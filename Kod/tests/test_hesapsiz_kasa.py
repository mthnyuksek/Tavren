"""Hesapsız kasa dışarı açılmaz, aktarılan bağlantı yerel sayılmaz, tek kullanımlık giriş bileti."""

import asyncio
import json
import os
import socket
import sys
import threading

import pytest

from tavren.cekirdek.kasa import Kasa
from tavren.istemciler import cli
from tavren.istemciler.panel import bilet, tunel as tunel_mod
from tavren.istemciler.panel.sunucu import erisim_ac
from tavren.kapi import arka_uc, surecler
from tavren.kapi.ayarlar import KapiAyarlari
from tavren.kapi.hesaplar import HesapHatasi, Hesaplar
from tavren.kapi.yonetim import Yonetim
from test_panel import Panel, hesap_bagla
from test_telefon import SahteTailscale as SahteTelefon
from test_tunel import SahteTailscale

PAROLA = "uzun-parola-123"


@pytest.fixture
def kasa(tmp_path):
    return Kasa.olustur(tmp_path / "K")


@pytest.fixture
def aktarici(monkeypatch):
    """Bağlantıyı kuran süreç tailscaled gibi görünsün."""
    monkeypatch.setattr(surecler, "_baglanan", lambda i, s: "tailscaled.exe")


def test_hesapsiz_kasa_sifreyle_de_disari_kapali(kasa):
    async def f():
        async with Panel(kasa) as p:
            p.erisim.sifre_belirle("cok-gizli-sifre")
            oturum = {"Authorization": f"Bearer {p.erisim.oturum_ac('telefon')}"}
            for uzak in ({"X-Forwarded-For": "100.64.0.9"}, {"Host": "pc.tail1.ts.net"}):
                for yontem, yol, govde in (("GET", "/", None), ("GET", "/js/app.js", None), ("GET", "/api/erisim", None),
                                           ("GET", "/api/durum", None), ("POST", "/api/uyandir", {"metin": "x"}),
                                           ("POST", "/api/giris", {"sifre": "cok-gizli-sifre"}),
                                           ("POST", "/api/sifre", {"yeni": "baska-sifre-1"})):
                    d, _ = await p.iste(yontem, yol, govde, basliklar={**oturum, **uzak})
                    assert d == 403, (yol, uzak)
            d, g = await p.iste("GET", "/api/durum", basliklar={**oturum, "X-Forwarded-For": "1.2.3.4"})
            assert g["kod"] == "hesap_gerekli" and "hesap ekle" in g["hata"]
            assert (await p.iste("GET", "/api/durum", basliklar=oturum))[0] == 200  # yerel kullanım sürer
            hesap_bagla(kasa)
            assert (await p.iste("GET", "/api/durum", basliklar={**oturum, "X-Forwarded-For": "1.2.3.4"}))[0] == 200
            assert (await p.iste("GET", "/api/durum", basliklar={"X-Forwarded-For": "1.2.3.4"}))[0] == 401
    asyncio.run(f())


def test_hesapsiz_kasada_tunel_ve_telefon_kurulmaz(kasa, monkeypatch, capsys):
    ts, telefon = SahteTailscale(), SahteTelefon()
    monkeypatch.setattr(tunel_mod.platform, "tailscale_yolu", lambda: "tailscale")
    monkeypatch.setattr(tunel_mod, "_calistir", ts)
    erisim_ac(kasa).sifre_belirle("cok-gizli-sifre")
    assert cli.main(["tunel", "ac", "--kasa", str(kasa.kok)]) == 1
    assert "hesap ekle" in capsys.readouterr().err and not ts.acik
    assert cli.main(["tunel", "kapat", "--kasa", str(kasa.kok)]) == 0  # eskiden açılmış tünel kapatılabilsin

    async def f():
        async with Panel(kasa) as p:
            p.api.telefon, p.api.port = telefon.kurulum(), 8765
            p.cerez = f"{p.api.cerez_adi}={p.erisim.oturum_ac('bu')}"
            assert (await p.iste("GET", "/api/telefon"))[1]["hesapli"] is False
            once = len(telefon.komutlar)
            for adim in ("kur", "giris", "bagla"):
                d, g = await p.iste("POST", f"/api/telefon/{adim}", {})
                assert d == 409 and g["kod"] == "hesap_gerekli" and "hesap ekle" in g["hata"]
            assert len(telefon.komutlar) == once
            assert (await p.iste("POST", "/api/telefon/kaldir", {}))[0] == 200
    asyncio.run(f())


