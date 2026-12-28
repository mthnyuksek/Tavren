"""v0.21 tek kapı: kaynak ayrımı, hesaplar, kasa panelinin kapı doğrulaması, uçtan uca ters vekil, yönetim paneli (eski adı kısıtlama paneli)."""

import asyncio
import json
import os
import sys
from pathlib import Path
from urllib.parse import quote, urlencode

import pytest

from tavren.cekirdek import kisitlama
from tavren.cekirdek.kasa import Kasa
from tavren.kapi import arka_uc, kaynak, surecler
from tavren.kapi.ayarlar import KapiAyarlari
from tavren.kapi.hesaplar import Hesaplar, HesapHatasi
from tavren.kapi.sunucu import Kapi
from tavren.kapi.uzak import UzakErisim, UzakRed
from tavren.kapi.yonetim import Yonetim
from tavren.istemciler.panel import http
from test_panel import Panel

PAROLA = "dogru-parola-123"
FUNNEL = {"X-Forwarded-For": "203.0.113.9", "X-Forwarded-Proto": "https", "X-Forwarded-Host": "m.ts.net",
          "Tailscale-Funnel-Request": "?1"}
TAILNET = {"X-Forwarded-For": "100.101.102.103", "X-Forwarded-Proto": "https", "X-Forwarded-Host": "m.ts.net",
           "Tailscale-User-Login": "metehan@example.com"}


def kos(f):
    return asyncio.run(f())


# ------------------------------------------------------------------ kaynak ayrımı
def test_kaynak_turu():
    k = kaynak.kaynak_turu
    assert k("127.0.0.1", {"host": "localhost:8770"}) == "yerel"
    assert k("::1", {}) == "yerel"
    h = {a.lower(): v for a, v in FUNNEL.items()}
    assert k("127.0.0.1", h) == "internet"
    t = {a.lower(): v for a, v in TAILNET.items()}
    assert k("127.0.0.1", t) == "tailnet"
    # Funnel işareti varsa kimlik başlığı olsa da internet
    assert k("127.0.0.1", {**t, "tailscale-funnel-request": "?1"}) == "internet"
    # kimlik başlığı ama XFF Tailscale adresi değil / çoklu / başka vekil → internet
    assert k("127.0.0.1", {**t, "x-forwarded-for": "8.8.8.8"}) == "internet"
    assert k("127.0.0.1", {**t, "x-forwarded-for": "8.8.8.8, 100.101.102.103"}) == "internet"
    assert k("127.0.0.1", {**t, "cf-connecting-ip": "1.1.1.1"}) == "internet"
    # vekil var ama kimlik yok (etiketli cihaz, Cloudflare...) → internet
    assert k("127.0.0.1", {"x-forwarded-for": "100.101.102.103"}) == "internet"
    # doğrudan Tailscale adresi (vekilsiz) → tailnet; ev ağı → internet
    assert k("100.88.1.2", {}) == "tailnet"
    assert k("100.88.1.2", {"x-forwarded-for": "1.2.3.4"}) == "internet"
    assert k("192.168.1.20", {}) == "internet"
    assert k("bozuk", {}) == "internet"
    assert kaynak.istemci_adresi("127.0.0.1", {"x-forwarded-for": "203.0.113.9"}) == "203.0.113.9"
    assert kaynak.istemci_adresi("192.168.1.5", {"x-forwarded-for": "203.0.113.9"}) == "192.168.1.5"


# ------------------------------------------------------------------ hesaplar
@pytest.fixture
def kapi_klasoru(tmp_path):
    return tmp_path / "kapi"


def _hesaplar(klasor, saat=None):
    a = KapiAyarlari(klasor)
    return Hesaplar(klasor, a, **({"saat": saat} if saat else {}))


def test_hesap_ekle_dogrula_sil(tmp_path, kapi_klasoru):
    k1 = Kasa.olustur(tmp_path / "K1")
    h = _hesaplar(kapi_klasoru)
    with pytest.raises(HesapHatasi):
        h.ekle("ab", "kisa", k1.kok)
    with pytest.raises(HesapHatasi):
        h.ekle("Kötü Ad", PAROLA, k1.kok)
    with pytest.raises(HesapHatasi):
        h.ekle("ali", PAROLA, tmp_path / "yok")
    h.ekle("Ali", PAROLA, k1.kok)
    with pytest.raises(HesapHatasi):
        h.ekle("ali", PAROLA, k1.kok)
    ham = json.loads((kapi_klasoru / "hesaplar.json").read_text(encoding="utf-8"))
    assert PAROLA not in json.dumps(ham) and ham["hesaplar"]["ali"]["parola"]["yontem"] == "scrypt"
    assert ham["hesaplar"]["ali"]["port"] == 8765  # kasanın panel.port ayarı (varsayılan)
    # kasaya yalnızca sırrın özeti yazılır
    kasa_tarafi = json.loads((k1.sistem / "kapi.json").read_text(encoding="utf-8"))
    sir = h.kasa_sirri("ali")
    assert sir and sir not in json.dumps(kasa_tarafi) and len(kasa_tarafi["ozet"]) == 64
    assert h.dogrula("ali", PAROLA) and h.dogrula("ALI", PAROLA)
    assert not h.dogrula("ali", "yanlis-parola-1") and not h.dogrula("veli", PAROLA)
    anahtar = h.oturum_ac("ali")
    assert h.oturum(anahtar) == "ali"
    # başka süreçten (yönetim paneli) değişiklik görünür
    h2 = _hesaplar(kapi_klasoru)
    h2.guncelle("ali", etkin=False)
    assert h.oturum(anahtar) is None and not h.dogrula("ali", PAROLA)
    h2.guncelle("ali", etkin=True)
    a2 = h.oturum_ac("ali")
    h2.parola_belirle("ali", "yeni-parola-456")
    assert h.oturum(a2) is None and h.dogrula("ali", "yeni-parola-456")
    a3 = h.oturum_ac("ali")
    h2.sil("ali")
    assert h.oturum(a3) is None and h.liste() == []


