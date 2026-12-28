"""Telefon bağlantısı sihirbazı (panel/telefon.py) — tamamen sahte Tailscale; gerçek kuruluma dokunulmaz."""

import asyncio
import json

import pytest

from tavren.cekirdek.kasa import Kasa
from tavren.istemciler.panel import qr, sunucu, tunel
from tavren.istemciler.panel.telefon import INDIRME_ADRESI, OTOMATIK_KAPALI, TelefonHatasi, TelefonKurulumu
from test_panel import Panel, hesap_bagla

MAKINE = "ev-pc.tail1234.ts.net"
IMZA = "CN=Tailscale Inc., O=Tailscale Inc., L=Toronto, C=CA"


class SahteTailscale:
    def __init__(self, durum="Running", kurulu=True, serve=None):
        self.durum, self.kurulu = durum, kurulu
        self.serve = serve or {}
        self.komutlar: list[list[str]] = []
        self.serve_hatasi = ""
        self.winget_kodu = 0

    def calistir(self, arg, zaman_asimi):
        self.komutlar.append(arg)
        a = arg[1:]
        if arg[0] == "winget":
            self.kurulu = self.winget_kodu == 0
            return self.winget_kodu, "" if self.kurulu else "iptal edildi"
        if a[:2] == ["status", "--json"]:
            return 0, "Warning: sürüm farkı\n" + json.dumps({
                "BackendState": self.durum, "AuthURL": "https://login.tailscale.com/a/abc" if self.durum == "NeedsLogin" else "",
                "Self": {"DNSName": MAKINE + ".", "UserID": 7}, "User": {"7": {"LoginName": "ben@ornek"}},
                "CertDomains": [MAKINE]})
        if a[:3] == ["serve", "status", "--json"]:
            return 0, json.dumps(self.serve)
        if a[0] == "serve" and "--bg" in a:
            if self.serve_hatasi:
                return 1, self.serve_hatasi
            port = a[2].split("=")[1]
            self.serve.setdefault("TCP", {})[port] = {"HTTPS": True}
            self.serve.setdefault("Web", {})[f"{MAKINE}:{port}"] = {"Handlers": {"/": {"Proxy": a[3]}}}
            return 0, ""
        if a[0] == "serve" and a[-1] == "off":
            port = a[1].split("=")[1]
            assert a[2] == "--set-path=/"  # yolsuz "off" porttaki bütün yolları silerdi
            yollar = self.serve["Web"][f"{MAKINE}:{port}"]["Handlers"]
            yollar.pop("/")
            if not yollar:
                self.serve["TCP"].pop(port)
                self.serve["Web"].pop(f"{MAKINE}:{port}")
            return 0, ""
        return 1, "bilinmeyen komut"

    def kurulum(self, **kw):
        kw.setdefault("winget_bul", lambda: "winget")
        kw.setdefault("windows", True)
        return TelefonKurulumu(calistir=self.calistir, yol_bul=lambda: "tailscale" if self.kurulu else None, **kw)


def funnel_443(hedef="http://127.0.0.1:8770"):
    return {"TCP": {"443": {"HTTPS": True}}, "Web": {f"{MAKINE}:443": {"Handlers": {"/": {"Proxy": hedef}}}},
            "AllowFunnel": {f"{MAKINE}:443": True}}


def test_bagla_adres_qr_ve_funnel_yok():
    s = SahteTailscale()
    t = s.kurulum()
    assert t.durum(8765)["adim"] == "bagla"
    t.bagla(8765)
    d = t.durum(8765)
    assert (d["adim"], d["adres"], d["hesap"]) == ("hazir", f"https://{MAKINE}", "ben@ornek")
    assert d["qr"].startswith("<svg") and d["qr"] == qr.svg(d["adres"])
    assert ["tailscale", "serve", "--bg", "--https=443", "http://127.0.0.1:8765"] in s.komutlar
    t.bagla(8765)  # ikinci kez: yeni kural eklenmez
    assert sum("--bg" in k for k in s.komutlar) == 1 and not any("funnel" in k for k in s.komutlar)
    t.kaldir(8765)
    assert t.durum(8765)["adim"] == "bagla" and not any("funnel" in k or "reset" in k for k in s.komutlar)


