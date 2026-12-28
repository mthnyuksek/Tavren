"""Panelin JSON API'si + canlı olay akışı. Arayüzden bağımsızdır: web arayüzü bunun bir
istemcisi; ileride mobil uygulama ya da başka istemciler de aynı API'yi kullanabilir.

Sohbet: `POST /api/mesaj` cevabı beklemeden döner (202); cevap ve tüm yeni mesajlar
`GET /api/akis` (SSE) üzerinden HER açık cihaza yayınlanır. Böylece telefonda ve bilgisayarda
açık iki panel aynı konuşmayı canlı görür; terminalden yazılanlar da yoklamayla akışa düşer.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import contextlib
import inspect
import json
import logging
import re
import secrets
import time
from collections.abc import Callable
from dataclasses import asdict
from datetime import timedelta
from importlib import resources
from pathlib import Path
from typing import Any

from tavren import __version__, modlar
from tavren.araclar import islem_gunlugu, sistem_araclari
from tavren.cekirdek import kisilik, kisitlama, skiller, tokenler, uyandirma
from tavren.cekirdek.ayarlar import SEMA, Ayarlar, AyarHatasi
from tavren.cekirdek.gorevler import Gorev, GorevHatasi, Gorevler, insan_zamani, zaman_coz
from tavren.cekirdek.orkestrator import Orkestrator, YedegeGecildi
from tavren.cekirdek.zamanlayici import Zamanlayici
from tavren.hafiza.arama import AramaHatasi
from tavren.hafiza.arsiv import ArsivMesaji
from tavren.hafiza.baglam import aralik_metni
from tavren.hafiza.bakim import BakimHatasi
from tavren.istemciler.panel import bilet, dosyalar, oturum_kapatma
from tavren.istemciler.panel.bildirim import Bildirici, BildirimHatasi, endpoint_dogrula
from tavren.istemciler.panel.erisim import Erisim, ErisimHatasi, yerel_mi
from tavren.istemciler.panel.telefon import TelefonHatasi, TelefonKurulumu, otomatik_izinli
from tavren.istemciler.panel.mod_yurutucu import ModIsleri
from tavren.kapi import arka_uc, gecis, surecler
from tavren.istemciler.panel.http import Cevap, HttpHatasi, Istek, SSEAkisi, Yonlendirici
from tavren.saglayicilar import kayit as saglayici_kaydi
from tavren.saglayicilar.temel import AracCagrisi, Bitti, MetinParcasi, SaglayiciHatasi
from tavren.ses import SesDosyasi, arama, duyma, konusma

log = logging.getLogger(__name__)

CEREZ = "asistan_oturum"  # + kasa kimliği: aynı tarayıcıda farklı portlardaki paneller birbirinin oturumunu ezmesin
# /api/uyandir kendi yetkisini denetler (token / şifre / oturum + yalnızca yerel ve Tailscale adresi).
HERKESE_ACIK = {("GET", "/api/erisim"), ("POST", "/api/giris"), ("POST", "/api/sifre"), ("POST", "/api/uyandir")}
# Kısıtlı modda (kisitlama.toml, panel_ayarlari = false) yalnızca bu bilgisayardan değiştirilebilenler.
# Kişilik (v0.13.2, kullanıcı isteği) misafire açık: kendi asistanının adını/üslubunu/fotoğrafını ayarlayabilsin.
KISITLI_YAZMA = ("/api/ayarlar", "/api/olgular", "/api/etiketler", "/api/oturumlar", "/api/sifre",
                 "/api/hafiza", "/api/disa-aktar", "/api/skiller", "/api/modlar", "/api/kasa", "/api/eksikler",
                 "/api/ses/sozluk", "/api/mod-ekle")  # mod eklemek = bilgisayarda çalışacak kod koymak
# v0.19.3: Modlar bölümü misafire açık: mod aç/kapat, kur, onayla ve mod sekmesinin araçları (silme yok;
# asistanın yazdığı modu onaylama mod_onayla'da ayrıca engellenir). Asistan kısıtlı modda mod yazamaz.
MISAFIR_MOD_YOLU = re.compile(r"^/api/modlar/[a-z][a-z0-9_]{1,31}(/kur|/onayla|/yukle|/arac/[a-z][a-z0-9_]{1,63})?$")
# Sekme düzeni ve tasarım seçimi misafire açık: yalnızca bu arayuz.* ayarları (görünüm; yetki vermez).
MISAFIR_ARAYUZ_YOLU = re.compile(r"^/api/ayarlar/arayuz\.(masaustu_sekmeleri|telefon_sekmeleri|tasarim)$")
# v0.21 tek kapı: kapıdan gelen istekte panel şifresi/oturumları ve yerel uçlar kullanılmaz (hesap parolası kapıda).
KAPIDAN_YASAK = {("POST", "/api/giris"), ("POST", "/api/sifre"), ("POST", "/api/cikis"), ("POST", "/api/uyandir")}
YUKLEME_YOLU = "/api/dosyalar/yukle"  # ham gövde (application/octet-stream), sınırı dosyalar.yukleme_mb
SOHBET_EK_YOLU = "/api/sohbet/ek"     # v0.13.2: sohbete dosya ekleme; aynı ham gövde ve sınır
HAM_YOLLAR = (YUKLEME_YOLU, SOHBET_EK_YOLU)
# v0.20: mod sekmesinden dosya yükleme (ham gövde, sınırı modlar.yukleme_mb; yalnızca modun kendi klasörüne)
MOD_YUKLEME_YOLU = re.compile(r"^/api/modlar/[a-z][a-z0-9_]{1,31}/yukle$")
HESAP_GEREKLI = ("Bu kasanın hesabı yok; yalnızca bu bilgisayardan açılır. Telefondan ya da internetten erişmek için "
                 "yönetim panelinde bu kasaya bir hesap ekle.")
SESSIZ_IS_SAKLA = 50  # bellekte tutulan son sessiz iş kaydı (sekme durumunu buradan okur)


def _ham_yol_mu(yol: str) -> bool:
    return yol in HAM_YOLLAR or bool(MOD_YUKLEME_YOLU.match(yol))
YENIDEN_ACILIS_GEREKEN = ("panel.", "telegram.etkin", "telegram.api_adresi")  # panel yeniden açılınca geçerli


ACILIS_MESAJ_SAYISI = 50  # sohbet.js SAYFA ile aynı: açılışta gömülen son mesajlar


def _liste(metin: Any) -> list[str]:
    """"sohbet;gorevler" -> ["sohbet", "gorevler"] (boşlar ve tekrarlar atılır)."""
    sonuc: list[str] = []
    for p in str(metin or "").split(";"):
        if (p := p.strip()) and p not in sonuc:
            sonuc.append(p)
    return sonuc


def statik_klasor() -> Path:
    return Path(str(resources.files("tavren.istemciler.panel").joinpath("statik")))


# Yeni arayüz (arayuz.tasarim = yeni): aynı sayfa ve modüller + statik/yeni/ teması ve kabuğu. Ekranda eskiye
# döndüren düğme/bağlantı yoktur (dönüş Ayarlar'dan); yeni arayüz bozulursa ?arayuz=eski adresi çalışır.
YENI_BAS = '<link rel="stylesheet" href="/yeni/stil.css"><script type="module" src="/yeni/kabuk.js"></script>\n</head>'


def yeni_arayuz(html: str) -> str:
    return (html.replace('<html lang="tr">', '<html lang="tr" data-arayuz="yeni">', 1)
            .replace("</head>", YENI_BAS, 1))


def ses_url(goreli: str) -> str:
    """Kasadaki "Ekler/Ses/x.ogg" -> panelin ses adresi."""
    return "/api/ses/dosya/" + goreli.rsplit("/", 1)[-1]


def _mesaj(m: ArsivMesaji, favoriler: set[int] | frozenset[int] = frozenset()) -> dict[str, Any]:
    d = asdict(m)
    d["favori"] = m.id in favoriler
    if m.ek and m.ek.get("sesler"):
        d["sesler"] = [ses_url(s) for s in m.ek["sesler"]]
    return d


def _skill_degisikligi(d: skiller.Degisiklik, ozet: bool = False) -> dict[str, Any]:
    v = asdict(d)
    if ozet:  # canlı akışta tam metin gerekmez
        v.pop("eski"), v.pop("yeni")
    return v


class Yayinci:
    """SSE abonelerine olay dağıtır."""

    def __init__(self) -> None:
        self._kuyruklar: set[asyncio.Queue] = set()

    def abone_ol(self) -> SSEAkisi:
        k: asyncio.Queue = asyncio.Queue(maxsize=1000)
        self._kuyruklar.add(k)

        def birak() -> None:
            self._kuyruklar.discard(k)
        return SSEAkisi(k, birak)

    def yayinla(self, olay: str, veri: Any) -> None:
        for k in list(self._kuyruklar):
            try:
                k.put_nowait((olay, veri))
            except asyncio.QueueFull:  # çok yavaş istemci: düşür, kendisi yeniden bağlanır
                self._kuyruklar.discard(k)
                with contextlib.suppress(asyncio.QueueFull):
                    k.put_nowait(None)

    def kapat(self) -> None:
        for k in list(self._kuyruklar):
            with contextlib.suppress(asyncio.QueueFull):
                k.put_nowait(None)
        self._kuyruklar.clear()

    @property
    def abone_sayisi(self) -> int:
        return len(self._kuyruklar)


class PanelApi:
    def __init__(self, ork: Orkestrator, erisim: Erisim):
        self.ork = ork
        self.port: int | None = None  # dinlenen gerçek port (sunucu.py yazar; yoksa panel.port)
        self.telefon = TelefonKurulumu()
        self.erisim = erisim
        self.yayinci = Yayinci()
        self._kilit = asyncio.Lock()  # tek konuşma: aynı anda tek cevap; ayar değişimi de bekler
        self._son_yayinlanan = ork.arsiv.son_id()
        self._onbellek_uyarildi = False  # v0.17.1: düşük okuma oranı notu bir kez düşsün
        self._son_skill_degisikligi = skiller.son_degisiklik_id(ork._db)
        self._bilinen_taslaklar: set | None = None  # asistanın onay bekleyen modları (yoklamayla duyurulur)
        self._gorevler: set[asyncio.Task] = set()
        self._yoklayici: asyncio.Task | None = None
        self.telegram = None  # TelegramBotu (sunucu kurar); durum /api/telegram'da
        self.zamanlayici = Zamanlayici(ork._db, lambda ad: self.ork.ayarlar.al(ad), self.gorev_calistir, ork.saat,
                                       self._mod_kancalari)
        # v0.19 uyandırma: sınır (kaynak başına + toplam), modların arka plan işlevleri
        self.sinirlayici = uyandirma.Sinirlayici()
        self._arka_plan: asyncio.Task | None = None
        self._arka_son: dict[str, float] = {}       # mod -> son çalışma (monotonic)
        self._arka_calisan: set[str] = set()        # şu an çalışan arka plan işlevleri (üst üste binmesin)
        self._olay_dongusu: asyncio.AbstractEventLoop | None = None
        # v0.20 sessiz işler: sırayla çalışır (ana sohbetten bağımsız); son kayıtlar sekmenin durum okuması için
        self._sessiz_kilit = asyncio.Lock()
        self._sessiz_isler: dict[str, dict[str, Any]] = {}
        self._sessiz_sayac = 0
        self._mod_isleri: ModIsleri | None = None  # v0.29: modların arka plan işleri + ayrı asistan oturumu
        # oturumu_kapat: bekleyen kapatma varsa süren cevabın bitiş işareti
        self._kapatma_bekliyor: asyncio.Event | None = None
        self.cerez_adi = f"{CEREZ}_{ork.kasa.kimlik.replace('-', '')[:8]}"
        # Web Push (v0.10.1): cevap / hatırlatma / onay / skill değişikliği telefona bildirim olarak.
        self.bildirici = Bildirici(ork._db, ork.kasa.sistem / "bildirim.json", lambda ad: self.ork.ayarlar.al(ad), ork.saat)
        self.yol = Yonlendirici()
        self._yollari_kur()

    @property
    def kasa(self):
        return self.ork.kasa

    def _mod_kancalari(self) -> list:
        """Kullanılabilir modların zamanlayıcı işleri (v0.17), bu kasaya bağlanmış olarak."""
        kasa = self.kasa
        return [lambda db, simdi, f=f: f(kasa, db, simdi) for f in modlar.zamanlayici_kancalari(self.ork.ayarlar)]

    def govde_siniri(self, yontem: str, yol: str) -> int | None:
        """HTTP katmanı için: dosya yükleme isteği ayardaki boyuta kadar gövde kabul eder."""
        if yontem == "POST" and yol in HAM_YOLLAR:
            return self.ork.ayarlar.al("dosyalar.yukleme_mb") * 1024 * 1024 + 1
        if yontem == "POST" and MOD_YUKLEME_YOLU.match(yol):
            return self.ork.ayarlar.al("modlar.yukleme_mb") * 1024 * 1024 + 1
        return None

    # ------------------------------------------------------------------ yaşam döngüsü
    def baslat(self) -> None:
        self._yoklayici = asyncio.create_task(self._yokla())
        self.zamanlayici.baslat()
        self._olay_dongusu = asyncio.get_running_loop()
        self._mod_isleri = ModIsleri(self, self._olay_dongusu)
        self._arka_plan = asyncio.create_task(self._arka_plan_dongusu())
        self.ork.onay.isleyiciler["uyandir"] = self._uyandir_koprusu  # MCP sürecindeki mod araçları için
        self.ork.onay.isleyiciler["oturum_kapat"] = self._oturum_kapat_koprusu
        # Onay soruları açık her cihaza gider; biri cevaplayınca diğerlerinde kapanır.
        def onay_geldi(i) -> None:
            self.yayinci.yayinla("onay", i.sozluk())
            self._bildir("onay", "Onay bekliyor", i.ozet, f"onay-{i.kimlik}", "/#sohbet")
        self.ork.onay.dinle(onay_geldi, lambda kimlik: self.yayinci.yayinla("onay_kapandi", {"kimlik": kimlik}))

    async def kapat(self) -> None:
        if self._kapatma_bekliyor is not None:  # panel kapanıyor: istenmiş oturum kapatma kaybolmasın
            await self.oturumlari_kapat()
        if self._mod_isleri is not None:
            self._mod_isleri.kapaniyor = True
        await self.zamanlayici.kapat()
        self.yayinci.kapat()
        for g in [self._yoklayici, self._arka_plan, *self._gorevler]:
            if g is not None and not g.done():
                g.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await g

    async def _yokla(self) -> None:
        while True:
            await asyncio.sleep(self.ork.ayarlar.al("panel.yoklama_saniye"))
            with contextlib.suppress(Exception):
                self._yeni_mesajlari_yayinla()
            with contextlib.suppress(Exception):
                self._skill_degisikliklerini_yayinla()
            with contextlib.suppress(Exception):
                self._mod_taslaklarini_yayinla(await asyncio.to_thread(self._bekleyen_taslaklar))
            with contextlib.suppress(Exception):
                if (kimlik := self.ork.arama_zaman_asimi()) is not None:
                    log.info("Arama %s uzun süre sessiz kaldı; kapatılıyor.", kimlik)
                    await self.arama_bitir(kimlik)

    def _yeni_mesajlari_yayinla(self) -> None:
        for m in self.ork.arsiv.sonrakiler(self._son_yayinlanan):
            self.yayinci.yayinla("mesaj", _mesaj(m))
            self._son_yayinlanan = max(self._son_yayinlanan, m.id)
        self._son_yayinlanan = max(self._son_yayinlanan, self.ork.arsiv.son_id())

    def _skill_degisikliklerini_yayinla(self) -> None:
        """Asistan skill_yaz'ı MCP alt sürecinde çalıştırır; değişiklik veritabanından yoklanıp her cihaza duyurulur."""
        for d in reversed(skiller.gecmis(self.ork._db, 50, self._son_skill_degisikligi)):
            self.yayinci.yayinla("skill", _skill_degisikligi(d, ozet=True))
            self._son_skill_degisikligi = max(self._son_skill_degisikligi, d.id)
            if d.kaynak == "asistan":
                ne = {"olustur": "oluşturdu", "degistir": "değiştirdi", "sil": "sildi"}.get(d.islem, d.islem)
                self._bildir("skill", "Skill değişti", f"{self.ork._asistan_adi} \"{d.ad}\" skill'ini {ne}.",
                             f"skill-{d.id}", "/#hafiza/skiller")

    @staticmethod
    @modlar.goruntu()
    def _bekleyen_taslaklar() -> set[tuple[str, str]]:
        """Asistanın onay bekleyen modları: (ad, özet). Yalnızca diskten okur (iş parçacığında çalışabilir)."""
        return {(m.ad, modlar.ozet(m.klasor)) for m in modlar.hepsi() if m.kaynak == "asistan" and not m.onayli}

    def _mod_taslaklarini_yayinla(self, bekleyen: set[tuple[str, str]] | None = None) -> None:
        """Asistan mod_yaz ile bir taslak yazınca (MCP alt sürecinde) panel ve telefon haber alsın."""
        if bekleyen is None:
            bekleyen = self._bekleyen_taslaklar()
        if self._bilinen_taslaklar is None:
            self._bilinen_taslaklar = bekleyen
            return
        for ad, _ in sorted(bekleyen - self._bilinen_taslaklar):
            metin = f"{self.ork._asistan_adi} \"{ad}\" modunu yazdı; çalışması için Ayarlar → Modlar'dan kodu inceleyip onayla."
            self.yayinci.yayinla("bilgi", {"mesaj": "🧩 " + metin})
            self._bildir("mod", "Mod onay bekliyor", metin, f"mod-{ad}", "/#ayarlar/Modlar")
        self._bilinen_taslaklar = bekleyen

    # ------------------------------------------------------------------ giriş noktası
    async def isle(self, istek: Istek) -> Cevap | SSEAkisi:
        try:  # v0.21: kapıdan mı geldi? (geçerliyse istek asla yerel sayılmaz; sahte başlık 403)
            kapi = arka_uc.dogrula(self.kasa.sistem, istek.istemci_ip, istek.basliklar)
        except arka_uc.KapiReddi as e:
            raise HttpHatasi(403, str(e), "kapi") from e
        if kapi is not None:
            istek.oturum = {"kapi": kapi}
        elif (red := await self._kaynak_denetle(istek)) is not None:
            return red
        if not istek.yol.startswith("/api/"):
            c = self._statik(istek.yol)
            if c.tur.startswith("text/html"):
                c = await self._acilis_sayfasi(c, istek)
            return c
        fn, parametreler = self.yol.bul(istek.yontem, istek.yol)
        istek.parametreler = parametreler
        if self._kapidan(istek) and ((istek.yontem, istek.yol) in KAPIDAN_YASAK or
                                     (istek.yontem == "DELETE" and istek.yol.startswith("/api/oturumlar"))):
            raise HttpHatasi(403, "Kapıdan girildi: çıkış ve parola kapıda, panel şifresi/oturumları buradan "
                                  "değiştirilmez.", "kapi")
        if (istek.yontem, istek.yol) not in HERKESE_ACIK:
            self._yetki(istek)
        if istek.yontem in ("POST", "PUT", "DELETE"):
            self._csrf(istek)
            self._kisitli_mi(istek)
        try:
            return await fn(istek)
        except (AyarHatasi, kisilik.KisilikHatasi, AramaHatasi, ErisimHatasi, GorevHatasi, skiller.SkillHatasi,
                BildirimHatasi, ValueError) as e:
            raise HttpHatasi(400, str(e)) from e

    async def _kaynak_denetle(self, istek: Istek) -> Cevap | None:
        """Doğrudan (kapısız) gelen istek: hesapsız kasa yalnızca yereldir; bilet oturuma çevrilir."""
        yerel = yerel_mi(istek.istemci_ip, istek.basliklar)
        if yerel and istek.sunucu_port and (program := await asyncio.to_thread(
                surecler.aktarilan_baglanti, istek.istemci_port, istek.sunucu_port)):
            istek.basliklar["x-forwarded-for"] = "aktarici"  # bundan sonra hiçbir denetim yerel saymaz
            yerel = False
            log.warning("Aktarılan bağlantı yerel sayılmadı (%s)", program)
        if not yerel and not arka_uc.bagli_mi(self.kasa.sistem):
            return self._reddet(istek, HESAP_GEREKLI, "hesap_gerekli")
        if istek.yontem == "GET" and istek.yol == "/" and "bilet" in istek.sorgu:
            if not yerel or not bilet.kullan(self.kasa.sistem, istek.sorgu["bilet"]):
                return self._reddet(istek, "Bağlantının süresi doldu ya da kullanıldı. Paneli yönetim panelinden ya da "
                                           "terminalden (asistan panel ac) yeniden aç.", "bilet")
            c = Cevap(303, b"", "text/plain; charset=utf-8", [("Location", "/"), ("Cache-Control", "no-store"),
                                                              ("Referrer-Policy", "no-referrer")])
            if self.erisim.oturum_dogrula(anahtar := self._anahtar(istek)):
                self.erisim.biletli_yap(anahtar)
                return c
            return self._cerezli(c, istek, self.erisim.oturum_ac(istek.basliklar.get("user-agent", ""), biletli=True))
        if (yerel and not self.erisim.sifre_var and self.ork.ayarlar.al("panel.yalniz_bilet")
                and istek.yol != "/api/uyandir"  # kendi token'ını ister
                and not self.erisim.oturum_dogrula(self._anahtar(istek))):
            return self._reddet(istek, "Bu panel yalnızca yönetim panelindeki \"Aç\" ile ya da terminalden "
                                       "(asistan panel ac) açılır.", "bilet_gerekli")
        return None

    @staticmethod
    def _reddet(istek: Istek, mesaj: str, kod: str) -> Cevap:
        if istek.yol.startswith("/api/"):
            raise HttpHatasi(403, mesaj, kod)
        return Cevap(403, mesaj.encode("utf-8"), "text/plain; charset=utf-8", [("Cache-Control", "no-store")])

    @staticmethod
    def _kapidan(istek: Istek) -> bool:
        return isinstance(istek.oturum, dict) and bool(istek.oturum.get("kapi"))

    def _yetki(self, istek: Istek) -> None:
        if self._kapidan(istek):  # kapı kendi hesabıyla doğruladı (arka_uc.dogrula)
            return
        if self.erisim.sifre_var:
            if not self.erisim.oturum_dogrula(self._anahtar(istek)):
                raise HttpHatasi(401, "Giriş gerekli.", "giris_gerekli")
        elif not yerel_mi(istek.istemci_ip, istek.basliklar):
            raise HttpHatasi(403, "Uzaktan erişim için önce bu bilgisayardan bir panel şifresi belirle.",
                             "sifre_gerekli")

    def _gecis_izinli(self, istek: Istek) -> bool:
        """Kasa listesi ve geçişi: yalnızca bu bilgisayardan, doğrudan (kapı, vekil, Tailscale yok) ve biletle
        açılmış oturumla. Yönetim paneli de yalnızca bu bilgisayarda biletle/anahtarla açılır; başka kasanın
        şifresini bilmek ya da porta erişebilmek diğer kasaları açmaya yetmez."""
        return (not self._kapidan(istek) and yerel_mi(istek.istemci_ip, istek.basliklar)
                and self.erisim.biletli_mi(self._anahtar(istek)))

    def _gecis_denetle(self, istek: Istek) -> None:
        if not self._gecis_izinli(istek):
            raise HttpHatasi(403, "Kasa değiştirmek için paneli bu bilgisayarda yönetim panelindeki \"Aç\" ile aç.",
                             "gecis_yok")

    def _kisitli_misafir(self, istek: Istek) -> bool:
        """Kısıtlı modda (panel_ayarlari kapalı) bu bilgisayar dışından gelen istek mi."""
        return (not yerel_mi(istek.istemci_ip, istek.basliklar)
                and not kisitlama.yukle(self.kasa.kok).panel_ayarlari)

    def _kisitli_mi(self, istek: Istek) -> None:
        """Misafir modu: panelden ayar/kişilik/hafıza/şifre değişikliği yalnızca bu bilgisayardan."""
        if not istek.yol.startswith(KISITLI_YAZMA):
            return
        if istek.yontem == "POST" and MISAFIR_MOD_YOLU.match(istek.yol):
            return
        if MISAFIR_ARAYUZ_YOLU.match(istek.yol):
            return
        if self._kisitli_misafir(istek):
            raise HttpHatasi(403, "Kısıtlı mod: bu değişiklik yalnızca panelin çalıştığı bilgisayardan yapılabilir.",
                             "kisitli")

    def _csrf(self, istek: Istek) -> None:
        """Başka bir sitenin tarayıcın üzerinden istek atmasını engeller: JSON gövde zorunlu,
        Origin varsa Host ile aynı olmalı."""
        tur = istek.basliklar.get("content-type", "")
        # Yükleme ham gövdeyle gelir; application/octet-stream da JSON gibi başka siteden ön kontrolsüz gönderilemez.
        ham = _ham_yol_mu(istek.yol) and tur.startswith("application/octet-stream")
        if istek.govde and not ham and not tur.startswith("application/json"):
            raise HttpHatasi(415, "İstek gövdesi application/json olmalı.")
        koken = istek.basliklar.get("origin")
        if koken and koken != "null":
            ana = koken.split("://", 1)[-1]
            hedef = istek.basliklar.get("x-forwarded-host") or istek.basliklar.get("host", "")
            if ana != hedef:
                raise HttpHatasi(403, "Kaynak uyuşmuyor.", "kaynak")

    def _sohbet_ek_klasoru(self) -> str:
        klasor = str(self.ork.ayarlar.al("dosyalar.sohbet_ek_klasoru") or "Sohbet_Ekleri").strip().strip("/\\")
        hedef = (self.kasa.alan / klasor).resolve()
        if not hedef.is_relative_to(self.kasa.alan.resolve()) or hedef == self.kasa.alan.resolve():
            raise HttpHatasi(400, "dosyalar.sohbet_ek_klasoru Alan/ içinde bir alt klasör olmalı.")
        return klasor

    def ek_kaydet(self, ad: str, veri: bytes) -> dict:
        """Sohbet eki: Alan/<dosyalar.sohbet_ek_klasoru>/ad (aynı ad varsa "ad (2)"). Panel yüklemesi ve Telegram
        (v0.17.2) aynı yoldan; dönen {ad, yol: "Alan/...", boyut} mesajın `ek.dosyalar` öğesidir."""
        klasor = self._sohbet_ek_klasoru()
        (self.kasa.alan / klasor).mkdir(parents=True, exist_ok=True)
        sonuc = dosyalar.yukle(self.kasa, "alan", klasor, ad, veri,
                               self.ork.ayarlar.al("dosyalar.yukleme_mb") * 1024 * 1024)
        return {**sonuc, "yol": "Alan/" + sonuc["yol"]}

    def _sohbet_ekleri(self, ham: Any) -> list[dict]:
        """Mesajla gelen ek listesi: yalnızca Alan/ içinde var olan dosyalar (yol istemciden gelir, doğrulanır)."""
        if not ham:
            return []
        if not isinstance(ham, list) or len(ham) > 20:
            raise HttpHatasi(400, "ekler en fazla 20 dosyalık bir liste olmalı.")
        sonuc = []
        for e in ham:
            yol = str((e or {}).get("yol") if isinstance(e, dict) else e or "")
            if not yol.startswith("Alan/"):
                raise HttpHatasi(400, f"Ek Alan/ içinde olmalı: {yol}")
            try:
                dosya = dosyalar.coz(self.kasa, "alan", yol.removeprefix("Alan/"))
            except dosyalar.DosyaHatasi as h:
                raise HttpHatasi(400, str(h)) from h
            if not dosya.is_file():
                raise HttpHatasi(400, f"Ek bulunamadı: {yol}")
            goreli = dosya.relative_to(self.kasa.alan.resolve()).as_posix()
            sonuc.append({"ad": dosya.name, "yol": f"Alan/{goreli}", "boyut": dosya.stat().st_size})
        return sonuc

    def _uyandirma_yetkisi(self, i: Istek) -> bool:
        """POST /api/uyandir: uyandırma token'ı, panel oturumu ya da panel şifresi."""
        token = i.basliklar.get("x-asistan-token") or self._anahtar(i)
        if token and uyandirma.token_dogru(self.kasa.sistem, token):
            return True
        if self.erisim.sifre_var:
            if self.erisim.oturum_dogrula(self._anahtar(i)):
                return True
            if (sifre := i.basliklar.get("x-asistan-sifre")) and self.erisim.sifre_dogru(sifre):
                return True
        return False

    def _anahtar(self, istek: Istek) -> str | None:
        yetki = istek.basliklar.get("authorization", "")
        if yetki.lower().startswith("bearer "):
            return yetki[7:].strip()
        return istek.cerez(self.cerez_adi)

    async def _acilis_sayfasi(self, c: Cevap, istek: Istek) -> Cevap:
        """index.html'e (v0.16.1, internetten erişimde tur sayısını azaltmak için):
        - tüm JS modülleri için `modulepreload` (tarayıcı hepsini ilk turda birlikte ister, içe aktarma zinciri beklemez),
        - açılış verisi `window.ASISTAN_ON` (erişim; giriş yapılmışsa durum, sekme düzeni, son mesajlar): app.js bunları
          ayrı istekle almaz. Kişiye özel olduğu için ETag'siz, önbelleklenmez."""
        kok = statik_klasor().resolve()
        onyukleme = "".join(f'<link rel="modulepreload" href="/{p.relative_to(kok).as_posix()}">'
                            for p in sorted((kok / "js").rglob("*.js"))
                            if p.parent.name != "diller")  # çevirileri js/dil.js yükler: yalnızca seçili dilinkini
        # ?arayuz=eski: ayar ne olursa olsun bu açılışta eski arayüz (yeni arayüz bozulursa geri dönüş yolu)
        yeni = istek.sorgu.get("arayuz") != "eski" and self.ork.ayarlar.al("arayuz.tasarim") == "yeni"
        veri: dict[str, Any] = {}
        istek.sorgu = {"adet": str(ACILIS_MESAJ_SAYISI)}
        for ad, yol in (("erisim", "/api/erisim"), ("durum", "/api/durum"), ("arayuz", "/api/arayuz"),
                        ("mesajlar", "/api/mesajlar")):
            try:
                if ad != "erisim":
                    self._yetki(istek)
                fn, istek.parametreler = self.yol.bul("GET", yol)
                veri[ad] = json.loads((await fn(istek)).govde)
            except HttpHatasi:
                break
            except Exception:  # açılış verisi yalnızca hızlandırır; alınamazsa sayfa kendisi ister
                log.exception("Açılış verisi hazırlanamadı (%s)", yol)
                break
        gomulu = json.dumps(veri, ensure_ascii=False, default=str).replace("</", "<\\/")
        html = c.govde.decode("utf-8").replace(
            "</head>", f"{onyukleme}<script>window.ASISTAN_ON={gomulu};</script>\n</head>", 1)
        if yeni:
            html = yeni_arayuz(html)
        return Cevap(200, html.encode("utf-8"), c.tur, [("Cache-Control", "no-store")])

    def _statik(self, yol: str) -> Cevap:
        kok = statik_klasor().resolve()
        hedef = (kok / (yol.lstrip("/") or "index.html")).resolve()
        if not hedef.is_relative_to(kok) or not hedef.is_file():
            if "." not in Path(yol).name:  # tek sayfalık uygulama: bilinmeyen yol -> index
                hedef = kok / "index.html"
            else:
                raise HttpHatasi(404, "Bulunamadı.")
        return Cevap.dosya(hedef)

    # ------------------------------------------------------------------ yollar
    def _yollari_kur(self) -> None:  # noqa: C901 - düz bir yol listesi
        y = self.yol

        # --- erişim
        @y.ekle("GET", "/api/erisim")
        async def erisim(i: Istek) -> Cevap:
            yerel = yerel_mi(i.istemci_ip, i.basliklar)
            if self._kapidan(i):
                return Cevap.json({"sifre_var": self.erisim.sifre_var, "yerel": False, "giris_gerekli": False,
                                   "kapi": i.oturum["kapi"], "surum": __version__})
            gerekli = self.erisim.sifre_var or not yerel
            return Cevap.json({"sifre_var": self.erisim.sifre_var, "yerel": yerel,
                               "hesapli": arka_uc.bagli_mi(self.kasa.sistem),
                               "giris_gerekli": gerekli and not self.erisim.oturum_dogrula(self._anahtar(i)),
                               "surum": __version__})

        @y.ekle("POST", "/api/giris")
        async def giris(i: Istek) -> Cevap:
            if not self.erisim.sifre_var:
                raise HttpHatasi(400, "Henüz şifre belirlenmedi.")
            if (kalan := self.erisim.kilit_suresi(i.istemci_ip)):
                raise HttpHatasi(429, f"Çok fazla yanlış deneme. {kalan} sn sonra tekrar dene.")
            if not self.erisim.sifre_dogru(str(i.json().get("sifre", ""))):
                self.erisim.basarisiz(i.istemci_ip)
                raise HttpHatasi(401, "Şifre yanlış.", "sifre_yanlis")
            if (eski := self._anahtar(i)) and self.erisim.oturum_dogrula(eski):
                self.erisim.oturum_kapat(eski)  # v0.19.2: aynı tarayıcıda yeniden giriş eskisinin yerine geçer
            anahtar = self.erisim.oturum_ac(i.basliklar.get("user-agent", ""))
            return self._cerezli(Cevap.json({"tamam": True, "anahtar": anahtar}), i, anahtar)

        @y.ekle("POST", "/api/uyandir")
        async def uyandir_ucu(i: Istek) -> Cevap:
            """v0.19: yerel script asistanı uyandırır. Gövde {metin, telegram?, kaynak?}. Yetki: uyandırma token'ı
            (X-Asistan-Token ya da Authorization: Bearer), panel şifresi (X-Asistan-Sifre) ya da panel oturumu.
            Yalnızca 127.0.0.1 ve Tailscale adresinden doğrudan; tünel/vekil başlıklı istek reddedilir."""
            ip = i.istemci_ip
            if not uyandirma.izinli_adres(ip, i.basliklar):
                self._uyandirma_gunlugu({"kaynak": f"http:{ip}"}, "adres izinli değil", "reddedildi")
                raise HttpHatasi(403, "Uyandırma yalnızca bu bilgisayardan ve Tailscale ağından (tünelsiz) yapılabilir.",
                                 "adres")
            if (kalan := self.erisim.kilit_suresi(ip)):
                raise HttpHatasi(429, f"Çok fazla yanlış deneme. {kalan} sn sonra tekrar dene.")
            if not self._uyandirma_yetkisi(i):
                self.erisim.basarisiz(ip)
                self._uyandirma_gunlugu({"kaynak": f"http:{ip}"}, "yetki yok (token/şifre yanlış ya da yok)",
                                        "reddedildi")
                raise HttpHatasi(401, "Uyandırma token'ı ya da panel şifresi gerekli (X-Asistan-Token, Authorization: "
                                      "Bearer ya da X-Asistan-Sifre). Token: asistan uyandirma token", "giris_gerekli")
            g = i.json()
            kaynak = f"http:{ip}:{uyandirma.kaynak_etiketi(str(g.get('kaynak') or 'script'))}"
            try:
                sonuc = await self.uyandir(str(g.get("metin") or ""), g.get("telegram") is True, kaynak,
                                           sessiz=g.get("sessiz") is True)
            except uyandirma.SinirAsildi as e:
                raise HttpHatasi(429, str(e), "sinir") from e
            except uyandirma.UyandirmaHatasi as e:
                raise HttpHatasi(400, str(e)) from e
            return Cevap.json({"tamam": True, "sonuc": sonuc, "kaynak": kaynak}, 202)

        @y.ekle("POST", "/api/cikis")
        async def cikis(i: Istek) -> Cevap:
            if (a := self._anahtar(i)):
                self.erisim.oturum_kapat(a)
            c = Cevap.json({"tamam": True})
            c.basliklar.append(("Set-Cookie", f"{self.cerez_adi}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax"))
            return c

        @y.ekle("POST", "/api/sifre")
        async def sifre(i: Istek) -> Cevap:
            g = i.json()
            if self.erisim.sifre_var:
                if not self.erisim.oturum_dogrula(self._anahtar(i)) or not self.erisim.sifre_dogru(str(g.get("eski", ""))):
                    raise HttpHatasi(401, "Mevcut şifre yanlış ya da giriş yapılmamış.", "sifre_yanlis")
            elif not yerel_mi(i.istemci_ip, i.basliklar):
                raise HttpHatasi(403, "İlk şifre yalnızca bu bilgisayardan belirlenebilir.", "sifre_gerekli")
            self.erisim.sifre_belirle(str(g.get("yeni", "")))
            anahtar = self.erisim.oturum_ac(i.basliklar.get("user-agent", ""))  # bu cihaz girişli kalsın
            return self._cerezli(Cevap.json({"tamam": True}), i, anahtar)

        @y.ekle("GET", "/api/oturumlar")
        async def oturumlar(i: Istek) -> Cevap:
            if self._kapidan(i):
                return Cevap.json({"oturumlar": [], "kapi": i.oturum["kapi"]})
            return Cevap.json({"oturumlar": self.erisim.oturumlar(self._anahtar(i))})

        @y.ekle("DELETE", "/api/oturumlar")
        async def oturumlari_kapat(i: Istek) -> Cevap:
            if i.sorgu.get("digerleri") == "1":  # v0.19.2: bu cihaz açık kalsın
                return Cevap.json({"kapatilan": self.erisim.digerlerini_kapat(self._anahtar(i))})
            return Cevap.json({"kapatilan": self.erisim.hepsini_kapat()})

        @y.ekle("DELETE", r"/api/oturumlar/(?P<kimlik>[0-9a-f]{12})")
        async def oturum_kapat(i: Istek) -> Cevap:
            if not self.erisim.kimlikle_kapat(i.parametreler["kimlik"]):
                raise HttpHatasi(404, "Böyle bir oturum yok.")
            return Cevap.json({"tamam": True})

        # --- durum + akış
        @y.ekle("GET", "/api/durum")
        async def durum(i: Istek) -> Cevap:
            d = {"surum": __version__, "mesgul": self._kilit.locked(), "cihaz": self.yayinci.abone_sayisi,
                 "kisitlama": kisitlama.yukle(self.kasa.kok).sozluk(),
                 "asistan_adi": self.ork._asistan_adi,  # panel arayüzü adı buradan alır (v0.10.4)
                 "asistan_foto": self._foto_adresi(),  # profil fotoğrafı adresi ya da None (v0.10.5)
                 **self.ork.durum()}
            return Cevap.json(d)

        @y.ekle("GET", "/api/akis")
        async def akis(i: Istek) -> SSEAkisi:
            a = self.yayinci.abone_ol()
            a.kuyruk.put_nowait(("merhaba", {"son_id": self._son_yayinlanan, "mesgul": self._kilit.locked(),
                                             "onaylar": [o.sozluk() for o in self.ork.onay.bekleyenler.values()]}))
            return a

        # --- sohbet
        @y.ekle("GET", "/api/mesajlar")
        async def mesajlar(i: Istek) -> Cevap:
            adet = max(1, min(int(i.sorgu.get("adet") or 50), 500))
            if i.sorgu.get("sonra"):  # bağlantı kopmuşsa arada kaçanlar
                liste = self.ork.arsiv.sonrakiler(int(i.sorgu["sonra"]))[:adet]
                fav = self.ork.arsiv.favori_kimlikleri([m.id for m in liste])
                return Cevap.json({"mesajlar": [_mesaj(m, fav) for m in liste], "daha_var": False})
            once = int(i.sorgu["once"]) if i.sorgu.get("once") else None
            liste = self.ork.arsiv.sayfa(once, adet)
            fav = self.ork.arsiv.favori_kimlikleri([m.id for m in liste])
            return Cevap.json({"mesajlar": [_mesaj(m, fav) for m in liste], "daha_var": len(liste) == adet})

        # --- sohbette mesaj araması (salt okuma; yetki /api/mesajlar ile aynı, yalnızca bu panelin kasası)
        @y.ekle("GET", "/api/mesajlar/ara")
        async def mesaj_ara(i: Istek) -> Cevap:
            once = int(i.sorgu["once"]) if i.sorgu.get("once") else None
            sonuclar, daha = self.ork.arama.mesaj_ara(i.sorgu.get("q", ""), once, int(i.sorgu.get("adet") or 20))
            return Cevap.json({"sonuclar": [{"id": s.mesaj.id, "zaman": s.mesaj.zaman, "rol": s.mesaj.rol,
                                             "kanal": s.mesaj.kanal, "parca": s.parca} for s in sonuclar],
                               "daha_var": daha})

        @y.ekle("GET", r"/api/mesajlar/(?P<no>\d+)/cevre")
        async def mesaj_cevresi(i: Istek) -> Cevap:
            cevre = self.ork.arama.mesaj_cevresi(int(i.parametreler["no"]))
            if cevre is None:
                raise HttpHatasi(404, "Mesaj bulunamadı.")
            liste, uzaklik = cevre
            return Cevap.json({"mesajlar": [_mesaj(m) for m in liste], "uzaklik": uzaklik})

        # --- favoriler (v0.13.2): mesajın ⋯ menüsü
        @y.ekle("PUT", r"/api/mesajlar/(?P<no>\d+)/favori")
        async def favori(i: Istek) -> Cevap:
            no, deger = int(i.parametreler["no"]), bool(i.json().get("favori", True))
            try:
                self.ork.arsiv.favori_ayarla(no, deger)
            except KeyError:
                raise HttpHatasi(404, "Mesaj bulunamadı.") from None
            self.yayinci.yayinla("favori", {"id": no, "favori": deger})
            return Cevap.json({"tamam": True, "favori": deger})

        @y.ekle("GET", "/api/favoriler")
        async def favoriler(i: Istek) -> Cevap:
            liste = self.ork.arsiv.favoriler()
            return Cevap.json({"mesajlar": [_mesaj(m, {m.id for m in liste}) for m in liste]})

        # --- sohbete dosya ekleme (v0.13.2): dosya Alan/<dosyalar.sohbet_ek_klasoru>/ içine iner,
        # mesajla birlikte yalnızca yolu gider; asistan okuyup okumamaya kendi karar verir.
        @y.ekle("POST", SOHBET_EK_YOLU)
        async def sohbet_eki(i: Istek) -> Cevap:
            if not i.basliklar.get("content-type", "").startswith("application/octet-stream"):
                raise HttpHatasi(415, "Dosya application/octet-stream olarak gönderilmeli.")
            try:
                sonuc = await asyncio.to_thread(self.ek_kaydet, i.sorgu.get("ad", ""), i.govde)
            except dosyalar.DosyaHatasi as e:
                raise HttpHatasi(e.durum, str(e)) from e
            log.info("Sohbete dosya eklendi: %s (%d bayt, %s)", sonuc["yol"], sonuc["boyut"], i.istemci_ip)
            return Cevap.json(sonuc, 201)

        @y.ekle("POST", "/api/mesaj")
        async def mesaj(i: Istek) -> Cevap:
            govde = i.json()
            metin = str(govde.get("metin", "")).strip()
            ekler = self._sohbet_ekleri(govde.get("ekler"))
            if not metin and not ekler:
                raise HttpHatasi(400, "Mesaj boş.")
            if self._kilit.locked():
                raise HttpHatasi(409, f"{self.ork._asistan_adi} şu an başka bir mesajı cevaplıyor.", "mesgul")
            gorev = asyncio.create_task(self.cevapla(metin, ek={"dosyalar": ekler} if ekler else None))
            self._gorevler.add(gorev)
            gorev.add_done_callback(self._gorevler.discard)
            return Cevap.json({"tamam": True}, 202)

        # --- ayarlar
        @y.ekle("GET", "/api/ayarlar")
        async def ayarlar(i: Istek) -> Cevap:
            a = Ayarlar(self.kasa)
            degisen = a.degisenler()
            kilitli = a.kilitliler()
            # Kısıtlı modda uzaktaki misafir değiştiremediği ayarları hiç görmez (v0.13.2): kilitliler her zaman,
            # panel_ayarlari kapalıysa hepsi. Bu bilgisayardan bakan sahibi hepsini (kilitliyi işaretli) görür.
            kisit = kisitlama.yukle(self.kasa.kok)
            misafir = kisit.etkin and not yerel_mi(i.istemci_ip, i.basliklar)
            salt_okunur = misafir and not kisit.panel_ayarlari
            sekmeler: dict[str, list] = {}
            for ayar in list(SEMA.values()):
                if misafir and (ayar.anahtar in kilitli or (salt_okunur and not ayar.anahtar.startswith("arayuz."))):
                    continue
                sekmeler.setdefault(ayar.sekme, []).append({
                    "anahtar": ayar.anahtar, "aciklama": ayar.aciklama, "tur": ayar.tur.__name__,
                    "varsayilan": ayar.varsayilan, "deger": a.al(ayar.anahtar), "degisti": ayar.anahtar in degisen,
                    "secenekler": ayar.secenekler, "min": ayar.min, "max": ayar.max,
                    "yeniden_acilis": ayar.anahtar.startswith(YENIDEN_ACILIS_GEREKEN),
                    "kilitli": ayar.anahtar in kilitli,
                    "model_secici": saglayici_kaydi.MODEL_AYARLARI.get(ayar.anahtar),
                    "yollar": ayar.yollar,
                })
            return Cevap.json({"sekmeler": [{"ad": s, "ayarlar": l} for s, l in sekmeler.items()],
                               "misafir": misafir, "salt_okunur": salt_okunur,
                               "model_uyarilari": [] if salt_okunur else saglayici_kaydi.uyarilar(a)})

        @y.ekle("GET", "/api/modeller")
        async def modeller(i: Istek) -> Cevap:
            # Model ayarlarını değiştiremeyen misafire liste (hangi anahtar tanımlı bilgisi) verilmez.
            kisit = kisitlama.yukle(self.kasa.kok)
            if kisit.etkin and not kisit.panel_ayarlari and not yerel_mi(i.istemci_ip, i.basliklar):
                return Cevap.json({"baglantilar": []})
            a = Ayarlar(self.kasa)
            return Cevap.json({"baglantilar": await asyncio.to_thread(saglayici_kaydi.baglantilar, a)})

        @y.ekle("PUT", r"/api/ayarlar/(?P<anahtar>[a-z0-9_]+\.[a-z0-9_]+)")
        async def ayar_yaz(i: Istek) -> Cevap:
            anahtar = i.parametreler["anahtar"]
            a = Ayarlar(self.kasa)  # önce kur: mod ayarları şemayla burada eşitlenir
            if anahtar not in SEMA:
                raise HttpHatasi(404, f"Bilinmeyen ayar: {anahtar}")
            a.ayarla(anahtar, i.json().get("deger"))
            await self._ayarlari_yenile()
            return Cevap.json({"tamam": True})

        @y.ekle("DELETE", r"/api/ayarlar/(?P<anahtar>[a-z0-9_]+\.[a-z0-9_]+)")
        async def ayar_sifirla(i: Istek) -> Cevap:
            Ayarlar(self.kasa).sifirla(i.parametreler["anahtar"])
            await self._ayarlari_yenile()
            return Cevap.json({"tamam": True})

        # --- kişilik
        @y.ekle("GET", "/api/kisilik")
        async def kisilik_al(i: Istek) -> Cevap:
            return Cevap.json(self._kisilik())

        @y.ekle("PUT", "/api/kisilik")
        async def kisilik_yaz(i: Istek) -> Cevap:
            alanlar = i.json().get("alanlar")
            if not isinstance(alanlar, dict):
                raise HttpHatasi(400, "'alanlar' nesnesi gerekli.")
            kisilik.kaydet(self.kasa, alanlar)
            await self._ayarlari_yenile()
            return Cevap.json(self._kisilik())

        # Profil fotoğrafı (v0.10.5). Genel DELETE /api/kisilik/<alan> yolundan ÖNCE tanımlı olmalı (ilk eşleşen kazanır).
        @y.ekle("GET", "/api/kisilik/foto")
        async def foto_al(i: Istek) -> Cevap:
            if (yol := kisilik.foto_yolu(self.kasa)) is None:
                raise HttpHatasi(404, "Profil fotoğrafı yok.")
            return Cevap.dosya(yol)

        @y.ekle("PUT", "/api/kisilik/foto")
        async def foto_yaz(i: Istek) -> Cevap:
            try:
                veri = base64.b64decode(str(i.json().get("veri") or ""), validate=True)
            except (binascii.Error, ValueError) as e:
                raise HttpHatasi(400, "Fotoğraf verisi bozuk.") from e
            kisilik.foto_kaydet(self.kasa, veri)
            return Cevap.json({"foto": self._foto_adresi()})

        @y.ekle("DELETE", "/api/kisilik/foto")
        async def foto_kaldir(i: Istek) -> Cevap:
            kisilik.foto_sil(self.kasa)
            return Cevap.json({"foto": None})

        @y.ekle("DELETE", r"/api/kisilik(?:/(?P<alan>[a-z_]+))?")
        async def kisilik_sifirla(i: Istek) -> Cevap:
            kisilik.sifirla(self.kasa, i.parametreler.get("alan"))
            await self._ayarlari_yenile()
            return Cevap.json(self._kisilik())

        # --- hafıza: olgular
        @y.ekle("GET", "/api/olgular")
        async def olgular(i: Istek) -> Cevap:
            durum = i.sorgu.get("durum") or "aktif"
            if durum == "aktif":
                return Cevap.json({"olgular": [asdict(o) for o in self.ork.olgular.aktifler()]})
            if durum != "arsiv":
                raise HttpHatasi(400, "durum: aktif ya da arsiv")
            # v0.18: arşiv = bakımın arşive aldıkları + birleştirilenler (prompta girmez, aramada bulunur)
            liste = self.ork.olgular.durumdakiler("arsiv") + self.ork.olgular.durumdakiler("birlesti")
            return Cevap.json({"olgular": [asdict(o) for o in sorted(liste, key=lambda o: -o.id)]})

        @y.ekle("POST", r"/api/olgular/(?P<no>\d+)/geri")
        async def olgu_geri(i: Istek) -> Cevap:
            if not self.ork.olgular.geri_getir(int(i.parametreler["no"])):
                raise HttpHatasi(404, "Arşivde böyle bir olgu yok.")
            return Cevap.json({"tamam": True})

        @y.ekle("PUT", r"/api/olgular/(?P<no>\d+)")
        async def olgu_yaz(i: Istek) -> Cevap:
            g = i.json()
            if not self.ork.olgular.guncelle(int(i.parametreler["no"]), g.get("metin"), g.get("kalici"), g.get("tur")):
                raise HttpHatasi(404, "Aktif olgu bulunamadı.")
            return Cevap.json({"tamam": True})

        @y.ekle("DELETE", r"/api/olgular/(?P<no>\d+)")
        async def olgu_sil(i: Istek) -> Cevap:
            if not self.ork.olgular.durum_degistir(int(i.parametreler["no"]), "silindi"):
                raise HttpHatasi(404, "Aktif olgu bulunamadı.")
            return Cevap.json({"tamam": True})

        # --- hafıza: bölümler + arama
        @y.ekle("GET", "/api/bolumler")
        async def bolumler(i: Istek) -> Cevap:
            adet = max(1, min(int(i.sorgu.get("adet") or 50), 500))
            return Cevap.json({"bolumler": [self._bolum(b) for b in reversed(self.ork.bolumler.liste(adet))],
                               "uzun_ozet": (u.icerik if (u := self.ork.bolumler.uzun_ozet()) else None)})

        @y.ekle("GET", r"/api/bolumler/(?P<no>\d+)")
        async def bolum(i: Istek) -> Cevap:
            b = self.ork.bolumler.al(int(i.parametreler["no"]))
            if b is None:
                raise HttpHatasi(404, "Bölüm yok.")
            return Cevap.json({**self._bolum(b),
                               "mesajlar": [_mesaj(m) for m in self.ork.arsiv.bolum_mesajlari(b.id)]})

        @y.ekle("GET", "/api/ara")
        async def ara(i: Istek) -> Cevap:
            q = i.sorgu
            sonuclar = self.ork.arama.ara(etiket=q.get("etiket"), metin=q.get("metin"), baslangic=q.get("bas"),
                                          bitis=q.get("bit"), adet=int(q.get("adet") or 20))
            olgular = self.ork.arama.olgu_ara(q.get("etiket"), q.get("metin"), say=False)
            return Cevap.json({"sonuclar": [{**self._bolum(s.bolum), "eslesen": [_mesaj(m) for m in s.eslesen_mesajlar]}
                                            for s in sonuclar],
                               "olgular": [asdict(o) for o in olgular]})

        # --- hafıza: prompttaki hafıza + bakım (v0.18)
        @y.ekle("GET", "/api/hafiza/durum")
        async def hafiza_durumu(i: Istek) -> Cevap:
            return Cevap.json(self.ork.hafiza_durumu())

        def bakim_json(k) -> dict:
            return {**asdict(k), "ozet_metni": k.ozet()}

        @y.ekle("GET", "/api/hafiza/bakim")
        async def bakim_listesi(i: Istek) -> Cevap:
            return Cevap.json({"bakimlar": [bakim_json(k) for k in self.ork.bakim.liste(20)],
                               "otomatik": self.ork.ayarlar.al("hafiza.bakim_otomatik")})

        @y.ekle("POST", "/api/hafiza/bakim")
        async def bakim_oner(i: Istek) -> Cevap:
            try:
                return Cevap.json(bakim_json(await self.ork.bakim_oner()))
            except BakimHatasi as e:
                raise HttpHatasi(422, str(e)) from e
            except SaglayiciHatasi as e:
                raise HttpHatasi(503, f"Hafıza modeli çalışmadı: {e}") from e

        @y.ekle("POST", r"/api/hafiza/bakim/(?P<no>\d+)/uygula")
        async def bakim_uygula(i: Istek) -> Cevap:
            g = i.json()
            sayilar = lambda ad: [int(x) for x in (g.get(ad) or []) if isinstance(x, int)]  # noqa: E731
            try:
                k = self.ork.bakim.uygula(int(i.parametreler["no"]), sayilar("kalicilik"),
                                          sayilar("birlestirme_haric"), sayilar("arsiv_haric"))
            except BakimHatasi as e:
                raise HttpHatasi(409, str(e)) from e
            return Cevap.json(bakim_json(k))

        @y.ekle("POST", r"/api/hafiza/bakim/(?P<no>\d+)/geri-al")
        async def bakim_geri_al(i: Istek) -> Cevap:
            try:
                return Cevap.json(self.ork.bakim.geri_al(int(i.parametreler["no"])))
            except BakimHatasi as e:
                raise HttpHatasi(409, str(e)) from e

        @y.ekle("DELETE", r"/api/hafiza/bakim/(?P<no>\d+)")
        async def bakim_vazgec(i: Istek) -> Cevap:
            if not self.ork.bakim.vazgec(int(i.parametreler["no"])):
                raise HttpHatasi(404, "Bekleyen önizleme yok.")
            return Cevap.json({"tamam": True})

        @y.ekle("POST", "/api/hafiza/isle")
        async def hafiza_isle(i: Istek) -> Cevap:
            self.ork.bolumler.yetis(self.ork.saat())
            self.ork.isleri_tetikle()
            return Cevap.json({"tamam": True}, 202)

        # --- hafıza: etiketler
        @y.ekle("GET", "/api/etiketler")
        async def etiketler(i: Istek) -> Cevap:
            return Cevap.json({"etiketler": [asdict(e) | {"gorunen": e.gorunen} for e in self.ork.etiketler.liste()]})

        @y.ekle("PUT", r"/api/etiketler/(?P<no>\d+)")
        async def etiket_adlandir(i: Istek) -> Cevap:
            self.ork.etiketler.yeniden_adlandir(int(i.parametreler["no"]), str(i.json().get("ad", "")))
            return Cevap.json({"tamam": True})

        @y.ekle("POST", r"/api/etiketler/(?P<no>\d+)/birlestir")
        async def etiket_birlestir(i: Istek) -> Cevap:
            self.ork.etiketler.birlestir(int(i.parametreler["no"]), int(i.json().get("hedef", 0)))
            return Cevap.json({"tamam": True})

        @y.ekle("DELETE", r"/api/etiketler/(?P<no>\d+)")
        async def etiket_sil(i: Istek) -> Cevap:
            self.ork.etiketler.sil(int(i.parametreler["no"]))
            return Cevap.json({"tamam": True})

        # --- onaylar
        @y.ekle("GET", "/api/onaylar")
        async def onaylar(i: Istek) -> Cevap:
            return Cevap.json({"onaylar": [o.sozluk() for o in self.ork.onay.bekleyenler.values()]})

        @y.ekle("POST", r"/api/onaylar/(?P<no>\d+)")
        async def onay_ver(i: Istek) -> Cevap:
            if not self.ork.onay.karar(int(i.parametreler["no"]), bool(i.json().get("onay"))):
                raise HttpHatasi(404, "Bu onay sorusu artık geçerli değil (cevaplanmış ya da süresi dolmuş).")
            return Cevap.json({"tamam": True})

        # --- işlem günlüğü + dışa aktarım
        @y.ekle("GET", "/api/islemler")
        async def islemler(i: Istek) -> Cevap:
            adet = max(1, min(int(i.sorgu.get("adet") or 100), 1000))
            # v0.10.2: çalıştırmalar + Asistan'nın cevapları + arka plan hafıza işleri, token bilgisiyle tek akış.
            # tur: hepsi / calistirma / mesaj / arka_plan
            tur = i.sorgu.get("tur") or "hepsi"
            ogeler: list[dict] = []
            if tur in ("hepsi", "calistirma"):
                ogeler += [{"tur": "calistirma", **asdict(x)} for x in islem_gunlugu.liste(self.ork._db, adet)]
            if tur in ("hepsi", "mesaj", "arka_plan"):
                kayit_turu = {"mesaj": "sohbet", "arka_plan": "hafiza"}.get(tur)
                for k in tokenler.liste(self.ork._db, adet, kayit_turu):
                    o = {**k.sozluk(), "tur": "mesaj" if k.tur == "sohbet" else "arka_plan", "kullanim_id": k.id}
                    if k.mesaj_id and (m := self.ork.arsiv.al(k.mesaj_id)) is not None:
                        o["metin"] = m.icerik[:400]
                    ogeler.append(o)
            ogeler.sort(key=lambda o: o["zaman"], reverse=True)
            return Cevap.json({"islemler": ogeler[:adet]})

        @y.ekle("GET", "/api/kullanim")
        async def kullanim(i: Istek) -> Cevap:
            gun = max(1, min(int(i.sorgu.get("gun") or 7), 365))
            return Cevap.json({**tokenler.ozet(self.ork._db, self.ork.saat(), gun),
                               "onbellek_sagligi": self.ork.onbellek_sagligi()})

        @y.ekle("POST", "/api/disa-aktar")
        async def disa_aktar(i: Istek) -> Cevap:
            s = self.ork.disa_aktar()
            return Cevap.json({"klasor": str(s.klasor), "gun": s.gun, "bolum": s.bolum, "mesaj": s.mesaj})

        # --- Telegram (bağlama CLI'dan: asistan telegram baglan)
        @y.ekle("GET", "/api/telegram")
        async def telegram(i: Istek) -> Cevap:
            from tavren.istemciler.telegram.kayit import kayit_ac
            kayit = kayit_ac(self.kasa)
            d: dict[str, Any] = {"kayitli": bool(kayit.token), "bot": kayit.bot_adi,
                                 "izinliler": [{"id": k, "ad": v} for k, v in kayit.izinliler.items()],
                                 "etkin": self.ork.ayarlar.al("telegram.etkin"), "calisiyor": False, "hata": None}
            if self.telegram is not None:
                d.update(self.telegram.durum())
            return Cevap.json(d)

        # --- ses (v0.8)
        @y.ekle("GET", "/api/ses")
        async def ses_durumu(i: Istek) -> Cevap:
            return Cevap.json({"duyma": duyma.bilgi(self.ork.ayarlar),
                               "konusma": konusma.bilgi(self.kasa, self.ork.ayarlar)})

        @y.ekle("POST", "/api/ses/mesaj")
        async def sesli_mesaj(i: Istek) -> Cevap:
            """Mikrofon kaydı (base64) -> yazı -> tek sohbete (sesli etiketiyle). Cevap yazıyla gelir."""
            try:
                veri = base64.b64decode(str(i.json().get("ses") or ""), validate=True)
            except (binascii.Error, ValueError) as e:
                raise HttpHatasi(400, "Ses verisi bozuk.") from e
            if not veri:
                raise HttpHatasi(400, "Ses boş.")
            if (neden := duyma.eksik(self.ork.ayarlar)) is not None:
                raise HttpHatasi(503, f"Ses tanıma kullanılamıyor: {neden}", "ses_yok")
            if self._kilit.locked():
                raise HttpHatasi(409, f"{self.ork._asistan_adi} şu an başka bir mesajı cevaplıyor.", "mesgul")
            try:
                metin = await asyncio.to_thread(duyma.yaziya_cevir, self.kasa, self.ork.ayarlar, veri)
            except duyma.DuymaHatasi as e:
                raise HttpHatasi(500, str(e), "ses_hatasi") from e
            if not metin:
                raise HttpHatasi(422, "Sesinden bir şey anlayamadım, tekrar dener misin?", "anlasilmadi")
            if self._kilit.locked():
                raise HttpHatasi(409, f"{self.ork._asistan_adi} şu an başka bir mesajı cevaplıyor.", "mesgul")
            gorev = asyncio.create_task(self.cevapla(metin, ek={"sesli": True}))
            self._gorevler.add(gorev)
            gorev.add_done_callback(self._gorevler.discard)
            return Cevap.json({"tamam": True, "metin": metin}, 202)

        # --- ses sözlüğü (v0.15.3): Whisper ipuçları
        @y.ekle("GET", "/api/ses/sozluk")
        async def ses_sozlugu(i: Istek) -> Cevap:
            from tavren.ses import sozluk
            return Cevap.json({"kelimeler": sozluk.oku(self.kasa), "dosya": str(sozluk.dosya(self.kasa)),
                               "ipucu": sozluk.ipucu_listesi(self.kasa, self.ork.ayarlar),
                               "acik": self.ork.ayarlar.al("ses.ipucu"), "sinir": self.ork.ayarlar.al("ses.ipucu_karakter")})

        @y.ekle("PUT", "/api/ses/sozluk")
        async def ses_sozlugu_yaz(i: Istek) -> Cevap:
            from tavren.ses import sozluk
            ham = i.json().get("kelimeler")
            if not isinstance(ham, list) or len(ham) > 500:
                raise HttpHatasi(400, "kelimeler en fazla 500 maddelik bir liste olmalı.")
            kelimeler = sozluk.yaz(self.kasa, [str(k) for k in ham])
            return Cevap.json({"kelimeler": kelimeler, "ipucu": sozluk.ipucu_listesi(self.kasa, self.ork.ayarlar)})

        @y.ekle("GET", r"/api/ses/dosya/(?P<ad>[0-9_]+\.ogg)")
        async def ses_dosyasi(i: Istek) -> Cevap:
            yol = self.kasa.ekler / "Ses" / i.parametreler["ad"]
            if not yol.is_file():
                raise HttpHatasi(404, "Ses bulunamadı.")
            return Cevap.dosya(yol)

        # --- sesli arama (v0.14): tarayıcı dinler, susunca kaydı yollar; cevap cümle cümle sesli döner
        @y.ekle("GET", "/api/arama")
        async def arama_durumu(i: Istek) -> Cevap:
            return Cevap.json(self._arama_durumu())

        # v0.15: arama ayrı oturum. Başlarken açılır, kapatınca sohbete iz düşer.
        @y.ekle("POST", "/api/arama/basla")
        async def arama_basla(i: Istek) -> Cevap:
            if (neden := self._arama_durumu()["neden"]) is not None:
                raise HttpHatasi(503, f"Sesli arama kullanılamıyor: {neden}", "ses_yok")
            oturum = str(i.json().get("oturum") or "")[:64]
            if not oturum:
                raise HttpHatasi(400, "oturum kimliği gerekli.")
            async with self._kilit:  # süren bir cevap/önceki aramanın sözü bitsin
                await self.ork.arama_baslat(oturum)
                self._yeni_mesajlari_yayinla()  # önceki arama kapandıysa izi
            return Cevap.json({"tamam": True})

        @y.ekle("POST", "/api/arama/bitir")
        async def arama_bitir(i: Istek) -> Cevap:
            sonuc = await self.arama_bitir(str(i.json().get("oturum") or "")[:64] or None)
            return Cevap.json({"tamam": True, **(sonuc or {"notlar": [], "soz": 0, "mesaj_id": None})})

        @y.ekle("GET", "/api/aramalar")
        async def aramalar(i: Istek) -> Cevap:
            return Cevap.json({"aramalar": [asdict(a) for a in self.ork.aramalar.liste()],
                               "dokum_gun": self.ork.ayarlar.al("ses.arama_dokum_gun")})

        @y.ekle("GET", r"/api/aramalar/(?P<no>\d+)")
        async def arama_dokumu(i: Istek) -> Cevap:
            return Cevap.json({"dokum": [asdict(d) for d in self.ork.aramalar.dokum(int(i.parametreler["no"]))]})

        @y.ekle("POST", "/api/arama/konus")
        async def arama_konus(i: Istek) -> Cevap:
            """Aramada söylenen bir söz (base64 ses) -> yazı -> arama oturumuna (sohbete yazılmaz). Cevabın sesi
            `arama_ses` olaylarıyla gelir (her cümle ayrı, sonda `son`). Anlaşılmazsa 422 (arama sürer)."""
            g = i.json()
            kimlik = str(g.get("arama") or "")[:64]
            oturum = str(g.get("oturum") or kimlik.split(":", 1)[0])[:64]
            try:
                veri = base64.b64decode(str(g.get("ses") or ""), validate=True)
            except (binascii.Error, ValueError) as e:
                raise HttpHatasi(400, "Ses verisi bozuk.") from e
            if not veri:
                raise HttpHatasi(400, "Ses boş.")
            if (neden := self._arama_durumu()["neden"]) is not None:
                raise HttpHatasi(503, f"Sesli arama kullanılamıyor: {neden}", "ses_yok")
            if self._kilit.locked():
                raise HttpHatasi(409, f"{self.ork._asistan_adi} şu an başka bir mesajı cevaplıyor.", "mesgul")
            duyma_basi = time.monotonic()
            try:
                metin = await asyncio.to_thread(duyma.yaziya_cevir, self.kasa, self.ork.ayarlar, veri)
            except duyma.DuymaHatasi as e:
                raise HttpHatasi(500, str(e), "ses_hatasi") from e
            self._arama_sure_yaz(f"duyma={time.monotonic() - duyma_basi:.1f}sn")
            if not metin:
                raise HttpHatasi(422, "Anlaşılmadı.", "anlasilmadi")
            if self._kilit.locked():
                raise HttpHatasi(409, f"{self.ork._asistan_adi} şu an başka bir mesajı cevaplıyor.", "mesgul")
            gorev = asyncio.create_task(self._arama_cevapla(oturum, kimlik, metin))
            self._gorevler.add(gorev)
            gorev.add_done_callback(self._gorevler.discard)
            return Cevap.json({"tamam": True, "metin": metin}, 202)

        # --- Tailscale tüneli (yalnızca durum; açıp kapatmak: asistan tunel ac|kapat)
        @y.ekle("GET", "/api/tunel")
        async def tunel(i: Istek) -> Cevap:
            from tavren.istemciler.panel.tunel import Tunel, TunelHatasi
            try:
                d = await asyncio.to_thread(Tunel().durum, self.ork.ayarlar.al("panel.tunel_portu"))
            except (TunelHatasi, OSError) as e:
                return Cevap.json({"kurulu": False, "durum": str(e)})
            return Cevap.json(asdict(d))

        # --- telefon bağlantısı sihirbazı (yalnızca bu bilgisayardan; funnel yok): panel/telefon.py
        def telefon_portu() -> int:
            return self.port or self.ork.ayarlar.al("panel.port")

        def yalnizca_yerel(i: Istek) -> None:
            if not yerel_mi(i.istemci_ip, i.basliklar):
                raise HttpHatasi(403, "Telefon bağlantısı yalnızca panelin çalıştığı bilgisayardan kurulur.", "yerel_degil")

        @y.ekle("GET", "/api/telefon")
        async def telefon(i: Istek) -> Cevap:
            if not yerel_mi(i.istemci_ip, i.basliklar):
                return Cevap.json({"yerel": False})
            d = await asyncio.to_thread(self.telefon.durum, telefon_portu())
            return Cevap.json({"yerel": True, "sifre_var": self.erisim.sifre_var,
                               "hesapli": arka_uc.bagli_mi(self.kasa.sistem),
                               "otomatik": otomatik_izinli() and self.ork.ayarlar.al("panel.telefon_otomatik"), **d})

        @y.ekle("POST", r"/api/telefon/(?P<adim>kur|giris|bagla|kaldir)")
        async def telefon_adimi(i: Istek) -> Cevap:
            yalnizca_yerel(i)
            adim = i.parametreler["adim"]
            if adim != "kaldir" and not arka_uc.bagli_mi(self.kasa.sistem):
                raise HttpHatasi(409, HESAP_GEREKLI, "hesap_gerekli")
            if adim == "bagla" and not self.erisim.sifre_var:
                raise HttpHatasi(409, "Önce panel şifresi belirle: telefon şifreyle girecek.", "sifre_gerekli")
            if adim == "kaldir":  # kaldırılan bağlantı bir sonraki açılışta kendiliğinden geri gelmesin
                self.ork.ayarlar.ayarla("panel.telefon_otomatik", False)
            try:
                if adim == "kur":
                    await asyncio.to_thread(self.telefon.kur, str(i.json().get("yontem") or ""))
                elif adim == "giris":
                    await asyncio.to_thread(self.telefon.giris)
                else:
                    await asyncio.to_thread(getattr(self.telefon, adim), telefon_portu())
            except TelefonHatasi as e:
                raise HttpHatasi(409, str(e), "telefon") from e
            if adim == "bagla":
                self.ork.ayarlar.ayarla("panel.telefon_otomatik", True)
            log.info("Telefon bağlantısı: %s (%s)", adim, i.istemci_ip)
            return Cevap.json({"tamam": True})

        # --- hatırlatmalar ve zamanlanmış görevler (v0.9)
        @y.ekle("GET", "/api/gorevler")
        async def gorevler(i: Istek) -> Cevap:
            g = Gorevler(self.ork._db)
            return Cevap.json({"bekleyenler": [x.sozluk() for x in g.bekleyenler()],
                               "gecmis": [x.sozluk() for x in g.gecmis(int(i.sorgu.get("adet") or 30))],
                               "calisiyor": self.zamanlayici.calisiyor and self.ork.ayarlar.al("gorevler.etkin"),
                               "telegram": self.telegram is not None and self.ork.ayarlar.al("gorevler.telegram")})

        @y.ekle("POST", "/api/gorevler")
        async def gorev_ekle(i: Istek) -> Cevap:
            g = i.json()
            gorev = Gorevler(self.ork._db).ekle(str(g.get("tur") or "hatirlatma"), str(g.get("metin") or ""),
                                                zaman_coz(str(g.get("zaman") or "")), self.ork.saat(),
                                                str(g.get("tekrar") or ""), "panel", bool(g.get("telegram", True)))
            self.zamanlayici.uyandir()
            return Cevap.json({"gorev": gorev.sozluk()}, 201)

        @y.ekle("PUT", r"/api/gorevler/(?P<no>\d+)")
        async def gorev_degistir(i: Istek) -> Cevap:
            g = i.json()
            if "telegram" not in g:
                raise HttpHatasi(400, "Değiştirilebilen alan: telegram.")
            if not Gorevler(self.ork._db).telegram_ayarla(int(i.parametreler["no"]), bool(g["telegram"])):
                raise HttpHatasi(404, "Bekleyen böyle bir görev yok.")
            return Cevap.json({"tamam": True})

        @y.ekle("DELETE", r"/api/gorevler/(?P<no>\d+)")
        async def gorev_iptal(i: Istek) -> Cevap:
            if not Gorevler(self.ork._db).iptal(int(i.parametreler["no"])):
                raise HttpHatasi(404, "Bekleyen böyle bir görev yok.")
            return Cevap.json({"tamam": True})

        # --- Dosyalar (v0.11): Alan + Asistan alanı; yükleme yalnızca Alan'a
        @y.ekle("GET", "/api/dosyalar")
        async def dosya_listesi(i: Istek) -> Cevap:
            try:
                return Cevap.json(await asyncio.to_thread(dosyalar.listele, self.kasa, i.sorgu.get("kok", "alan"),
                                                          i.sorgu.get("yol")))
            except dosyalar.DosyaHatasi as e:
                raise HttpHatasi(e.durum, str(e)) from e

        @y.ekle("GET", "/api/dosyalar/indir")
        async def dosya_indir(i: Istek) -> Cevap:
            try:
                yol, tur, basliklar = dosyalar.indirme_bilgisi(self.kasa, i.sorgu.get("kok", ""), i.sorgu.get("yol", ""),
                                                               i.sorgu.get("goster") == "1")
                veri = await asyncio.to_thread(yol.read_bytes)
            except dosyalar.DosyaHatasi as e:
                raise HttpHatasi(e.durum, str(e)) from e
            return Cevap(200, veri, tur, basliklar)

        @y.ekle("POST", YUKLEME_YOLU)
        async def dosya_yukle(i: Istek) -> Cevap:
            if not i.basliklar.get("content-type", "").startswith("application/octet-stream"):
                raise HttpHatasi(415, "Dosya application/octet-stream olarak gönderilmeli.")
            try:
                sonuc = await asyncio.to_thread(dosyalar.yukle, self.kasa, i.sorgu.get("kok", "alan"), i.sorgu.get("yol"),
                                                i.sorgu.get("ad", ""), i.govde,
                                                self.ork.ayarlar.al("dosyalar.yukleme_mb") * 1024 * 1024)
            except dosyalar.DosyaHatasi as e:
                raise HttpHatasi(e.durum, str(e)) from e
            log.info("Dosya yüklendi: Alan/%s (%d bayt, %s)", sonuc["yol"], sonuc["boyut"], i.istemci_ip)
            return Cevap.json(sonuc, 201)

        # --- kasa sıfırlama (v0.13.1): onay metni şart; önce yedek; sohbet sürerken yapılmaz
        @y.ekle("POST", "/api/kasa/sifirla")
        async def kasa_sifirla(i: Istek) -> Cevap:
            from tavren.cekirdek import sifirlama
            if i.json().get("onay") != "SIFIRLA":
                raise HttpHatasi(400, "Onay için SIFIRLA yazılmalı.", "onay_gerekli")
            if self._kilit.locked():
                raise HttpHatasi(409, f"{self.ork._asistan_adi} şu an cevap yazıyor; bitince tekrar dene.", "mesgul")
            async with self._kilit:
                await self.ork.yeniden_baslat()  # Claude süreçlerini ve hafıza işini durdur
                try:
                    sonuc = await asyncio.to_thread(sifirlama.sifirla, self.kasa,
                                                    self.ork.saat().astimezone().replace(tzinfo=None))
                except sifirlama.SifirlamaHatasi as e:
                    raise HttpHatasi(500, str(e), "yedek") from e
                await self.ork.yeniden_baslat()  # kişilik/ayarlar/hafıza görüntüsü sıfırdan
                self.ork._program_notlari.clear()  # silinen oyunların bekleyen notu yeni sohbete gitmesin
                self._son_yayinlanan = self.ork.arsiv.son_id()
                self._son_skill_degisikligi = skiller.son_degisiklik_id(self.ork._db)
                self._bilinen_taslaklar = None
            log.warning("Kasa panelden sıfırlandı (%s); yedek %s", i.istemci_ip, sonuc["yedek"])
            self.yayinci.yayinla("kasa_sifirlandi", {"yedek": sonuc["yedek"]})
            return Cevap.json(sonuc)

        # --- modlar (v0.12)
        @y.ekle("GET", "/api/modlar")
        async def mod_listesi(i: Istek) -> Cevap:
            return Cevap.json({"modlar": await asyncio.to_thread(modlar.durum, self.ork.ayarlar),
                               "misafir": self._kisitli_misafir(i),
                               "asistan_yazabilir": self.ork.ayarlar.al("izinler.mod_yaz") != "kapali"})

        @y.ekle("POST", r"/api/modlar/(?P<ad>[a-z][a-z0-9_]{1,31})")
        async def mod_ac_kapat(i: Istek) -> Cevap:
            try:
                modlar.ayarla(self.ork.ayarlar, i.parametreler["ad"], bool(i.json().get("acik")))
            except modlar.ModHatasi as e:
                raise HttpHatasi(404, str(e)) from e
            await self._ayarlari_yenile()
            return Cevap.json({"modlar": modlar.durum(self.ork.ayarlar)})

        @y.ekle("POST", "/api/mod-ekle")
        async def mod_ekle(i: Istek) -> Cevap:
            """Ayarlar → Modlar: klasör ya da zip olarak mod ekleme. Mod onaysız yazılır (modlar/ekleme.py)."""
            from tavren.modlar import ekleme
            if self._kisitli_misafir(i):  # _kisitli_mi de engeller; burada ayrıca (savunma)
                raise HttpHatasi(403, "Kısıtlı mod: mod yalnızca panelin çalıştığı bilgisayardan eklenebilir.",
                                 "kisitli")
            govde = i.json()
            try:
                paket = await asyncio.to_thread(ekleme.paket_oku, govde)
                m, islem, atlanan = ekleme.ekle(self.kasa.kok, paket, self.kasa.yedekler / "modlar",
                                                self.ork.saat().isoformat(timespec="seconds"),
                                                degistir=govde.get("degistir") is True)
            except ekleme.EklemeHatasi as e:
                raise HttpHatasi(e.durum, str(e), e.kod) from e
            except OSError as e:
                raise HttpHatasi(500, f"Mod yazılamadı: {e}", "mod_ekle") from e
            log.info("Mod panelden eklendi (%s, onay bekliyor): %s (%s)", islem, m.ad, i.istemci_ip)
            await self._ayarlari_yenile()
            return Cevap.json({"mod": {"ad": m.ad, "baslik": m.baslik}, "islem": islem, "atlanan": atlanan,
                               "modlar": modlar.durum(self.ork.ayarlar)}, 201)

        # --- kasa değiştirme (kapi/gecis.py): yönetim panelinin listesi ve "Aç" akışı
        gecis_kilidi = asyncio.Lock()  # art arda iki tık aynı kasayı iki kez başlatmasın

        @y.ekle("GET", "/api/gecis")
        async def gecis_listesi(i: Istek) -> Cevap:
            if not self._gecis_izinli(i):
                return Cevap.json({"izin": False, "kasalar": []})
            kasalar = await asyncio.to_thread(gecis.liste, gecis.kapi_klasoru(), self.kasa.kok)
            return Cevap.json({"izin": True, "kasalar": kasalar})

        @y.ekle("POST", "/api/gecis")
        async def gecis_yap(i: Istek) -> Cevap:
            self._gecis_denetle(i)
            klasor = gecis.kapi_klasoru()
            try:
                kok = gecis.kok_bul(klasor, str(i.json().get("kimlik", "")))
                async with gecis_kilidi:
                    port = (await asyncio.to_thread(gecis.yardimci_calistir, klasor, kok))["port"]
                adres = await asyncio.to_thread(bilet.adres, Path(kok) / "Sistem", port)
            except (gecis.GecisHatasi, OSError) as e:
                raise HttpHatasi(409, str(e)) from e
            return Cevap.json({"adres": adres})

        @y.ekle("POST", "/api/gecis/yonetim")
        async def gecis_yonetim(i: Istek) -> Cevap:
            self._gecis_denetle(i)
            try:
                await asyncio.to_thread(gecis.yardimci_calistir, gecis.kapi_klasoru())
            except (gecis.GecisHatasi, OSError) as e:
                raise HttpHatasi(409, str(e)) from e
            return Cevap.json({"tamam": True})

        # --- arayüz (v0.16): sekme düzeni + mod sekmeleri
        @y.ekle("GET", "/api/arayuz")
        async def arayuz(i: Istek) -> Cevap:
            a = self.ork.ayarlar
            return Cevap.json({"mod_sekmeleri": await asyncio.to_thread(modlar.sekmeler, a),
                               "tasarim": a.al("arayuz.tasarim"),
                               "masaustu": _liste(a.al("arayuz.masaustu_sekmeleri")),
                               "telefon": _liste(a.al("arayuz.telefon_sekmeleri"))})

        @y.ekle("GET", r"/api/modlar/(?P<ad>[a-z][a-z0-9_]{1,31})/sekme\.js")
        async def mod_sekmesi(i: Istek) -> Cevap:
            m = modlar.bul(i.parametreler["ad"])
            if m is None or not modlar.sekme_kullanilabilir_mi(self.ork.ayarlar, m):
                raise HttpHatasi(404, "Bu modun kullanılabilir bir sekmesi yok (mod kapalı ya da onaysız).")
            return Cevap(200, (m.klasor / modlar.SEKME_DOSYASI).read_bytes(), "text/javascript; charset=utf-8",
                         [("Cache-Control", "no-store")])

        @y.ekle("POST", r"/api/modlar/(?P<ad>[a-z][a-z0-9_]{1,31})/arac/(?P<arac>[a-z][a-z0-9_]{1,63})")
        async def mod_araci(i: Istek) -> Cevap:
            """Mod sekmesi kendi modunun aracını çalıştırır (kullanıcı panelde bastığı için onay sorulmaz; izin
            ayarı "kapali" ise yine çalışmaz). Başka modun ya da çekirdeğin araçlarına erişemez."""
            with modlar.goruntu():
                m = modlar.bul(i.parametreler["ad"])
                if m is None or not modlar.kullanilabilir_mi(self.ork.ayarlar, m.ad):
                    raise HttpHatasi(404, "Mod kapalı, onaysız ya da kurulu değil.")
                arac = next((t for t in modlar.araclari(m) if t.ad == i.parametreler["arac"]), None)
            if arac is None:
                raise HttpHatasi(404, f"{m.ad} modunda böyle bir araç yok.")
            girdi = i.json().get("girdi") or {}
            if not isinstance(girdi, dict):
                raise HttpHatasi(400, "'girdi' bir nesne olmalı.")

            def calistir() -> tuple[str, bool]:
                from tavren.araclar.kayit import calistir_denetimli
                baglam = self._mod_baglami(m.ad, "kullanici", lambda *_: (True, "kullanıcı panelden"))
                try:
                    sonuc, hata = calistir_denetimli(arac, baglam, girdi)
                finally:
                    baglam.arama.db.close()
                return str(sonuc), hata

            metin, hata = await asyncio.to_thread(calistir)
            self.zamanlayici.uyandir()  # mod hatırlatma kurmuş/değiştirmiş olabilir (ör. takvim)
            return Cevap.json({"sonuc": metin, "hata": hata})

        @y.ekle("POST", r"/api/modlar/(?P<ad>[a-z][a-z0-9_]{1,31})/yukle")
        async def mod_yukle(i: Istek) -> Cevap:
            """v0.20: mod sekmesinden dosya (ham gövde). Yalnızca modun Sistem/Mod_Verisi/<mod>/yuklemeler/ klasörüne;
            ad/klasör/uzantı/boyut denetimi modlar/yukleme.py'de."""
            from tavren.modlar import yukleme
            m = modlar.bul(i.parametreler["ad"])
            if m is None or not modlar.sekme_kullanilabilir_mi(self.ork.ayarlar, m):
                raise HttpHatasi(404, "Bu modun kullanılabilir bir sekmesi yok (mod kapalı ya da onaysız).")
            if not i.basliklar.get("content-type", "").startswith("application/octet-stream"):
                raise HttpHatasi(415, "Dosya application/octet-stream olarak gönderilmeli.")
            azami_mb = self.ork.ayarlar.al("modlar.yukleme_mb")
            if m.yukleme_mb:
                azami_mb = min(azami_mb, m.yukleme_mb)
            try:
                uzantilar = yukleme.izinli_uzantilar(m.yukleme_uzantilari, i.sorgu.get("uzantilar"))
                veri_klasoru = self.kasa.sistem / "Mod_Verisi" / m.ad
                sonuc = await asyncio.to_thread(yukleme.kaydet, veri_klasoru, i.sorgu.get("ad", ""), i.govde,
                                                azami_mb * 1024 * 1024, uzantilar, i.sorgu.get("klasor"),
                                                self.ork.saat().astimezone().replace(tzinfo=None))
            except yukleme.YuklemeHatasi as e:
                raise HttpHatasi(e.durum, str(e)) from e
            log.info("Mod dosyası yüklendi: %s/%s (%d bayt, %s)", m.ad, sonuc["yol"], sonuc["boyut"], i.istemci_ip)
            return Cevap.json(sonuc, 201)

        @y.ekle("GET", r"/api/modlar/(?P<ad>[a-z][a-z0-9_]{1,31})/isler")
        async def mod_isleri(i: Istek) -> Cevap:
            """v0.20: bu modun son sessiz işleri (en yenisi sonda); sekme v.isBekle ile yoklar."""
            kaynak = f"mod:{i.parametreler['ad']}"
            return Cevap.json({"isler": [dict(k) for k in self._sessiz_isler.values() if k["kaynak"] == kaynak]})

        @y.ekle("GET", r"/api/modlar/(?P<ad>[a-z][a-z0-9_]{1,31})/kod")
        async def mod_kodu(i: Istek) -> Cevap:
            if (m := modlar.bul(i.parametreler["ad"])) is None:
                raise HttpHatasi(404, "Böyle bir mod yok.")
            return Cevap.json({**modlar.kod(m), "kaynak": m.kaynak, "asistan_yazdi": m.asistan_yazdi,
                               "misafir": self._kisitli_misafir(i), "onayli": m.onayli, "onay_gerekli": m.onay_gerekli,
                               "bagimliliklar": [b.paket for b in m.bagimliliklar]})

        @y.ekle("POST", r"/api/modlar/(?P<ad>[a-z][a-z0-9_]{1,31})/onayla")
        async def mod_onayla(i: Istek) -> Cevap:
            if (m := modlar.bul(i.parametreler["ad"])) is None:
                raise HttpHatasi(404, "Böyle bir mod yok.")
            if m.asistan_yazdi and self._kisitli_misafir(i):
                raise HttpHatasi(403, "Kısıtlı mod: asistanın yazdığı mod yalnızca panelin çalıştığı bilgisayardan "
                                      "onaylanabilir.", "kisitli")
            try:
                modlar.onayla(m, str(i.json().get("ozet") or ""), self.ork.saat().isoformat(timespec="seconds"))
            except modlar.ModHatasi as e:
                raise HttpHatasi(409, str(e)) from e
            if not modlar.acik_mi(self.ork.ayarlar, m.ad):
                modlar.ayarla(self.ork.ayarlar, m.ad, True)
            log.info("Mod onaylandı: %s (%s, %s)", m.ad, m.kaynak, i.istemci_ip)
            await self._ayarlari_yenile()
            return Cevap.json({"modlar": modlar.durum(self.ork.ayarlar)})

        @y.ekle("DELETE", r"/api/modlar/(?P<ad>[a-z][a-z0-9_]{1,31})")
        async def mod_sil(i: Istek) -> Cevap:
            if (m := modlar.bul(i.parametreler["ad"])) is None:
                raise HttpHatasi(404, "Böyle bir mod yok.")
            try:
                modlar.sil(m, self.kasa.yedekler / "modlar", self.ork.saat().isoformat(timespec="seconds"))
            except modlar.ModHatasi as e:
                raise HttpHatasi(400, str(e)) from e
            modlar.ayarla(self.ork.ayarlar, m.ad, False) if modlar.bul(m.ad) else None
            await self._ayarlari_yenile()
            return Cevap.json({"modlar": modlar.durum(self.ork.ayarlar)})

        @y.ekle("POST", r"/api/modlar/(?P<ad>[a-z][a-z0-9_]{1,31})/kur")
        async def mod_kur(i: Istek) -> Cevap:
            if (m := modlar.bul(i.parametreler["ad"])) is None:
                raise HttpHatasi(404, "Böyle bir mod yok.")
            if not m.onayli:
                raise HttpHatasi(409, "Önce modun kodunu inceleyip onayla; onaysız modun paketleri kurulmaz.")
            try:
                cikti = await asyncio.to_thread(modlar.kur, m, self.ork.ayarlar.al("modlar.kurulum_zaman_asimi"))
            except modlar.ModHatasi as e:
                raise HttpHatasi(500, str(e), "kurulum") from e
            if not modlar.acik_mi(self.ork.ayarlar, m.ad):
                modlar.ayarla(self.ork.ayarlar, m.ad, True)
            await self._ayarlari_yenile()
            return Cevap.json({"cikti": cikti, "modlar": modlar.durum(self.ork.ayarlar)})

        # --- Asistan'nın eksikleri
        @y.ekle("GET", "/api/eksikler")
        async def eksikler(i: Istek) -> Cevap:
            return Cevap.json({"eksikler": [asdict(e) for e in sistem_araclari.eksikler(self.kasa)],
                               "dosya": str(sistem_araclari.dosya(self.kasa))})

        @y.ekle("DELETE", "/api/eksikler")
        async def eksik_sil(i: Istek) -> Cevap:
            g = i.json()
            hedef = sistem_araclari.Eksik(str(g.get("zaman") or ""), str(g.get("ne") or ""), None)
            if not sistem_araclari.sil(self.kasa, tam=hedef, kim="panel",
                                       zaman=self.ork.saat().astimezone().strftime("%Y-%m-%d %H:%M")):
                raise HttpHatasi(404, "Bu eksik listede yok.")
            return Cevap.json({"tamam": True})

        # --- skiller (v0.10)
        @y.ekle("GET", "/api/skiller")
        async def skill_listesi(i: Istek) -> Cevap:
            iyiler, hatalilar = skiller.tara(self.kasa)
            d = {s.ad: s.aciklama for s in iyiler}
            sinir = self.ork.ayarlar.al("skiller.aciklama_uyari_token")
            return Cevap.json({
                "skiller": [{"ad": s.ad, "aciklama": s.aciklama, "boyut": s.boyut, "degisti": s.degisti,
                             "yerlesik": s.yerlesik} for s in iyiler],
                "hatalilar": [asdict(h) for h in hatalilar],
                "toplam_token": skiller.dizin_tokeni(d), "uyari_siniri": sinir,
                "uyari": skiller.boyut_uyarisi(d, sinir),
                "azami_aciklama": self.ork.ayarlar.al("skiller.aciklama_azami_karakter"),
                "etkin": self.ork.ayarlar.al("skiller.etkin"),
                "klasor": str(skiller.klasor(self.kasa))})

        @y.ekle("GET", "/api/skiller/gecmis")
        async def skill_gecmisi(i: Istek) -> Cevap:
            adet = max(1, min(int(i.sorgu.get("adet") or 100), 500))
            return Cevap.json({"gecmis": [_skill_degisikligi(d) for d in skiller.gecmis(self.ork._db, adet)]})

        @y.ekle("GET", r"/api/skiller/(?P<ad>[a-z0-9_-]+)")
        async def skill_al(i: Istek) -> Cevap:
            try:
                s = skiller.oku(self.kasa, i.parametreler["ad"])
            except skiller.SkillHatasi as e:
                raise HttpHatasi(404, str(e)) from e
            return Cevap.json(asdict(s))

        @y.ekle("PUT", r"/api/skiller/(?P<ad>[a-z0-9_-]+)")
        async def skill_yaz(i: Istek) -> Cevap:
            g = i.json()
            if i.parametreler["ad"] == "gecmis":
                raise HttpHatasi(400, "'gecmis' adı panelde ayrılmış; başka bir ad seç.")
            s, islem = skiller.yaz(self.kasa, self.ork._db, i.parametreler["ad"], str(g.get("aciklama") or ""),
                                   str(g.get("icerik") or ""), "panel", self.ork.saat(),
                                   self.ork.ayarlar.al("skiller.aciklama_azami_karakter"))
            self._skill_degisikliklerini_yayinla()
            return Cevap.json({"tamam": True, "islem": islem, "skill": asdict(s),
                               "uyari": skiller.boyut_uyarisi(skiller.dizin(self.kasa),
                                                              self.ork.ayarlar.al("skiller.aciklama_uyari_token"))})

        @y.ekle("DELETE", r"/api/skiller/(?P<ad>[a-z0-9_-]+)")
        async def skill_sil(i: Istek) -> Cevap:
            try:
                yedek = skiller.sil(self.kasa, self.ork._db, i.parametreler["ad"], "panel", self.ork.saat())
            except skiller.SkillHatasi as e:
                raise HttpHatasi(400 if skiller.yerlesik_mi(i.parametreler["ad"]) else 404, str(e)) from e
            self._skill_degisikliklerini_yayinla()
            return Cevap.json({"tamam": True, "yedek": yedek})

        # --- bildirimler (v0.10.1)
        @y.ekle("GET", "/api/bildirim")
        async def bildirim_durumu(i: Istek) -> Cevap:
            b = self.bildirici
            neden = b.neden
            return Cevap.json({"kurulu": neden is None, "neden": neden, "etkin": self.ork.ayarlar.al("bildirim.etkin"),
                               "acik_anahtar": b.anahtarlar().acik if neden is None else None,
                               "abonelikler": [a.gorunen() for a in b.abonelikler()] if neden is None else [],
                               "https": self._https_mi(i)})

        @y.ekle("POST", "/api/bildirim/abone")
        async def bildirim_abone(i: Istek) -> Cevap:
            g = i.json()
            a = g.get("abonelik") or {}
            anahtarlar = a.get("keys") or {}
            self.bildirici.anahtarlar()  # kurulu değilse 400
            kimlik = self.bildirici.abone_ekle(endpoint_dogrula(a.get("endpoint")), str(anahtarlar.get("p256dh") or ""),
                                               str(anahtarlar.get("auth") or ""), str(g.get("cihaz") or "")[:64] or None,
                                               str(g.get("ad") or "") or None)
            return Cevap.json({"tamam": True, "id": kimlik})

        @y.ekle("DELETE", r"/api/bildirim/abone(?:/(?P<no>\d+))?")
        async def bildirim_abone_sil(i: Istek) -> Cevap:
            no = i.parametreler.get("no")
            silindi = (self.bildirici.abone_sil(kimlik=int(no)) if no
                       else self.bildirici.abone_sil(endpoint=str(i.json().get("endpoint") or "")))
            if not silindi:
                raise HttpHatasi(404, "Böyle bir abonelik yok.")
            return Cevap.json({"tamam": True})

        @y.ekle("POST", "/api/bildirim/dene")
        async def bildirim_dene(i: Istek) -> Cevap:
            self.bildirici.anahtarlar()
            sayi = await self.bildirici.bildir("deneme", self.ork._asistan_adi, "Bildirimler çalışıyor.", "deneme", "/")
            return Cevap.json({"gonderilen": sayi, "abonelik": len(self.bildirici.abonelikler())})

        @y.ekle("POST", "/api/bildirim/gorunurluk")
        async def bildirim_gorunurluk(i: Istek) -> Cevap:
            g = i.json()
            self.bildirici.gorunurluk(str(g.get("cihaz") or ""), bool(g.get("gorunur")))
            return Cevap.json({"tamam": True})

    # ------------------------------------------------------------------ yardımcılar
    def _https_mi(self, i: Istek) -> bool:
        """Push yalnızca güvenli bağlamda: https (tünel) ya da bu bilgisayar (localhost)."""
        return i.basliklar.get("x-forwarded-proto") == "https" or yerel_mi(i.istemci_ip, i.basliklar)

    def _onbellek_denetle(self) -> None:
        """Okuma oranı eşiğin altına İNDİĞİ turda sohbete bir kez not düşer (v0.17.1); düzelince yeniden kurulur."""
        saglik = self.ork.onbellek_sagligi()
        if saglik["uyari"] and not self._onbellek_uyarildi:
            self.yayinci.yayinla("bilgi", {"mesaj": "⚠️ " + saglik["mesaj"]})
        if saglik["yeterli"]:
            self._onbellek_uyarildi = saglik["uyari"]

    def _bildir(self, tur: str, baslik: str, govde: str, etiket: str, url: str = "/") -> None:
        """Bildirimi arka planda gönder (cevabı/teslimi bekletmesin)."""
        if not govde or self.bildirici.neden is not None:
            return
        gorev = asyncio.create_task(self.bildirici.bildir(tur, baslik, govde, etiket, url))
        self._gorevler.add(gorev)
        gorev.add_done_callback(self._gorevler.discard)

    def _cerezli(self, c: Cevap, i: Istek, anahtar: str) -> Cevap:
        guvenli = "; Secure" if i.basliklar.get("x-forwarded-proto") == "https" else ""
        yas = self.erisim.oturum_gun * 86400
        c.basliklar.append(("Set-Cookie", f"{self.cerez_adi}={anahtar}; Path=/; Max-Age={yas}; HttpOnly; SameSite=Lax{guvenli}"))
        return c

    async def _ayarlari_yenile(self) -> None:
        async with self._kilit:  # süren bir cevap varsa bitmesini bekle
            await self.ork.yeniden_baslat()

    def _foto_adresi(self) -> str | None:
        """Fotoğraf değişince adres de değişsin (tarayıcı önbelleği eskisini göstermesin)."""
        yol = kisilik.foto_yolu(self.kasa)
        return f"/api/kisilik/foto?v={yol.stat().st_mtime_ns}" if yol else None

    def _kisilik(self) -> dict[str, Any]:
        varsayilan = kisilik.varsayilan()
        guncel = kisilik.yukle(self.kasa)
        alanlar = []
        for ad, aciklama in kisilik.ALANLAR.items():
            v = varsayilan[ad]
            if ad in kisilik.KAYDIRICILAR:
                tur = "kaydirici"
            elif ad in kisilik.SECENEKLER:
                tur = "secenek"
            else:
                tur = "uzun_metin" if ad == "serbest_metin" else "metin"
            alanlar.append({"ad": ad, "aciklama": aciklama, "tur": tur, "deger": guncel[ad], "varsayilan": v,
                            "degisti": guncel[ad] != v, "secenekler": kisilik.SECENEKLER.get(ad)})
        return {"alanlar": alanlar, "onizleme": kisilik.sistem_promptu(self.kasa), "foto": self._foto_adresi()}

    def _bolum(self, b) -> dict[str, Any]:
        return {"id": b.id, "durum": b.durum, "baslangic": b.baslangic, "bitis": b.bitis,
                "aralik": aralik_metni(b), "ozet": b.ozet, "kapanis_sebebi": b.kapanis_sebebi,
                "etiketler": [e.gorunen for e in self.ork.etiketler.bolumun(b.id)]}

    def mesgul(self) -> bool:
        return self._kilit.locked()

    async def gorev_calistir(self, g: Gorev, gecikme: timedelta) -> str | None:
        """Zamanlayıcıdan: hatırlatmayı iletir ya da görevi Asistan'ya yaptırır. Sonuç sohbete (panelde canlı)
        ve ayar açıksa Telegram'a gider. Hata olursa metnini döndürür (görev kaydına yazılır)."""
        # Telegram: genel ayar + görevin kendi seçeneği; görev türünde Asistan telegram_atla ile o seferliğine vazgeçebilir.
        tg = self.telegram if self.ork.ayarlar.al("gorevler.telegram") and g.telegram else None
        if g.tur == "hatirlatma":
            metin = g.metin
            if gecikme > timedelta(minutes=5):
                metin += f"\n\n(Bu hatırlatma {insan_zamani(g.zaman)} içindi; o sırada kapalıydım.)"
            async with self._kilit:  # süren bir cevabın ortasına girmesin
                self.ork.kendiliginden(metin, {"gorev": g.id, "tur": "hatirlatma"})
                self._yeni_mesajlari_yayinla()
            self.yayinci.yayinla("hatirlatma", {"gorev": g.id, "metin": metin})
            self._bildir("hatirlatma", "⏰ Hatırlatma", metin, f"gorev-{g.id}", "/#sohbet")
            if tg is not None:
                await tg.bildir("⏰ " + metin)
            return None

        return await self._yaptir_ve_teslim(g.metin, "zamanlayici", {"gorev": g.id}, tg, f"gorev-{g.id}",
                                            f"Zamanlanmış görevi yapamadım (#{g.id}: {g.metin[:80]})")

    async def _yaptir_ve_teslim(self, talimat: str, kanal: str, ek: dict, tg: Any, etiket: str,
                                hata_basligi: str) -> str | None:
        """Kullanıcı yazmadan gelen talimatı (zamanlanmış görev, uyandırma) Asistan'ya yaptırır; sonuç sohbete
        (panelde canlı), bildirime ve `tg` verilmişse Telegram'a gider. Hata olursa metnini döndürür."""
        son = ""

        def dinleyici(olay: Any) -> None:
            nonlocal son
            if isinstance(olay, Bitti):
                son = olay.metin

        hata = await self.cevapla(talimat, kanal, dinleyici, ek=ek,
                                  ses_hedefi=tg.sesli_bildir if tg is not None else None)
        metin = son.strip()
        if hata:
            metin = f"{hata_basligi}. Hata: {hata}"
        if tg is not None and self.ork.tur_teslim.get("telegram") is False:
            tg = None  # Asistan bu seferlik Telegram'a gerek görmedi (telegram_atla)
        if metin:
            self.yayinci.yayinla("hatirlatma", {**ek, "metin": metin, "telegram": tg is not None})
            self._bildir("hatirlatma", self.ork._asistan_adi, metin, etiket, "/#sohbet")
            if tg is not None:
                await tg.bildir(metin)
        return hata

    # ------------------------------------------------------------------ uyandırma (v0.19)
    async def uyandir(self, metin: str, telegram: bool, kaynak: str, sessiz: bool = False) -> str:
        """Asistanı uyandırır: sınırı denetler, işlem günlüğüne yazar, talimatı sıraya koyar (cevabı beklemez).
        Kabul edilmezse `UyandirmaHatasi` (o da günlüğe 'reddedildi' olarak düşer).
        v0.20 `sessiz`: ayrı oturumda, sohbete/panele yazmadan (bkz. `_sessiz_calistir`); aynı sınıra tabi."""
        a = self.ork.ayarlar
        girdi = {"kaynak": kaynak, "telegram": bool(telegram), "metin": str(metin or "")[:300]}
        if sessiz:
            girdi["sessiz"] = True
        try:
            if not a.al("uyandirma.etkin"):
                raise uyandirma.UyandirmaHatasi("Uyandırma kapalı (ayar: uyandirma.etkin).")
            metin = uyandirma.metni_dogrula(metin, a.al("uyandirma.azami_karakter"))
            self.sinirlayici.dene(kaynak, a.al("uyandirma.dakikada_en_fazla"), a.al("uyandirma.dakikada_toplam"))
        except uyandirma.UyandirmaHatasi as e:
            self._uyandirma_gunlugu(girdi, str(e), "reddedildi")
            log.info("Uyandırma reddedildi (%s): %s", kaynak, e)
            raise
        tg = self.telegram if telegram and self.telegram is not None else None
        if sessiz:
            self._sessiz_sayac += 1
            kimlik = f"s{self._sessiz_sayac}"
            sonuc = (f"Sessiz iş kuyruğa alındı (iş: {kimlik}); sohbete yazılmayacak"
                     + (", sonuç Telegram'a gidecek." if tg is not None else "."))
            girdi["is"] = kimlik
            self._uyandirma_gunlugu(girdi, sonuc, "serbest")
            self._sessiz_kaydet(kimlik, kaynak, "bekliyor")
            g = asyncio.create_task(self._sessiz_calistir(kimlik, metin, kaynak, tg))
            self._gorevler.add(g)
            g.add_done_callback(self._gorevler.discard)
            return sonuc
        sonuc = "Uyandırma kuyruğa alındı" + (" (sonuç Telegram'a da gidecek)." if tg is not None else
                                             " (Telegram bağlı değil; yalnızca sohbete)." if telegram else ".")
        self._uyandirma_gunlugu(girdi, sonuc, "serbest")
        g = asyncio.create_task(self._uyandirma_calistir(metin, kaynak, tg))
        self._gorevler.add(g)
        g.add_done_callback(self._gorevler.discard)
        return sonuc

    def _uyandirma_gunlugu(self, girdi: dict, sonuc: str, durum: str) -> None:
        try:
            islem_gunlugu.ekle(self.ork._db, self.ork.saat(), "uyandir", girdi, sonuc, durum)
        except Exception:  # günlük yazılamadı diye uyandırma kaybolmasın
            log.exception("Uyandırma günlüğe yazılamadı")

    async def _uyandirma_calistir(self, metin: str, kaynak: str, tg: Any) -> None:
        hata = await self._yaptir_ve_teslim(metin, "uyandirma", {"uyandirma": True, "kaynak": kaynak}, tg,
                                            f"uyandirma-{kaynak}", f"Uyandırma talimatını yapamadım ({kaynak})")
        if hata:
            self._uyandirma_gunlugu({"kaynak": kaynak, "metin": metin[:300]}, hata, "hata")

    def _sessiz_kaydet(self, kimlik: str, kaynak: str, durum: str, **ek: Any) -> None:
        """Sessiz işin durumunu günceller ve canlı akışa `sessiz_is` olayı yayınlar (sekme v.isBekle ile dinler)."""
        kayit = self._sessiz_isler.setdefault(kimlik, {"kimlik": kimlik, "kaynak": kaynak,
                                                       "baslangic": self.ork.saat().isoformat(timespec="seconds")})
        kayit.update(durum=durum, **ek)
        if durum in ("bitti", "hata"):
            kayit["bitis"] = self.ork.saat().isoformat(timespec="seconds")
        while len(self._sessiz_isler) > SESSIZ_IS_SAKLA:
            self._sessiz_isler.pop(next(iter(self._sessiz_isler)))
        self.yayinci.yayinla("sessiz_is", dict(kayit))

    async def _sessiz_calistir(self, kimlik: str, metin: str, kaynak: str, tg: Any) -> None:
        """Sessiz iş: sohbete, panel akışına, bildirime yazılmaz; Telegram'a yalnızca açıkça istendiyse.
        İz: işlem günlüğünde 'sessiz_is' (talimatın başı + sonucun özeti), modele sonraki mesajda tek satır."""
        baslangic = time.monotonic()
        async with self._sessiz_kilit:
            self._sessiz_kaydet(kimlik, kaynak, "calisiyor")
            girdi = {"kaynak": kaynak, "is": kimlik, "metin": metin[:300]}
            try:
                s = await self.ork.sessiz_is(metin, kaynak)
            except Exception as e:  # sağlayıcı hatası: iş düşer, sohbet etkilenmez
                log.warning("Sessiz iş %s (%s) yapılamadı: %s", kimlik, kaynak, e)
                with contextlib.suppress(Exception):
                    islem_gunlugu.ekle(self.ork._db, self.ork.saat(), "sessiz_is", girdi, f"Hata: {e}", "hata",
                                       int((time.monotonic() - baslangic) * 1000))
                self._sessiz_kaydet(kimlik, kaynak, "hata", hata=str(e)[:300])
                return
            ozet = s["metin"].strip()
            with contextlib.suppress(Exception):
                islem_gunlugu.ekle(self.ork._db, self.ork.saat(), "sessiz_is", {**girdi, "araclar": s["araclar"]},
                                   ozet[:2000], "serbest", int((time.monotonic() - baslangic) * 1000))
            self._sessiz_kaydet(kimlik, kaynak, "bitti", araclar=s["araclar"], sonuc=ozet[:500])
        if tg is not None and ozet:
            with contextlib.suppress(Exception):
                await tg.bildir(ozet)

    async def _uyandir_koprusu(self, istek: dict) -> dict:
        """Köprüden: MCP sürecinde çalışan bir mod aracı `b.uyandir(...)` dedi."""
        try:
            neden = await self.uyandir(str(istek.get("metin") or ""), bool(istek.get("telegram")),
                                       uyandirma.kaynak_etiketi(str(istek.get("kaynak") or "arac")),
                                       sessiz=istek.get("sessiz") is True)
            return {"tamam": True, "neden": neden}
        except uyandirma.UyandirmaHatasi as e:
            return {"tamam": False, "neden": str(e)}

    # ------------------------------------------------------------------ oturum kapatma
    async def _oturum_kapat_koprusu(self, istek: dict) -> dict:
        """Köprüden: oturumu_kapat. Hemen kapatmaz: cevap bitsin, birkaç saniye görünsün."""
        arama_mi = istek.get("kanal") == "arama" and self.ork.arama_oturumu is not None
        if istek.get("kanal") == "sessiz" or not (arama_mi or self.ork.tur_kanali in ("panel", "telegram")):
            return {"tamam": False, "neden": "Bu araç yalnızca birinin yazdığı ya da konuştuğu turda kullanılır "
                                             "(zamanlanmış görevde, uyandırmada, sessiz işte değil). Oturum kapatılmadı."}
        kapi = await asyncio.to_thread(oturum_kapatma.kapi_durumu, self.kasa.kok)
        if not (kapi.kullanicilar or kapi.sorun or self.erisim.sifre_var):
            return {"tamam": False, "neden": "Kapatılacak oturum yok: bu kasanın ne tek kapı hesabı ne de panel şifresi "
                                             "var; bu bilgisayardan doğrudan açılan panel şifre istemez. Hiçbir oturum "
                                             "kapatılmadı."}
        gecikme = float(self.ork.ayarlar.al("panel.oturum_kapatma_gecikme_saniye"))
        if self._kapatma_bekliyor is None:
            self._kapatma_bekliyor = asyncio.Event()
            g = asyncio.create_task(self._oturum_kapatma_sirasi(
                self._kapatma_bekliyor, gecikme,
                float(self.ork.ayarlar.al("panel.oturum_kapatma_azami_saniye"))))
            self._gorevler.add(g)
            g.add_done_callback(self._gorevler.discard)
        neden = (f"Oturum kapatma alındı: cevabın bittikten yaklaşık {gecikme:.0f} sn sonra web panelindeki tüm "
                 "oturumlar kapanacak. Şimdi kısa cevabını yaz.")
        if kapi.sorun:
            neden += f" UYARI: {kapi.sorun} Kapıdan girilen oturum açık kalabilir."
        if self.ork.tur_kanali == "telegram":
            neden += " Telegram'daki oturum bununla kapanmaz."
        return {"tamam": True, "neden": neden}

    def _oturum_kapatma_turu_bitti(self) -> None:
        if self._kapatma_bekliyor is not None:
            self._kapatma_bekliyor.set()

    async def _oturum_kapatma_sirasi(self, bitti: asyncio.Event, gecikme: float, azami: float) -> None:
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(bitti.wait(), azami)
        await asyncio.sleep(gecikme)
        if self._kapatma_bekliyor is bitti:
            await self.oturumlari_kapat()

    async def oturumlari_kapat(self) -> dict[str, Any]:
        """Bu kasanın tüm web oturumlarını (kapı + panel) ve bildirim aboneliklerini kaldırır, açık sayfaları
        giriş ekranına gönderir. Başka kasaların hesaplarına dokunmaz."""
        self._kapatma_bekliyor = None
        kapi = await asyncio.to_thread(oturum_kapatma.kapi_oturumlarini_kapat, self.kasa.kok)
        sonuc: dict[str, Any] = {"kapi_kullanicilari": list(kapi.kullanicilar), "kapi_oturumu": kapi.oturum,
                                 "panel_oturumu": 0, "bildirim_aboneligi": 0}
        sorunlar = [kapi.sorun] if kapi.sorun else []
        try:
            if self.erisim.sifre_var:
                sonuc["panel_oturumu"] = self.erisim.hepsini_kapat()
        except OSError as e:
            sorunlar.append(f"Panel oturumları kapatılamadı: {e}")
        try:  # çıkış yaptırılan cihaza mesaj içeriği bildirim olarak gitmesin
            sonuc["bildirim_aboneligi"] = sum(self.bildirici.abone_sil(a.id) for a in self.bildirici.abonelikler())
        except Exception as e:
            sorunlar.append(f"Bildirim abonelikleri silinemedi: {e}")
        # Açık sayfalar: önce olay, sonra akışı kes (yeniden bağlanan 401 alır).
        self.yayinci.yayinla("oturum_kapandi", {})
        self.yayinci.kapat()
        try:
            islem_gunlugu.ekle(self.ork._db, self.ork.saat(), "oturum_kapatma", {},
                               json.dumps({**sonuc, "sorunlar": sorunlar}, ensure_ascii=False),
                               "hata" if sorunlar else "serbest")
        except Exception:
            log.exception("Oturum kapatma günlüğe yazılamadı")
        log.warning("Oturumlar kapatıldı: %s %s", sonuc, sorunlar)
        if sorunlar:  # sahibi sohbette görsün: kapandı sanmasın
            async with self._kilit:
                self.ork.kendiliginden("⚠️ Oturum kapatma tamamlanamadı: " + " ".join(sorunlar),
                                       {"tur": "oturum_kapatma"})
        if self.ork.arama_oturumu is not None:
            await self.arama_bitir(None)
        return {**sonuc, "sorunlar": sorunlar}

    def _uyandirici(self) -> Callable[..., str]:
        """İş parçacığında çalışan mod kodu için (arka plan işlevi, sekme aracı): olay döngüsüne geçip uyandırır."""
        dongu = self._olay_dongusu

        def cagir(metin: str, telegram: bool, kaynak: str, sessiz: bool = False) -> str:
            from tavren.araclar.kayit import AracHatasi
            if dongu is None or dongu.is_closed():
                raise AracHatasi("Panel kapanıyor; uyandırılamadı.")
            try:
                return asyncio.run_coroutine_threadsafe(
                    self.uyandir(metin, telegram, uyandirma.kaynak_etiketi(kaynak), sessiz=sessiz), dongu).result(30)
            except uyandirma.UyandirmaHatasi as e:
                raise AracHatasi(str(e)) from e

        return cagir

    def _mod_baglami(self, mod: str | None, kaynak: str, onay_iste=None):
        """Panel sürecinde mod kodu için araç bağlamı (uyandırabilir). İş bitince `baglam.arama.db.close()`."""
        from tavren.araclar.kayit import AracBaglami, _onay_yok
        from tavren.araclar.mcp_sunucu import arama_kur
        return AracBaglami(kasa=self.kasa, arama=arama_kur(self.kasa), saat=self.ork.saat,
                           onay_iste=onay_iste or _onay_yok, kaynak=kaynak, uyandirici=self._uyandirici(), mod=mod,
                           yurutucu=self._mod_isleri.yurutucu(mod) if mod and self._mod_isleri else None)

    async def _arka_plan_dongusu(self) -> None:
        while True:
            await asyncio.sleep(min(15.0, float(self.ork.ayarlar.al("uyandirma.arka_plan_en_kisa_saniye"))))
            try:
                if self.ork.ayarlar.al("uyandirma.arka_plan"):
                    # Mod taraması ve kod yükleme iş parçacığında; başlatma döngüde.
                    islevler = await asyncio.to_thread(modlar.arka_plan_islevleri, self.ork.ayarlar)
                    self.arka_plan_turu(islevler=islevler)
            except Exception:  # döngü ölmesin
                log.exception("Arka plan turu hata verdi")

    def arka_plan_turu(self, simdi: float | None = None, islevler: list | None = None) -> list[str]:
        """Zamanı gelen mod arka plan işlevlerini ayrı iş parçacığında başlatır; başlatılan mod adlarını döndürür."""
        if not self.ork.ayarlar.al("uyandirma.arka_plan"):
            return []
        simdi = time.monotonic() if simdi is None else simdi
        baslatilan = []
        if islevler is None:
            islevler = modlar.arka_plan_islevleri(self.ork.ayarlar)
        for ad, fn, aralik in islevler:
            son = self._arka_son.get(ad)
            if ad in self._arka_calisan or (son is not None and simdi - son < aralik):
                continue
            self._arka_son[ad] = simdi
            self._arka_calisan.add(ad)
            g = asyncio.create_task(self._arka_plan_calistir(ad, fn))
            self._gorevler.add(g)
            g.add_done_callback(self._gorevler.discard)
            baslatilan.append(ad)
        return baslatilan

    async def _arka_plan_calistir(self, ad: str, fn: Callable) -> None:
        def calistir() -> None:
            baglam = self._mod_baglami(ad, "arka_plan")
            try:
                fn(baglam)
            finally:
                baglam.arama.db.close()
        try:
            await asyncio.to_thread(calistir)
        except Exception:
            log.exception("Modun arka plan işlevi hata verdi (%s)", ad)
        finally:
            self._arka_calisan.discard(ad)

    def _arama_durumu(self) -> dict[str, Any]:
        a = self.ork.ayarlar
        neden = ("sesli arama kapalı (ayar: ses.arama)" if not a.al("ses.arama")
                 else duyma.eksik(a) or konusma.eksik(self.kasa, a))
        return {"hazir": neden is None, "neden": neden, "sessizlik_ms": a.al("ses.arama_sessizlik_ms"),
                "hassasiyet": a.al("ses.arama_hassasiyet")}

    async def arama_bitir(self, oturum: str | None) -> dict | None:
        """Aramayı kapat (süren söz bitince); sohbete düşen iz her cihaza yayınlanır."""
        async with self._kilit:
            sonuc = await self.ork.arama_bitir(oturum)
            self._yeni_mesajlari_yayinla()
        if sonuc is not None:
            self.yayinci.yayinla("arama_bitti", {"oturum": oturum, **sonuc})
        return sonuc

    def _arama_sure_yaz(self, satir: str) -> None:
        """Aramadaki beklemelerin kaydı (yalnızca süreler, söz içeriği yok)."""
        try:
            klasor = self.kasa.sistem / "Loglar"
            klasor.mkdir(parents=True, exist_ok=True)
            with (klasor / "arama_sure.log").open("a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {satir}\n")
        except OSError:
            log.warning("Arama süresi yazılamadı", exc_info=True)

    async def _arama_cevapla(self, oturum: str, kimlik: str, metin: str) -> None:
        """Aramadaki sözü cevapla; akan cevap cümle cümle seslendirilip `arama_ses` olayıyla yayınlanır
        (aramayı yapan cihaz kendi `arama` kimliğiyle süzer). Sohbete yazılmaz (v0.15)."""
        basi = time.monotonic()
        ilk: dict[str, float] = {}

        def teslim(p: arama.SesParcasi) -> None:
            if p.ses:
                ilk.setdefault("ses", time.monotonic() - basi)
            self.yayinci.yayinla("arama_ses", {
                "arama": kimlik, "sira": p.sira, "metin": p.metin, "sure": p.sure, "son": p.son, "hata": p.hata,
                "ses": base64.b64encode(p.ses).decode() if p.ses else None})

        sesci = arama.CumleSeslendirici(self.kasa, self.ork.ayarlar, teslim)

        hata: str | None = None
        try:
            async with self._kilit:
                self.yayinci.yayinla("durum", {"mesgul": True, "arama": True})
                try:
                    async for olay in self.ork.arama_mesaj(oturum, metin):
                        if isinstance(olay, MetinParcasi):
                            ilk.setdefault("kelime", time.monotonic() - basi)
                            sesci.ekle(olay.metin)
                        elif isinstance(olay, AracCagrisi):
                            self.yayinci.yayinla("arama_arac", {"arama": kimlik, "ad": olay.ad})
                except SaglayiciHatasi as e:
                    hata = str(e)
                except Exception as e:
                    log.exception("Aramada beklenmeyen hata")
                    hata = f"Beklenmeyen hata: {e}"
                finally:
                    self.yayinci.yayinla("durum", {"mesgul": False})
        except BaseException:
            self._oturum_kapatma_turu_bitti()
            sesci.iptal()
            raise
        if hata:
            sesci.ekle(" Bir sorun çıktı, cevap veremedim.")
        cevap_sn = time.monotonic() - basi
        await sesci.bitir()
        self._oturum_kapatma_turu_bitti()  # sesli cevap da gittikten sonra
        parcalar = [f"ilk_{ad}={sn:.1f}sn" for ad, sn in ilk.items()]
        self._arama_sure_yaz(" ".join([*parcalar, f"cevap={cevap_sn:.1f}sn",
                                       f"caba={self.ork.ayarlar.al('ses.arama_caba') or 'varsayilan'}",
                                       *(["hata"] if hata else [])]))

    async def cevapla(self, metin: str, kanal: str = "panel",
                      dinleyici: Callable[[Any], None] | None = None, ek: dict | None = None,
                      ses_hedefi: Callable[[SesDosyasi], Any] | None = None) -> str | None:
        """Tek konuşmaya bir mesaj: kilidi bekler, olayları tüm cihazlara yayınlar, `dinleyici`ye de verir
        (Telegram akan cevabı böyle alır). Asistan sesli cevap gönderirse ses paneldeki tüm cihazlara
        yayınlanır, `ses_hedefi` verilmişse ona da (Telegram sesli mesajı). Hata olursa mesajını döndürür."""
        hata: str | None = None
        cevap_metni = ""

        async def ses_ilet(dosya: SesDosyasi) -> None:
            self.yayinci.yayinla("ses", {"dosya": dosya.goreli, "url": ses_url(dosya.goreli), "sure": dosya.sure})
            if ses_hedefi is not None:
                sonuc = ses_hedefi(dosya)
                if inspect.isawaitable(sonuc):
                    await sonuc

        async with self._kilit:
            self.yayinci.yayinla("durum", {"mesgul": True})
            try:
                ilk = True
                async for olay in self.ork.mesaj(metin, kanal=kanal, ek=ek, ses_hedefi=ses_ilet):
                    if dinleyici is not None:
                        try:
                            dinleyici(olay)
                        except Exception:
                            log.exception("Cevap dinleyicisi hata verdi")
                    if ilk or isinstance(olay, Bitti):  # kullanıcı mesajı / asistanın arşivlenen cevabı
                        self._yeni_mesajlari_yayinla()
                        ilk = False
                    if isinstance(olay, MetinParcasi):
                        self.yayinci.yayinla("parca", {"metin": olay.metin})
                    elif isinstance(olay, AracCagrisi):
                        self.yayinci.yayinla("arac", {"ad": olay.ad, "hedef": olay.hedef})
                    elif isinstance(olay, YedegeGecildi):
                        self.yayinci.yayinla("bilgi", {"mesaj": f"Ana model hata verdi, yedek kullanılıyor: {olay.yedek}"})
                    elif isinstance(olay, Bitti):
                        cevap_metni = olay.metin
                        self.yayinci.yayinla("bitti", {"model": olay.model})
            except SaglayiciHatasi as e:
                hata = str(e)
            except Exception as e:
                log.exception("Cevapta beklenmeyen hata")
                hata = f"Beklenmeyen hata: {e}"
            finally:
                if hata:
                    self.yayinci.yayinla("hata", {"mesaj": hata})
                self._yeni_mesajlari_yayinla()
                self.yayinci.yayinla("durum", {"mesgul": False})
                self._oturum_kapatma_turu_bitti()
        if not hata:
            self._onbellek_denetle()
        if not hata and kanal in ("panel", "telegram"):  # zamanlayıcı kendi bildirimini gönderir
            self._bildir("cevap" if kanal == "panel" else "telegram_cevap", self.ork._asistan_adi, cevap_metni,
                         "cevap", "/#sohbet")
        return hata
