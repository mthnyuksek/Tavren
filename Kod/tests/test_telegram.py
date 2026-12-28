"""v0.7: Telegram istemcisi. Gerçek Telegram yerine yerel sahte Bot API sunucusu (panelin HTTP sunucusuyla)."""

import asyncio
import re

import pytest

import sahte_ses

from tavren.cekirdek.ayarlar import Ayarlar
from tavren.cekirdek.kasa import Kasa
from tavren.cekirdek.orkestrator import Orkestrator
from tavren.istemciler import cli
from tavren.istemciler.panel import http
from tavren.istemciler.panel.api import PanelApi
from tavren.istemciler.panel.erisim import Erisim
from tavren.istemciler.telegram import bicim
from tavren.istemciler.telegram.bot import TelegramBotu, bot_kur, eslestir
from tavren.istemciler.telegram.istemci import BotApi, TelegramHatasi, _parcali_coz
from tavren.istemciler.telegram.kayit import kayit_ac
from tavren.saglayicilar.temel import Bitti, MetinParcasi, Saglayici, Yetenekler

TOKEN = "123:gizli"
BEN, YABANCI = 1001, 2002


def _cok_parcali_coz(govde: bytes, tur: str) -> dict:
    """multipart/form-data -> {alan: metin | bayt}."""
    sinir = tur.split("boundary=", 1)[1].encode()
    sonuc = {}
    for parca in govde.split(b"--" + sinir)[1:-1]:
        bas, _, icerik = parca.strip(b"\r\n").partition(b"\r\n\r\n")
        ad = re.search(rb'name="([^"]+)"', bas).group(1).decode()
        sonuc[ad] = icerik if b"filename=" in bas else icerik.decode("utf-8")
    return sonuc


class SahteTelegram:
    """Bot API'nin kullandığımız kadarı: getUpdates (uzun yoklama, offset), sendMessage, editMessageText..."""

    def __init__(self):
        self.guncellemeler: list[dict] = []
        self.cagrilar: list[tuple[str, dict]] = []
        self.mesajlar: dict[int, dict] = {}       # message_id -> {chat, text, reply_markup}
        self.hatalar: dict[str, list[tuple[int, str]]] = {}
        self._yeni = asyncio.Event()
        self._no = 0
        self._mesaj_no = 500
        self.dosyalar: dict[str, bytes] = {}      # file_path -> bayt (getFile + /file/ indirme)

    def ekle(self, **guncelleme):
        self._no += 1
        self.guncellemeler.append({"update_id": self._no, **guncelleme})
        self._yeni.set()

    def yaz(self, kimden, metin, tur="private"):
        self.ekle(message={"message_id": self._no, "from": {"id": kimden, "first_name": "Mete"},
                           "chat": {"id": kimden, "type": tur}, "text": metin})

    def gonderilen(self, sohbet):
        return [m["text"] for _, m in sorted(self.mesajlar.items()) if m["chat"] == sohbet]

    def cagrilan(self, yontem):
        return [p for y, p in self.cagrilar if y == yontem]

    async def isle(self, i):
        if (d := re.match(r"^/file/bot(?P<t>[^/]+)/(?P<yol>.+)$", i.yol)):  # dosya indirme (sesli mesaj)
            if d["t"] != TOKEN or d["yol"] not in self.dosyalar:
                return http.Cevap.json({"ok": False}, 404)
            return http.Cevap(200, self.dosyalar[d["yol"]], "audio/ogg")
        m = re.match(r"^/bot(?P<t>[^/]+)/(?P<y>\w+)$", i.yol)
        if not m or m["t"] != TOKEN:
            return http.Cevap.json({"ok": False, "error_code": 401, "description": "Unauthorized"}, 401)
        yontem = m["y"]
        tur = i.basliklar.get("content-type", "")
        p = _cok_parcali_coz(i.govde, tur) if tur.startswith("multipart/") else i.json()
        self.cagrilar.append((yontem, p))
        if self.hatalar.get(yontem):
            kod, aciklama = self.hatalar[yontem].pop(0)
            return http.Cevap.json({"ok": False, "error_code": kod, "description": aciklama}, kod)
        sonuc = True
        if yontem == "getUpdates":
            offset = p.get("offset")
            if offset is not None:
                self.guncellemeler = [g for g in self.guncellemeler if g["update_id"] >= offset]
            if not self.guncellemeler and p.get("timeout"):
                self._yeni.clear()
                try:
                    await asyncio.wait_for(self._yeni.wait(), p["timeout"])
                except asyncio.TimeoutError:
                    pass
            sonuc = list(self.guncellemeler)
        elif yontem == "getMe":
            sonuc = {"id": 1, "username": "asistan_test_bot"}
        elif yontem == "sendMessage":
            self._mesaj_no += 1
            self.mesajlar[self._mesaj_no] = {"chat": p["chat_id"], "text": p["text"], "markup": p.get("reply_markup")}
            sonuc = {"message_id": self._mesaj_no}
        elif yontem == "getFile":
            yol = next((y for y in self.dosyalar if y.rsplit("/", 1)[-1].split(".")[0] == p["file_id"]),
                       f"voice/{p['file_id']}.oga")
            sonuc = {"file_id": p["file_id"], "file_path": yol, "file_size": len(self.dosyalar.get(yol, b""))}
        elif yontem == "sendVoice":
            self._mesaj_no += 1
            sonuc = {"message_id": self._mesaj_no}
        elif yontem == "editMessageText":
            mesaj = self.mesajlar[p["message_id"]]
            if mesaj["text"] == p["text"] and mesaj["markup"] is None:
                return http.Cevap.json({"ok": False, "error_code": 400, "description": "Bad Request: message is not modified"}, 400)
            mesaj.update(text=p["text"], markup=p.get("reply_markup"))
        return http.Cevap.json({"ok": True, "result": sonuc})