def test_aktarilan_baglanti_yerel_sayilmaz(kasa, aktarici):
    """Host localhost, vekil başlığı yok: ham TCP yönlendirmesinin panele görünen hâli."""
    async def f():
        async with Panel(kasa) as p:
            assert (await p.iste("GET", "/api/erisim"))[0] == 403
            hesap_bagla(kasa)
            d, g = await p.iste("GET", "/api/erisim")
            assert d == 200 and not g["yerel"] and g["giris_gerekli"]
            d, g = await p.iste("GET", "/api/durum")
            assert d == 403 and g["kod"] == "sifre_gerekli"
            assert (await p.iste("POST", "/api/sifre", {"yeni": "saldirgan-1"}))[0] == 403 and not p.erisim.sifre_var
            assert (await p.iste("GET", f"/?bilet={bilet.uret(kasa.sistem)}"))[0] == 403
    asyncio.run(f())


def test_aktarici_adlari(monkeypatch):
    for ad, beklenen in (("tailscaled.exe", True), ("nginx", True), ("NGINX.EXE", True), ("com.docker.back", True),
                         ("chrome.exe", False), ("python", False), ("sshd", False)):
        monkeypatch.setattr(surecler, "_baglanan", lambda i, s, ad=ad: ad)
        assert bool(surecler.aktarilan_baglanti(1, 2)) is beklenen, ad
    monkeypatch.setattr(surecler, "_baglanan", lambda i, s: None)  # tablo okunamıyor: yerel kullanım bozulmasın
    assert surecler.aktarilan_baglanti(1, 2) is None
    monkeypatch.setattr(surecler, "_baglanan", lambda i, s: "")    # istemci beklemeden kapatmış
    assert surecler.aktarilan_baglanti(1, 2) == "?"


