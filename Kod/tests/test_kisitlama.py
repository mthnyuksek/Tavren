"""v0.9.1: kısıtlı mod (kasadaki kisitlama.toml) — misafirlere denetirken komut / dış klasör / panel ayarları kilidi."""

import asyncio
import os

import pytest

from test_panel import Panel, Sahte, hesap_bagla

from tavren.araclar import kayit
from tavren.araclar.kayit import AracBaglami
from tavren.cekirdek import kisitlama
from tavren.cekirdek.ayarlar import Ayarlar, AyarHatasi
from tavren.cekirdek.kasa import Kasa
from tavren.cekirdek.orkestrator import Orkestrator
from tavren.istemciler import cli
from tavren.saglayicilar.temel import Yetenekler


@pytest.fixture
def kasa(tmp_path):
    return Kasa.olustur(tmp_path / "K")


def _baglam(kasa):
    from tavren.araclar.mcp_sunucu import arama_kur
    return AracBaglami(kasa=kasa, arama=arama_kur(kasa))


def _yaz(kasa, metin):
    yol = kisitlama.dosya(kasa.kok)
    yol.write_text(metin, encoding="utf-8")
    st = yol.stat()  # önbellek değişiklik zamanına bakar: hızlı ardışık yazımlarda zamanı ilerlet
    os.utime(yol, (st.st_atime, st.st_mtime + len(metin)))


def test_dosya_yoksa_kisitlama_yok_bos_dosya_hepsini_kapatir(kasa):
    assert not kisitlama.yukle(kasa.kok).etkin
    _yaz(kasa, "")
    k = kisitlama.yukle(kasa.kok)
    assert k.etkin and not k.komut and not k.dis_okuma and not k.dis_yazma and not k.panel_ayarlari and k.alan_okuma
    _yaz(kasa, "komut = true\nalan_okuma = false\n")
    k = kisitlama.yukle(kasa.kok)
    assert k.komut and not k.alan_okuma and not k.dis_okuma
    _yaz(kasa, "bozuk = = toml")
    assert kisitlama.yukle(kasa.kok) == kisitlama._KAPALI  # bozuk dosya: en sıkı


def test_ayarlar_kilitlenir(kasa, tmp_path):
    a = Ayarlar(kasa)
    a.ayarla("izinler.komut", "serbest")
    a.ayarla("dosyalar.okuma_klasorleri", str(tmp_path))
    _yaz(kasa, "")
    a = Ayarlar(kasa)
    assert a.al("izinler.komut") == "kapali" and a.al("dosyalar.okuma_klasorleri") == ""
    with pytest.raises(AyarHatasi, match="kısıtlı"):
        a.ayarla("izinler.komut", "onay")
    a.ayarla("izinler.web_ara", "onay")  # kilitsiz ayarlar değişir
    kisitlama.kaldir(kasa.kok)
    assert Ayarlar(kasa).al("izinler.komut") == "serbest"  # dosya gidince eski ayar geri gelir


def test_araclar_kisitlanir(kasa, tmp_path):
    dis = tmp_path / "dis"
    dis.mkdir()
    (dis / "gizli.txt").write_text("gizli", encoding="utf-8")
    (kasa.alan / "not.md").write_text("alan notu", encoding="utf-8")
    a = Ayarlar(kasa)
    a.ayarla("dosyalar.okuma_klasorleri", str(dis))
    a.ayarla("dosyalar.yazma_klasorleri", str(dis))
    a.ayarla("izinler.komut", "serbest")
    b = _baglam(kasa)
    oku, yaz, komut = kayit.bul("dosya_oku"), kayit.bul("dosya_yaz"), kayit.bul("komut_calistir")
    metin, hata = kayit.calistir_denetimli(oku, b, {"yol": str(dis / "gizli.txt")})
    assert not hata and metin.endswith("gizli")

    _yaz(kasa, "alan_okuma = false\n")
    assert kayit.calistir_denetimli(oku, b, {"yol": str(dis / "gizli.txt")})[1]
    assert kayit.calistir_denetimli(yaz, b, {"yol": str(dis / "yeni.txt"), "icerik": "x"})[1]
    assert not (dis / "yeni.txt").exists()
    assert kayit.calistir_denetimli(oku, b, {"yol": "Alan/not.md"})[1]
    assert kayit.calistir_denetimli(oku, b, {"yol": "kisitlama.toml"})[1]
    metin, hata = kayit.calistir_denetimli(komut, b, {"komut": "echo merhaba"})
    assert hata and "kapatılmış" in metin
    assert not kayit.calistir_denetimli(yaz, b, {"yol": "Asistan_Alani/not.md", "icerik": "x"})[1]  # kendi alanı açık
    b.arama.db.close()