class Sahte(Saglayici):
    def __init__(self, parcalar=("Mer", "haba **dostum**")):
        self.parcalar = parcalar
        self.yetenekler = Yetenekler()
        self.istekler = []

    @classmethod
    def ayarlardan(cls, model, ayarlar, kasa):
        raise NotImplementedError

    async def sohbet(self, istek):
        self.istekler.append(istek)
        for p in self.parcalar:
            yield MetinParcasi(p)
            await asyncio.sleep(0.01)
        yield Bitti("".join(self.parcalar), "sahte")


async def bekle(kosul, sure=5.0):
    bitis = asyncio.get_running_loop().time() + sure
    while not kosul():
        if asyncio.get_running_loop().time() > bitis:
            raise AssertionError("koşul gerçekleşmedi")
        await asyncio.sleep(0.02)


@pytest.fixture
def kasa(tmp_path):
    k = Kasa.olustur(tmp_path / "K")
    a = Ayarlar(k)
    a.ayarla("telegram.yoklama_saniye", 1)
    a.ayarla("telegram.duzenleme_saniye", 0.5)
    return k


class Ortam:
    def __init__(self, kasa, saglayici=None):
        self.kasa = kasa
        self.tg = SahteTelegram()
        self.saglayici = saglayici or Sahte()

    async def __aenter__(self):
        self.sunucu = await http.baslat("127.0.0.1", 0, self.tg.isle)
        self.adres = f"http://127.0.0.1:{self.sunucu.sockets[0].getsockname()[1]}"
        Ayarlar(self.kasa).ayarla("telegram.api_adresi", self.adres)
        kayit = kayit_ac(self.kasa)
        kayit.token_yaz(TOKEN, "asistan_test_bot")
        kayit.izinli_ekle(BEN, "Mete")
        self.ork = Orkestrator(self.kasa, saglayici_uret=lambda t, a, k: self.saglayici)
        self.api = PanelApi(self.ork, Erisim(self.kasa.sistem / "erisim.json"))
        self.api.baslat()
        self.bot = bot_kur(self.kasa, self.api)
        assert isinstance(self.bot, TelegramBotu)
        self.api.telegram = self.bot
        self.bot.baslat()
        return self

    async def __aexit__(self, *a):
        await self.bot.kapat()
        self.sunucu.close()
        await self.api.kapat()
        await self.ork.kapat()