@pytest.mark.parametrize("hedef", ["http://127.0.0.1:8770", "http://127.0.0.1:8765"])
def test_var_olan_kuralin_ustune_yazilmaz(hedef):
    s = SahteTailscale(serve=funnel_443(hedef))
    t = s.kurulum()
    d = t.durum(8765)
    assert d["adim"] == "bagla" and d["internete_acik"] is (hedef.endswith("8765"))
    t.bagla(8765)
    assert s.serve["Web"][f"{MAKINE}:443"]["Handlers"]["/"]["Proxy"] == hedef  # dokunulmadı
    assert t.durum(8765)["adres"] == f"https://{MAKINE}:8443"
    t.kaldir(8765)
    assert "443" in s.serve["TCP"] and "8443" not in s.serve["TCP"]


def test_anlasilir_hatalar():
    s = SahteTailscale()
    s.serve_hatasi = "Serve is not enabled on your tailnet. To enable, visit:\nhttps://login.tailscale.com/f/serve?node=n1\n"
    with pytest.raises(TelefonHatasi, match=r"https://login\.tailscale\.com/f/serve\?node=n1"):
        s.kurulum().bagla(8765)
    with pytest.raises(TelefonHatasi, match="giriş"):
        SahteTailscale(durum="NeedsLogin").kurulum().bagla(8765)
    bozuk = TelefonKurulumu(calistir=lambda a, z: (1, "failed to connect to local tailscaled"), yol_bul=lambda: "ts")
    d = bozuk.durum(8765)
    assert d["adim"] == "giris" and "hizmetine ulaşılamadı" in d["hata"]


def test_giris():
    s = SahteTailscale(durum="NeedsLogin")
    baslatilan = []

    class Surec:
        def poll(self):
            return None

    t = s.kurulum(baslat=lambda a: baslatilan.append(a) or Surec())
    t.giris()
    t.giris()  # süren giriş varken ikinci süreç açılmaz
    assert baslatilan == [["tailscale", "login", "--timeout=10m"]]
    d = t.durum(8765)
    assert d["adim"] == "giris" and d["giris_adresi"] == "https://login.tailscale.com/a/abc"


def test_winget_ile_kurulum_ve_hatasi():
    s = SahteTailscale(kurulu=False)
    t = s.kurulum()
    assert t.durum(8765)["adim"] == "kur" and not s.komutlar  # kurulu değilken hiçbir komut çalışmaz
    s.winget_kodu = 1
    t.kur()
    t.bekle()
    assert "winget kuramadı" in t.kurulum["hata"] and not t.kurulum["suruyor"]
    s.winget_kodu = 0
    t.kur()
    t.bekle()
    assert s.kurulu and not t.kurulum["hata"] and s.komutlar[-1][:4] == ["winget", "install", "--id", "Tailscale.Tailscale"]


@pytest.mark.parametrize("imza,calisir", [(("Valid", IMZA), True), (("NotSigned", ""), False),
                                          (("Valid", "CN=Kotu, O=Kotu Ltd"), False),
                                          (("Valid", "CN=x, O=Tailscale Inc. Sahte"), False),
                                          (("HashMismatch", IMZA), False)])
def test_indirilen_yukleyici_imzasiz_calismaz(imza, calisir):
    indirilen, acilan = [], []

    def indir(adres, hedef):
        indirilen.append(adres)
        hedef.write_bytes(b"MZ")

    s = SahteTailscale(kurulu=False)
    t = s.kurulum(winget_bul=lambda: None, indir=indir, imzaci=lambda d: imza, ac=acilan.append)
    t.kur()
    t.bekle()
    assert indirilen == [INDIRME_ADRESI] and INDIRME_ADRESI.startswith("https://pkgs.tailscale.com/")
    assert bool(acilan) is calisir and bool(t.kurulum["hata"]) is not calisir