def test_hesap_yeniden_adlandir(tmp_path, kapi_klasoru):
    k = Kasa.olustur(tmp_path / "K")
    h = _hesaplar(kapi_klasoru)
    h.ekle("ali", PAROLA, k.kok, sahip=True, port=9001)
    h.ekle("veli", PAROLA, Kasa.olustur(tmp_path / "K2").kok, port=9002)
    once, sir = dict(h.hesap("ali")), h.kasa_sirri("ali")
    eski_oturum, veli_oturum = h.oturum_ac("ali"), h.oturum_ac("veli")
    hayalet = h.oturum_ac("ayse")  # yeni addan kalmış oturum canlanmamalı
    for kotu in ("", "   ", "a", "Kötü Ad", "-ali", "a/b", "x" * 33, "veli", "VELI", "ali", " Ali "):
        with pytest.raises(HesapHatasi):
            h.yeniden_adlandir("ali", kotu)
    with pytest.raises(HesapHatasi):
        h.yeniden_adlandir("yok", "baska")
    assert h.hesap("ali") == once and h.oturum(eski_oturum) == "ali"  # reddedilen istek hiçbir şeyi değiştirmez

    assert h.yeniden_adlandir("ali", " Ayse ") == "ayse"
    taze = _hesaplar(kapi_klasoru)  # diskten (kapı süreci gibi)
    assert taze.hesap("ali") is None and taze.hesap("ayse") == once
    assert taze.kasa_sirri("ayse") == sir
    assert taze.dogrula("ayse", PAROLA) and not taze.dogrula("ali", PAROLA)
    assert h.oturum(eski_oturum) is None and h.oturum(hayalet) is None
    assert h.oturum(veli_oturum) == "veli"
    # eski ad yeniden kullanılırsa: eski oturum geçmez, kapı onu farklı hesap sayar (site verisi silinir)
    kapi = Kapi(kapi_klasoru)
    kim = kapi._kim("ayse")
    h.ekle("ali", PAROLA, Kasa.olustur(tmp_path / "K3").kok, port=9003)
    assert h.oturum(eski_oturum) is None and kapi._kim("ali") != kim


def test_ozel_ag_kurali(tmp_path, kapi_klasoru):
    sahip_kasa = Kasa.olustur(tmp_path / "Sahip")
    misafir_kasa = Kasa.olustur(tmp_path / "Misafir")
    kisitlama.olustur(misafir_kasa.kok)
    h = _hesaplar(kapi_klasoru)
    h.ekle("metehan", PAROLA, sahip_kasa.kok, port=9001)
    h.ekle("misafir", PAROLA, misafir_kasa.kok, port=9002)
    ozel_kasa = Kasa.olustur(tmp_path / "Ozel")
    kisitlama.olustur(ozel_kasa.kok)
    h.ekle("ozel", PAROLA, ozel_kasa.kok, sahip=True, port=9003)
    assert h.yalniz_ozel_ag("metehan")        # kısıtsız kasa → işaretsiz de olsa yalnızca özel ağ
    assert not h.yalniz_ozel_ag("misafir")
    assert h.yalniz_ozel_ag("ozel")           # sahip işareti
    assert h.yalniz_ozel_ag("yok")
    kisitlama.kaldir(misafir_kasa.kok)        # kısıtlama kalkınca misafir de internetten giremez
    assert h.yalniz_ozel_ag("misafir")


def test_deneme_siniri(tmp_path, kapi_klasoru):
    simdi = [1000.0]
    h = _hesaplar(kapi_klasoru, saat=lambda: simdi[0])
    for _ in range(4):
        h.basarisiz("hesap:a")
    assert h.kilit_suresi("hesap:a") == 0
    h.basarisiz("hesap:a")
    assert 55 < h.kilit_suresi("hesap:a", "ip:x") <= 61
    simdi[0] += 61
    assert h.kilit_suresi("hesap:a") == 0
    h.basarisiz("hesap:a")                     # 6. yanlış → 120 sn
    assert 115 < h.kilit_suresi("hesap:a") <= 121
    h.basarili("hesap:a")
    assert h.kilit_suresi("hesap:a") == 0