# ------------------------------------------------------------------ biçim + istemci
def test_bol_ve_html():
    uzun = ("satır " * 50 + "\n") * 30
    parcalar = bicim.bol(uzun, 1000)
    assert all(len(p) <= 1000 for p in parcalar) and len(parcalar) > 1
    assert "".join(parcalar).replace("\n", "").replace(" ", "") == uzun.replace("\n", "").replace(" ", "")
    assert bicim.bol("   ") == []
    h = bicim.html("# Başlık\n**kalın** ve `a<b` <script>\n```py\nx = 1 < 2\n```\nyarım **işaret")
    assert "<b>Başlık</b>" in h and "<b>kalın</b>" in h and "<code>a&lt;b</code>" in h
    assert "&lt;script&gt;" in h and "<pre>x = 1 &lt; 2</pre>" in h and "yarım **işaret" in h


def test_parcali_cozme():
    assert _parcali_coz(b"4\r\nWiki\r\n5\r\npedia\r\n0\r\n\r\n") == b"Wikipedia"


def test_kayit(kasa):
    k = kayit_ac(kasa)
    assert not k.hazir
    k.token_yaz("a:b", "bot1")
    k.izinli_ekle(5, "Ali")
    k = kayit_ac(kasa)  # diskten
    assert k.hazir and k.izinliler == {5: "Ali"} and k.bot_adi == "bot1"
    k.token_yaz("c:d", "bot2")  # başka bot: izinler sıfırlanır
    assert k.izinliler == {} and not k.hazir
    k.kaldir()
    assert not (kasa.sistem / "telegram.json").exists()


def test_bot_kur_kosullari(kasa):
    async def calis():
        ork = Orkestrator(kasa, saglayici_uret=lambda t, a, k: Sahte())
        api = PanelApi(ork, Erisim(kasa.sistem / "erisim.json"))
        assert bot_kur(kasa, api) is None                     # kayıt yok
        k = kayit_ac(kasa)
        k.token_yaz(TOKEN, "b")
        assert bot_kur(kasa, api) is None                     # izinli yok
        k.izinli_ekle(BEN, "Mete")
        assert bot_kur(kasa, api) is not None
        Ayarlar(kasa).ayarla("telegram.etkin", False)
        await ork.yeniden_baslat()
        assert bot_kur(kasa, api) is None                     # ayarla kapalı
        await ork.kapat()
    asyncio.run(calis())


def test_istemci_hatalari(kasa):
    async def calis():
        async with Ortam(kasa) as o:
            with pytest.raises(TelegramHatasi) as e:
                await BotApi("yanlis:token", o.adres).cagir("getMe")
            assert e.value.kod == 401 and "yanlis" not in str(e.value)
            with pytest.raises(TelegramHatasi) as e:
                await BotApi(TOKEN, "http://127.0.0.1:1").cagir("getMe")
            assert e.value.kod == 0
    asyncio.run(calis())


# ------------------------------------------------------------------ sohbet
def test_mesaj_cevap_ve_arsiv(kasa):
    async def calis():
        async with Ortam(kasa) as o:
            o.tg.yaz(BEN, "selam")
            await bekle(lambda: o.tg.gonderilen(BEN) == ["Merhaba <b>dostum</b>"])
            assert o.tg.cagrilan("sendChatAction")
            mesajlar = o.ork.arsiv.son(10)
            assert [(m.rol, m.icerik, m.kanal) for m in mesajlar][-2:] == [
                ("kullanici", "selam", "telegram"), ("asistan", "Merhaba **dostum**", "telegram")]
            assert "selam" in o.saglayici.istekler[0].mesajlar[-1].icerik
    asyncio.run(calis())