def test_uclar_yalnizca_bu_bilgisayardan(tmp_path):
    kasa = Kasa.olustur(tmp_path / "K")
    s = SahteTailscale()

    async def f():
        async with Panel(kasa) as p:
            hesap_bagla(p.ork.kasa)
            p.api.telefon, p.api.port = s.kurulum(), 8765
            d, v = await p.iste("GET", "/api/telefon")
            assert d == 200 and v["yerel"] and not v["sifre_var"] and v["adim"] == "bagla"
            d, v = await p.iste("POST", "/api/telefon/bagla", {})
            assert d == 409 and v["kod"] == "sifre_gerekli"  # şifresiz panel telefona açılmaz
            p.erisim.sifre_belirle("cok-gizli-sifre")
            assert (await p.iste("POST", "/api/telefon/bagla", {}))[0] == 401
            oturum = {"Authorization": f"Bearer {p.erisim.oturum_ac('test')}"}
            uzak = {**oturum, "X-Forwarded-For": "100.64.0.9"}
            once = len(s.komutlar)
            assert (await p.iste("GET", "/api/telefon", basliklar=uzak))[1] == {"yerel": False}
            for adim in ("kur", "giris", "bagla", "kaldir"):
                assert (await p.iste("POST", f"/api/telefon/{adim}", {}, basliklar=uzak))[0] == 403, adim
            assert len(s.komutlar) == once
            assert (await p.iste("POST", "/api/telefon/bagla", {}, basliklar=oturum))[0] == 200
            assert (await p.iste("GET", "/api/telefon", basliklar=oturum))[1]["adim"] == "hazir"
            assert (await p.iste("POST", "/api/telefon/kaldir", {}, basliklar=oturum))[0] == 200
            assert p.ork.ayarlar.al("panel.telefon_otomatik") is False  # kaldırılan geri gelmez
            assert (await p.iste("POST", "/api/telefon/bagla", {}, basliklar=oturum))[0] == 200
            assert p.ork.ayarlar.al("panel.telefon_otomatik") is True

    asyncio.run(f())


def test_kaldir_ayni_porttaki_baska_yollari_birakir():
    s = SahteTailscale()
    t = s.kurulum()
    t.bagla(8765)
    s.serve["Web"][f"{MAKINE}:443"]["Handlers"]["/benim"] = {"Proxy": "http://127.0.0.1:3000"}
    t.kaldir(8765)
    assert list(s.serve["Web"][f"{MAKINE}:443"]["Handlers"]) == ["/benim"]


def test_otomatik_baglanti():
    s = SahteTailscale()
    assert f"https://{MAKINE}" in s.kurulum().otomatik_bagla(8765)
    assert s.kurulum().otomatik_bagla(8765) == "" and sum("--bg" in k for k in s.komutlar) == 1
    funnel = SahteTailscale(serve=funnel_443("http://127.0.0.1:8765"))
    assert funnel.kurulum().otomatik_bagla(8765) == "" and not any("--bg" in k for k in funnel.komutlar)
    assert "kurulu değil" in SahteTailscale(kurulu=False).kurulum().otomatik_bagla(8765)
    assert "giriş yap" in SahteTailscale(durum="NeedsLogin").kurulum().otomatik_bagla(8765)
    assert SahteTailscale(durum="Starting").kurulum().otomatik_bagla(8765) is None
    yetkisiz = SahteTailscale()
    yetkisiz.serve_hatasi = "Access denied: serve config denied"
    assert "sudo tailscale set --operator" in yetkisiz.kurulum(windows=False).otomatik_bagla(8765)

    def patlar(arg, zaman_asimi):
        raise PermissionError("erişim engellendi")

    assert TelefonKurulumu(calistir=patlar, yol_bul=lambda: "ts").otomatik_bagla(8765) is None


@pytest.mark.parametrize("sifre,hesap,ayar,adres,acilir", [
    (True, True, True, "127.0.0.1", True), (True, True, True, "0.0.0.0", True),
    (False, True, True, "127.0.0.1", False), (True, False, True, "127.0.0.1", False),
    (True, True, False, "127.0.0.1", False), (True, True, True, "192.168.1.5", False)])
def test_panel_acilisinda_otomatik_kosullari(tmp_path, monkeypatch, sifre, hesap, ayar, adres, acilir):
    monkeypatch.delenv(OTOMATIK_KAPALI, raising=False)
    kasa = Kasa.olustur(tmp_path / "K")
    s = SahteTailscale()

    async def f():
        async with Panel(kasa) as p:
            if hesap:
                hesap_bagla(p.ork.kasa)
            if sifre:
                p.erisim.sifre_belirle("cok-gizli-sifre")
            p.ork.ayarlar.ayarla("panel.telefon_otomatik", ayar)
            p.api.telefon, p.api.port = s.kurulum(), 8765
            await sunucu.telefona_ac(p.api, adres, bilgi=lambda m: None)

    asyncio.run(f())
    assert any("--bg" in k for k in s.komutlar) is acilir and not any("funnel" in k for k in s.komutlar)
    assert acilir or not s.komutlar


def test_zaman_asiminda_bayt_cikti_baglantiyi_kaybetmez(monkeypatch):
    def calistir(*a, **kw):
        raise tunel.subprocess.TimeoutExpired("ts", 1, output=b"https://login.tailscale.com/f/serve")

    monkeypatch.setattr(tunel.subprocess, "run", calistir)
    assert tunel._calistir(["ts"], 1) == (124, "https://login.tailscale.com/f/serve")