def test_kisitlama_yaz_yedekli(tmp_path):
    k = Kasa.olustur(tmp_path / "K")
    assert kisitlama.yaz(k.kok, {"komut": False, "alan_okuma": True}) is None  # önce dosya yoktu → yedek yok
    assert kisitlama.yukle(k.kok).etkin and not kisitlama.yukle(k.kok).komut
    yedek = kisitlama.yaz(k.kok, {**kisitlama.varsayilan_kisitli(), "komut": True})
    assert yedek and yedek.is_file() and "komut = false" in yedek.read_text(encoding="utf-8")
    assert yedek.parent == k.sistem / "Yedekler" / "kisitlama"
    assert kisitlama.yukle(k.kok).komut
    with pytest.raises(ValueError):
        kisitlama.yaz(k.kok, {"bilinmeyen": True})
    yedek2 = kisitlama.yaz(k.kok, None)
    assert yedek2.is_file() and not kisitlama.yukle(k.kok).etkin
    with pytest.raises(ValueError):
        kisitlama.yaz(tmp_path, None)  # kasa değil


# ------------------------------------------------------------------ kasa paneli: kapı doğrulaması
def test_arka_uc_dogrulama(tmp_path):
    k = Kasa.olustur(tmp_path / "K")
    b = {"x-asistan-kapi": "sir"}
    with pytest.raises(arka_uc.KapiReddi):  # kapı kurulmamış
        arka_uc.dogrula(k.sistem, "127.0.0.1", dict(b))
    import hashlib
    (k.sistem / "kapi.json").write_text(json.dumps({"ozet": hashlib.sha256(b"sir").hexdigest()}), encoding="utf-8")
    basliklar = {**b, "x-asistan-kapi-kullanici": "ali"}
    assert arka_uc.dogrula(k.sistem, "127.0.0.1", basliklar) == "ali"
    assert basliklar.get("x-forwarded-for") and "x-asistan-kapi" not in basliklar
    with pytest.raises(arka_uc.KapiReddi):
        arka_uc.dogrula(k.sistem, "192.168.1.5", dict(b))   # loopback değil
    with pytest.raises(arka_uc.KapiReddi):
        arka_uc.dogrula(k.sistem, "127.0.0.1", {"x-asistan-kapi": "yanlis"})
    temiz = {"x-asistan-kapi-kullanici": "sahte"}
    assert arka_uc.dogrula(k.sistem, "127.0.0.1", temiz) is None and "x-asistan-kapi-kullanici" not in temiz