def test_izinsiz_ve_grup_mesaji_yok_sayilir(kasa):
    async def calis():
        async with Ortam(kasa) as o:
            o.tg.yaz(YABANCI, "ben de konuşayım")
            o.tg.yaz(BEN, "gruptan", tur="group")
            o.tg.yaz(BEN, "/yardim")  # en son işlenen; buna cevap geldiyse öncekiler de işlendi
            await bekle(lambda: o.tg.gonderilen(BEN))
            assert o.ork.arsiv.sayi() == 0 and not o.saglayici.istekler
            assert not o.tg.gonderilen(YABANCI)
            assert "Asistan" in o.tg.gonderilen(BEN)[0] and "/durum" in o.tg.gonderilen(BEN)[0]
    asyncio.run(calis())


def test_durum_komutu_ve_yazi_olmayan(kasa):
    async def calis():
        async with Ortam(kasa) as o:
            o.tg.yaz(BEN, "/durum@asistan_test_bot")
            o.tg.ekle(message={"message_id": 9, "from": {"id": BEN}, "chat": {"id": BEN, "type": "private"},
                               "sticker": {"file_id": "x"}})
            await bekle(lambda: len(o.tg.gonderilen(BEN)) == 2)
            durum, cikartma = o.tg.gonderilen(BEN)
            assert "sohbet_modeli" in durum and "mesgul: hayır" in durum
            assert "bu türü henüz değil" in cikartma
    asyncio.run(calis())


def _sesli_yaz(tg, kimlik, soz):
    tg.dosyalar[f"voice/{kimlik}.oga"] = soz.encode("utf-8")   # sahte duyucu baytları metin sayar
    tg.ekle(message={"message_id": 10, "from": {"id": BEN}, "chat": {"id": BEN, "type": "private"},
                     "voice": {"file_id": kimlik, "duration": 2}})


def test_sesli_mesaj_yaziya_cevrilir_cevap_yazili(kasa):
    sahte_ses.kur(kasa, ses_modeli=False)

    async def calis():
        async with Ortam(kasa) as o:
            _sesli_yaz(o.tg, "s1", "yarın hava nasıl olacak")
            # akan cevap düzenlenerek tamamlanır: son hâlini bekle
            await bekle(lambda: o.tg.gonderilen(BEN)[1:] == ["Merhaba <b>dostum</b>"])
            duyulan, cevap = o.tg.gonderilen(BEN)
            assert duyulan == "🎤 <i>yarın hava nasıl olacak</i>"
            assert cevap == "Merhaba <b>dostum</b>"
            kul = o.ork.arsiv.son(2)[0]
            assert kul.icerik == "yarın hava nasıl olacak" and kul.kanal == "telegram" and kul.ek == {"sesli": True}
            assert "· Telegram · sesli] yarın hava" in o.saglayici.istekler[-1].mesajlar[-1].icerik
            assert not o.tg.cagrilan("sendVoice")                       # istenmedikçe ses yok

            _sesli_yaz(o.tg, "s2", "   ")                              # boş konuşma
            await bekle(lambda: len(o.tg.gonderilen(BEN)) == 3)
            assert "anlayamadım" in o.tg.gonderilen(BEN)[-1]

            Ayarlar(kasa).ayarla("ses.duyma", False)
            await o.ork.yeniden_baslat()
            _sesli_yaz(o.tg, "s3", "kapalıyken")
            await bekle(lambda: len(o.tg.gonderilen(BEN)) == 4)
            assert "yazıya çeviremiyorum" in o.tg.gonderilen(BEN)[-1]
            assert len(o.ork.arsiv.son(10)) == 2
    asyncio.run(calis())


class SesliCevap(Sahte):
    """Cevabın ortasında Asistan'nın sesli_gonder'i kullanması (köprü yerine doğrudan orkestratör)."""

    def __init__(self):
        super().__init__(parcalar=("Sesli gönderdim.",))
        self.ork = None
        self.sonuc = None

    async def sohbet(self, istek):
        self.sonuc = await self.ork._ses_istegi({"metin": "Merhaba, bu benim sesim."})
        async for o in super().sohbet(istek):
            yield o


