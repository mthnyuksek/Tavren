"""Telegram botu: panel sürecinin içinde çalışır.

Akış:
- Yoklayıcı `getUpdates` ile uzun yoklar. Mesajlar bir kuyruğa girer, tek işçi sırayla cevaplar.
  Yoklama cevap sürerken de devam eder: onay düğmesine basılması cevabın ortasında gelir.
- Yalnızca kayıtlı (izinli) kullanıcıların özel sohbetlerinden gelen mesajlar işlenir; diğerleri
  günlüğe yazılıp yok sayılır (bot kimseye cevap vermez, varlığını belli etmez).
- Cevap akarken tek bir Telegram mesajı belli aralıklarla düzenlenir; 4000 karakteri aşınca yeni mesaj.
- Onay soruları izinli kullanıcılara Onayla/Reddet düğmeleriyle gider; biri cevaplayınca mesaj kapanır.
- Sesli mesaj (v0.8): indirilir, yerelde yazıya çevrilir, duyulan gösterilir, cevap yazıyla gelir.
  Asistan sesli_gonder kullanırsa ses sendVoice ile gelir.
- Fotoğraf / dosya (v0.17.2): indirilir, panel ekleriyle aynı yere (Alan/<dosyalar.sohbet_ek_klasoru>/) kaydedilir,
  mesaja `ek.dosyalar` olarak bağlanır (modele yalnızca yol gider; açıklama yazısı mesaj metni olur). Albüm
  (media_group_id) parçaları kısa bir beklemeyle tek mesajda toplanır. Bot API 20 MB'tan büyüğünü vermez.
"""

from __future__ import annotations

import asyncio
import contextlib
import html
import logging
import mimetypes
from collections.abc import Callable
from datetime import datetime
from typing import Any, Protocol

from tavren.cekirdek import kisilik
from tavren.cekirdek.onay import OnayIstegi
from tavren.istemciler.telegram import bicim
from tavren.istemciler.telegram.istemci import BotApi, TelegramHatasi
from tavren.istemciler.telegram.kayit import TelegramKaydi, kayit_ac
from tavren.saglayicilar.temel import AracCagrisi, MetinParcasi
from tavren.ses import SesDosyasi, duyma

log = logging.getLogger(__name__)

YAZIYOR_ARALIK = 4  # Telegram "yazıyor…" göstergesi ~5 sn sürer
ALBUM_BEKLEME = 1.5  # albümün parçaları ayrı güncellemeler olarak art arda gelir
TELEGRAM_AZAMI = 20 * 1024 * 1024  # Bot API getFile sınırı

YARDIM = ("Ben {ad}. Buradan yazdığın her şey bilgisayardaki ve paneldeki konuşmayla aynı sohbete gider.\n\n"
          "/durum  model ve hafıza durumu\n/yardim  bu mesaj\n\n"
          "Yazabilir, sesli mesaj, fotoğraf ya da dosya atabilirsin; ben yazıyla cevap veririm. Sesli cevap istersen söylemen yeter.")
YAZI_DEGIL = "Yazı, sesli mesaj, fotoğraf ve dosya alabiliyorum; bu türü henüz değil."
EK_BUYUK = "Bu dosya {mb} MB; Telegram botlara en fazla 20 MB'lık dosya veriyor. Panelden (sohbette ataç) yükleyebilirsin."
EK_ALINAMADI = "Dosyayı alamadım: {neden}"
SES_YOK = "Sesli mesajı şu an yazıya çeviremiyorum ({neden}). Yazarak dener misin?"
ANLASILMADI = "Sesinden bir şey anlayamadım, tekrar dener misin?"


def _ek_bilgisi(m: dict) -> dict | None:
    """Mesajdaki fotoğraf / dosya / video: indirilecek kimlik, kaydedilecek ad, bildirilen boyut."""
    zaman = datetime.fromtimestamp(m["date"]).strftime("%Y-%m-%d_%H-%M-%S") if m.get("date") else str(m.get("message_id"))
    if fotolar := m.get("photo"):  # aynı fotoğrafın boyutları; en büyüğü sonda
        f = max(fotolar, key=lambda x: ((x.get("width") or 0) * (x.get("height") or 0), x.get("file_size") or 0))
        return {"file_id": f["file_id"], "ad": f"telegram_{zaman}.jpg", "boyut": int(f.get("file_size") or 0)}
    for tur in ("document", "video", "animation"):
        if d := m.get(tur):
            ad = d.get("file_name")
            if not ad:
                uzanti = mimetypes.guess_extension(d.get("mime_type") or "") or ""
                ad = f"telegram_{zaman}{uzanti}"
            return {"file_id": d["file_id"], "ad": ad, "boyut": int(d.get("file_size") or 0)}
    return None


