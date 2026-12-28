"""v0.23: yerleşik Excel ve Word okuma modları: keşif, varsayılan kapalı, skill, okuma/arama/sınırlar, güvenlik."""

import io
import re
import zipfile
from datetime import datetime

import pytest

from test_panel import Sahte
from tavren import modlar
from tavren.araclar import islem_gunlugu, kayit
from tavren.araclar.kayit import calistir_denetimli
from tavren.araclar.mcp_sunucu import baglam_kur
from tavren.cekirdek import kisitlama
from tavren.cekirdek.ayarlar import SEMA, Ayarlar
from tavren.cekirdek.kasa import Kasa
from tavren.cekirdek.orkestrator import Orkestrator


@pytest.fixture
def kasa(tmp_path):
    return Kasa.olustur(tmp_path / "K")


@pytest.fixture
def b(kasa):
    baglam = baglam_kur(kasa)
    yield baglam
    baglam.arama.db.close()


def calistir(b, ad, **girdi):
    return calistir_denetimli(kayit.bul(ad), b, girdi)


def zip_degistir(yol, ad: str, donustur) -> None:
    """Zip içindeki bir kaydın metnini değiştirir (openpyxl/python-docx'in yazamadığı durumlar için)."""
    eski = yol.read_bytes()
    with zipfile.ZipFile(io.BytesIO(eski)) as z:
        kayitlar = [(k, z.read(k.filename)) for k in z.infolist()]
    with zipfile.ZipFile(yol, "w", zipfile.ZIP_DEFLATED) as z:
        for k, veri in kayitlar:
            if k.filename == ad:
                veri = donustur(veri.decode("utf-8")).encode("utf-8")
            z.writestr(k.filename, veri)


# ------------------------------------------------------------------ keşif / varsayılan / skill
def test_modlar_kesfedilir_varsayilan_kapali_skill(kasa):
    ex, wd = modlar.bul("excel"), modlar.bul("word")
    assert ex and wd and ex.kaynak == wd.kaynak == "yerlesik"
    assert not ex.onay_gerekli and not wd.onay_gerekli and ex.onayli and wd.onayli  # PDF modu gibi
    assert [x.modul for x in ex.bagimliliklar] == ["openpyxl"] and [x.modul for x in wd.bagimliliklar] == ["docx"]
    assert SEMA["modlar.acik"].varsayilan == "pdf"  # kendiliğinden açılmaz
    assert SEMA["mod_excel.azami_satir"].sekme == "Modlar" and SEMA["mod_word.azami_acik_mb"].varsayilan == 200
    ay = Ayarlar(kasa)
    assert not modlar.kullanilabilir_mi(ay, "excel") and "excel" not in modlar.skill_dosyalari(ay)
    araclar = {t.ad: t.mod for t in kayit.tumu() if t.mod in ("excel", "word")}
    okuma = {"excel_sayfalar", "excel_oku", "excel_ara", "word_basliklar", "word_oku", "word_ara"}
    yazma = {"excel_olustur", "excel_yaz", "word_olustur", "word_yaz"}  # v0.24 (tests/test_ofis_yazma.py)
    assert set(araclar) == okuma | yazma and all(araclar[a] == a.split("_")[0] for a in araclar)
    assert all(kayit.bul(a).izin_ayari == "izinler.dosya_oku" and kayit.bul(a).gunlukle for a in okuma)
    assert all(kayit.bul(a).izin_ayari == "izinler.dosya_yaz" and kayit.bul(a).gunlukle for a in yazma)
    ork = Orkestrator(kasa, saglayici_uret=lambda t, a, k: Sahte(arac=True))
    s = Sahte(arac=True)
    assert "excel_oku" not in ork.araclar(s) and "word_oku" not in ork.araclar(s)
    if not (ex.kurulu and wd.kurulu):
        pytest.skip("openpyxl / python-docx kurulu değil")
    modlar.ayarla(ay, "excel", True)
    modlar.ayarla(ay, "word", True)
    ork.ayarlar = Ayarlar(kasa)
    assert "excel_oku" in ork.araclar(s) and "word_ara" in ork.araclar(s)
    skiller = modlar.skill_dosyalari(Ayarlar(kasa))
    assert skiller["excel"][1].ad == "excel" and skiller["word"][1].ad == "word"
    modlar.ayarla(ay, "word", False)
    assert "word" not in modlar.skill_dosyalari(Ayarlar(kasa)) and "excel" in modlar.skill_dosyalari(Ayarlar(kasa))