def test_istenince_sesli_cevap_telegrama_gider(kasa):
    pytest.importorskip("av")
    sahte_ses.kur(kasa)

    async def calis():
        s = SesliCevap()
        async with Ortam(kasa, s) as o:
            s.ork = o.ork
            o.tg.yaz(BEN, "bunu sesli söyler misin")
            await bekle(lambda: o.tg.cagrilan("sendVoice") and o.tg.gonderilen(BEN))
            ses = o.tg.cagrilan("sendVoice")[0]
            assert ses["chat_id"] == str(BEN) and ses["duration"] == "1" and ses["voice"][:4] == b"OggS"
            assert s.sonuc == {"tamam": True, "neden": "Ses gönderildi (1 sn)."}
            await bekle(lambda: o.ork.arsiv.son(1)[0].rol == "asistan")
            assert o.ork.arsiv.son(1)[0].ek["sesler"][0].startswith("Ekler/Ses/")
    asyncio.run(calis())


def test_uzun_cevap_bolunur_ve_sira(kasa):
    async def calis():
        uzun = ("kelime " * 100 + "\n") * 12   # ~8400 karakter
        async with Ortam(kasa, Sahte(parcalar=(uzun[:3000], uzun[3000:]))) as o:
            o.tg.yaz(BEN, "bir")
            o.tg.yaz(BEN, "iki")
            await bekle(lambda: len(o.ork.arsiv.son(10)) == 4, 10)
            await bekle(lambda: len([t for t in o.tg.gonderilen(BEN) if "kelime" in t]) == 6, 10)
            gonderilen = o.tg.gonderilen(BEN)
            assert any("sıradasın" in t for t in gonderilen)
            assert all(len(t) <= 4096 for t in gonderilen)
            assert [m.icerik for m in o.ork.arsiv.son(10) if m.rol == "kullanici"] == ["bir", "iki"]
    asyncio.run(calis())


def test_html_reddedilirse_duz_metin(kasa):
    async def calis():
        async with Ortam(kasa, Sahte(parcalar=("tamam",))) as o:
            o.tg.hatalar["sendMessage"] = [(400, "Bad Request: can't parse entities")]
            o.tg.yaz(BEN, "selam")
            await bekle(lambda: o.tg.gonderilen(BEN) == ["tamam"])
            ilk, ikinci = o.tg.cagrilan("sendMessage")[:2]
            assert ilk.get("parse_mode") == "HTML" and "parse_mode" not in ikinci
    asyncio.run(calis())


def test_saglayici_hatasi_bildirilir(kasa):
    from tavren.saglayicilar.temel import SaglayiciHatasi

    class Bozuk(Sahte):
        async def sohbet(self, istek):
            raise SaglayiciHatasi("limit doldu")
            yield

    async def calis():
        async with Ortam(kasa, Bozuk()) as o:
            o.tg.yaz(BEN, "selam")
            await bekle(lambda: any("limit doldu" in t for t in o.tg.gonderilen(BEN)))
    asyncio.run(calis())


def test_yoklama_hatasi_sonra_toparlanir(kasa):
    async def calis():
        async with Ortam(kasa) as o:
            pass
        o2 = Ortam(kasa)
        o2.tg = SahteTelegram()
        o2.tg.hatalar["getUpdates"] = [(409, "Conflict: terminated by other getUpdates request")]
        async with o2:
            await bekle(lambda: o2.bot.hata is not None and "başka bir yer" in o2.bot.hata)
            o2.tg.yaz(BEN, "selam")
            await bekle(lambda: o2.tg.gonderilen(BEN), 8)
            assert o2.bot.hata is None
    asyncio.run(calis())


