"""v0.24: Excel ve Word modlarına yazma: oluşturma, yazma, yedek, biçim/makro koruma, riskli içerik, kilit, izinler.

Testler gerçek dosya yazar ve hem modun okuma araçlarıyla hem de doğrudan openpyxl/python-docx ile geri okur.
"""

import base64
import hashlib
import io
import os
import zipfile

import pytest

from tavren.araclar import kayit
from tavren.araclar.kayit import calistir_denetimli
from tavren.araclar.mcp_sunucu import baglam_kur
from tavren.cekirdek import kisitlama
from tavren.cekirdek.ayarlar import Ayarlar
from tavren.cekirdek.kasa import Kasa

openpyxl = pytest.importorskip("openpyxl")
docx = pytest.importorskip("docx")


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


def ozet(yol) -> str:
    return hashlib.sha256(yol.read_bytes()).hexdigest()


def yedekler(kasa) -> list[str]:
    k = kasa.yedekler / "dosyalar"
    return sorted(x.name for x in k.iterdir()) if k.is_dir() else []


def xlsm_yap(kaynak, hedef, vba=b"SAHTE_VBA_PROJESI_123"):
    """Bir .xlsx'i makro içeren .xlsm'e çevirir (gerçek VBA yerine sahte ikili; korunup korunmadığı denetlenir)."""
    with zipfile.ZipFile(kaynak) as z, zipfile.ZipFile(hedef, "w", zipfile.ZIP_DEFLATED) as out:
        for k in z.infolist():
            veri = z.read(k.filename)
            if k.filename == "[Content_Types].xml":
                s = veri.decode().replace("spreadsheetml.sheet.main+xml", "PLACEHOLDER")
                s = s.replace("application/vnd.openxmlformats-officedocument.PLACEHOLDER",
                              "application/vnd.ms-excel.sheet.macroEnabled.main+xml")
                s = s.replace("<Default ", '<Default Extension="bin" ContentType="application/vnd.ms-office.vbaProject"/><Default ', 1)
                veri = s.encode()
            if k.filename == "xl/_rels/workbook.xml.rels":
                veri = veri.decode().replace("</Relationships>", '<Relationship Id="rIdVBA" Type="http://schemas.'
                                             'microsoft.com/office/2006/relationships/vbaProject" Target="vbaProject.bin"/>'
                                             "</Relationships>").encode()
            out.writestr(k.filename, veri)
        out.writestr("xl/vbaProject.bin", vba)


PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


# ------------------------------------------------------------------ Excel
def test_excel_olustur_yaz_geri_oku(kasa, b):
    metin, hata = calistir(b, "excel_olustur", yol="Asistan_Alani/Butce/yeni.xlsx", sayfalar=["Gider", "Gelir"],
                           degerler=[["Kalem", "Tutar"], ["Kira", 1000], ["Fatura", 250.5]])
    assert not hata, metin
    yol = kasa.asistan_alani / "Butce" / "yeni.xlsx"
    assert yol.is_file() and yedekler(kasa) == []  # yeni dosyada yedek yok
    assert calistir(b, "excel_olustur", yol="Asistan_Alani/Butce/yeni.xlsx")[1]  # varsa yazmaz

    metin, hata = calistir(b, "excel_yaz", yol="Asistan_Alani/Butce/yeni.xlsx", islem="hucre", hucre="A4",
                           degerler=[["Toplam", "=SUM(B2:B3)"]])
    assert not hata and "Gider!A4:B5" not in metin and "Gider!A4:B4 (2 hücre)" in metin, metin
    assert len(yedekler(kasa)) == 1  # Asistan_Alani içindeki var olan Office dosyası da yedeklenir
    calistir(b, "excel_yaz", yol="Asistan_Alani/Butce/yeni.xlsx", islem="satir_ekle", degerler=["Not", True])
    calistir(b, "excel_yaz", yol="Asistan_Alani/Butce/yeni.xlsx", islem="satir_ekle", sayfa="Gelir",
             degerler=[["Maaş", 5000]])
    metin, hata = calistir(b, "excel_yaz", yol="Asistan_Alani/Butce/yeni.xlsx", islem="sayfa_ekle", sayfa="Özet",
                           degerler=[["=Gider!B4"]])
    assert not hata, metin
    assert calistir(b, "excel_yaz", yol="Asistan_Alani/Butce/yeni.xlsx", islem="sayfa_ekle", sayfa="özet")[1]
    assert calistir(b, "excel_yaz", yol="Asistan_Alani/Butce/yeni.xlsx", islem="sayfa_ekle", sayfa="a/b")[1]
    assert calistir(b, "excel_yaz", yol="Asistan_Alani/Butce/yeni.xlsx", islem="hucre", hucre="X",
                    degerler=[[1]])[1]
    assert len(yedekler(kasa)) == 4

    # modun kendi okuma araçlarıyla geri oku
    metin, _ = calistir(b, "excel_oku", yol="Asistan_Alani/Butce/yeni.xlsx")
    assert "2\tKira\t1000" in metin and "3\tFatura\t250.5" in metin and "5\tNot\tDOĞRU" in metin
    assert "4\tToplam\t[formül, kayıtlı değer yok: =SUM(B2:B3)]" in metin
    assert "Gelir" in calistir(b, "excel_sayfalar", yol="Asistan_Alani/Butce/yeni.xlsx")[0]
    # doğrudan openpyxl ile
    wb = openpyxl.load_workbook(yol)
    assert wb.sheetnames == ["Gider", "Gelir", "Özet"] and wb["Gelir"]["A1"].value == "Maaş"
    assert wb["Gider"]["B4"].value == "=SUM(B2:B3)" and wb["Özet"]["A1"].value == "=Gider!B4"
    assert wb.calculation.fullCalcOnLoad  # Excel açınca hesaplar
    assert not list(yol.parent.glob(".*asistan_yazim*"))  # geçici dosya kalmaz


