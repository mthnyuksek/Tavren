"""Yönetim paneli (v0.22; v0.21'de "kısıtlama paneli"): `asistan yonetim` (eski adı `asistan kapi yonetim` de
çalışır) → yalnızca bu bilgisayarda (127.0.0.1) açılan web arayüzü.

İki sekme. Kasalar: liste ve kasa başına bir sayfa (çalışma, en fazla bir hesap, yetkiler = `kisitlama.toml`,
listeden kaldırma), yeni kasa, var olan kasayı ekleme. Ayarlar: giriş kapısı ve ayarları, oturum açılışında başlatma, dil,
paneli kapatma. Sayfanın kendisi `yonetim_sayfasi.py`de.

Uzaktan erişim (varsayılan kapalı, `yonetim.uzak_port`): yalnızca `tailscale serve` üzerinden ve yalnızca bu
bilgisayarın sahibi; denetimler `uzak.py`de. Uzaktan panel kapatılamaz, `/_denetim/*` yoktur; CSRF/Origin aynıdır.

Yerel erişim kuralları (kapıdan ve ağdan erişilemez):
- Yalnızca 127.0.0.1'de dinler (ayarla değiştirilemez); bağlantı loopback değilse ya da vekil/Tailscale başlığı
  varsa 403 (uzaktan erişim açıksa vekil başlıklı istek uzak denetimden geçer).
- Host başlığı `127.0.0.1:<port>` ya da `localhost:<port>` olmalı (DNS rebinding'e karşı).
- Açılışta rastgele bir giriş anahtarı üretilir; panel yalnızca konsolda yazan bağlantıyla ya da başlatıcının açtığı
  tek kullanımlık biletle açılır (bu bilgisayardaki başka kullanıcılara/süreçlere karşı). Anahtar HttpOnly +
  SameSite=Strict çereze yazılır; diske yazılmaz.
- Değiştiren her istek: JSON gövde + sayfaya gömülü CSRF anahtarı (`X-Yonetim`) + Origin/Sec-Fetch-Site denetimi.
- `/_denetim/*` (başlatıcının çalışan kopyaya "tarayıcıyı aç"/"kapat" demesi): yukarıdaki yerel denetimlerden sonra
  `X-Yonetim-Denetim` başlığında denetim anahtarı (`yonetim.json`, yalnızca bu kullanıcı) ister; başka bir şey yapamaz.
"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import logging
import os
import secrets
import sys
import time
import webbrowser
from pathlib import Path
from typing import Any

from tavren.cekirdek import kisitlama, platform, yapilandirma
from tavren.cekirdek.ayarlar import AyarHatasi
from tavren.istemciler.panel import bilet
from tavren.istemciler.panel.http import Cevap, HttpHatasi, Istek, Yonlendirici, baslat
from tavren.kapi import baslatici, kasa_arama
from tavren.kapi import kaynak as kaynak_mod
from tavren.kapi.ayarlar import KAPI_SEMA, KapiAyarlari
from tavren.kapi.hesaplar import Hesaplar, HesapHatasi, kasa_anahtari, kasa_bilgisi
from tavren.kapi.kasa_yonetimi import KasaYonetimi, YonetimHatasi
from tavren.kapi.uzak import FUNNEL_PORTLARI, UzakErisim, UzakRed
from tavren.kapi.yonetim_sayfasi import BETIK, SAYFA, STIL

log = logging.getLogger(__name__)

CEREZ = "kapi_yonetim"
DILLER = Path(__file__).resolve().parent / "diller"
DIL_JS = DILLER.parents[1] / "istemciler" / "panel" / "statik" / "js" / "dil.js"
IKON_PNG = DIL_JS.parents[1] / "ikon-192.png"  # panel sekmesiyle aynı; Edge/Chrome --app penceresinin görev çubuğu ikonu
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; "
       "form-action 'none'; frame-ancestors 'none'; base-uri 'none'")

# Kısıtlı modda (kisitlama.toml varken) seçeneklerden bağımsız her zaman geçerli olanlar (api.py ve kisitlama.py'den).
SABIT_KURALLAR = [
    "Sohbet, görevler, dosya yükleme, kişilik ve mod sekmeleri kullanılabilir.",
    "Ayar değiştirme kapalıysa ayarlar, hafıza, skill'ler, kasa sıfırlama, ses sözlüğü, panel şifresi ve oturumlar "
    "yalnızca bu bilgisayardan değişir.",
    "Yerleşik ve elle eklenmiş modlar açılıp kapatılabilir, kurulabilir, onaylanabilir. Asistanın yazdığı mod "
    "onaylanamaz, mod silinemez.",
    "Asistan kisitlama.toml dosyasını okuyamaz ve değiştiremez.",
    "Hesapla giren herkes uzak sayılır: /api/uyandir ve panel şifresi değiştirme çalışmaz.",
]


def _dis_adres(port: int) -> str:
    """Kapının Tailscale'deki adresi (telefondan "Aç" buraya gider); yoksa boş."""
    from tavren.istemciler.panel.telefon import TelefonKurulumu
    return TelefonKurulumu().disaridan_adres(port)