# ------------------------------------------------------------------ onay
def test_onay_dugmesi(kasa):
    async def calis():
        async with Ortam(kasa) as o:
            o.ork._tur_kanal = "telegram"  # soru Telegram'dan gelen mesajın cevabında
            soru = asyncio.create_task(o.ork.onay.iste("komut_calistir", "Komut: dir", "dir C:\\"))
            await bekle(lambda: any(m["markup"] for m in o.tg.mesajlar.values()))
            mesaj_id, mesaj = next((k, m) for k, m in o.tg.mesajlar.items() if m["markup"])
            assert "Komut: dir" in mesaj["text"] and "dir C:\\" in mesaj["text"]
            dugmeler = mesaj["markup"]["inline_keyboard"][0]
            o.tg.ekle(callback_query={"id": "x1", "from": {"id": YABANCI}, "data": dugmeler[0]["callback_data"]})
            o.tg.ekle(callback_query={"id": "x2", "from": {"id": BEN}, "data": dugmeler[0]["callback_data"]})
            onay, neden = await asyncio.wait_for(soru, 5)
            assert onay and "Telegram" in neden
            await bekle(lambda: len(o.tg.cagrilan("answerCallbackQuery")) == 2)
            cevaplar = {p["callback_query_id"]: p["text"] for p in o.tg.cagrilan("answerCallbackQuery")}
            assert cevaplar == {"x1": "Yetkin yok.", "x2": "Onaylandı."}
            await bekle(lambda: o.tg.mesajlar[mesaj_id]["markup"] is None)
            assert o.tg.mesajlar[mesaj_id]["text"].endswith("Onaylandı.")
            # Geç kalan düğme
            o.tg.ekle(callback_query={"id": "x3", "from": {"id": BEN}, "data": dugmeler[1]["callback_data"]})
            await bekle(lambda: len(o.tg.cagrilan("answerCallbackQuery")) == 3)
            assert o.tg.cagrilan("answerCallbackQuery")[-1]["text"] == "Bu soru artık geçerli değil."
    asyncio.run(calis())


def test_onay_baska_yerden_cevaplaninca_kapanir(kasa):
    async def calis():
        async with Ortam(kasa) as o:
            o.ork._tur_kanal = "telegram"
            soru = asyncio.create_task(o.ork.onay.iste("komut_calistir", "Komut: ls", ""))
            await bekle(lambda: any(m["markup"] for m in o.tg.mesajlar.values()))
            mesaj_id = next(k for k, m in o.tg.mesajlar.items() if m["markup"])
            o.ork.onay.karar(next(iter(o.ork.onay.bekleyenler)), False)  # ör. panelden reddedildi
            assert (await soru)[0] is False
            await bekle(lambda: o.tg.mesajlar[mesaj_id]["markup"] is None)
            assert "başka yerden" in o.tg.mesajlar[mesaj_id]["text"]
    asyncio.run(calis())


def test_onay_yalniz_telegramdan(kasa):
    async def calis():
        async with Ortam(kasa) as o:
            for kanal in (None, "panel", "cli", "zamanlayici", "uyandirma"):  # Telegram'a düşmez
                o.ork._tur_kanal = kanal
                soru = asyncio.create_task(o.ork.onay.iste("komut_calistir", "Komut: ls", ""))
                await asyncio.sleep(0.2)
                assert not o.tg.cagrilan("sendMessage"), kanal
                o.ork.onay.karar(next(iter(o.ork.onay.bekleyenler)), False)
                await soru
            o.ork.ayarlar.ayarla("telegram.onay_yalniz_telegramdan", False)  # eski davranış: hepsi gider
            o.ork._tur_kanal = "panel"
            soru = asyncio.create_task(o.ork.onay.iste("komut_calistir", "Komut: ls", ""))
            await bekle(lambda: o.tg.cagrilan("sendMessage"))
            o.ork.onay.karar(next(iter(o.ork.onay.bekleyenler)), False)
            await soru
    asyncio.run(calis())


def test_onay_sorulari_kapali(kasa):
    async def calis():
        Ayarlar(kasa).ayarla("telegram.onay_sorulari", False)
        async with Ortam(kasa) as o:
            soru = asyncio.create_task(o.ork.onay.iste("komut_calistir", "Komut: ls", ""))
            await asyncio.sleep(0.5)
            assert not o.tg.cagrilan("sendMessage")
            o.ork.onay.karar(next(iter(o.ork.onay.bekleyenler)), False)
            await soru
    asyncio.run(calis())