# ------------------------------------------------------------------ uçtan uca
async def iste(port, yontem, yol, govde=b"", basliklar=None, tur=None):
    r, w = await asyncio.open_connection("127.0.0.1", port)
    b = {"Host": f"127.0.0.1:{port}", **(basliklar or {})}
    if isinstance(govde, dict):
        govde, tur = json.dumps(govde).encode(), tur or "application/json"
    if tur:
        b["Content-Type"] = tur
    b["Content-Length"] = str(len(govde))
    w.write((f"{yontem} {yol} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in b.items()) + "\r\n").encode() + govde)
    await w.drain()
    ham = await asyncio.wait_for(r.read(), 10)
    w.close()
    bas, _, g = ham.partition(b"\r\n\r\n")
    satirlar = bas.decode("latin-1").split("\r\n")
    hl = [tuple(s.split(": ", 1)) for s in satirlar[1:]]
    tur_c = dict((a.lower(), d) for a, d in hl).get("content-type", "")
    return int(satirlar[0].split()[1]), hl, (json.loads(g) if "json" in tur_c and g else g)


def _cerezler(hl):
    return {d.split("=", 1)[0]: d.split(";")[0].split("=", 1)[1] for a, d in hl if a.lower() == "set-cookie"}


async def giris(port, ad, parola, ek=None):
    d, hl, g = await iste(port, "POST", "/kapi/giris", urlencode({"kullanici": ad, "parola": parola}).encode(),
                          ek, tur="application/x-www-form-urlencoded")
    c = _cerezler(hl)
    return d, hl, g, (f"kapi_oturum={c['kapi_oturum']}" if c.get("kapi_oturum") else None)


class Ortam:
    """İki kasa paneli (biri kısıtlı) + kapı, hepsi rastgele portta."""

    def __init__(self, tmp_path):
        self.k1 = Kasa.olustur(tmp_path / "Sahip")
        self.k2 = Kasa.olustur(tmp_path / "Misafir")
        kisitlama.olustur(self.k2.kok)
        self.klasor = tmp_path / "kapi"

    async def __aenter__(self):
        self.p1 = await Panel(self.k1).__aenter__()
        self.p2 = await Panel(self.k2).__aenter__()
        self.p1.erisim.sifre_belirle("kasa-sifresi-1")  # kasa panel şifresi kapıyı etkilemez
        self.kapi = Kapi(self.klasor)
        self.kapi.hesaplar.ekle("metehan", PAROLA, self.k1.kok, port=self.p1.port)
        self.kapi.hesaplar.ekle("misafir", PAROLA, self.k2.kok, port=self.p2.port)
        self.sunucu = await asyncio.start_server(self.kapi.baglanti, "127.0.0.1", 0)
        self.port = self.sunucu.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *a):
        self.sunucu.close()
        await self.p1.__aexit__()
        if self.p2 is not None:
            await self.p2.__aexit__()


def test_uctan_uca_yalitim_ve_vekil(tmp_path):
    async def senaryo():
        async with Ortam(tmp_path) as o:
            # girişsiz: sayfa → giriş ekranı, API → 401 kapi_giris
            d, hl, _ = await iste(o.port, "GET", "/")
            assert d == 303 and ("Location", "/kapi/giris") in hl
            d, _, g = await iste(o.port, "GET", "/api/durum")
            assert d == 401 and g["kod"] == "kapi_giris"
            d, hl, g = await iste(o.port, "GET", "/kapi/giris")
            assert d == 200 and b"Kullan" in g and any(a == "Content-Security-Policy" for a, _ in hl)

            d, _, _, c_yanlis = await giris(o.port, "metehan", "yanlis-parola")
            assert d == 401 and c_yanlis is None
            d, hl, _, c1 = await giris(o.port, "metehan", PAROLA)
            assert d == 200 and c1 and ("Clear-Site-Data", '"storage"') in hl
            d, hl, _, c2 = await giris(o.port, "misafir", PAROLA)
            assert d == 200 and c2

            # her oturum yalnızca kendi kasasına gider; kasa panel şifresi istenmez
            d, hl, g = await iste(o.port, "GET", "/api/erisim", basliklar={"Cookie": c1})
            assert d == 200 and g["kapi"] == "metehan" and g["giris_gerekli"] is False and g["yerel"] is False
            d, hl, g = await iste(o.port, "GET", "/api/durum", basliklar={"Cookie": c1})
            assert d == 200 and g["kisitlama"]["etkin"] is False
            assert not any(a.lower() == "set-cookie" for a, _ in hl)
            assert ("Cache-Control", "no-store, private") in hl
            d, _, g = await iste(o.port, "GET", "/api/durum", basliklar={"Cookie": c2})
            assert g["kisitlama"]["etkin"] is True

            # istemci kapı başlığı uyduramaz, hedefi değiştiremez
            sahte = {"Cookie": c2, "X-Asistan-Kapi": "uydurma", "X-Asistan-Kapi-Kullanici": "metehan",
                     "Authorization": "Bearer x"}
            d, _, g = await iste(o.port, "GET", "/api/erisim", basliklar=sahte)
            assert d == 200 and g["kapi"] == "misafir"
            d, _, g = await iste(o.port, "GET", "/api/durum", basliklar={"Cookie": f"{c2}; {c1}"})
            assert d == 200  # ilk çerez geçerli: yine de yalnızca bir kasa
            # kapı başlığını doğrudan kasa paneline uydurmak 403
            d, g = await o.p1.iste("GET", "/api/durum", basliklar={"X-Asistan-Kapi": "uydurma"})
            assert d == 403 and g["kod"] == "kapi"
            # eski kullanım: doğrudan panel girişsiz 401 (şifreli kasa)
            d, _ = await o.p1.iste("GET", "/api/durum")
            assert d == 401

            # statik + açılış sayfası kapıdan
            d, _, g = await iste(o.port, "GET", "/", basliklar={"Cookie": c1})
            assert d == 200 and b"ASISTAN_ON" in g
            d, hl, g = await iste(o.port, "GET", "/sw.js", basliklar={"Cookie": c1})
            assert d == 200 and b"push" in g

            # yerel uçlar ve panel şifre/oturum uçları kapıdan geçmez
            d, _, g = await iste(o.port, "POST", "/api/uyandir", {"metin": "x"}, {"Cookie": c1})
            assert d == 403
            d, _, g = await iste(o.port, "POST", "/api/sifre", {"yeni": "x" * 10}, {"Cookie": c1})
            assert d == 403
            d, _, g = await iste(o.port, "DELETE", "/api/oturumlar", basliklar={"Cookie": c1})
            assert d == 403
            # kısıtlı kasada kapıdan gelen istek uzaktır → panel ayarları kilitli
            d, _, g = await iste(o.port, "PUT", "/api/ayarlar/panel.yoklama_saniye", {"deger": 3}, {"Cookie": c2})
            assert d == 403 and g["kod"] == "kisitli"

            # CSRF: başka kaynaktan POST reddedilir
            d, _, _ = await iste(o.port, "POST", "/api/mesaj", {"metin": "x"},
                                 {"Cookie": c1, "Origin": "https://kotu.example"})
            assert d == 403

            # dosya yükleme + indirme kapıdan
            d, _, g = await iste(o.port, "POST", "/api/dosyalar/yukle?kok=alan&ad=" + quote("not.txt"), b"merhaba",
                                 {"Cookie": c2, "Origin": f"http://127.0.0.1:{o.port}"}, tur="application/octet-stream")
            assert d == 201 and (o.k2.alan / "not.txt").read_bytes() == b"merhaba"
            assert not (o.k1.alan / "not.txt").exists()
            d, _, g = await iste(o.port, "GET", "/api/dosyalar/indir?kok=alan&yol=not.txt", basliklar={"Cookie": c2})
            assert d == 200 and g == b"merhaba"
            d, _, g = await iste(o.port, "GET", "/api/dosyalar/indir?kok=alan&yol=not.txt", basliklar={"Cookie": c1})
            assert d != 200

            # canlı akış (SSE) kapıdan akar
            r, w = await asyncio.open_connection("127.0.0.1", o.port)
            w.write(f"GET /api/akis HTTP/1.1\r\nHost: 127.0.0.1:{o.port}\r\nCookie: {c1}\r\n\r\n".encode())
            await w.drain()
            bas = await asyncio.wait_for(r.readuntil(b"\r\n\r\n"), 5)
            assert b"text/event-stream" in bas
            veri = b""
            while b"event: merhaba" not in veri:
                veri += await asyncio.wait_for(r.read(1024), 5)
            w.close()

            # çıkış: oturum kapanır, site verisi silinir
            d, hl, g = await iste(o.port, "POST", "/api/cikis", {}, {"Cookie": c1})
            assert d == 200 and ("Clear-Site-Data", '"storage"') in hl
            d, _, g = await iste(o.port, "GET", "/api/durum", basliklar={"Cookie": c1})
            assert d == 401
            # kasa paneli kapalıysa 502
            await o.p2.__aexit__()
            o.p2 = None
            d, _, g = await iste(o.port, "GET", "/api/durum", basliklar={"Cookie": c2})
            assert d == 502 and g["kod"] == "kapi_arka"

    kos(senaryo)


def test_sahip_internetten_giremez(tmp_path):
    async def senaryo():
        async with Ortam(tmp_path) as o:
            d, _, g, c = await giris(o.port, "metehan", PAROLA, FUNNEL)
            assert d == 401 and c is None and "yanlış" in g.decode()
            d, _, _, c = await giris(o.port, "metehan", PAROLA, {"X-Forwarded-For": "8.8.8.8"})
            assert d == 401 and c is None  # kimlik başlığı yok → internet
            # misafir (kısıtlı kasa) internetten girebilir
            d, _, _, cm = await giris(o.port, "misafir", PAROLA, FUNNEL)
            assert d == 200 and cm
            d, _, g = await iste(o.port, "GET", "/api/erisim", basliklar={"Cookie": cm, **FUNNEL})
            assert d == 200 and g["kapi"] == "misafir"
            # tailnet'ten sahip girer; aynı çerez Funnel'dan kullanılamaz
            d, hl, _, c = await giris(o.port, "metehan", PAROLA, TAILNET)
            assert d == 200 and c and "Secure" in [v for a, v in hl if a == "Set-Cookie"][0]
            d, _, g = await iste(o.port, "GET", "/api/durum", basliklar={"Cookie": c, **TAILNET})
            assert d == 200
            d, _, g = await iste(o.port, "GET", "/api/durum", basliklar={"Cookie": c, **FUNNEL})
            assert d == 403 and g["kod"] == "kapi_ozel_ag"
            d, _, g = await iste(o.port, "GET", "/", basliklar={"Cookie": c, **FUNNEL})
            assert d == 403
            # bu bilgisayardan doğrudan girer
            d, _, _, c = await giris(o.port, "metehan", PAROLA)
            assert d == 200 and c
            # Funnel'dan sahibe doğru parola denemesi hesabı kilitlemez (internetten sahibi kilitleyemesinler)
            for _ in range(8):
                await giris(o.port, "metehan", PAROLA, {**FUNNEL, "X-Forwarded-For": "203.0.113.50"})
            d, _, _, c = await giris(o.port, "metehan", PAROLA, TAILNET)
            assert d == 200

    kos(senaryo)


def test_kapi_deneme_siniri_ve_kaynak(tmp_path):
    async def senaryo():
        async with Ortam(tmp_path) as o:
            for _ in range(5):
                d, *_ = await giris(o.port, "misafir", "yanlis-parola")
                assert d == 401
            d, _, g, c = await giris(o.port, "misafir", PAROLA)
            assert d == 429 and c is None
            # başka kaynaktan giriş formu (login CSRF) reddedilir
            d, *_ = await giris(o.port, "metehan", PAROLA, {"Origin": "https://kotu.example"})
            assert d == 403
            d, *_ = await giris(o.port, "metehan", PAROLA, {"Sec-Fetch-Site": "cross-site"})
            assert d == 403
            # parçalı gövde reddedilir
            d, *_ = await iste(o.port, "POST", "/kapi/giris", b"", {"Transfer-Encoding": "chunked"})
            assert d == 411

    kos(senaryo)


# ------------------------------------------------------------------ yönetim paneli
def test_yonetim_paneli(tmp_path):
    async def senaryo():
        k = Kasa.olustur(tmp_path / "K")
        y = Yonetim(tmp_path / "kapi", 0, giris_anahtari="anahtar123")
        sunucu = await http.baslat("127.0.0.1", 0, y.isle)
        y.port = port = sunucu.sockets[0].getsockname()[1]
        try:
            d, _, _ = await iste(port, "GET", "/api/durum")
            assert d == 403  # anahtarsız
            d, _, _ = await iste(port, "GET", "/?anahtar=yanlis")
            assert d == 403
            d, hl, _ = await iste(port, "GET", "/?anahtar=anahtar123")
            assert d == 303
            cerez = "kapi_yonetim=" + _cerezler(hl)["kapi_yonetim"]
            assert "SameSite=Strict" in [v for a, v in hl if a == "Set-Cookie"][0]
            # Host denetimi (DNS rebinding) ve vekil başlığı
            d, _, _ = await iste(port, "GET", "/api/durum", basliklar={"Cookie": cerez, "Host": "kotu.example"})
            assert d == 403
            d, _, _ = await iste(port, "GET", "/api/durum", basliklar={"Cookie": cerez, "X-Forwarded-For": "1.2.3.4"})
            assert d == 403
            d, _, _ = await iste(port, "GET", "/api/durum", basliklar={"Cookie": cerez, "Tailscale-User-Login": "x"})
            assert d == 403
            d, hl, g = await iste(port, "GET", "/", basliklar={"Cookie": cerez})
            assert d == 200 and y.csrf.encode() in g and any(a == "Content-Security-Policy" for a, _ in hl)
            # CSRF anahtarı olmadan değişiklik yok
            import socket
            from tavren.cekirdek.ayarlar import Ayarlar
            with socket.socket() as bos:  # boş bir port (kasa paneli "kapalı" görünsün)
                bos.bind(("127.0.0.1", 0))
                bos_port = bos.getsockname()[1]
            Ayarlar(k).ayarla("panel.port", bos_port)
            yeni = {"ad": "misafir", "parola": PAROLA, "kasa": str(k.kok), "port": 9399}
            d, _, _ = await iste(port, "POST", "/api/hesap", yeni, {"Cookie": cerez})
            assert d == 403
            ok = {"Cookie": cerez, "X-Yonetim": y.csrf}
            d, _, _ = await iste(port, "POST", "/api/hesap", yeni, {**ok, "Origin": "http://kotu.example"})
            assert d == 403
            d, _, g = await iste(port, "POST", "/api/hesap", yeni, ok)
            assert d == 200, g
            d, _, g = await iste(port, "GET", "/api/durum", basliklar={"Cookie": cerez})
            assert g["hesaplar"][0]["ad"] == "misafir" and g["hesaplar"][0]["yalniz_ozel_ag"] is True
            assert {s["ad"] for s in g["secenekler"]} == set(kisitlama.secenekler())
            assert "kasalar" not in g and g["hesaplar"][0]["port"] == bos_port  # hesabın ayrı portu yok
            assert "bu bilgisayar" in g["erisim"].lower()
            d, _, g = await iste(port, "POST", "/api/hesap", {**yeni, "ad": "ikinci"}, ok)
            assert d == 400 and "zaten bir hesabı var: misafir" in g["hata"]
            # kısıtlama: yaz → yedek → kapat
            d, _, g = await iste(port, "POST", "/api/kisitlama",
                                 {"kok": str(k.kok), "etkin": True, "degerler": {"komut": False, "mod_yaz": False}}, ok)
            assert d == 200 and g["yedek"] is None and kisitlama.yukle(k.kok).etkin
            d, _, g = await iste(port, "POST", "/api/kisitlama",
                                 {"kok": str(k.kok), "etkin": True, "degerler": {"komut": True}}, ok)
            assert d == 200 and Path(g["yedek"]).is_file() and kisitlama.yukle(k.kok).komut
            d, _, g = await iste(port, "GET", "/api/durum", basliklar={"Cookie": cerez})
            assert g["hesaplar"][0]["yalniz_ozel_ag"] is False  # kasa kısıtlı → internetten girebilir
            d, _, g = await iste(port, "POST", "/api/kisitlama", {"kok": str(k.kok), "etkin": False}, ok)
            assert d == 200 and not kisitlama.dosya(k.kok).exists()
            # parola, kapat, sil
            d, _, _ = await iste(port, "POST", "/api/hesap/misafir/parola", {"parola": "kisa"}, ok)
            assert d == 400
            d, _, _ = await iste(port, "POST", "/api/hesap/misafir/parola", {"parola": "yepyeni-parola-1"}, ok)
            assert d == 200 and y.hesaplar.dogrula("misafir", "yepyeni-parola-1")
            d, _, _ = await iste(port, "POST", "/api/hesap/misafir", {"etkin": False}, ok)
            assert d == 200 and not y.hesaplar.dogrula("misafir", "yepyeni-parola-1")
            d, _, _ = await iste(port, "POST", "/api/ayarlar", {"degerler": {"kapi.port": "8799"}}, ok)
            assert d == 200 and KapiAyarlari(tmp_path / "kapi").al("kapi.port") == 8799
            # yeniden adlandırma: CSRF, boş/geçersiz/aynı ad, başarı
            d, _, _ = await iste(port, "POST", "/api/hesap/misafir/ad", {"yeni": "konuk"}, {"Cookie": cerez})
            assert d == 403
            for kotu in ("", "Kötü Ad", "misafir"):
                d, _, _ = await iste(port, "POST", "/api/hesap/misafir/ad", {"yeni": kotu}, ok)
                assert d == 400
            d, _, g = await iste(port, "POST", "/api/hesap/misafir/ad", {"yeni": "konuk"}, ok)
            assert d == 200 and g["ad"] == "konuk" and [h["ad"] for h in y.hesaplar.liste()] == ["konuk"]
            d, _, _ = await iste(port, "DELETE", "/api/hesap/konuk", basliklar=ok)
            assert d == 200 and y.hesaplar.liste() == []
        finally:
            sunucu.close()

    kos(senaryo)


# ------------------------------------------------------------------ yönetim paneline uzaktan erişim
UZAK_HOST = "pc.tail1.ts.net:8447"
SAHIP_BASLIK = {"Host": UZAK_HOST, "X-Forwarded-For": "100.64.0.2", "X-Forwarded-Proto": "https",
                "X-Forwarded-Host": UZAK_HOST, "Tailscale-User-Login": "sahip@example.com"}


def _durum():
    def cihaz(ip, kim=1, **ek):
        return {"UserID": kim, "TailscaleIPs": [ip], **ek}
    return {"BackendState": "Running",
            "Self": {**cihaz("100.64.0.1"), "DNSName": "pc.tail1.ts.net."},
            "User": {"1": {"LoginName": "sahip@example.com"}, "2": {"LoginName": "yabanci@example.com"}},
            "Peer": {"telefon": cihaz("100.64.0.2"), "yabanci": cihaz("100.64.0.3", 2),
                     "etiketli": cihaz("100.64.0.4", Tags=["tag:sunucu"]),
                     "paylasilan": cihaz("100.64.0.5", ShareeNode=True)}}


def _uzak(durum_oku=_durum, tailscaled=True, **kw):
    return UzakErisim(8447, durum_oku=durum_oku, vekil_dogrula=lambda a, b: tailscaled, **kw)


KUCUK = {a.lower(): v for a, v in SAHIP_BASLIK.items()}


def test_uzak_kimlik_kurallari():
    u = _uzak()
    assert u.denetle("127.0.0.1", 1, 2, KUCUK) == UZAK_HOST
    assert u.denetle("127.0.0.1", 1, 2, {**KUCUK, "tailscale-user-login": "Sahip@Example.com"}) == UZAK_HOST

    def red(degisen, ip="127.0.0.1", erisim=u):
        h = {**KUCUK, **degisen}
        with pytest.raises(UzakRed):
            erisim.denetle(ip, 1, 2, {a: v for a, v in h.items() if v is not None})

    red({}, ip="100.64.0.2")                                    # vekilsiz doğrudan bağlantı
    red({}, erisim=_uzak(tailscaled=False))                     # başlıkları tailscaled değil başka süreç yazmış
    for giris in (None, "", "yabanci@example.com"):             # başlıksız / boş / yabancı kimlik
        red({"tailscale-user-login": giris})
    red({"tailscale-funnel-request": "?1"})
    red({"x-real-ip": "1.2.3.4"})
    for host in ("kotu.example", "pc.tail1.ts.net", "pc.tail1.ts.net:443", "127.0.0.1:2"):
        red({"host": host})
    red({"x-forwarded-proto": "http"})
    for xff in (None, "8.8.8.8", "100.64.0.2, 100.64.0.2",
                "100.64.0.1",                                   # bu bilgisayarın kendisi
                "100.64.0.3", "100.64.0.4", "100.64.0.5",       # yabancı / etiketli / paylaşılan
                "100.64.0.99"):                                 # bilinmeyen cihaz
        red({"x-forwarded-for": xff})
    for boz in ({"BackendState": "Stopped"}, {"Self": {**_durum()["Self"], "Tags": ["tag:x"]}}, {"User": {}}):
        red({}, erisim=_uzak(lambda b=boz: {**_durum(), **b}))
    for port in (443, 8443, 10000):
        with pytest.raises(ValueError):
            UzakErisim(port)


def test_uzak_durum_onbellegi_hatada_kapanir():
    an, calisiyor = [0.0], [True]

    def oku():
        if not calisiyor[0]:
            raise UzakRed("okunamadı")
        return _durum()

    u = _uzak(oku, saat=lambda: an[0])
    u.denetle("127.0.0.1", 1, 2, KUCUK)
    calisiyor[0], an[0] = False, 10
    u.denetle("127.0.0.1", 1, 2, KUCUK)  # önbellek süresi içinde
    for an[0] in (100, 101):             # süre doldu: eski sonuçla devam edilmez
        with pytest.raises(UzakRed):
            u.denetle("127.0.0.1", 1, 2, KUCUK)


def test_yonetim_uzaktan(tmp_path):
    async def senaryo():
        baglantilar = []
        u = UzakErisim(8447, durum_oku=_durum, vekil_dogrula=lambda a, b: baglantilar.append((a, b)) or True)
        y = Yonetim(tmp_path / "kapi", 0, giris_anahtari="anahtar123", uzak=u)
        y.denetim_anahtari = "denetim"
        sunucu = await http.baslat("127.0.0.1", 0, y.isle)
        y.port = port = sunucu.sockets[0].getsockname()[1]
        try:
            d, hl, g = await iste(port, "GET", "/", basliklar=SAHIP_BASLIK)
            assert d == 200 and y.csrf.encode() in g and b'class="uzak"' in g
            assert any(a == "Content-Security-Policy" for a, _ in hl)
            assert not any(a == "Set-Cookie" for a, _ in hl) and y.giris_anahtari.encode() not in g
            assert baglantilar[-1][0] > 0 and baglantilar[-1][1] == port  # gerçek kaynak portu denetlenir
            basliksiz = {a: v for a, v in SAHIP_BASLIK.items() if a != "Tailscale-User-Login"}
            yabanci = {**SAHIP_BASLIK, "Tailscale-User-Login": "yabanci@example.com"}
            for h in (basliksiz, yabanci):
                for yol, ek in (("/", {}), ("/api/durum", {}), ("/yonetim.js", {}), ("/?anahtar=anahtar123", {}),
                                ("/api/durum", {"Cookie": "kapi_yonetim=anahtar123"})):  # yerel anahtar geçmez
                    d, *_ = await iste(port, "GET", yol, basliklar={**h, **ek})
                    assert d == 403, (yol, h)
            ayar = {"degerler": {"kapi.port": "8799"}}
            ok = {**SAHIP_BASLIK, "X-Yonetim": y.csrf, "Origin": f"https://{UZAK_HOST}"}
            for h in (SAHIP_BASLIK, {**ok, "Origin": "https://kotu.example"}, {**ok, "Origin": f"http://{UZAK_HOST}"},
                      {**ok, "Sec-Fetch-Site": "cross-site"}, {**ok, "Tailscale-User-Login": "yabanci@example.com"}):
                d, *_ = await iste(port, "POST", "/api/ayarlar", ayar, h)
                assert d == 403
            d, _, g = await iste(port, "POST", "/api/ayarlar", ayar, ok)
            assert d == 200, g
            d, *_ = await iste(port, "POST", "/api/kapat", {"hepsi": False}, ok)
            assert d == 403 and not y.kapanis.is_set()
            d, *_ = await iste(port, "POST", "/_denetim/kapat", {}, {**ok, "X-Yonetim-Denetim": "denetim"})
            assert d == 404
            # yerel koruma aynı: anahtarsız girilmez, uzak Host başlıksız (vekilsiz) istekte geçmez
            d, *_ = await iste(port, "GET", "/api/durum")
            assert d == 403
            cerez = {"Cookie": "kapi_yonetim=anahtar123"}
            d, *_ = await iste(port, "GET", "/api/durum", basliklar=cerez)
            assert d == 200
            d, *_ = await iste(port, "GET", "/api/durum", basliklar={**cerez, "Host": UZAK_HOST})
            assert d == 403
        finally:
            sunucu.close()

    kos(senaryo)


def test_uydurma_baslik_gercek_surec_denetiminden_gecmez(tmp_path):
    """Bu bilgisayardaki sıradan bir süreç kimlik başlıklarını elle yazsa da giremez (gerçek bağlantı tablosu)."""
    if getattr(os, "geteuid", lambda: 1)() == 0:
        pytest.skip("root: Linux denetimi root soketine güvenir")

    async def senaryo():
        y = Yonetim(tmp_path / "kapi", 0, uzak=UzakErisim(8447, durum_oku=_durum))
        sunucu = await http.baslat("127.0.0.1", 0, y.isle)
        y.port = port = sunucu.sockets[0].getsockname()[1]
        try:
            d, _, g = await iste(port, "GET", "/", basliklar=SAHIP_BASLIK)
            assert d == 403 and "Tailscale'den gelmiyor" in g["hata"]
            if sys.platform == "win32":  # bağlantı tablosu gerçekten bu süreci buluyor
                r, w = await asyncio.open_connection("127.0.0.1", port)
                assert surecler._baglanti_pid(w.get_extra_info("sockname")[1], port) == os.getpid()
                w.close()
        finally:
            sunucu.close()

    kos(senaryo)
