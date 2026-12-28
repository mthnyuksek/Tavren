"""v0.18.1 çok adımlı cevaplar: dosya_yaz 'baslik' modu (başlığın altına ekleme, yedek) ve sistem promptundaki
"Araç adımları" notu."""

import asyncio
from datetime import datetime, timezone

import pytest

from tavren.araclar.dosya_araclari import baslik_altina_ekle
from tavren.araclar.kayit import AracHatasi
from tavren.cekirdek.kasa import Kasa
from tavren.cekirdek.orkestrator import Orkestrator
from tavren.saglayicilar.temel import Bitti, Saglayici, Yetenekler

GUNLUK = "# Ne Yaptım:\n- Sabah ders.\n\n# Ruh Hali:\n- İyi.\n\n# Etiketler:\n#konu/ders\n"


def test_baslik_altina_ekle_bolum_sonuna():
    yeni, bulundu = baslik_altina_ekle(GUNLUK, "# Ne Yaptım:", "- Akşam yürüyüş.")
    assert bulundu
    assert yeni == "# Ne Yaptım:\n- Sabah ders.\n- Akşam yürüyüş.\n\n# Ruh Hali:\n- İyi.\n\n# Etiketler:\n#konu/ders\n"
    # '#'siz, büyük/küçük harf ve ':' farkı; son bölüme
    yeni, _ = baslik_altina_ekle(GUNLUK, "etiketler", "#konu/yürüyüş")
    assert yeni.endswith("# Etiketler:\n#konu/ders\n#konu/yürüyüş\n")
    # alt başlık bölümü bitirmez, aynı seviyedeki başlık bitirir
    metin = "# A\nbir\n## A1\niki\n# B\nüç"
    assert baslik_altina_ekle(metin, "# A", "yeni")[0] == "# A\nbir\n## A1\niki\nyeni\n\n# B\nüç"
    assert baslik_altina_ekle(metin, "## A1", "yeni")[0] == "# A\nbir\n## A1\niki\nyeni\n\n# B\nüç"


def test_baslik_yoksa_sona_baslikla_eklenir():
    yeni, bulundu = baslik_altina_ekle(GUNLUK, "# Hayatımda Değişen:", "- Yeni iş.")
    assert not bulundu and yeni.endswith("#konu/ders\n\n# Hayatımda Değişen:\n- Yeni iş.\n")
    assert baslik_altina_ekle("", "Notlar", "x") == ("# Notlar\nx\n", False)


class _Sahte(Saglayici):
    def __init__(self):
        self.istekler = []
        self.yetenekler = Yetenekler(arac=True)

    @classmethod
    def ayarlardan(cls, model, ayarlar, kasa):
        raise NotImplementedError

    async def sohbet(self, istek):
        self.istekler.append(istek)
        yield Bitti("tamam", "sahte")


@pytest.fixture
def kasa(tmp_path):
    return Kasa.olustur(tmp_path / "K")


def test_dosya_yaz_baslik_modu_yedekler(kasa, tmp_path):
    from tavren.araclar import kayit
    from tavren.araclar.kayit import AracBaglami
    from tavren.cekirdek.ayarlar import Ayarlar

    dis = tmp_path / "Ikinci_Beyin"
    dis.mkdir()
    dosya = dis / "2026 - 11 - 22.md"
    dosya.write_text(GUNLUK, encoding="utf-8")
    Ayarlar(kasa).ayarla("dosyalar.yazma_klasorleri", str(dis))
    ork = Orkestrator(kasa, saglayici_uret=lambda t, a, k: _Sahte())
    b = AracBaglami(kasa, ork.arama, saat=lambda: datetime(2026, 11, 22, 20, 0, tzinfo=timezone.utc))
    tanim = kayit.bul("dosya_yaz")
    sonuc = tanim.calistir(b, {"yol": str(dosya), "mod": "baslik", "baslik": "# Ruh Hali:", "icerik": "- Akşam yorgun."})
    assert "'# Ruh Hali:' altına" in sonuc and "yedeklendi" in sonuc
    assert dosya.read_text(encoding="utf-8").startswith("# Ne Yaptım:\n- Sabah ders.\n\n# Ruh Hali:\n- İyi.\n- Akşam yorgun.\n\n")
    assert [f.read_text(encoding="utf-8") for f in (kasa.yedekler / "dosyalar").iterdir()] == [GUNLUK]
    with pytest.raises(AracHatasi):
        tanim.calistir(b, {"yol": str(dosya), "mod": "baslik", "icerik": "x"})
    # birkaç başlığa tek çağrıda: tek yazma, tek yedek
    sonuc = tanim.calistir(b, {"yol": str(dosya), "mod": "baslik", "icerik": "", "ekler": [
        {"baslik": "# Ne Yaptım:", "icerik": "- Yürüdüm."}, {"baslik": "Etiketler", "icerik": "#konu/yuruyus"}]})
    assert "'# Ne Yaptım:' altına, 'Etiketler' altına" in sonuc
    metin = dosya.read_text(encoding="utf-8")
    assert "- Sabah ders.\n- Yürüdüm.\n" in metin and metin.endswith("#konu/ders\n#konu/yuruyus\n")
    assert len(list((kasa.yedekler / "dosyalar").iterdir())) <= 2
    with pytest.raises(AracHatasi):
        tanim.calistir(b, {"yol": str(dosya), "mod": "baslik", "icerik": "", "ekler": [{"baslik": "# A", "icerik": ""}]})
    asyncio.run(ork.kapat())


def test_sistem_promptunda_arac_adimlari_notu(kasa):
    ork = Orkestrator(kasa, saglayici_uret=lambda t, a, k: _Sahte())
    araclar = ork.araclar(ork.sohbet_saglayicisi())
    sistem = ork.sistem(araclar)
    assert "## Araç adımları" in sistem and "Bağımsız çağrıları aynı adımda" in sistem and "`ekle`/`baslik`" in sistem
    assert "## Araç adımları" not in ork.sistem(())   # araçsız sağlayıcıda yok
    assert "`ekle`/`baslik`" not in ork.sistem(("hafizada_ara",))  # dosya_yaz yoksa dosya satırı yok
    asyncio.run(ork.kapat())