@pytest.mark.parametrize("aile, adres", [(socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")])
def test_baglanan_surec_gercek_soketle(aile, adres):
    with socket.socket(aile) as dinleyen, socket.socket(aile) as istemci:
        try:
            dinleyen.bind((adres, 0))
        except OSError:
            pytest.skip("IPv6 yok")
        dinleyen.listen()
        istemci.connect(dinleyen.getsockname())
        karsi, uc = dinleyen.accept()
        port = dinleyen.getsockname()[1]
        ad = surecler._baglanan(uc[1], port)
        assert ad and ad.lower() == surecler.tablo()[os.getpid()].ad.lower()
        assert surecler.aktarilan_baglanti(uc[1], port) is None
        istemci.close()  # kör istek: karşı uç gitti
        karsi.close()
        assert surecler.aktarilan_baglanti(uc[1], port) == "?"


def test_bilet_tek_kullanimlik(kasa):
    b = bilet.uret(kasa.sistem)
    dosyalar = list((kasa.sistem / bilet.KLASOR).iterdir())
    assert len(dosyalar) == 1 and b not in dosyalar[0].name + dosyalar[0].read_text()  # diskte yalnızca özet
    assert not bilet.kullan(kasa.sistem, "yanlis") and not bilet.kullan(kasa.sistem, "../../kasa.toml")
    for _ in range(60):  # aynı anda 8 istek: Windows'ta dosya silmek tek başına ayırmıyordu
        b, sonuc, hazir = bilet.uret(kasa.sistem), [], threading.Barrier(8)
        isler = [threading.Thread(target=lambda: (hazir.wait(), sonuc.append(bilet.kullan(kasa.sistem, b)))) for _ in range(8)]
        [t.start() for t in isler], [t.join() for t in isler]
        assert sonuc.count(True) == 1 and not bilet.kullan(kasa.sistem, b)
    assert not bilet.kullan(kasa.sistem, bilet.uret(kasa.sistem, -1))  # süresi dolmuş


def test_biletle_giris_ve_yalniz_bilet(kasa):
    async def f():
        async with Panel(kasa) as p:
            p.erisim.sifre_belirle("cok-gizli-sifre")
            assert (await p.iste("GET", "/api/durum"))[0] == 401
            b = bilet.uret(kasa.sistem)
            assert (await p.iste("GET", f"/?bilet={b}"))[0] == 303
            cerez = p.son_cerez
            assert (await p.iste("GET", "/api/durum", basliklar={"Cookie": cerez}))[0] == 200
            assert (await p.iste("GET", f"/?bilet={b}"))[0] == 403  # ikinci kez olmaz

            p.erisim.sifreyi_kaldir()
            assert (await p.iste("GET", "/api/durum"))[0] == 200  # varsayılan: localhost doğrudan açılır
            p.ork.ayarlar.ayarla("panel.yalniz_bilet", True)
            for yontem, yol, govde in (("GET", "/", None), ("GET", "/api/durum", None),
                                       ("POST", "/api/sifre", {"yeni": "saldirgan-1"})):
                assert (await p.iste(yontem, yol, govde))[0] == 403, yol
            assert not p.erisim.sifre_var
            assert (await p.iste("POST", "/api/uyandir", {"metin": "x"}))[0] == 401  # kendi token'ını sorar
            assert (await p.iste("GET", f"/?bilet={bilet.uret(kasa.sistem)}"))[0] == 303
            assert (await p.iste("GET", "/api/durum", basliklar={"Cookie": p.son_cerez}))[0] == 200
    asyncio.run(f())


def test_hesap_silinince_kasa_hesapsiz_kalir(tmp_path, monkeypatch):
    k1, k2 = Kasa.olustur(tmp_path / "K1"), Kasa.olustur(tmp_path / "K2")
    klasor = tmp_path / "kapi"
    h = Hesaplar(klasor, KapiAyarlari(klasor))
    h.ekle("ali", PAROLA, k1.kok)
    with pytest.raises(HesapHatasi, match="zaten bir hesabı var: ali"):
        h.ekle("veli", PAROLA, k1.kok)
    h.ekle("veli", PAROLA, k2.kok)
    with pytest.raises(HesapHatasi, match="zaten bir hesabı var: ali"):
        h.guncelle("veli", kasa=k1.kok)
    monkeypatch.setattr(h, "_hesapsiz_olmali", lambda *a: None)  # eski sürümden kalan ikinci hesap
    h.guncelle("veli", kasa=k1.kok)
    monkeypatch.undo()
    h.sil("ali")
    assert arka_uc.bagli_mi(k1.sistem) and h.kasa_sirri("veli")  # öteki hesap hâlâ bağlı
    h.guncelle("veli", kasa=k2.kok)
    assert not (k1.sistem / "kapi.json").exists() and arka_uc.bagli_mi(k2.sistem)
    h.sil("veli")
    assert not (k2.sistem / "kapi.json").exists()
    h.ekle("ali", PAROLA, k1.kok)
    assert arka_uc.bagli_mi(k1.sistem)
    # başka bir kapının yazdığı bağlantıya dokunulmaz
    hesap_bagla(k1)
    h.sil("ali")
    assert arka_uc.bagli_mi(k1.sistem)


def test_eski_surumden_kalan_bag_kaldirilir(tmp_path):
    k = Kasa.olustur(tmp_path / "K")
    klasor = tmp_path / "kapi"
    h = Hesaplar(klasor, KapiAyarlari(klasor))
    h.ekle("ali", PAROLA, k.kok)
    veri = json.loads((klasor / "hesaplar.json").read_text(encoding="utf-8"))
    veri["hesaplar"] = {}  # eski sürüm hesabı silerken kapi.json'a dokunmuyordu
    (klasor / "hesaplar.json").write_text(json.dumps(veri), encoding="utf-8")
    yeni = Hesaplar(klasor, KapiAyarlari(klasor))
    assert arka_uc.bagli_mi(k.sistem)
    yeni.artik_baglari_kaldir()
    assert not arka_uc.bagli_mi(k.sistem)


def test_yonetim_kasayi_biletle_acar(tmp_path, monkeypatch):
    from tavren.istemciler.panel.http import HttpHatasi, Istek
    kasa = Kasa.olustur(tmp_path / "K")
    y = Yonetim(tmp_path / "kapi", 8771)
    acilan, baslatilan, durum = [], [], {"durum": "kapali", "calisan_port": 8765}
    y.adres_ac = acilan.append

    def ac(oturum=None):
        i = Istek("POST", "/api/kasalar/ac", {}, {"x-yonetim": y.csrf, "content-type": "application/json"},
                  json.dumps({"kok": str(kasa.kok)}).encode(), "127.0.0.1", oturum=oturum)
        return asyncio.run(y._yonlendir(i))

    monkeypatch.setattr(y.kasalar, "durum", lambda h: dict(durum))
    monkeypatch.setattr(y.kasalar, "baslat", lambda h: baslatilan.append(h.kok))
    monkeypatch.setattr(y.kasalar, "dinlemeyi_bekle", lambda h: durum["durum"] == "calisiyor")
    with pytest.raises(HttpHatasi, match="telefondan açılmaz"):  # hesapsız kasa uzaktan başlatılmaz da
        ac("uzak")
    assert not baslatilan
    with pytest.raises(HttpHatasi, match="Kasa açılamadı"):
        ac()
    assert len(baslatilan) == 1 and not acilan
    monkeypatch.setattr(y.kasalar, "baslat", lambda h: durum.update(durum="calisiyor"))
    c = ac()  # kapalıydı: başlatıldı, sonra açıldı
    assert len(acilan) == 1 and acilan[0].startswith("http://localhost:8765/?bilet=")
    b = acilan[0].split("bilet=")[1]
    assert b.encode() not in c.govde and bilet.kullan(kasa.sistem, b)


def test_telefondan_acma_kapidan_gecer(tmp_path, monkeypatch):
    """Telefondan "Aç": bilet yok; açık hesap ve çalışan kapı şart, giriş kapısının adresi döner."""
    from tavren.istemciler.panel.http import HttpHatasi, Istek
    kasa = Kasa.olustur(tmp_path / "K")
    y = Yonetim(tmp_path / "kapi", 8771)
    y.adres_ac = lambda a: pytest.fail("bu bilgisayarda tarayıcı açılmamalı")
    y.kapi_adresi = lambda port: adresler.get(port, "")
    adresler, kapi, acilan = {}, {"durum": "kapali", "calisan_port": 8780}, []
    monkeypatch.setattr(y.kasalar, "durum", lambda h: dict(kapi))
    monkeypatch.setattr(y.kasalar, "acik_olsun", lambda h: acilan.append(h.kok) or 8765)

    def ac():
        i = Istek("POST", "/api/kasalar/ac", {}, {"x-yonetim": y.csrf, "content-type": "application/json"},
                  json.dumps({"kok": str(kasa.kok)}).encode(), "127.0.0.1", oturum="uzak")
        return json.loads(asyncio.run(y._yonlendir(i)).govde)

    y.hesaplar.ekle("ali", PAROLA, kasa.kok)
    y.hesaplar.guncelle("ali", etkin=False)
    with pytest.raises(HttpHatasi, match="hesabı kapalı"):
        ac()
    y.hesaplar.guncelle("ali", etkin=True)
    with pytest.raises(HttpHatasi, match="Giriş kapısı kapalı"):
        ac()
    kapi["durum"] = "calisiyor"
    with pytest.raises(HttpHatasi, match="adresi bulunamadı"):
        ac()
    assert not acilan
    adresler[8780] = "https://pc.tail1.ts.net:8443/"
    assert ac() == {"tamam": True, "adres": "https://pc.tail1.ts.net:8443/"} and acilan == [str(kasa.kok)]
    assert not (kasa.sistem / bilet.KLASOR).exists()


def test_cli_panel_ac(kasa, monkeypatch, capsys):
    import webbrowser
    acilan = []
    monkeypatch.setattr(webbrowser, "open", acilan.append)
    monkeypatch.setattr(surecler, "dinleyen_pid", lambda port: None)
    assert cli.main(["panel", "ac", "--kasa", str(kasa.kok)]) == 1 and not acilan
    monkeypatch.setattr(surecler, "dinleyen_pid", lambda port: 1)
    assert cli.main(["panel", "ac", "--kasa", str(kasa.kok), "--port", "8799"]) == 0
    assert acilan[0].startswith("http://localhost:8799/?bilet=") and acilan[0] in capsys.readouterr().out