class Sohbet(Protocol):
    """Botun konuştuğu taraf (PanelApi): tek konuşma kilidi + canlı yayın onda."""
    ork: Any

    def mesgul(self) -> bool: ...

    def ek_kaydet(self, ad: str, veri: bytes) -> dict: ...

    async def cevapla(self, metin: str, kanal: str = "panel",
                      dinleyici: Callable[[Any], None] | None = None, ek: dict | None = None,
                      ses_hedefi: Callable[[SesDosyasi], Any] | None = None) -> str | None: ...


class AkanMesaj:
    """Akan cevabı bir ya da birkaç Telegram mesajına eşitler."""

    def __init__(self, bot: "TelegramBotu", sohbet_id: int):
        self.bot, self.sohbet_id = bot, sohbet_id
        self.metin = ""
        self._mesajlar: list[tuple[int, str]] = []  # (message_id, gönderilen parça)

    async def esitle(self) -> None:
        for i, parca in enumerate(bicim.bol(self.metin)):
            if i < len(self._mesajlar):
                kimlik, eski = self._mesajlar[i]
                if eski != parca:
                    await self.bot.duzenle(self.sohbet_id, kimlik, parca)
                    self._mesajlar[i] = (kimlik, parca)
            else:
                kimlik = await self.bot.gonder(self.sohbet_id, parca)
                self._mesajlar.append((kimlik, parca))

    @property
    def bos(self) -> bool:
        return not self._mesajlar