# ------------------------------------------------------------------ Excel
def excel_yap(yol, satir_sayisi: int = 0):
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Satış"
    ws.append(["Ad", "Tutar", "Tarih"])
    ws.append(["Elma", 3, datetime(2026, 1, 2)])
    ws["B3"] = "=B2*2"            # kayıtlı değer yok
    ws["B4"] = "=B2+1"            # kayıtlı değeri aşağıda XML'e eklenir
    ws["A6"] = "İstanbul şubesi"
    ws["D6"] = 1.5
    for i in range(satir_sayisi):
        ws.cell(row=10 + i, column=1, value=f"satır{i}")
    gizli = wb.create_sheet("Gizli")
    gizli.sheet_state = "hidden"
    gizli["A1"] = "saklı istanbul"
    wb.save(yol)
    zip_degistir(yol, "xl/worksheets/sheet1.xml",
                 lambda x: re.sub(r'(<c r="B4"[^>]*>)<f>B2\+1</f><v\s*/?>(</v>)?', r"\1<f>B2+1</f><v>4</v>", x))


def test_excel_oku_formul_aralik_ara(kasa, b):
    yol = kasa.alan / "tablo.xlsx"
    excel_yap(yol, satir_sayisi=30)
    metin, hata = calistir(b, "excel_sayfalar", yol="Alan/tablo.xlsx")
    assert not hata and "2 sayfa" in metin and "1. Satış" in metin and "2. Gizli" in metin and "gizli" in metin

    metin, hata = calistir(b, "excel_oku", yol="Alan/tablo.xlsx", satirlar="1-6")
    assert not hata, metin
    assert "satır\tA\tB\tC\tD" in metin and "1\tAd\tTutar\tTarih" in metin and "2\tElma\t3\t2026-01-02" in metin
    assert "3\t\t[formül, kayıtlı değer yok: =B2*2]" in metin and "4\t\t4" in metin
    assert "1 formül hücresinin dosyada kayıtlı değeri yok" in metin
    assert "\n5\t" not in metin and "6\tİstanbul şubesi\t\t\t1.5" in metin  # boş satır atlanır

    metin, _ = calistir(b, "excel_oku", yol="Alan/tablo.xlsx", sayfa="2")
    assert "saklı istanbul" in metin
    metin, _ = calistir(b, "excel_oku", yol="Alan/tablo.xlsx", satirlar="2", sutunlar="A")
    assert "satır\tA\n2\tElma" in metin and "Tutar" not in metin and "3\t" not in metin.split("\n", 2)[2]

    Ayarlar(kasa).ayarla("mod_excel.azami_satir", 10)
    metin, _ = calistir(b, "excel_oku", yol="Alan/tablo.xlsx")
    assert "satır 1-10" in metin and "satirlar='11-39'" in metin and "satır1\t" not in metin
    metin, _ = calistir(b, "excel_oku", yol="Alan/tablo.xlsx", satirlar="38-")
    assert "38\tsatır28" in metin and "39\tsatır29" in metin and "sınıra" not in metin
    Ayarlar(kasa).ayarla("mod_excel.azami_satir", 200)
    Ayarlar(kasa).ayarla("mod_excel.azami_karakter", 2000)
    yol2 = kasa.alan / "genis.xlsx"
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    for i in range(1, 40):
        wb.active.cell(row=i, column=1, value="x" * 100)
    wb.save(yol2)
    metin, _ = calistir(b, "excel_oku", yol="Alan/genis.xlsx")
    assert "sınıra gelindi, devamı için satirlar='" in metin and len(metin) < 2600

    metin, hata = calistir(b, "excel_ara", yol="Alan/tablo.xlsx", metin="istanbul")
    assert not hata and "Satış!A6: İstanbul şubesi" in metin and "Gizli!A1" in metin
    metin, _ = calistir(b, "excel_ara", yol="Alan/tablo.xlsx", metin="istanbul", sayfa="Satış")
    assert "Gizli" not in metin
    assert "bulunamadı" in calistir(b, "excel_ara", yol="Alan/tablo.xlsx", metin="yokboyle")[0]

    # .xlsm de okunur (makro yüklenmez)
    (kasa.alan / "makrolu.xlsm").write_bytes(yol.read_bytes())
    metin, hata = calistir(b, "excel_sayfalar", yol="Alan/makrolu.xlsm")
    assert not hata and "makrolar okunmaz" in metin

    for girdi in ({"yol": "Alan/tablo.xlsx", "sayfa": "Yok"}, {"yol": "Alan/tablo.xlsx", "satirlar": "x"},
                  {"yol": "Alan/tablo.xlsx", "satirlar": "5-2"}, {"yol": "Alan/tablo.xlsx", "sutunlar": "1-2"},
                  {"yol": "Alan/yok.xlsx"}, {"yol": "../disari.xlsx"}, {"yol": "Sistem/asistan.db"}):
        metin, hata = calistir(b, "excel_oku", **girdi)
        assert hata, girdi
    durumlar = [i.arac for i in islem_gunlugu.liste(b.arama.db, 200)]
    assert "excel_oku" in durumlar and "excel_ara" in durumlar and "excel_sayfalar" in durumlar