class Yonetim:
    def __init__(self, klasor: Path, port: int, ayarlar: KapiAyarlari | None = None,
                 hesaplar: Hesaplar | None = None, giris_anahtari: str | None = None,
                 kasalar: KasaYonetimi | None = None, uzak: UzakErisim | None = None):
        self.klasor = Path(klasor)
        self.port = port
        self.ayarlar = ayarlar or KapiAyarlari(self.klasor)
        self.hesaplar = hesaplar or Hesaplar(self.klasor, self.ayarlar)
        self.uzak = uzak
        if uzak is None and (uzak_port := self.ayarlar.al("yonetim.uzak_port")):
            try:
                self.uzak = UzakErisim(uzak_port)
            except ValueError as e:
                log.warning("Uzaktan erişim kapalı: %s", e)
        self.giris_anahtari = giris_anahtari or secrets.token_urlsafe(24)
        self.csrf = secrets.token_urlsafe(24)
        self.denetim_anahtari: str | None = None  # başlatıcı ayarlar (yonetim.json)
        self.pencere_ac = None  # paneli açan işlev (tepsi: uygulama penceresi); None = varsayılan tarayıcı
        self.adres_ac = webbrowser.open  # kasa panelleri kullanıcının kendi tarayıcısında açılır
        self.kapi_adresi = _dis_adres
        self.biletler: dict[str, float] = {}  # tek kullanımlık giriş biletleri → son geçerlilik (monotonic)
        self.kapanis = asyncio.Event()
        self.kasalar = kasalar or KasaYonetimi(self.klasor, self.ayarlar)
        self.yol = Yonlendirici()
        self._yollari_kur()

    # ------------------------------------------------------------------ giriş noktası
    async def isle(self, i: Istek) -> Cevap:
        i.oturum = None
        if self.uzak is not None and kaynak_mod.vekil_var(i.basliklar):
            return await self._uzak_isle(i)
        self._yerel_denetle(i)
        if i.yol.startswith("/_denetim/"):
            return await self._denetim(i)
        if i.yontem == "GET" and i.yol == "/" and ("anahtar" in i.sorgu or "bilet" in i.sorgu):
            if "bilet" in i.sorgu:
                if not self._bilet_kullan(i.sorgu["bilet"]):
                    raise HttpHatasi(403, "Bağlantının süresi doldu ya da kullanıldı. Yönetim panelini yeniden aç "
                                          "(başlatıcıya tekrar tıkla).")
            elif not hmac.compare_digest(i.sorgu["anahtar"], self.giris_anahtari):
                raise HttpHatasi(403, "Anahtar yanlış. Konsolda yazan bağlantıyı kullan.")
            c = Cevap(303, b"", "text/plain; charset=utf-8", [("Location", "/"), ("Cache-Control", "no-store"),
                                                              ("Referrer-Policy", "no-referrer")])
            c.basliklar.append(("Set-Cookie", f"{CEREZ}={self.giris_anahtari}; Path=/; HttpOnly; SameSite=Strict"))
            return c
        if not hmac.compare_digest(i.cerez(CEREZ) or "", self.giris_anahtari):
            return Cevap(403, "Yönetim paneli yalnızca başlatıcının açtığı ya da konsolda yazan bağlantıyla açılır "
                         "(asistan yonetim).".encode("utf-8"), "text/plain; charset=utf-8",
                         [("Cache-Control", "no-store")])
        return await self._yonlendir(i)

    async def _uzak_isle(self, i: Istek) -> Cevap:
        """Tailscale Serve'den gelen istek: kimlik her istekte denetlenir, yerel anahtar/çerez kullanılmaz."""
        try:
            await asyncio.to_thread(self.uzak.denetle, i.istemci_ip, i.istemci_port, self.port, i.basliklar)
        except UzakRed as e:
            log.warning("Uzak istek reddedildi (%s %r): %s", i.yontem, i.yol, e)
            raise HttpHatasi(403, str(e)) from e
        if i.yol.startswith("/_denetim/"):
            raise HttpHatasi(404, "Bulunamadı.")
        if i.yol == "/api/kapat":
            raise HttpHatasi(403, "Panel uzaktan kapatılamaz (yeniden açmak bu bilgisayarda yapılır).")
        i.oturum = "uzak"
        return await self._yonlendir(i)

    async def _yonlendir(self, i: Istek) -> Cevap:
        if i.yontem in ("POST", "PUT", "DELETE"):
            self._csrf(i)
        fn, i.parametreler = self.yol.bul(i.yontem, i.yol)
        try:
            c = await fn(i)
        except (HesapHatasi, YonetimHatasi, AyarHatasi, ValueError, OSError) as e:
            raise HttpHatasi(400, str(e)) from e
        c.basliklar += [("Cache-Control", "no-store"), ("Content-Security-Policy", CSP), ("X-Frame-Options", "DENY")]
        return c

    def _yerel_denetle(self, i: Istek) -> None:
        a = kaynak_mod._adres(i.istemci_ip)
        if a is None or not a.is_loopback or kaynak_mod.vekil_var(i.basliklar):
            raise HttpHatasi(403, "Yönetim paneli yalnızca bu bilgisayardan, doğrudan açılır.")
        if i.basliklar.get("host", "").lower() not in (f"127.0.0.1:{self.port}", f"localhost:{self.port}"):
            raise HttpHatasi(403, "Geçersiz Host (yalnızca 127.0.0.1 ya da localhost).")

    # ------------------------------------------------------------------ bilet / denetim
    def bilet_uret(self, sure: float = 120.0) -> str:
        simdi = time.monotonic()
        self.biletler = {b: s for b, s in self.biletler.items() if s > simdi}
        bilet = secrets.token_urlsafe(24)
        self.biletler[bilet] = simdi + sure
        return bilet

    def _bilet_kullan(self, bilet: str) -> bool:
        simdi = time.monotonic()
        for b, son in list(self.biletler.items()):
            if hmac.compare_digest(b, bilet):
                del self.biletler[b]
                return son > simdi
        return False

    def tarayici_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/?bilet={self.bilet_uret()}"

    def tarayici_ac(self) -> str:
        url = self.tarayici_url()
        with contextlib.suppress(Exception):
            (self.pencere_ac or webbrowser.open)(url)
        return url

    async def sohbet_ac(self) -> bool:
        """Etkin kasanın (yoksa listedeki ilk kasanın) sohbet panelini uygulama penceresinde açar; kapalıysa
        başlatır. Açılacak kasa yoksa ya da açılamazsa False."""
        def ac() -> bool:
            etkin = yapilandirma.etkin_kasa()
            for kok in [*([str(etkin)] if etkin else []), *(k["kok"] for k in self.kasalar.liste()["kasalar"])]:
                try:
                    h = self.kasalar.kasa_hedefi(kok)
                except (YonetimHatasi, HesapHatasi, OSError) as e:
                    log.warning("Kasa okunamadı: %s (%s)", kok, e)
                    continue
                try:
                    port = self.kasalar.acik_olsun(h)
                except (YonetimHatasi, HesapHatasi, OSError) as e:
                    log.warning("Sohbet açılamadı: %s (%s)", kok, e)
                    return False
                pencere = self.pencere_ac
                if pencere is None and platform.WINDOWS:  # tepsisiz kopya (oturum açılışı): yine uygulama penceresi
                    from tavren.kapi.tepsi import pencere_ac as pencere
                (pencere or webbrowser.open)(bilet.adres(Path(h.kok) / "Sistem", port))
                return True
            return False
        return await asyncio.to_thread(ac)

    async def _denetim(self, i: Istek) -> Cevap:
        if i.yontem != "POST" or not self.denetim_anahtari:
            raise HttpHatasi(404, "Bulunamadı.")
        if not hmac.compare_digest(i.basliklar.get("x-yonetim-denetim", ""), self.denetim_anahtari):
            raise HttpHatasi(403, "Denetim anahtarı yanlış.")
        islem = i.yol.removeprefix("/_denetim/")
        if islem == "ac":
            if not ((i.json() if i.govde else {}).get("sohbet") and await self.sohbet_ac()):
                await asyncio.to_thread(self.tarayici_ac)
            return Cevap.json({"tamam": True})
        if islem == "durum":
            return Cevap.json({"tamam": True, "pid": os.getpid(), "port": self.port})
        if islem == "kapat":
            g = i.json() if i.govde else {}
            sonuc = await self.kapat(bool(g.get("hepsi")))
            return Cevap.json({"tamam": True, "durdurulan": sonuc})
        raise HttpHatasi(404, "Bulunamadı.")

    async def kapat(self, hepsi: bool) -> list[dict[str, Any]]:
        """Paneli kapatır; `hepsi` ise önce kapıyı ve listedeki kasaları durdurur."""
        sonuc: list[dict[str, Any]] = []
        if hepsi:
            sonuc = await asyncio.to_thread(self.kasalar.hepsini_durdur)
        asyncio.get_running_loop().call_later(0.3, self.kapanis.set)  # cevap gitsin, sonra kapan
        return [{"ad": s.get("ad", s.get("anahtar")), "kapi": s.get("anahtar") == "kapi", "not": s.get("not", s.get("mesaj", ""))} for s in sonuc]

    def _csrf(self, i: Istek) -> None:
        if not hmac.compare_digest(i.basliklar.get("x-yonetim", ""), self.csrf):
            raise HttpHatasi(403, "CSRF anahtarı eksik ya da yanlış. Sayfayı yenile.")
        if i.govde and not i.basliklar.get("content-type", "").startswith("application/json"):
            raise HttpHatasi(415, "Gövde application/json olmalı.")
        koken = i.basliklar.get("origin")
        sema = "https" if i.oturum == "uzak" else "http"
        if koken and koken != f"{sema}://{i.basliklar.get('host', '')}":
            raise HttpHatasi(403, "Kaynak uyuşmuyor.")
        site = i.basliklar.get("sec-fetch-site")
        if site and site not in ("same-origin", "none"):
            raise HttpHatasi(403, "Başka siteden istek reddedildi.")

    # ------------------------------------------------------------------ veri
    def _kasa_hesaplari(self) -> dict[str, list[dict[str, Any]]]:
        """Kasa anahtarı → o kasanın hesapları (kasası yazılı olmayan hesap boş anahtarda)."""
        sonuc: dict[str, list[dict[str, Any]]] = {}
        for h in self.hesaplar.liste():
            sonuc.setdefault(kasa_anahtari(h["kasa"]) if h.get("kasa") else "", []).append(h)
        return sonuc

    def kasa_durumu(self) -> dict[str, Any]:
        d, hesaplar = self.kasalar.tum_durum(), self._kasa_hesaplari()
        for k in d["kasalar"]:
            k["hesaplar"] = hesaplar.pop(k["anahtar"], [])
        calisan = {kasa_anahtari(b["kok"]) for b in d["listede_olmayan_calisanlar"]}
        d["sahipsiz_hesaplar"] = [h for a, hs in hesaplar.items() if a not in calisan for h in hs]
        d["baslangic"] = baslatici.baslangic_durumu()
        return d

    def durum(self, uzaktan: bool = False) -> dict[str, Any]:
        return {
            "hesaplar": self.hesaplar.liste(),
            "secenekler": [{"ad": ad, "aciklama": kisitlama.ACIKLAMALAR.get(ad, ad),
                            "varsayilan": v} for ad, v in kisitlama.varsayilan_kisitli().items()],
            "sabit_kurallar": SABIT_KURALLAR,
            "ayarlar": [{"anahtar": a, "deger": self.ayarlar.al(a), "varsayilan": s.varsayilan,
                         "aciklama": s.aciklama, "min": s.min, "max": s.max} for a, s in KAPI_SEMA.items()],
            "klasor": str(self.klasor),
            "erisim": ("Bu bilgisayar ve kendi Tailscale cihazların." if self.uzak is not None or uzaktan
                       else "Yalnızca bu bilgisayar."),
        }

    def _bulunan_kasalar(self) -> list[dict[str, str]]:
        """Listeye eklenebilecek kasalar (listede olmayanlar). Yalnızca okur; bkz. kasa_arama.py."""
        listede = {kasa_anahtari(k["kok"]): Path(k["kok"]) for k in self.kasalar.liste()["kasalar"]}
        bilinen = [Path(h["kasa"]) for h in self.hesaplar.liste() if h.get("kasa")]
        if (etkin := yapilandirma.etkin_kasa()):
            bilinen.append(etkin)
        bilinen += [*yapilandirma.gecmis_kasalar(), *listede.values()]
        return kasa_arama.bul(bilinen, haric=listede)

    def _yeni_kasa_yeri(self) -> str:
        """Yeni kasa klasörünün önerilen üst klasörü: son eklenen kasanınki, yoksa etkin kasanınki, yoksa ev klasörü."""
        kasalar = [Path(k["kok"]) for k in self.kasalar.liste()["kasalar"]]
        ornek = kasalar[-1] if kasalar else yapilandirma.etkin_kasa()
        return str(ornek.parent if ornek else Path.home()).rstrip("\\/") + os.sep

    def _ayarlari_yaz(self, degerler: dict[str, Any]) -> None:
        """Hepsini denetler, sonra yazar: biri geçersizse hiçbiri değişmez."""
        yeni: dict[str, Any] = {}
        for anahtar, deger in degerler.items():
            if anahtar not in KAPI_SEMA:
                raise HttpHatasi(400, "Bilinmeyen kapı ayarı.")
            sema = KAPI_SEMA[anahtar]
            yeni[anahtar] = sema.metinden(deger.strip()) if isinstance(deger, str) else sema.dogrula(deger)
        son = {a: yeni.get(a, self.ayarlar.al(a)) for a in KAPI_SEMA}
        if not son["kapi.adres"]:
            raise YonetimHatasi("Kapının adresi boş olamaz.")
        if son["yonetim.uzak_port"] in FUNNEL_PORTLARI:
            raise YonetimHatasi("Telefondan erişim portu 443, 8443 ya da 10000 olamaz: bunlar internete açılabilir.")
        if son["kapi.port"] == son["kapi.yonetim_port"]:
            raise YonetimHatasi("Kapının ve panelin portu aynı olamaz.")
        kasa_portlari = {k.get("port"): k["ad"] for k in self.kasalar.tum_durum()["kasalar"]}
        for a in ("kapi.port", "kapi.yonetim_port"):
            if a in yeni and yeni[a] != self.ayarlar.al(a) and yeni[a] in kasa_portlari:
                raise YonetimHatasi(f"Port {yeni[a]} zaten kullanılıyor: {kasa_portlari[yeni[a]]}.")
        if son["kapi.port"] != self.ayarlar.al("kapi.port"):
            self.kasalar.kapi_portu_degisecek()
        for a, v in yeni.items():
            self.ayarlar.ayarla(a, v)

    async def _kasayi_ac(self, kok: str, uzaktan: bool) -> dict[str, Any]:
        """Kapalıysa başlatır. Bu bilgisayarda kasanın panelini tek kullanımlık biletle tarayıcıda açar (bilet sayfaya
        verilmez); telefondan bağlıyken giriş kapısının adresini döndürür, orada parola sorulur."""
        h = await asyncio.to_thread(self.kasalar.kasa_hedefi, kok)
        if not uzaktan:
            port = await asyncio.to_thread(self.kasalar.acik_olsun, h)
            await asyncio.to_thread(lambda: self.adres_ac(bilet.adres(Path(h.kok) / "Sistem", port)))
            return {}
        if not any(x["etkin"] for x in self._kasa_hesaplari().get(h.anahtar, [])):
            raise HttpHatasi(403, "Hesabı olmayan ya da hesabı kapalı kasa telefondan açılmaz.")
        kapi = await asyncio.to_thread(lambda: self.kasalar.durum(self.kasalar.kapi_hedefi()))
        if kapi["durum"] != "calisiyor":
            raise HttpHatasi(409, "Giriş kapısı kapalı. Önce Ayarlar'dan başlat.")
        adres = await asyncio.to_thread(self.kapi_adresi, kapi["calisan_port"])
        if not adres:
            raise HttpHatasi(409, "Giriş kapısının Tailscale adresi bulunamadı (tailscale serve kapının portuna bağlı "
                                  "olmalı).")
        await asyncio.to_thread(self.kasalar.acik_olsun, h)
        return {"adres": adres}

    # ------------------------------------------------------------------ yollar
    def _yollari_kur(self) -> None:  # noqa: C901
        y = self.yol

        @y.ekle("GET", "/")
        async def sayfa(i: Istek) -> Cevap:
            metin = SAYFA.replace("{{CSRF}}", self.csrf).replace("{{SINIF}}", "uzak" if i.oturum == "uzak" else "")
            return Cevap(200, metin.encode("utf-8"), "text/html; charset=utf-8")

        @y.ekle("GET", "/yonetim.js")
        async def betik(i: Istek) -> Cevap:
            return Cevap(200, BETIK.encode("utf-8"), "text/javascript; charset=utf-8")

        # Dil: panelin dil.js'i, bu sayfanın kendi katalogları (kapi/diller/)
        @y.ekle("GET", "/js/dil.js")
        async def dil(i: Istek) -> Cevap:
            return Cevap(200, DIL_JS.read_bytes(), "text/javascript; charset=utf-8")

        @y.ekle("GET", r"/js/diller/(?P<ad>(sunucu_)?(en|de|pt|zh))\.js")
        async def katalog(i: Istek) -> Cevap:
            return Cevap(200, (DILLER / f"{i.parametreler['ad']}.js").read_bytes(), "text/javascript; charset=utf-8")

        @y.ekle("GET", "/ikon-192.png")
        async def ikon(i: Istek) -> Cevap:
            return Cevap(200, await asyncio.to_thread(IKON_PNG.read_bytes), "image/png")

        @y.ekle("GET", "/yonetim.css")
        async def stil(i: Istek) -> Cevap:
            return Cevap(200, STIL.encode("utf-8"), "text/css; charset=utf-8")

        @y.ekle("GET", "/api/durum")
        async def durum(i: Istek) -> Cevap:
            return Cevap.json(await asyncio.to_thread(self.durum, i.oturum == "uzak"))

        @y.ekle("POST", "/api/hesap")
        async def hesap_ekle(i: Istek) -> Cevap:
            g = i.json()
            h = await asyncio.to_thread(self.kasalar.kasa_hedefi, str(g.get("kasa", "")).strip())
            await asyncio.to_thread(self.hesaplar.ekle, str(g.get("ad", "")), str(g.get("parola", "")), h.kok,
                                    bool(g.get("sahip")), h.port)
            return Cevap.json({"tamam": True})

        @y.ekle("POST", r"/api/hesap/(?P<ad>[a-z0-9_.-]{1,32})/parola")
        async def parola(i: Istek) -> Cevap:
            await asyncio.to_thread(self.hesaplar.parola_belirle, i.parametreler["ad"], str(i.json().get("parola", "")))
            return Cevap.json({"tamam": True})

        @y.ekle("POST", r"/api/hesap/(?P<ad>[a-z0-9_.-]{1,32})/ad")
        async def adlandir(i: Istek) -> Cevap:
            eski = i.parametreler["ad"]
            yeni = self.hesaplar.yeniden_adlandir(eski, str(i.json().get("yeni") or ""))
            log.info("Hesap yeniden adlandırıldı: %s → %s", eski, yeni)
            return Cevap.json({"tamam": True, "ad": yeni})

        @y.ekle("POST", r"/api/hesap/(?P<ad>[a-z0-9_.-]{1,32})")
        async def guncelle(i: Istek) -> Cevap:
            g = i.json()
            h = self.kasalar.kasa_hedefi(str(g["kasa"]).strip()) if g.get("kasa") else None
            self.hesaplar.guncelle(i.parametreler["ad"],
                                   etkin=g["etkin"] if isinstance(g.get("etkin"), bool) else None,
                                   sahip=g["sahip"] if isinstance(g.get("sahip"), bool) else None,
                                   kasa=h.kok if h else None, port=h.port if h else None)
            return Cevap.json({"tamam": True})

        @y.ekle("POST", r"/api/hesap/(?P<ad>[a-z0-9_.-]{1,32})/oturumlar")
        async def oturumlar(i: Istek) -> Cevap:
            return Cevap.json({"kapanan": self.hesaplar.oturumlari_kapat(i.parametreler["ad"])})

        @y.ekle("POST", r"/api/hesap/(?P<ad>[a-z0-9_.-]{1,32})/onar")
        async def onar(i: Istek) -> Cevap:
            self.hesaplar.kasa_baglantisini_onar(i.parametreler["ad"])
            return Cevap.json({"tamam": True})

        @y.ekle("DELETE", r"/api/hesap/(?P<ad>[a-z0-9_.-]{1,32})")
        async def sil(i: Istek) -> Cevap:
            self.hesaplar.sil(i.parametreler["ad"])
            return Cevap.json({"tamam": True})

        @y.ekle("POST", "/api/kasa")
        async def kasa_incele(i: Istek) -> Cevap:
            """Listeye eklenecek kasanın önizlemesi; hiçbir şey yazılmaz."""
            kb = kasa_bilgisi(str(i.json().get("kok", "")).strip())
            anahtar = kasa_anahtari(kb["kok"])
            if any(kasa_anahtari(k["kok"]) == anahtar for k in self.kasalar.liste()["kasalar"]):
                raise YonetimHatasi(f"Bu kasa zaten listede: {kb['kok']}")
            try:
                port = self.kasalar.port_uygun(kb["port"])
            except YonetimHatasi:
                port = self.kasalar.bos_port()
            return Cevap.json({**kb, "anahtar": anahtar, "onerilen_port": port,
                               "hesaplar": list(self.hesaplar.kasa_kullanicilari(kb["kok"]))})

        @y.ekle("POST", "/api/kisitlama")
        async def kisitlama_yaz(i: Istek) -> Cevap:
            g = i.json()
            kb = kasa_bilgisi(str(g.get("kok", "")).strip())
            if g.get("etkin"):
                degerler = g.get("degerler") or {}
                if not isinstance(degerler, dict) or not all(isinstance(v, bool) for v in degerler.values()):
                    raise HttpHatasi(400, "degerler: {seçenek: true/false}")
                yedek = kisitlama.yaz(Path(kb["kok"]), degerler)
            else:
                yedek = kisitlama.yaz(Path(kb["kok"]), None)
            log.info("Kısıtlama yazıldı: %s (yedek: %s)", kb["kok"], yedek)
            return Cevap.json({"tamam": True, "yedek": str(yedek) if yedek else None})

        @y.ekle("POST", "/api/ayarlar")
        async def ayarlar(i: Istek) -> Cevap:
            degerler = i.json().get("degerler")
            if not isinstance(degerler, dict):
                raise HttpHatasi(400, "degerler: {ayar: değer}")
            await asyncio.to_thread(self._ayarlari_yaz, degerler)
            return Cevap.json({"tamam": True})

        # -------------------------------------------------------------- Kasalar (v0.22)
        @y.ekle("GET", "/api/kasalar")
        async def kasalar(i: Istek) -> Cevap:
            return Cevap.json(await asyncio.to_thread(self.kasa_durumu))

        @y.ekle("GET", "/api/kasalar/oneriler")
        async def oneriler(i: Istek) -> Cevap:
            return Cevap.json({"klasor": self._yeni_kasa_yeri(), "port": await asyncio.to_thread(self.kasalar.bos_port)})

        @y.ekle("GET", "/api/kasalar/bulunan")
        async def bulunan(i: Istek) -> Cevap:
            """Ayrı yol: arama birkaç saniye sürebilir, formlar beklemesin."""
            return Cevap.json({"kasalar": await asyncio.to_thread(self._bulunan_kasalar)})

        @y.ekle("POST", "/api/kasalar/yeni")
        async def kasa_olustur(i: Istek) -> Cevap:
            g, hata = i.json(), None
            hesap = g.get("hesap") if isinstance(g.get("hesap"), dict) else None
            if hesap:  # kasa oluşmadan önce: yanlış ad ya da parola yarım iş bırakmasın
                self.hesaplar.denetle(str(hesap.get("ad", "")), str(hesap.get("parola", "")))
            kayit = await asyncio.to_thread(self.kasalar.kasa_olustur, str(g.get("kok", "")), str(g.get("ad", "")),
                                            g.get("port"), bool(g.get("acilista")))
            if hesap:
                try:
                    h = await asyncio.to_thread(self.kasalar.kasa_hedefi, kayit["kok"])
                    await asyncio.to_thread(self.hesaplar.ekle, str(hesap["ad"]), str(hesap["parola"]), h.kok,
                                            bool(hesap.get("sahip")), h.port)
                except (HesapHatasi, OSError) as e:
                    hata = str(e)
            return Cevap.json({"tamam": True, "kasa": kayit, "anahtar": kasa_anahtari(kayit["kok"]),
                               "hesap_hatasi": hata})

        @y.ekle("POST", "/api/kasalar")
        async def kasa_listeye_ekle(i: Istek) -> Cevap:
            g = i.json()
            kayit = await asyncio.to_thread(self.kasalar.kasa_ekle, str(g.get("kok", "")).strip(), g.get("port"),
                                            bool(g.get("acilista")))
            await asyncio.to_thread(self._portu_esitle, kayit["kok"])
            return Cevap.json({"tamam": True, "kasa": kayit})

        @y.ekle("POST", "/api/kasalar/guncelle")
        async def kasa_guncelle(i: Istek) -> Cevap:
            g = i.json()
            degisiklik = {a: g[a] for a in ("port", "acilista") if a in g}
            kayit = await asyncio.to_thread(self.kasalar.kasa_guncelle, str(g.get("kok", "")), **degisiklik)
            if "port" in degisiklik:
                await asyncio.to_thread(self._portu_esitle, kayit["kok"])
            return Cevap.json({"tamam": True, "kasa": kayit})

        @y.ekle("POST", "/api/kasalar/cikar")
        async def kasa_cikar(i: Istek) -> Cevap:
            """Listeden kaldırır; kasanın hesabı silinir, klasörüne dokunulmaz. İstenirse önce kasa durdurulur."""
            g = i.json()
            anahtar = kasa_anahtari(str(g.get("kok", "")))
            kok = next((k["kok"] for k in self.kasalar.liste()["kasalar"] if kasa_anahtari(k["kok"]) == anahtar), None)
            if kok is None:
                raise YonetimHatasi("Kasa listede yok.")
            if g.get("durdur"):
                h = await asyncio.to_thread(self.kasalar.kasa_hedefi, kok)
                await asyncio.to_thread(self.kasalar.durdur, h)
            for ad in self.hesaplar.kasa_kullanicilari(kok):
                await asyncio.to_thread(self.hesaplar.sil, ad)
            await asyncio.to_thread(self.kasalar.kasa_cikar, kok)
            return Cevap.json({"tamam": True})

        @y.ekle("POST", "/api/kasalar/port-esitle")
        async def port_esitle(i: Istek) -> Cevap:
            await asyncio.to_thread(self._portu_esitle, str(i.json().get("kok", "")))
            return Cevap.json({"tamam": True})

        @y.ekle("POST", "/api/kasalar/islem")
        async def kasa_islem(i: Istek) -> Cevap:
            g = i.json()
            fn = {"baslat": self.kasalar.baslat, "durdur": self.kasalar.durdur,
                  "yeniden": self.kasalar.yeniden_baslat}.get(g.get("islem"))
            if fn is None:
                raise HttpHatasi(400, "islem: baslat | durdur | yeniden")
            h = await asyncio.to_thread(self.kasalar.hedef, str(g.get("hedef", "")))
            sonuc = await asyncio.to_thread(fn, h)
            return Cevap.json({"tamam": True, **sonuc})

        @y.ekle("POST", "/api/kasalar/ac")
        async def kasa_ac(i: Istek) -> Cevap:
            sonuc = await self._kasayi_ac(str(i.json().get("kok", "")), i.oturum == "uzak")
            return Cevap.json({"tamam": True, **sonuc})

        @y.ekle("POST", "/api/kasalar/gunluk")
        async def kasa_gunluk(i: Istek) -> Cevap:
            h = await asyncio.to_thread(self.kasalar.hedef, str(i.json().get("hedef", "")))
            return Cevap.json(await asyncio.to_thread(self.kasalar.son_satirlar, h))

        @y.ekle("POST", "/api/kapi/acilista")
        async def kapi_acilista(i: Istek) -> Cevap:
            await asyncio.to_thread(self.kasalar.kapi_acilista, bool(i.json().get("acik")))
            return Cevap.json({"tamam": True})

        @y.ekle("POST", "/api/baslangic")
        async def baslangic(i: Istek) -> Cevap:
            if i.json().get("acik"):
                d = await asyncio.to_thread(baslatici.baslangic_ac, self.klasor)
            else:
                d = await asyncio.to_thread(baslatici.baslangic_kapat)
            return Cevap.json({"tamam": True, **d})

        @y.ekle("POST", "/api/kapat")
        async def kapat(i: Istek) -> Cevap:
            sonuc = await self.kapat(bool(i.json().get("hepsi")))
            return Cevap.json({"tamam": True, "durdurulan": sonuc})

    def _portu_esitle(self, kok: str) -> None:
        """Hesabın ayrı portu yoktur: kapı kasaya, kasanın portundan gider."""
        h = self.kasalar.kasa_hedefi(kok)
        self.hesaplar.port_esitle(h.kok, h.port)