def test_excel_bicim_korunur_disarida_yedek(kasa, b, tmp_path):
    from openpyxl.comments import Comment
    from openpyxl.styles import Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation
    dis = tmp_path / "Disari"
    dis.mkdir()
    Ayarlar(kasa).ayarla("dosyalar.yazma_klasorleri", str(dis))
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A1"], ws["B1"] = "Başlık", 0.25
    ws["A1"].font = Font(bold=True, color="FF0000")
    ws["A1"].fill = PatternFill("solid", fgColor="FFFF00")
    ws["B1"].number_format = "0.00%"
    ws.merge_cells("C1:E1")
    ws.column_dimensions["A"].width = 33
    ws.freeze_panes = "A2"
    dv = DataValidation(type="list", formula1='"Evet,Hayır"')
    ws.add_data_validation(dv)
    dv.add("F2")
    ws["A3"].comment = Comment("not", "kullanıcı")
    yol = dis / "bicimli.xlsx"
    wb.save(yol)
    metin, hata = calistir(b, "excel_yaz", yol=str(yol), hucre="B5", degerler=7)
    assert not hata and "yedeklendi" in metin, metin
    assert yedekler(kasa) and ozet(kasa.yedekler / "dosyalar" / yedekler(kasa)[0]) != ozet(yol)
    w = openpyxl.load_workbook(yol)
    s = w.active
    assert s["B5"].value == 7 and s["A1"].font.b and s["A1"].font.color.rgb.endswith("FF0000")
    assert s["A1"].fill.fgColor.rgb.endswith("FFFF00") and s["B1"].number_format == "0.00%"
    assert "C1:E1" in str(s.merged_cells) and s.column_dimensions["A"].width == 33 and s.freeze_panes == "A2"
    assert s.data_validations.dataValidation and s["A3"].comment.text == "not"


def test_xlsm_makro_korunur(kasa, b):
    kaynak = kasa.asistan_alani / "k.xlsx"
    openpyxl.Workbook().save(kaynak)
    yol = kasa.asistan_alani / "makrolu.xlsm"
    xlsm_yap(kaynak, yol)
    metin, hata = calistir(b, "excel_yaz", yol="Asistan_Alani/makrolu.xlsm", hucre="A1", degerler="merhaba")
    assert not hata and "Makro korundu" in metin, metin
    with zipfile.ZipFile(yol) as z:
        assert z.read("xl/vbaProject.bin") == b"SAHTE_VBA_PROJESI_123"
        assert b"macroEnabled.main+xml" in z.read("[Content_Types].xml")
    assert "merhaba" in calistir(b, "excel_oku", yol="Asistan_Alani/makrolu.xlsm")[0]
    assert calistir(b, "excel_olustur", yol="Asistan_Alani/yeni.xlsm")[1]  # makrolu yeni dosya oluşturulmaz


def test_riskli_icerik_reddedilir_ya_da_uyarilir(kasa, b):
    from openpyxl.chart import BarChart, Reference
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["a", 1])
    ws.append(["b", 2])
    grafik = BarChart()
    grafik.add_data(Reference(ws, min_col=2, min_row=1, max_row=2))
    ws.add_chart(grafik, "D2")
    yol = kasa.asistan_alani / "grafikli.xlsx"
    wb.save(yol)
    once = ozet(yol)
    metin, hata = calistir(b, "excel_yaz", yol="Asistan_Alani/grafikli.xlsx", hucre="A5", degerler=1)
    assert hata and "grafik" in metin and "kayip_kabul" in metin and ozet(yol) == once and not yedekler(kasa)
    metin, hata = calistir(b, "excel_yaz", yol="Asistan_Alani/grafikli.xlsx", hucre="A5", degerler=1, kayip_kabul=True)
    assert not hata and "Uyarı:" in metin and "grafik" in metin.split("Uyarı:")[1] and yedekler(kasa)