# ------------------------------------------------------------------ Word
def word_yap(yol, uzun_paragraf: int = 0, tablo_satir: int = 3):
    docx = pytest.importorskip("docx")
    d = docx.Document()
    d.core_properties.title = "Rapor"
    d.add_heading("Giriş", level=1)
    d.add_paragraph("Bu belge Ankara toplantısını anlatır.")
    d.add_paragraph("")
    d.add_paragraph("birinci madde", style="List Bullet")
    d.add_heading("Bütçe", level=2)
    t = d.add_table(rows=tablo_satir, cols=3)
    t.cell(0, 0).text, t.cell(0, 1).text, t.cell(0, 2).text = "Kalem", "Tutar", "Not"
    for i in range(1, tablo_satir):
        t.cell(i, 0).text, t.cell(i, 1).text = f"kalem{i}", str(i * 10)
    t.cell(1, 2).merge(t.cell(2, 2)).text = "İzmir ofisi"
    for i in range(uzun_paragraf):
        d.add_paragraph(f"P{i} " + "y" * 900)
    d.add_paragraph("Son söz.")
    d.save(yol)


def test_word_oku_basliklar_ara(kasa, b):
    word_yap(kasa.alan / "rapor.docx")
    metin, hata = calistir(b, "word_basliklar", yol="Alan/rapor.docx")
    assert not hata, metin
    assert "6 parça" in metin and "başlık: Rapor" in metin and "[1] Giriş" in metin and "  [4] Bütçe" in metin
    assert "[5] (tablo 1, 3 satır)" in metin

    metin, hata = calistir(b, "word_oku", yol="Alan/rapor.docx")
    assert not hata and "parça 1-6" in metin and "sınıra" not in metin
    assert "[1] # Giriş" in metin and "[3] - birinci madde" in metin and "[4] ## Bütçe" in metin
    assert "[5] (tablo 1)\n| Kalem | Tutar | Not |\n| kalem1 | 10 | İzmir ofisi |" in metin
    assert metin.count("İzmir ofisi") == 2  # birleştirilmiş hücre satır başına bir kez
    metin, _ = calistir(b, "word_oku", yol="Alan/rapor.docx", baslangic=2, bitis=3)
    assert "parça 2-3" in metin and "Ankara" in metin and "Giriş" not in metin.split("\n", 1)[1]

    metin, hata = calistir(b, "word_ara", yol="Alan/rapor.docx", metin="izmir")
    assert not hata and "parça 5 (tablo 1) (2 kez)" in metin
    assert "parça 2 (1 kez)" in calistir(b, "word_ara", yol="Alan/rapor.docx", metin="ankara")[0]
    assert "bulunamadı" in calistir(b, "word_ara", yol="Alan/rapor.docx", metin="yokboyle")[0]

    word_yap(kasa.alan / "uzun.docx", uzun_paragraf=6, tablo_satir=90)
    Ayarlar(kasa).ayarla("mod_word.azami_karakter", 2000)
    metin, _ = calistir(b, "word_oku", yol="Alan/uzun.docx", baslangic=8)
    assert "sınıra gelindi, devamı için baslangic=" in metin and len(metin) < 2600
    metin, _ = calistir(b, "word_basliklar", yol="Alan/uzun.docx")
    assert "(tablo 1, 90 satır)" in metin and "tablo 1, satır" not in metin
    metin, _ = calistir(b, "word_oku", yol="Alan/uzun.docx", baslangic=6, bitis=6)
    assert "(tablo 1, satır 41-80 / 90)" in metin

    for girdi in ({"yol": "Alan/rapor.docx", "baslangic": 99}, {"yol": "Alan/rapor.docx", "baslangic": "x"},
                  {"yol": "Alan/yok.docx"}, {"yol": "Ayarlar/ayarlar.toml"}):
        assert calistir(b, "word_oku", **girdi)[1], girdi
    Ayarlar(kasa).ayarla("izinler.dosya_oku", "kapali")
    metin, hata = calistir(b, "word_oku", yol="Alan/rapor.docx")
    assert hata and "kapatılmış" in metin