async def calistir(klasor: Path, port: int | None = None, hazir: asyncio.Event | None = None, bilgi=None,
                   tarayici: bool = True, kilit: baslatici.TekKopya | None = None, acilistakiler: bool = False,
                   yonetim_kutusu: list | None = None, konsol: bool | None = None, pencere_ac=None) -> None:
    """Yönetim panelini çalıştırır. `kilit`: tek kopya kilidi (alınmış); verilirse denetim anahtarı `yonetim.json`'a
    yazılır. `acilistakiler`: "açılışta çalıştır" işaretli kasaları ve kapıyı başlat (başlatıcı)."""
    bilgi = bilgi or (lambda m: print(m, flush=True))
    ayarlar = KapiAyarlari(klasor)
    port = port if port is not None else ayarlar.al("kapi.yonetim_port")
    y = Yonetim(klasor, port, ayarlar)
    await asyncio.to_thread(y.hesaplar.artik_baglari_kaldir)
    y.pencere_ac = pencere_ac
    if yonetim_kutusu is not None:
        yonetim_kutusu.append(y)
    sunucu = await baslat("127.0.0.1", port, y.isle)
    y.port = sunucu.sockets[0].getsockname()[1]
    if kilit is not None:
        y.denetim_anahtari = secrets.token_urlsafe(24)
        kilit.bilgi_yaz({"pid": os.getpid(), "port": y.port, "denetim": y.denetim_anahtari})
        await asyncio.to_thread(baslatici.baslangic_tasi)  # eski adlı başlangıç kısayolu
    # Giriş anahtarlı bağlantı yalnızca gerçek bir terminale yazılır: penceresiz açılışta çıktı günlük dosyasına
    # gider ve anahtar diske yazılmamalı (tarayıcı tek kullanımlık biletle açılır).
    if konsol is None:
        konsol = bool(getattr(sys.stdout, "isatty", lambda: False)())
    if konsol:
        url = f"http://127.0.0.1:{y.port}/?anahtar={y.giris_anahtari}"
        bilgi(f"Yönetim paneli (yalnızca bu bilgisayar): {url}\n(bağlantı bu açılışa özel; kapatmak için Ctrl+C "
              "ya da paneldeki \"Paneli kapat\")")
    else:
        bilgi(f"Yönetim paneli açıldı: 127.0.0.1:{y.port} (açmak için başlatıcıya tıkla ya da: asistan yonetim)")
    log.info("Yönetim paneli açıldı: 127.0.0.1:%s (pid %s)", y.port, os.getpid())
    if y.uzak is not None:
        log.info("Uzaktan erişim açık: tailscale serve portu %s, yalnızca bilgisayar sahibi.", y.uzak.port)
    if acilistakiler:
        for s in await asyncio.to_thread(y.kasalar.acilistakileri_baslat):
            log.info("Açılışta: %s → %s %s", s.get("ad") or s.get("kok"), s.get("durum"),
                     s.get("not", s.get("mesaj", "")))
    if tarayici:
        await asyncio.to_thread(y.tarayici_ac)
    if hazir is not None:
        hazir.set()
    async with sunucu:
        sunucu_gorevi = asyncio.create_task(sunucu.serve_forever())
        await y.kapanis.wait()
        sunucu_gorevi.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await sunucu_gorevi
    log.info("Yönetim paneli kapandı.")
