"""Toplu araç çağrısı: her öğe tekli çağrının izin/onay/günlük/yedek yolundan geçer."""

from datetime import datetime, timezone

import pytest

from tavren.araclar import islem_gunlugu, kayit
from tavren.araclar.kayit import GorselSonuc, calistir_denetimli
from tavren.araclar.mcp_sunucu import Sunucu, baglam_kur
from tavren.cekirdek.ayarlar import Ayarlar
from tavren.cekirdek.kasa import Kasa
from tavren.saglayicilar.claude_cli import _arac_hedefi

Z = datetime(2026, 12, 5, 10, 0, tzinfo=timezone.utc)


@pytest.fixture
def kasa(tmp_path):
    return Kasa.olustur(tmp_path / "K")


@pytest.fixture
def b(kasa):
    baglam = baglam_kur(kasa)
    baglam.saat = lambda: Z
    yield baglam
    baglam.arama.db.close()


def calistir(b, ad, **girdi):
    return calistir_denetimli(kayit.bul(ad), b, girdi)


def gunluk(b, ad):
    return [i for i in islem_gunlugu.liste(b.arama.db, 100) if i.arac == ad]


def notlar(kasa, *adlar):
    (kasa.asistan_alani / "N").mkdir(parents=True, exist_ok=True)
    for ad in adlar:
        (kasa.asistan_alani / "N" / ad).write_text(f"icerik-{ad}", encoding="utf-8")


def test_toplu_okuma_hatalar_ayri_bildirilir_ve_her_oge_gunluge_duser(kasa, b):
    notlar(kasa, "a.md", "c.md")
    metin, hata = calistir(b, "dosya_oku", toplu=[{"yol": "Asistan_Alani/N/a.md"}, {"yol": "Asistan_Alani/N/yok.md"},
                                                  {}, "bozuk", {"yol": "Asistan_Alani/N/c.md"}])
    assert not hata and "5 işlemden 2 tamam, 3 olmadı" in metin
    assert "icerik-a.md" in metin and "icerik-c.md" in metin
    assert "[2/5] HATA" in metin and "Dosya yok" in metin and "eksik alan: yol" in metin and "[4/5] HATA" in metin
    assert len(gunluk(b, "dosya_oku")) == 3  # araca ulaşan her öğe ayrı kayıt


def test_tekli_kullanim_degismedi_ve_bos_liste_tekli_sayilir(kasa, b):
    notlar(kasa, "a.md")
    tek, hata = calistir(b, "dosya_oku", yol="Asistan_Alani/N/a.md")
    assert not hata and "Toplu" not in tek and "icerik-a.md" in tek
    assert calistir(b, "dosya_oku", yol="Asistan_Alani/N/a.md", toplu=[]) == (tek, False)


def test_ortak_alanlar_ve_hepsi_basarisizsa_hata(kasa, b):
    metin, hata = calistir(b, "dosya_yaz", mod="ekle", toplu=[{"yol": "Asistan_Alani/x.md", "icerik": "1"},
                                                              {"yol": "Asistan_Alani/x.md", "icerik": "2"}])
    assert not hata and (kasa.asistan_alani / "x.md").read_text(encoding="utf-8") == "12"
    ayar_dosyasi = kasa.ayarlar / "ayarlar.toml"  # yeni kasada baştan var (arayuz.tasarim)
    once = ayar_dosyasi.read_bytes()
    metin, hata = calistir(b, "dosya_yaz", toplu=[{"yol": "Alan/a.md", "icerik": "x"},
                                                  {"yol": "Ayarlar/ayarlar.toml", "icerik": "x"}])
    assert hata and "0 tamam" in metin and not (kasa.alan / "a.md").exists()
    assert "erişim yok" in metin and ayar_dosyasi.read_bytes() == once


def test_her_oge_ayri_onay_ister_reddedilen_yapilmaz(kasa, b):
    Ayarlar(kasa).ayarla("izinler.dosya_yaz", "onay")
    sorular = []

    def sor(arac, ozet, ayrinti):
        sorular.append(ozet)
        return "b.md" not in ozet, "istemiyorum"

    b.onay_iste = sor
    metin, hata = calistir(b, "dosya_yaz", toplu=[{"yol": f"Asistan_Alani/{x}.md", "icerik": x} for x in "abc"])
    assert not hata and "3 işlemden 2 tamam" in metin and "onay vermedi" in metin
    assert [s[:5] for s in sorular] == ["(1/3)", "(2/3)", "(3/3)"]
    assert [(kasa.asistan_alani / f"{x}.md").exists() for x in "abc"] == [True, False, True]
    assert sorted(i.durum for i in gunluk(b, "dosya_yaz")) == ["onaylandi", "onaylandi", "reddedildi"]


def test_kapali_izin_topluyu_da_durdurur(kasa, b):
    Ayarlar(kasa).ayarla("izinler.dosya_yaz", "kapali")
    metin, hata = calistir(b, "dosya_yaz", toplu=[{"yol": "Asistan_Alani/a.md", "icerik": "x"}])
    assert hata and "kapatılmış" in metin and not (kasa.asistan_alani / "a.md").exists()
    assert [i.durum for i in gunluk(b, "dosya_yaz")] == ["kapali"]