# ------------------------------------------------------------------ güvenlik
def test_guvenlik_denetimleri(kasa, b):
    pytest.importorskip("openpyxl")
    pytest.importorskip("docx")
    (kasa.alan / "eski.xls").write_bytes(b"\xd0\xcf\x11\xe0" + b"\0" * 100)
    metin, hata = calistir(b, "excel_oku", yol="Alan/eski.xls")
    assert hata and ".xlsx olarak kaydedip" in metin
    (kasa.alan / "eski.doc").write_bytes(b"\xd0\xcf\x11\xe0")
    assert ".docx olarak" in calistir(b, "word_oku", yol="Alan/eski.doc")[0]
    (kasa.alan / "metin.txt").write_text("x", encoding="utf-8")
    assert "yalnızca .docx" in calistir(b, "word_oku", yol="Alan/metin.txt")[0]

    # uzantı docx ama içerik değil (ya da parola korumalı OLE dosyası)
    (kasa.alan / "sahte.docx").write_bytes(b"\xd0\xcf\x11\xe0 parola korumali")
    metin, hata = calistir(b, "word_oku", yol="Alan/sahte.docx")
    assert hata and "uyuşmuyor" in metin
    (kasa.alan / "bozuk.xlsx").write_bytes(b"PK\x03\x04bozuk")
    metin, hata = calistir(b, "excel_oku", yol="Alan/bozuk.xlsx")
    assert hata and "zip yapısı bozuk" in metin

    # zip bombası: açılınca sınırdan büyük
    with zipfile.ZipFile(kasa.alan / "bomba.xlsx", "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("xl/sifir.bin", b"\0" * (11 * 1024 * 1024))
    assert (kasa.alan / "bomba.xlsx").stat().st_size < 100_000
    Ayarlar(kasa).ayarla("mod_excel.azami_acik_mb", 10)
    metin, hata = calistir(b, "excel_sayfalar", yol="Alan/bomba.xlsx")
    assert hata and "zip bombası" in metin

    # dosya boyutu sınırı
    Ayarlar(kasa).ayarla("mod_word.azami_mb", 1)
    (kasa.alan / "buyuk.docx").write_bytes(b"PK\x03\x04" + b"\0" * (1024 * 1024 + 10))
    metin, hata = calistir(b, "word_oku", yol="Alan/buyuk.docx")
    assert hata and "çok büyük" in metin
    Ayarlar(kasa).ayarla("mod_word.azami_mb", 20)

    # DTD / entity (billion laughs, XXE) reddedilir
    word_yap(kasa.alan / "dtd.docx")
    zip_degistir(kasa.alan / "dtd.docx", "word/document.xml",
                 lambda x: x.replace("?>", '?><!DOCTYPE w [<!ENTITY a "aaaaaaaaaa">]>', 1))
    metin, hata = calistir(b, "word_oku", yol="Alan/dtd.docx")
    assert hata and "DOCTYPE" in metin

    # çok fazla zip kaydı
    with zipfile.ZipFile(kasa.alan / "kalabalik.docx", "w") as z:
        for i in range(5001):
            z.writestr(f"p{i}", b"")
    assert "çok fazla parça" in calistir(b, "word_oku", yol="Alan/kalabalik.docx")[0]
    assert any(i.arac == "word_oku" for i in islem_gunlugu.liste(b.arama.db, 200))  # reddedilenler de günlükte


def test_kisitli_modda_ayni_politika(kasa, b):
    pytest.importorskip("openpyxl")
    pytest.importorskip("docx")
    excel_yap(kasa.alan / "t.xlsx")
    excel_yap(kasa.asistan_alani / "t.xlsx")
    word_yap(kasa.alan / "r.docx")
    kisitlama.dosya(kasa.kok).write_text(kisitlama.ORNEK.replace("alan_okuma = true", "alan_okuma = false"),
                                         encoding="utf-8")
    metin, hata = calistir(b, "excel_oku", yol="Alan/t.xlsx")
    assert hata and "okuma yetkim yok" in metin
    assert calistir(b, "word_oku", yol="Alan/r.docx")[1]
    metin, hata = calistir(b, "excel_oku", yol="Asistan_Alani/t.xlsx")
    assert not hata and "Elma" in metin