def test_model_kisitlamayi_bilir(kasa):
    Ayarlar(kasa).ayarla("izinler.komut", "serbest")
    _yaz(kasa, "")
    ork = Orkestrator(kasa, saglayici_uret=lambda t, a, k: None)
    s = Sahte(arac=True)
    s.yetenekler = Yetenekler(arac=True)
    araclar = ork.araclar(s)
    assert "komut_calistir" not in araclar and "dosya_oku" in araclar
    sistem = ork.sistem(araclar)
    assert "## Kısıtlı mod" in sistem and "komut çalıştırma" in sistem
    asyncio.run(ork.kapat())


def test_panel_kilidi_yalnizca_uzaktan(kasa):
    _yaz(kasa, "")

    async def f():
        async with Panel(kasa) as p:
            hesap_bagla(p.ork.kasa)
            p.erisim.sifre_belirle("cok-gizli-sifre")
            anahtar = p.erisim.oturum_ac("test")
            uzak = {"Authorization": f"Bearer {anahtar}", "X-Forwarded-For": "100.64.0.9"}
            d, v = await p.iste("GET", "/api/durum", basliklar=uzak)
            assert v["kisitlama"]["etkin"] and v["kisitlama"]["komut"] is False
            # uzaktaki misafir degistiremedigi ayarlari gormez; yalnizca gorunum (arayuz.*) ayarlari gelir
            d, v = await p.iste("GET", "/api/ayarlar", basliklar=uzak)
            assert v["misafir"] and v["salt_okunur"]
            gorunen = [x["anahtar"] for s in v["sekmeler"] for x in s["ayarlar"]]
            assert gorunen and all(a.startswith("arayuz.") for a in gorunen)
            d, v = await p.iste("GET", "/api/ayarlar", basliklar={"Authorization": f"Bearer {anahtar}"})
            ayarlar = {x["anahtar"]: x for s in v["sekmeler"] for x in s["ayarlar"]}
            assert not v["misafir"] and ayarlar["izinler.komut"]["kilitli"] and ayarlar["izinler.komut"]["deger"] == "kapali"
            # v0.13.2: kişilik misafire açık
            d, v = await p.iste("PUT", "/api/kisilik", {"alanlar": {"ad": "Jinx"}}, basliklar=uzak)
            assert d == 200, v
            for yontem, yol, govde in (("PUT", "/api/ayarlar/izinler.web_ara", {"deger": "onay"}),
                                       ("DELETE", "/api/oturumlar", None),
                                       ("POST", "/api/sifre", {"eski": "cok-gizli-sifre", "yeni": "baska-sifre"})):
                d, v = await p.iste(yontem, yol, govde, basliklar=uzak)
                assert d == 403 and v["kod"] == "kisitli", yol
            # sohbet ve görevler uzaktan serbest
            assert (await p.iste("POST", "/api/mesaj", {"metin": "selam"}, basliklar=uzak))[0] == 202
            # bu bilgisayardan değiştirilebilir (kilitli ayar hariç)
            yerel = {"Authorization": f"Bearer {anahtar}"}
            assert (await p.iste("PUT", "/api/ayarlar/izinler.web_ara", {"deger": "onay"}, basliklar=yerel))[0] == 200
            assert (await p.iste("PUT", "/api/ayarlar/izinler.komut", {"deger": "onay"}, basliklar=yerel))[0] == 400
            await asyncio.sleep(0.1)
    asyncio.run(f())


def test_cli_kisitla(kasa, capsys):
    assert cli.main(["kisitla", "durum", "--kasa", str(kasa.kok)]) == 0
    assert "kapalı" in capsys.readouterr().out
    assert cli.main(["kisitla", "ac", "--kasa", str(kasa.kok)]) == 0
    cikti = capsys.readouterr().out
    assert "Kısıtlı mod açık" in cikti and "KAPALI" in cikti
    assert kisitlama.yukle(kasa.kok) == kisitlama._KAPALI  # örnek dosya = varsayılan kısıtlama
    assert cli.main(["kisitla", "kapat", "--kasa", str(kasa.kok)]) == 0
    assert not kisitlama.yukle(kasa.kok).etkin