class TelegramBotu:
    def __init__(self, api: BotApi, kayit: TelegramKaydi, sohbet: Sohbet):
        self.api, self.kayit, self.sohbet = api, kayit, sohbet
        self.bot_adi = kayit.bot_adi
        self.hata: str | None = None
        self.calisiyor = False
        self._offset: int | None = None
        self._kuyruk: asyncio.Queue[tuple[int, str]] = asyncio.Queue()
        self._gorevler: set[asyncio.Task] = set()
        self._albumler: dict[str, dict] = {}  # media_group_id -> toplanan parçalar (v0.17.2)
        self._onay_mesajlari: dict[int, list[tuple[int, int, str]]] = {}  # kimlik -> (sohbet, mesaj, metin)
        self._onay_sonuclari: dict[int, str] = {}
        self._kapali = False

    def _ayar(self, ad: str) -> Any:
        return self.sohbet.ork.ayarlar.al(ad)

    def _gorev(self, coro) -> asyncio.Task:
        g = asyncio.create_task(coro)
        self._gorevler.add(g)
        g.add_done_callback(self._gorevler.discard)
        return g

    # ------------------------------------------------------------------ yaşam döngüsü
    def baslat(self) -> None:
        self.calisiyor = True
        self._gorev(self._yokla())
        self._gorev(self._isci())
        self.sohbet.ork.onay.dinle(self._onay_geldi, self._onay_kapandi)

    async def kapat(self) -> None:
        self._kapali = True
        self.calisiyor = False
        self.sohbet.ork.onay.birak(self._onay_geldi)
        for g in list(self._gorevler):
            g.cancel()
        for g in list(self._gorevler):
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await g

    def durum(self) -> dict[str, Any]:
        return {"bot": self.bot_adi, "calisiyor": self.calisiyor, "hata": self.hata,
                "izinliler": [{"id": k, "ad": v} for k, v in self.kayit.izinliler.items()]}

    # ------------------------------------------------------------------ Telegram'a yazma
    async def _cagir(self, yontem: str, **p: Any) -> Any:
        try:
            return await self.api.cagir(yontem, **p)
        except TelegramHatasi as e:
            if e.kod == 429 and e.bekle:
                await asyncio.sleep(min(e.bekle, 30))
                return await self.api.cagir(yontem, **p)
            raise

    async def _metinli(self, yontem: str, metin: str, **p: Any) -> Any:
        try:
            return await self._cagir(yontem, text=bicim.html(metin), parse_mode="HTML", **p)
        except TelegramHatasi as e:
            if "parse" not in str(e).lower() and "entit" not in str(e).lower():
                raise
            return await self._cagir(yontem, text=metin, **p)  # HTML reddedildi: düz metin

    async def gonder(self, sohbet_id: int, metin: str, klavye: dict | None = None) -> int:
        p: dict[str, Any] = {"chat_id": sohbet_id}
        if klavye:
            p["reply_markup"] = klavye
        sonuc = await self._metinli("sendMessage", metin, **p)
        return int(sonuc["message_id"])

    async def duzenle(self, sohbet_id: int, mesaj_id: int, metin: str) -> None:
        try:
            await self._metinli("editMessageText", metin, chat_id=sohbet_id, message_id=mesaj_id)
        except TelegramHatasi as e:
            if "not modified" not in str(e).lower():
                raise

    async def _guvenli_gonder(self, sohbet_id: int, metin: str) -> None:
        try:
            await self.gonder(sohbet_id, metin)
        except TelegramHatasi as e:
            log.warning("Telegram mesajı gönderilemedi: %s", e)

    # ------------------------------------------------------------------ gelen
    async def _yokla(self) -> None:
        bekleme = 1.0
        while True:
            uzun = self._ayar("telegram.yoklama_saniye")
            p: dict[str, Any] = {"timeout": uzun, "allowed_updates": ["message", "callback_query"]}
            if self._offset is not None:
                p["offset"] = self._offset
            try:
                guncellemeler = await self.api.cagir("getUpdates", zaman_asimi=uzun + 15, **p)
                self.hata, bekleme = None, 1.0
            except TelegramHatasi as e:
                if e.kod == 401:
                    self.hata = "Token geçersiz (bot silinmiş ya da token yenilenmiş olabilir): asistan telegram baglan"
                elif e.kod == 409:
                    self.hata = "Bu botu başka bir yer de dinliyor (ikinci bir panel ya da 'asistan telegram baglan' açık)."
                else:
                    self.hata = str(e)
                log.warning("Telegram yoklama hatası: %s", self.hata)
                await asyncio.sleep(e.bekle or bekleme)
                bekleme = min(bekleme * 2, 60)
                continue
            for g in guncellemeler or []:
                self._offset = int(g["update_id"]) + 1
                try:
                    await self._guncelleme(g)
                except Exception:
                    log.exception("Telegram güncellemesi işlenemedi")

    async def _guncelleme(self, g: dict[str, Any]) -> None:
        if "callback_query" in g:
            await self._dugme(g["callback_query"])
            return
        m = g.get("message")
        if not m:
            return
        kimden = (m.get("from") or {}).get("id")
        sohbet = m.get("chat") or {}
        if kimden not in self.kayit.izinliler or sohbet.get("type") != "private":
            log.warning("Telegram: izinsiz mesaj yok sayıldı (kullanıcı %s, sohbet türü %s)", kimden, sohbet.get("type"))
            return
        sohbet_id = int(sohbet["id"])
        metin = m.get("text")
        ses = m.get("voice") or m.get("audio") or m.get("video_note")
        ek = _ek_bilgisi(m) if ses is None else None
        if ek is not None:
            metin = m.get("caption") or ""
        if metin is None and ses is None:
            await self._guvenli_gonder(sohbet_id, YAZI_DEGIL)
            return
        if ek is not None and ek["boyut"] > TELEGRAM_AZAMI:
            await self._guvenli_gonder(sohbet_id, EK_BUYUK.format(mb=round(ek["boyut"] / 1024 / 1024)))
            return
        if ek is not None and (grup := m.get("media_group_id")):
            self._albume_ekle(str(grup), sohbet_id, metin, ek)
            return
        if metin is not None and metin.startswith("/"):
            await self._komut(sohbet_id, metin.split()[0].split("@")[0].lower())
            return
        if ses is not None and (neden := duyma.eksik(self.sohbet.ork.ayarlar)) is not None:
            await self._guvenli_gonder(sohbet_id, SES_YOK.format(neden=neden))
            return
        await self._siraya(sohbet_id, metin, ses["file_id"] if ses else None, [ek] if ek else [])

    async def _siraya(self, sohbet_id: int, metin: str | None, ses_kimligi: str | None, ekler: list[dict]) -> None:
        if self.sohbet.mesgul() or not self._kuyruk.empty():
            await self._guvenli_gonder(sohbet_id, "(Önceki mesajı cevaplıyorum, sıradasın.)")
        await self._kuyruk.put((sohbet_id, metin, ses_kimligi, ekler))

    def _albume_ekle(self, grup: str, sohbet_id: int, metin: str, ek: dict) -> None:
        """Albüm parçaları ayrı güncellemelerle gelir; son parçadan ALBUM_BEKLEME sn sonra tek mesaj olur."""
        simdi = asyncio.get_running_loop().time()
        a = self._albumler.get(grup)
        if a is None:
            a = self._albumler[grup] = {"sohbet": sohbet_id, "metin": "", "ekler": [], "son": simdi}
            self._gorev(self._album_bitir(grup))
        a["ekler"].append(ek)
        a["metin"] = a["metin"] or metin  # açıklama albümde yalnızca bir parçada gelir
        a["son"] = simdi

    async def _album_bitir(self, grup: str) -> None:
        dongu = asyncio.get_running_loop()
        while (kalan := self._albumler[grup]["son"] + ALBUM_BEKLEME - dongu.time()) > 0:
            await asyncio.sleep(kalan)
        a = self._albumler.pop(grup)
        await self._siraya(a["sohbet"], a["metin"], None, a["ekler"])

    async def _komut(self, sohbet_id: int, komut: str) -> None:
        if komut == "/durum":
            d = self.sohbet.ork.durum()
            satirlar = [f"{k}: {v}" for k, v in d.items()]
            satirlar.append(f"mesgul: {'evet' if self.sohbet.mesgul() else 'hayır'}")
            await self._guvenli_gonder(sohbet_id, "\n".join(satirlar))
        else:  # /start, /yardim, /help ve bilinmeyenler
            try:
                ad = kisilik.yukle(self.sohbet.ork.kasa)["ad"]
            except kisilik.KisilikHatasi:
                ad = "Asistan"
            await self._guvenli_gonder(sohbet_id, YARDIM.format(ad=ad))

    # ------------------------------------------------------------------ cevap
    async def _isci(self) -> None:
        while True:
            sohbet_id, metin, ses_kimligi, ekler = await self._kuyruk.get()
            try:
                if ekler:
                    if (kayitli := await self._ekleri_kaydet(sohbet_id, ekler)):
                        await self._cevapla(sohbet_id, metin or "", {"dosyalar": kayitli})
                elif ses_kimligi is None:
                    await self._cevapla(sohbet_id, metin)
                elif (metin := await self._sesi_yaziya(sohbet_id, ses_kimligi)):
                    await self._cevapla(sohbet_id, metin, {"sesli": True})
            except Exception as e:
                log.exception("Telegram cevabı başarısız")
                await self._guvenli_gonder(sohbet_id, f"Hata: {e}")

    async def _yaziyor(self, sohbet_id: int) -> None:
        while True:
            with contextlib.suppress(TelegramHatasi):
                await self.api.cagir("sendChatAction", chat_id=sohbet_id, action="typing")
            await asyncio.sleep(YAZIYOR_ARALIK)

    async def _ekleri_kaydet(self, sohbet_id: int, ekler: list[dict]) -> list[dict]:
        """İndirip panel ekleriyle aynı klasöre kaydeder; nereye kaydedildiğini kullanıcıya gösterir."""
        with contextlib.suppress(TelegramHatasi):
            await self._cagir("sendChatAction", chat_id=sohbet_id, action="upload_document")
        kayitli = []
        for ek in ekler:
            try:
                veri = await self.api.dosya_indir(ek["file_id"], TELEGRAM_AZAMI)
                kayitli.append(await asyncio.to_thread(self.sohbet.ek_kaydet, ek["ad"], veri))
            except Exception as e:  # indirme / boyut sınırı / klasör ayarı
                log.warning("Telegram eki alınamadı (%s): %s", ek["ad"], e)
                await self._guvenli_gonder(sohbet_id, EK_ALINAMADI.format(neden=e))
        if kayitli:
            with contextlib.suppress(TelegramHatasi):
                await self._cagir("sendMessage", chat_id=sohbet_id, parse_mode="HTML",
                                  text="\n".join(f"📎 <i>{html.escape(k['yol'])}</i>" for k in kayitli))
        return kayitli

    async def _sesi_yaziya(self, sohbet_id: int, ses_kimligi: str) -> str | None:
        """Sesli mesajı indirip yazıya çevirir; duyulanı kullanıcıya gösterir (yanlış anlaşıldıysa görsün)."""
        with contextlib.suppress(TelegramHatasi):
            await self._cagir("sendChatAction", chat_id=sohbet_id, action="typing")
        try:
            veri = await self.api.dosya_indir(ses_kimligi)
            ork = self.sohbet.ork
            metin = await asyncio.to_thread(duyma.yaziya_cevir, ork.kasa, ork.ayarlar, veri)
        except (TelegramHatasi, duyma.DuymaHatasi) as e:
            log.warning("Telegram sesli mesajı yazıya çevrilemedi: %s", e)
            await self._guvenli_gonder(sohbet_id, SES_YOK.format(neden=e))
            return None
        if not metin:
            await self._guvenli_gonder(sohbet_id, ANLASILMADI)
            return None
        with contextlib.suppress(TelegramHatasi):
            await self._cagir("sendMessage", chat_id=sohbet_id, text=f"🎤 <i>{html.escape(metin)}</i>",
                              parse_mode="HTML")
        return metin

    async def sesli_gonder(self, sohbet_id: int, dosya: SesDosyasi) -> None:
        await self.api.dosya_gonder("sendVoice", "voice", "asistan.ogg", dosya.yol.read_bytes(), "audio/ogg",
                                    chat_id=sohbet_id, duration=max(1, round(dosya.sure)))

    async def bildir(self, metin: str) -> None:
        """Asistan'nın kendiliğinden mesajı (hatırlatma, görev sonucu): tüm izinli kullanıcılara. Hata yutulur."""
        for kullanici in self.kayit.izinliler:
            for parca in bicim.bol(metin):
                await self._guvenli_gonder(kullanici, parca)

    async def sesli_bildir(self, dosya: SesDosyasi) -> None:
        for kullanici in self.kayit.izinliler:
            try:
                await self.sesli_gonder(kullanici, dosya)
            except TelegramHatasi as e:
                log.warning("Sesli mesaj Telegram'a gönderilemedi: %s", e)

    async def _cevapla(self, sohbet_id: int, metin: str, ek: dict | None = None) -> None:
        akan = AkanMesaj(self, sohbet_id)
        degisti = asyncio.Event()

        def dinleyici(olay: Any) -> None:
            if isinstance(olay, MetinParcasi):
                akan.metin += olay.metin
                degisti.set()
            elif isinstance(olay, AracCagrisi) and akan.metin and not akan.metin.endswith("\n\n"):
                akan.metin += "\n\n"  # araçtan sonra yeni paragraf (terminal/panelle aynı)

        son = asyncio.Event()

        async def guncelle() -> None:
            # İptal EDİLMEZ, kendisi biter: gönderim ortasında iptal, Telegram'a ulaşmış ama kimliği
            # alınamamış bir mesaj bırakır ve son eşitleme onu bir daha gönderirdi (çift mesaj).
            while not son.is_set():
                await degisti.wait()
                degisti.clear()
                if son.is_set():
                    break
                with contextlib.suppress(TelegramHatasi):
                    await akan.esitle()
                with contextlib.suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(son.wait(), self._ayar("telegram.duzenleme_saniye"))

        yaziyor = self._gorev(self._yaziyor(sohbet_id))
        guncelleyici = self._gorev(guncelle())
        try:
            hata = await self.sohbet.cevapla(metin, "telegram", dinleyici, ek=ek,
                                             ses_hedefi=lambda d: self.sesli_gonder(sohbet_id, d))
        finally:
            son.set()
            degisti.set()
            with contextlib.suppress(Exception):
                await guncelleyici
            yaziyor.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await yaziyor
        await akan.esitle()
        if hata:
            await self._guvenli_gonder(sohbet_id, f"Hata: {hata}")
        elif akan.bos:
            await self._guvenli_gonder(sohbet_id, "(boş cevap)")

    # ------------------------------------------------------------------ onay soruları
    def _onay_geldi(self, istek: OnayIstegi) -> None:
        if self._kapali or not self._ayar("telegram.onay_sorulari"):
            return
        if self._ayar("telegram.onay_yalniz_telegramdan") and self.sohbet.ork.tur_kanali != "telegram":
            return  # bilgisayardan/panelden gelen işin onayı telefona düşmesin (v0.19.1)
        self._gorev(self._onay_gonder(istek))

    async def _onay_gonder(self, istek: OnayIstegi) -> None:
        metin = f"İzin istiyor: {istek.ozet}"
        if istek.ayrinti and istek.ayrinti.strip() != istek.ozet.strip():
            metin += f"\n\n{istek.ayrinti[:1500]}"
        k = istek.kimlik
        klavye = {"inline_keyboard": [[{"text": "Onayla", "callback_data": f"onay:{k}:1"},
                                       {"text": "Reddet", "callback_data": f"onay:{k}:0"}]]}
        for kullanici in self.kayit.izinliler:
            try:
                mesaj_id = await self.gonder(kullanici, metin, klavye)
                self._onay_mesajlari.setdefault(k, []).append((kullanici, mesaj_id, metin))
            except TelegramHatasi as e:
                log.warning("Onay sorusu Telegram'a gönderilemedi: %s", e)
        if k not in self.sohbet.ork.onay.bekleyenler:  # biz gönderirken başka yerden cevaplandı
            await self._onay_kapat(k)

    def _onay_kapandi(self, kimlik: int) -> None:
        if not self._kapali and kimlik in self._onay_mesajlari:
            self._gorev(self._onay_kapat(kimlik))

    async def _onay_kapat(self, kimlik: int) -> None:
        sonuc = self._onay_sonuclari.pop(kimlik, "Kapandı (başka yerden cevaplandı ya da süresi doldu).")
        for sohbet_id, mesaj_id, metin in self._onay_mesajlari.pop(kimlik, []):
            with contextlib.suppress(TelegramHatasi):
                await self.duzenle(sohbet_id, mesaj_id, f"{metin}\n\n{sonuc}")  # düğmeler kalkar

    async def _dugme(self, cq: dict[str, Any]) -> None:
        kimden = (cq.get("from") or {}).get("id")
        veri = str(cq.get("data", ""))
        cevap = "Bu soru artık geçerli değil."
        if kimden not in self.kayit.izinliler:
            cevap = "Yetkin yok."
        elif veri.startswith("onay:"):
            with contextlib.suppress(ValueError):
                _, k, e = veri.split(":")
                onay = e == "1"
                neden = "kullanıcı Telegram'dan onayladı" if onay else "kullanıcı Telegram'dan reddetti"
                if self.sohbet.ork.onay.karar(int(k), onay, neden):
                    cevap = "Onaylandı." if onay else "Reddedildi."
                    self._onay_sonuclari[int(k)] = cevap
        with contextlib.suppress(TelegramHatasi):
            await self.api.cagir("answerCallbackQuery", callback_query_id=cq.get("id"), text=cevap)