def test_ayni_saniyede_ayni_adli_yedekler_ezilmez(kasa, b, tmp_path):
    disari = tmp_path / "Proje"
    for k in ("bir", "iki"):
        (disari / k).mkdir(parents=True)
        (disari / k / "n.md").write_text(f"eski-{k}", encoding="utf-8")
    Ayarlar(kasa).ayarla("dosyalar.yazma_klasorleri", str(disari))
    metin, hata = calistir(b, "dosya_yaz", icerik="yeni",
                           toplu=[{"yol": str(disari / "bir" / "n.md")}, {"yol": str(disari / "iki" / "n.md")}])
    assert not hata and "2 tamam" in metin
    yedekler = [p.read_text(encoding="utf-8") for p in kasa.yedekler.rglob("*n.md")]
    assert sorted(yedekler) == ["eski-bir", "eski-iki"]


def test_sinirlar(kasa, b):
    notlar(kasa, "a.md", "b.md")
    a = Ayarlar(kasa)
    a.ayarla("araclar.toplu_azami", 2)
    metin, hata = calistir(b, "dosya_yaz", toplu=[{"yol": f"Asistan_Alani/{i}.md", "icerik": "x"} for i in range(3)])
    assert hata and "en fazla 2" in metin and not list(kasa.asistan_alani.glob("?.md"))
    metin, hata = calistir(b, "dosya_oku", toplu="yol")
    assert hata and "liste olmalı" in metin
    (kasa.asistan_alani / "N" / "a.md").write_text("x" * 5000, encoding="utf-8")
    a.ayarla("araclar.toplu_azami_cikti", 2000)
    metin, hata = calistir(b, "dosya_oku", toplu=[{"yol": "Asistan_Alani/N/a.md"}, {"yol": "Asistan_Alani/N/b.md"}])
    assert not hata and len(metin) < 2500 and "kısaltıldı" in metin and "[2-2/2] YAPILMADI" in metin


def test_sure_siniri(kasa, b, monkeypatch):
    saat = iter(range(0, 10_000, 400))
    monkeypatch.setattr(kayit.time, "monotonic", lambda: next(saat))
    metin, _ = calistir(b, "dosya_yaz", toplu=[{"yol": f"Asistan_Alani/{i}.md", "icerik": "x"} for i in range(4)])
    assert "süre sınırı" in metin and not (kasa.asistan_alani / "3.md").exists()


def test_beklenmeyen_hata_digerlerini_yutmaz(b):
    def patla(_b, g):
        if g["n"] == 2:
            raise RuntimeError("bum")
        return f"ok {g['n']}"

    arac = kayit.AracTanimi("deneme", "x", {"type": "object", "properties": {"toplu": kayit.TOPLU}}, patla, "mod",
                            gunlukle=True)
    metin, hata = calistir_denetimli(arac, b, {"toplu": [{"n": 1}, {"n": 2}, {"n": 3}]})
    assert not hata and "ok 1" in metin and "bum" in metin and "ok 3" in metin
    assert sorted(i.durum for i in gunluk(b, "deneme")) == ["hata", "serbest", "serbest"]


def test_gorseller_birlesir(kasa, b):
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40
    for ad in ("a.png", "b.png"):
        (kasa.asistan_alani / ad).write_bytes(png)
    sonuc, hata = calistir(b, "gorsel_oku", toplu=[{"yol": "Asistan_Alani/a.png"}, {"yol": "Asistan_Alani/b.png"}])
    assert not hata and isinstance(sonuc, GorselSonuc) and len(sonuc.gorseller) == 2


def test_hafiza_ve_gorev_toplu(b):
    metin, hata = calistir(b, "hafizaya_kaydet", toplu=[{"metin": "Bir."}, {"metin": "İki."}])
    assert not hata and "2 tamam" in metin
    metin, hata = calistir(b, "gorev_kur", dakika_sonra=30, toplu=[{"metin": "Su iç."}, {"metin": "Kalk."}])
    assert not hata and "2 tamam" in metin


def test_model_semasi_ve_geri_alinamaz_araclar():
    sunulan = {t["name"]: t["inputSchema"] for t in
               Sunucu.isle(type("S", (Sunucu,), {"__init__": lambda s: setattr(s, "araclar", [
                   t for t in kayit.tumu() if t.calistir])})(), {"id": 1, "method": "tools/list"})["result"]["tools"]}
    assert "toplu" in sunulan["dosya_oku"]["properties"] and "required" not in sunulan["dosya_oku"]
    assert kayit.bul("dosya_oku").sema["required"] == ["yol"]  # öğe başına denetim için durur
    assert sunulan["bolumu_oku"]["properties"]["toplu"] == kayit.TOPLU
    for ad in ("komut_calistir", "gorev_iptal", "eksik_sil", "takvim_sil", "ajan_durdur", "oturumu_kapat",
               "mod_yaz", "skill_yaz", "sesli_gonder", "izin_iste"):
        if (t := kayit.bul(ad)) is not None:
            assert not t.toplu_destekli, ad


def test_arac_hedefi_toplu():
    assert _arac_hedefi('{"toplu": [{"yol": "a"}, {"yol": "b"}]}') == "2 işlem"