# ------------------------------------------------------------------ eşleştirme + CLI
def test_eslestir(kasa):
    async def calis():
        async with Ortam(kasa) as o:
            await o.bot.kapat()           # eşleştirme sırasında panel kapalı olmalı
            o.tg.yaz(YABANCI, "eski mesaj")   # eşleştirmeden önce gelmiş: atlanır
            api = BotApi(TOKEN, o.adres)
            g = asyncio.create_task(eslestir(api, 5, yoklama=1))
            await asyncio.sleep(0.3)
            o.tg.yaz(BEN, "/start", tur="group")   # grup sayılmaz
            o.tg.yaz(BEN, "/start")
            assert await g == (BEN, "Mete")
            assert o.tg.cagrilan("getUpdates")[-1]["offset"] == o.tg._no + 1
            assert await eslestir(api, 0.5, yoklama=1) is None
    asyncio.run(calis())


def test_cli_baglan_durum_kaldir(kasa, monkeypatch, capsys):
    async def sunucu_ac():
        tg = SahteTelegram()
        s = await http.baslat("127.0.0.1", 0, tg.isle)
        return tg, s

    import threading
    hazir = threading.Event()
    durum = {}

    def arka_plan():
        async def calis():
            tg, s = await sunucu_ac()
            durum["tg"], durum["port"] = tg, s.sockets[0].getsockname()[1]
            durum["dongu"] = asyncio.get_running_loop()
            hazir.set()
            durum["dur"] = asyncio.Event()
            await durum["dur"].wait()
            s.close()
        asyncio.run(calis())

    t = threading.Thread(target=arka_plan, daemon=True)
    t.start()
    hazir.wait(5)
    tg = durum["tg"]
    Ayarlar(kasa).ayarla("telegram.api_adresi", f"http://127.0.0.1:{durum['port']}")

    def girdi(soru):
        return "e"

    def gizli(soru):
        # token sorulduğu anda kullanıcı bota /start yazmış olsun (eşleştirme eskileri atlar; bu yüzden geç ekle)
        threading.Timer(0.5, lambda: durum["dongu"].call_soon_threadsafe(tg.yaz, BEN, "/start")).start()
        return TOKEN

    import argparse
    cli._telegram_baglan(argparse.Namespace(kasa=str(kasa.kok), sure=5), girdi=girdi, gizli_girdi=gizli)
    cikti = capsys.readouterr().out
    assert "@asistan_test_bot bağlandı" in cikti
    k = kayit_ac(kasa)
    assert k.token == TOKEN and k.izinliler == {BEN: "Mete"}
    assert any("Bağlandık" in p["text"] for p in tg.cagrilan("sendMessage"))

    assert cli.main(["telegram", "durum", "--kasa", str(kasa.kok)]) == 0
    assert "izinli: Mete" in capsys.readouterr().out
    assert cli.main(["telegram", "kaldir", "--kimlik", str(BEN), "--kasa", str(kasa.kok)]) == 0
    assert kayit_ac(kasa).izinliler == {}
    assert cli.main(["telegram", "kaldir", "--kasa", str(kasa.kok)]) == 0
    assert not kayit_ac(kasa).token
    durum["dongu"].call_soon_threadsafe(durum["dur"].set)
    t.join(5)


# ------------------------------------------------------------------ panel API
def test_panel_telegram_durumu(kasa):
    async def calis():
        async with Ortam(kasa) as o:
            fn, _ = o.api.yol.bul("GET", "/api/telegram")
            import json
            d = json.loads((await fn(None)).govde)
            assert d["kayitli"] and d["bot"] == "asistan_test_bot" and d["calisiyor"]
            assert d["izinliler"] == [{"id": BEN, "ad": "Mete"}]
    asyncio.run(calis())


# ------------------------------------------------------------------ fotoğraf / dosya (v0.17.2)
def _mesaj(no, **alan):
    return {"message_id": no, "date": 1795000000 + no, "from": {"id": BEN}, "chat": {"id": BEN, "type": "private"}, **alan}