# ---------------------------------------------------------------------- kurulum
def bot_kur(kasa, sohbet: Sohbet) -> TelegramBotu | None:
    """Kayıt hazırsa ve ayar açıksa botu kurar (başlatmaz)."""
    if not sohbet.ork.ayarlar.al("telegram.etkin"):
        return None
    kayit = kayit_ac(kasa)
    if not kayit.hazir:
        return None
    return TelegramBotu(BotApi(kayit.token, sohbet.ork.ayarlar.al("telegram.api_adresi")), kayit, sohbet)


async def eslestir(api: BotApi, sure: float, yoklama: int = 25) -> tuple[int, str] | None:
    """Bota özelden ilk yazan kişiyi döndürür (id, ad). Bekleyen eski güncellemeler önce atlanır."""
    eski = await api.cagir("getUpdates", timeout=0)
    offset = (int(eski[-1]["update_id"]) + 1) if eski else None
    bitis = asyncio.get_running_loop().time() + sure
    while (kalan := bitis - asyncio.get_running_loop().time()) > 0:
        p: dict[str, Any] = {"timeout": int(min(yoklama, max(kalan, 1)))}
        if offset is not None:
            p["offset"] = offset
        for g in await api.cagir("getUpdates", zaman_asimi=p["timeout"] + 15, **p):
            offset = int(g["update_id"]) + 1
            m = g.get("message") or {}
            kimden = m.get("from") or {}
            if (m.get("chat") or {}).get("type") == "private" and kimden.get("id"):
                await api.cagir("getUpdates", offset=offset, timeout=0)  # onayla: bot bunu yeniden işlemesin
                ad = " ".join(x for x in (kimden.get("first_name"), kimden.get("last_name")) if x)
                if kimden.get("username"):
                    ad += f" (@{kimden['username']})"
                return int(kimden["id"]), ad.strip() or str(kimden["id"])
    return None