def test_kilitli_dosya(kasa, b, monkeypatch):
    yol = kasa.asistan_alani / "acik.xlsx"
    openpyxl.Workbook().save(yol)
    (kasa.asistan_alani / "~$acik.xlsx").write_bytes(b"x")
    metin, hata = calistir(b, "excel_yaz", yol="Asistan_Alani/acik.xlsx", hucre="A1", degerler=1)
    assert hata and "açık görünüyor" in metin and not yedekler(kasa)
    (kasa.asistan_alani / "~$acik.xlsx").unlink()

    once = ozet(yol)
    gercek = os.replace

    def kilitli(kaynak, hedef):
        if str(hedef).endswith("acik.xlsx"):
            raise PermissionError(13, "kullanımda")
        return gercek(kaynak, hedef)
    monkeypatch.setattr(os, "replace", kilitli)
    metin, hata = calistir(b, "excel_yaz", yol="Asistan_Alani/acik.xlsx", hucre="A1", degerler=1)
    assert hata and "açık görünüyor" in metin and ozet(yol) == once
    assert not list(kasa.asistan_alani.glob(".*asistan_yazim*"))


def test_yazma_izinleri_ve_kisitli_mod(kasa, b, tmp_path):
    openpyxl.Workbook().save(kasa.alan / "kullanici.xlsx")
    docx.Document().save(kasa.alan / "kullanici.docx")
    metin, hata = calistir(b, "excel_yaz", yol="Alan/kullanici.xlsx", hucre="A1", degerler=1)
    assert hata and "yazma yetkim yok" in metin
    assert "yazma yetkim yok" in calistir(b, "word_yaz", yol="Alan/kullanici.docx", ogeler=["x"])[0]
    assert "yazma yetkim yok" in calistir(b, "excel_olustur", yol="Alan/yeni.xlsx")[0]
    assert calistir(b, "word_olustur", yol="Sistem/x.docx")[1]

    Ayarlar(kasa).ayarla("izinler.dosya_yaz", "onay")  # onay kanalı yok -> reddedilir (dosya_yaz ile aynı)
    metin, hata = calistir(b, "excel_olustur", yol="Asistan_Alani/o.xlsx")
    assert hata and "onay vermedi" in metin and not (kasa.asistan_alani / "o.xlsx").exists()
    Ayarlar(kasa).ayarla("izinler.dosya_yaz", "kapali")
    assert "kapatılmış" in calistir(b, "word_olustur", yol="Asistan_Alani/o.docx")[0]
    Ayarlar(kasa).ayarla("izinler.dosya_yaz", "serbest")

    dis = tmp_path / "Dis"
    dis.mkdir()
    Ayarlar(kasa).ayarla("dosyalar.yazma_klasorleri", str(dis))
    assert not calistir(b, "word_olustur", yol=str(dis / "a.docx"))[1]
    kisitlama.dosya(kasa.kok).write_text(kisitlama.ORNEK, encoding="utf-8")  # dis_yazma = false
    metin, hata = calistir(b, "word_olustur", yol=str(dis / "b.docx"))
    assert hata and "yazma yetkim yok" in metin and not (dis / "b.docx").exists()
    assert not calistir(b, "word_olustur", yol="Asistan_Alani/kisitli.docx")[1]