def test_fotograf_ve_dosya_eke_kaydedilir(kasa):
    async def calis():
        async with Ortam(kasa) as o:
            o.tg.dosyalar["photos/f_buyuk.jpg"] = b"\xff\xd8\xffbuyuk"
            o.tg.ekle(message=_mesaj(20, caption="bu ne?", photo=[
                {"file_id": "f_kucuk", "file_size": 10, "width": 90, "height": 90},
                {"file_id": "f_buyuk", "file_size": 9, "width": 800, "height": 800}]))
            await bekle(lambda: o.tg.gonderilen(BEN)[1:] == ["Merhaba <b>dostum</b>"])
            assert o.tg.gonderilen(BEN)[0].startswith("📎 <i>Alan/Sohbet_Ekleri/telegram_")
            kul = o.ork.arsiv.son(2)[0]
            assert kul.icerik == "bu ne?" and kul.kanal == "telegram"
            ek, = kul.ek["dosyalar"]
            assert ek["yol"].endswith(".jpg") and (kasa.kok / ek["yol"]).read_bytes() == b"\xff\xd8\xffbuyuk"
            istek = o.saglayici.istekler[-1].mesajlar[-1].icerik
            assert "bu ne?" in istek and ek["yol"] in istek and "gorsel_oku" in istek  # modele yalnızca yol

            o.tg.dosyalar["documents/d1.pdf"] = b"%PDF-1.4 x"
            o.tg.ekle(message=_mesaj(21, document={"file_id": "d1", "file_name": "rapor.pdf", "file_size": 10}))
            await bekle(lambda: len(o.saglayici.istekler) == 2)
            kul = [m for m in o.ork.arsiv.son(4) if m.rol == "kullanici"][-1]
            assert kul.icerik == "" and kul.ek["dosyalar"][0]["yol"] == "Alan/Sohbet_Ekleri/rapor.pdf"
    asyncio.run(calis())


def test_album_tek_mesaj_olur(kasa):
    async def calis():
        async with Ortam(kasa) as o:
            for n in (1, 2, 3):
                o.tg.dosyalar[f"photos/a{n}.jpg"] = b"\xff\xd8\xff" + bytes([n])
            o.tg.ekle(message=_mesaj(30, media_group_id="g1", photo=[{"file_id": "a1", "file_size": 4}]))
            o.tg.ekle(message=_mesaj(31, media_group_id="g1", caption="tatil", photo=[{"file_id": "a2", "file_size": 4}]))
            o.tg.ekle(message=_mesaj(32, media_group_id="g1", photo=[{"file_id": "a3", "file_size": 4}]))
            await bekle(lambda: len(o.saglayici.istekler) == 1, 8)
            await asyncio.sleep(0.3)
            assert len(o.saglayici.istekler) == 1
            kul = [m for m in o.ork.arsiv.son(4) if m.rol == "kullanici"][-1]
            assert kul.icerik == "tatil" and len(kul.ek["dosyalar"]) == 3
            assert len({d["yol"] for d in kul.ek["dosyalar"]}) == 3  # aynı saniye: "ad (2)" ile ayrı dosyalar
    asyncio.run(calis())


def test_buyuk_ve_inemeyen_dosya(kasa):
    async def calis():
        async with Ortam(kasa) as o:
            o.tg.ekle(message=_mesaj(40, document={"file_id": "kocaman", "file_name": "film.mkv",
                                                   "file_size": 25 * 1024 * 1024}))
            await bekle(lambda: o.tg.gonderilen(BEN))
            assert "20 MB" in o.tg.gonderilen(BEN)[0]
            o.tg.ekle(message=_mesaj(41, document={"file_id": "yok", "file_name": "kayip.txt", "file_size": 5}))
            await bekle(lambda: len(o.tg.gonderilen(BEN)) == 2)
            assert "Dosyayı alamadım" in o.tg.gonderilen(BEN)[1]
            await asyncio.sleep(0.2)
            assert o.ork.arsiv.sayi() == 0 and not o.saglayici.istekler
    asyncio.run(calis())