# ------------------------------------------------------------------ Word
def test_word_olustur_ekle_degistir_geri_oku(kasa, b):
    metin, hata = calistir(b, "word_olustur", yol="Asistan_Alani/rapor.docx", baslik="Rapor", ogeler=[
        {"tur": "baslik", "metin": "Giriş", "duzey": 1}, "Ankara toplantısı yapıldı.",
        {"tur": "madde", "metin": "ilk madde"}, {"tur": "tablo", "satirlar": [["Kalem", "Tutar"], ["Kira", 1000]]}])
    assert not hata, metin
    yol = kasa.asistan_alani / "rapor.docx"
    assert calistir(b, "word_olustur", yol="Asistan_Alani/rapor.docx")[1]

    metin, hata = calistir(b, "word_yaz", yol="Asistan_Alani/rapor.docx", ogeler=[{"tur": "baslik", "metin": "Sonuç",
                                                                                    "duzey": 2}, "Bitti."])
    assert not hata and "belge sonuna" in metin and "yedeklendi" in metin
    metin, hata = calistir(b, "word_yaz", yol="Asistan_Alani/rapor.docx", ogeler=["Araya giren paragraf"], sonra=1)
    assert not hata and "parça 1 arkasına" in metin
    calistir(b, "word_yaz", yol="Asistan_Alani/rapor.docx", ogeler=["En baştaki not"], sonra=0)
    assert calistir(b, "word_yaz", yol="Asistan_Alani/rapor.docx", ogeler=["x"], sonra=99)[1]
    assert calistir(b, "word_yaz", yol="Asistan_Alani/rapor.docx", ogeler=[{"tur": "tablo"}])[1]

    metin, hata = calistir(b, "word_yaz", yol="Asistan_Alani/rapor.docx", islem="degistir", bul="Ankara",
                           yeni="İzmir")
    assert not hata and "1 yerde" in metin, metin
    assert "bulunamadı" in calistir(b, "word_yaz", yol="Asistan_Alani/rapor.docx", islem="degistir", bul="ankara",
                                    yeni="x")[0]  # birebir

    metin, _ = calistir(b, "word_oku", yol="Asistan_Alani/rapor.docx")
    sira = ["En baştaki not", "# Giriş", "Araya giren paragraf", "İzmir toplantısı", "- ilk madde",
            "| Kalem | Tutar |", "| Kira | 1000 |", "## Sonuç", "Bitti."]
    konumlar = [metin.find(s) for s in sira]
    assert all(k >= 0 for k in konumlar) and konumlar == sorted(konumlar), metin
    belge = docx.Document(str(yol))
    assert belge.core_properties.title == "Rapor" and belge.paragraphs[1].style.name == "Heading 1"
    assert belge.tables[0].cell(1, 1).text == "1000"


def test_word_degistir_bicim_resim_izlenen(kasa, b):
    from docx.shared import Inches
    d = docx.Document()
    p = d.add_paragraph()
    p.add_run("Toplantı ")
    kalin = p.add_run("Ankara")
    kalin.bold = True
    p.add_run(" şubesinde. Ankara yine.")
    p2 = d.add_paragraph()
    p2.add_run("Yarı").italic = True
    p2.add_run("m kalan iş")
    d.add_picture(io.BytesIO(PNG), width=Inches(0.5))
    d.sections[0].header.paragraphs[0].text = "Üst bilgi"
    yol = kasa.asistan_alani / "bicim.docx"
    d.save(str(yol))

    metin, hata = calistir(b, "word_yaz", yol="Asistan_Alani/bicim.docx", islem="degistir", bul="Ankara", yeni="Bursa")
    assert hata and "2 yerde" in metin and "tumu=true" in metin
    metin, hata = calistir(b, "word_yaz", yol="Asistan_Alani/bicim.docx", islem="degistir", bul="Ankara",
                           yeni="Bursa", tumu=True)
    assert not hata and "2 yerde" in metin and "ilk parçanın biçimini" not in metin
    metin, hata = calistir(b, "word_yaz", yol="Asistan_Alani/bicim.docx", islem="degistir", bul="Yarım", yeni="Bitmemiş")
    assert not hata and "ilk parçanın biçimini" in metin
    belge = docx.Document(str(yol))
    runs = belge.paragraphs[0].runs
    assert [r.text for r in runs] == ["Toplantı ", "Bursa", " şubesinde. Bursa yine."] and runs[1].bold
    assert belge.paragraphs[1].text == "Bitmemiş kalan iş" and belge.paragraphs[1].runs[0].italic
    assert belge.inline_shapes and len(belge.inline_shapes) == 1  # resim korundu
    assert belge.sections[0].header.paragraphs[0].text == "Üst bilgi"
    with zipfile.ZipFile(yol) as z:
        assert any(n.startswith("word/media/") for n in z.namelist())

    # izlenen değişiklik varsa reddedilir
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls
    belge.paragraphs[0]._p.append(parse_xml(f'<w:ins {nsdecls("w")} w:id="1" w:author="a"><w:r><w:t>ek</w:t></w:r></w:ins>'))
    belge.save(str(yol))
    once = ozet(yol)
    metin, hata = calistir(b, "word_yaz", yol="Asistan_Alani/bicim.docx", islem="degistir", bul="Bursa", yeni="x",
                           tumu=True)
    assert hata and "izlenen değişiklikler" in metin and ozet(yol) == once
    # ekleme izlenen değişikliklere dokunmaz; izinli
    assert not calistir(b, "word_yaz", yol="Asistan_Alani/bicim.docx", ogeler=["son"])[1]
