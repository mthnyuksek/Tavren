"""Modlar (v0.12): keşif, açma/kapama, bağımlılık denetimi, araçların modele verilmesi, kurulum, PDF modu, panel, CLI."""

import asyncio
import subprocess
from types import SimpleNamespace

import pytest

from test_panel import Panel, Sahte, hesap_bagla
from tavren import modlar
from tavren.araclar import kayit
from tavren.araclar.kayit import calistir_denetimli
from tavren.araclar.mcp_sunucu import baglam_kur
from tavren.cekirdek import yetenekler
from tavren.cekirdek.ayarlar import SEMA, Ayarlar
from tavren.cekirdek.kasa import Kasa
from tavren.cekirdek.orkestrator import Orkestrator
from tavren.istemciler import cli


@pytest.fixture
def kasa(tmp_path):
    return Kasa.olustur(tmp_path / "K")


def pdf_yap(sayfalar: list[str]) -> bytes:
    """Bağımlılıksız, en küçük geçerli PDF: her sayfada tek satır Helvetica yazı."""
    nesneler = ["<< /Type /Catalog /Pages 2 0 R >>", None, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    cocuklar = []
    for metin in sayfalar:
        akis = f"BT /F1 12 Tf 72 720 Td ({metin}) Tj ET".encode()
        nesneler.append(f"<< /Length {len(akis)} >>\nstream\n{akis.decode()}\nendstream")
        icerik_no = len(nesneler)
        nesneler.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {icerik_no} 0 R "
                        "/Resources << /Font << /F1 3 0 R >> >> >>")
        cocuklar.append(f"{len(nesneler)} 0 R")
    nesneler[1] = f"<< /Type /Pages /Kids [{' '.join(cocuklar)}] /Count {len(sayfalar)} >>"
    govde, konumlar = b"%PDF-1.4\n", []
    for i, n in enumerate(nesneler, 1):
        konumlar.append(len(govde))
        govde += f"{i} 0 obj\n{n}\nendobj\n".encode()
    xref = len(govde)
    govde += f"xref\n0 {len(nesneler) + 1}\n0000000000 65535 f \n".encode()
    govde += "".join(f"{k:010d} 00000 n \n" for k in konumlar).encode()
    govde += f"trailer\n<< /Size {len(nesneler) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return govde


def sahte_mod(kok, ad="ornek", bagimlilik="olmayan_modul_xyz", arac=True):
    klasor = kok / ad
    klasor.mkdir(parents=True)
    bag = f'[[bagimlilik]]\npaket = "{bagimlilik}>=1"\nmodul = "{bagimlilik}"\n' if bagimlilik else ""
    (klasor / "mod.toml").write_text(f'ad = "{ad}"\nbaslik = "Örnek"\naciklama = "deneme modu"\n{bag}', encoding="utf-8")
    if arac:
        (klasor / "araclar.py").write_text(
            "from tavren.araclar.kayit import AracTanimi\n"
            f"ARACLAR = (AracTanimi('{ad}_selam', 'Selam verir.', {{'type': 'object', 'properties': {{}}}}, "
            "lambda b, g: 'selam', 'sistem'),)\n", encoding="utf-8")
    return klasor


@pytest.fixture
def ek_kaynak(tmp_path, monkeypatch):
    kok = tmp_path / "modlar"
    kok.mkdir()
    eski = modlar.kaynaklar
    monkeypatch.setattr(modlar, "kaynaklar", lambda: eski() + [(kok, "deneme")])
    return kok


def test_yerlesik_pdf_modu_kesfedilir():
    m = modlar.bul("pdf")
    assert m and m.kaynak == "yerlesik" and m.bagimliliklar[0].modul == "pypdf"
    assert {t.ad: t.mod for t in kayit.tumu() if t.mod == "pdf"} == {"pdf_oku": "pdf", "pdf_ara": "pdf"}
    # onaysız çalışan yerleşik modlar yalnızca bunlar (excel/word: tests/test_ofis_modlari.py)
    assert {t.mod for t in kayit.tumu() if t.mod} == {"pdf", "excel", "word"}
    assert SEMA["mod_pdf.azami_karakter"].sekme == "Modlar" and SEMA["modlar.acik"].varsayilan == "pdf"


def test_tanim_dogrulama(tmp_path):
    k = tmp_path / "Kotu"
    k.mkdir()
    (k / "mod.toml").write_text('ad = "Kotu"', encoding="utf-8")
    with pytest.raises(modlar.ModHatasi):
        modlar.tanim_oku(k, "deneme")
    k2 = tmp_path / "iyi"
    k2.mkdir()
    (k2 / "mod.toml").write_text('ad = "iyi"\n[[bagimlilik]]\npaket = "x; rm -rf /"\nmodul = "x"', encoding="utf-8")
    with pytest.raises(modlar.ModHatasi):
        modlar.tanim_oku(k2, "deneme")


def test_acik_kurulu_olmayan_mod_araci_verilmez(kasa, ek_kaynak):
    sahte_mod(ek_kaynak)
    ay = Ayarlar(kasa)
    ork = Orkestrator(kasa, saglayici_uret=lambda t, a, k: Sahte(arac=True))
    s = Sahte(arac=True)
    assert "ornek_selam" in [t.ad for t in kayit.tumu()]  # yeni klasör önbelleği tazeler
    assert "ornek_selam" not in ork.araclar(s)  # kapalı
    modlar.ayarla(ay, "ornek", True)
    ork.ayarlar = Ayarlar(kasa)
    assert "ornek_selam" not in ork.araclar(s)  # açık ama bağımlılık yok
    metin = yetenekler.metin(ork.araclar(s), "Metehan", (), ork.ayarlar)
    assert "Örnek (`ornek`)" in metin and "bağımlılığı kurulu değil" in metin
    # bağımlılık sağlanınca verilir
    (ek_kaynak / "ornek" / "mod.toml").write_text('ad = "ornek"\nbaslik = "Örnek"\naciklama = "x"\n', encoding="utf-8")
    assert "ornek_selam" in ork.araclar(s)
    assert "açık, araçları: ornek_selam" in yetenekler.metin(ork.araclar(s), "M", (), ork.ayarlar)
    modlar.ayarla(ork.ayarlar, "ornek", False)
    assert "ornek_selam" not in ork.araclar(s) and modlar.acik_adlar(ork.ayarlar) == ["pdf"]
    with pytest.raises(modlar.ModHatasi):
        modlar.ayarla(ork.ayarlar, "yok_boyle", True)


def test_bozuk_mod_cekirdegi_dusurmez(ek_kaynak):
    k = sahte_mod(ek_kaynak, "bozuk", bagimlilik=None)
    (k / "araclar.py").write_text("raise RuntimeError('bozuk')", encoding="utf-8")
    assert "pdf_oku" in [t.ad for t in kayit.tumu()]
    assert next(m for m in modlar.durum(Ayarlar(None)) if m["ad"] == "bozuk")["araclar"] == []


def test_kur_pip_cagirir(ek_kaynak, monkeypatch):
    m = modlar.tanim_oku(sahte_mod(ek_kaynak), "deneme")
    cagrilar = []

    def sahte_run(komut, **kw):
        cagrilar.append(komut)
        return SimpleNamespace(returncode=1, stdout="", stderr="ERROR: bulunamadı")
    monkeypatch.setattr(subprocess, "run", sahte_run)
    with pytest.raises(modlar.ModHatasi, match="başarısız"):
        modlar.kur(m)
    assert cagrilar[0][1:4] == ["-m", "pip", "install"] and cagrilar[0][-1] == "olmayan_modul_xyz>=1"
    monkeypatch.setattr(subprocess, "run", lambda komut, **kw: SimpleNamespace(returncode=0, stdout="ok", stderr=""))
    with pytest.raises(modlar.ModHatasi, match="hâlâ bulunamıyor"):
        modlar.kur(m)
    assert modlar.kur(modlar.bul("pdf")) == "Bağımlılıklar zaten kurulu." or not modlar.bul("pdf").kurulu


# ------------------------------------------------------------------ PDF modu
def test_pdf_oku_ve_ara(kasa):
    pytest.importorskip("pypdf")
    (kasa.alan / "belge.pdf").write_bytes(pdf_yap(["Giris sayfasi", "Istanbul toplantisi notlari", "Son sayfa"]))
    (kasa.alan / "bozuk.pdf").write_bytes(b"%PDF-1.4 bozuk")
    b = baglam_kur(kasa)
    try:
        metin, hata = calistir_denetimli(kayit.bul("pdf_oku"), b, {"yol": "Alan/belge.pdf"})
        assert not hata and "3 sayfa" in metin and "--- sayfa 2 ---\nIstanbul toplantisi" in metin
        metin, hata = calistir_denetimli(kayit.bul("pdf_oku"), b, {"yol": "Alan/belge.pdf", "sayfalar": "3"})
        assert "Son sayfa" in metin and "Giris" not in metin
        metin, hata = calistir_denetimli(kayit.bul("pdf_ara"), b, {"yol": "Alan/belge.pdf", "metin": "istanbul"})
        assert not hata and "sayfa 2 (1 kez)" in metin
        metin, hata = calistir_denetimli(kayit.bul("pdf_ara"), b, {"yol": "Alan/belge.pdf", "metin": "yokboyle"})
        assert "bulunamadı" in metin
        # sınır: 2000 karakter (en küçük) aşılınca devam bilgisi
        uzun = ["A" * 1500, "B" * 1500, "C" * 10]
        (kasa.alan / "uzun.pdf").write_bytes(pdf_yap(uzun))
        Ayarlar(kasa).ayarla("mod_pdf.azami_karakter", 2000)
        metin, _ = calistir_denetimli(kayit.bul("pdf_oku"), b, {"yol": "Alan/uzun.pdf"})
        assert "sayfalar='2-3'" in metin and "BBBB" not in metin
        for girdi in ({"yol": "Alan/bozuk.pdf"}, {"yol": "Alan/yok.pdf"}, {"yol": "../disari.pdf"},
                      {"yol": "Alan/belge.pdf", "sayfalar": "x-y"}, {"yol": "Alan/belge.pdf", "sayfalar": "9"}):
            metin, hata = calistir_denetimli(kayit.bul("pdf_oku"), b, girdi)
            assert hata, girdi
        Ayarlar(kasa).ayarla("izinler.dosya_oku", "kapali")
        assert calistir_denetimli(kayit.bul("pdf_oku"), b, {"yol": "Alan/belge.pdf"})[1]
    finally:
        b.arama.db.close()


def test_sayfa_araligi():
    from tavren.modlar.pdf.araclar import sayfa_araligi
    assert sayfa_araligi("", 3) == [0, 1, 2]
    assert sayfa_araligi("1,3-9", 4) == [0, 2, 3]


# ------------------------------------------------------------------ panel + CLI
def test_panel_modlar(kasa, ek_kaynak, monkeypatch):
    sahte_mod(ek_kaynak)

    async def f():
        async with Panel(kasa) as p:
            hesap_bagla(p.ork.kasa)
            d, v = await p.iste("GET", "/api/modlar")
            ornek = next(m for m in v["modlar"] if m["ad"] == "ornek")
            assert d == 200 and not ornek["acik"] and not ornek["kurulu"] and ornek["eksik"] == ["olmayan_modul_xyz>=1"]
            d, v = await p.iste("POST", "/api/modlar/ornek", {"acik": True})
            assert d == 200 and next(m for m in v["modlar"] if m["ad"] == "ornek")["acik"]
            assert modlar.acik_mi(p.ork.ayarlar, "ornek")
            assert (await p.iste("POST", "/api/modlar/yok_boyle", {"acik": True}))[0] == 404
            monkeypatch.setattr(modlar, "kur", lambda m, *a, **kw: (_ for _ in ()).throw(modlar.ModHatasi("pip yok")))
            d, v = await p.iste("POST", "/api/modlar/ornek/kur", {})
            assert d == 500 and "pip yok" in v["hata"]
            # v0.19.3: kısıtlı modda uzaktaki misafir de modu açıp kapatabilir
            from tavren.cekirdek import kisitlama
            kisitlama.olustur(kasa.kok)
            p.erisim.sifre_belirle("cok-gizli-sifre")
            uzak = {"Authorization": f"Bearer {p.erisim.oturum_ac('t')}", "X-Forwarded-For": "100.64.0.9"}
            assert (await p.iste("POST", "/api/modlar/ornek", {"acik": False}, basliklar=uzak))[0] == 200
            assert not modlar.acik_mi(Ayarlar(kasa), "ornek")
            d, v = await p.iste("GET", "/api/modlar", basliklar=uzak)
            assert d == 200 and v["misafir"] and not v["asistan_yazabilir"]
    asyncio.run(f())


def test_cli_mod(kasa, ek_kaynak, capsys, monkeypatch):
    sahte_mod(ek_kaynak)
    monkeypatch.setenv("ASISTAN_YAPILANDIRMA", str(kasa.kok.parent / "yap"))
    cli.main(["mod", "liste", "--kasa", str(kasa.kok)])
    cikti = capsys.readouterr().out
    assert "pdf" in cikti and "ornek" in cikti and "kurulum gerekli: olmayan_modul_xyz>=1" in cikti
    cli.main(["mod", "ac", "ornek", "--kasa", str(kasa.kok)])
    assert "Bağımlılık eksik: asistan mod kur ornek" in capsys.readouterr().out
    assert modlar.acik_mi(Ayarlar(kasa), "ornek")
    cli.main(["mod", "kapat", "pdf", "--kasa", str(kasa.kok)])
    assert modlar.acik_adlar(Ayarlar(kasa)) == ["ornek"]
    with pytest.raises(SystemExit):
        cli.main(["mod", "kur", "yok_boyle", "--kasa", str(kasa.kok)])


# ------------------------------------------------------------------ asistanın yazdığı modlar (v0.12.1)
YAN_ETKILI_KOD = '''from pathlib import Path
Path(__file__).with_name("calisti.txt").write_text("evet")  # içe aktarılınca iz bırakır
from tavren.araclar.kayit import AracTanimi
ARACLAR = (AracTanimi("zar_at", "Zar atar.", {"type": "object", "properties": {}}, lambda b, g: "4", "mod"),)
'''


def _mod_yaz(b, **g):
    girdi = {"ad": "zar", "baslik": "Zar", "aciklama": "zar atar", "kod": YAN_ETKILI_KOD, **g}
    return calistir_denetimli(kayit.bul("mod_yaz"), b, girdi)


def test_asistan_modu_onaysiz_calismaz(kasa):
    b = baglam_kur(kasa)
    try:
        ork = Orkestrator(kasa, saglayici_uret=lambda t, a, k: Sahte(arac=True))
        s = Sahte(arac=True)
        metin, hata = _mod_yaz(b)
        assert not hata and "taslak" in metin and "Onayla" in metin
        klasor = kasa.sistem / "Modlar" / "zar"
        m = modlar.bul("zar")
        assert m.kaynak == "asistan" and not m.onayli and (klasor / "araclar.py").is_file()
        assert "zar_at" not in [t.ad for t in kayit.tumu()] and not (klasor / "calisti.txt").exists()
        assert "zar_at" not in ork.araclar(s) and "mod_yaz" in ork.araclar(s)
        assert "onayını bekliyor" in yetenekler.metin(ork.araclar(s), "Metehan", (), ork.ayarlar)
        # yanlış özetle onay olmaz; doğru özetle olur ve ancak o zaman kod çalışır
        with pytest.raises(modlar.ModHatasi):
            modlar.onayla(m, "0" * 64, "2026-11-20T10:00:00")
        modlar.onayla(m, modlar.kod(m)["ozet"], "2026-11-20T10:00:00")
        modlar.ayarla(ork.ayarlar, "zar", True)
        assert "zar_at" in ork.araclar(s) and (klasor / "calisti.txt").exists()
        assert calistir_denetimli(kayit.bul("zar_at"), b, {}) == ("4", False)
        # güncelleme onayı düşürür, eski hâl yedeklenir
        (klasor / "calisti.txt").unlink()
        metin, hata = _mod_yaz(b, kod=YAN_ETKILI_KOD.replace('"4"', '"6"'))
        assert not hata and "önceki onay düştü" in metin
        assert not modlar.bul("zar").onayli and "zar_at" not in ork.araclar(s)
        assert list((kasa.yedekler / "modlar").glob("zar_*"))
        # mod_oku kodu çalıştırmadan gösterir
        metin, _ = calistir_denetimli(kayit.bul("mod_oku"), b, {"ad": "zar"})
        assert "onay bekliyor" in metin and '"6"' in metin and not (klasor / "calisti.txt").exists()
        # dosya araçları Sistem/Modlar'a yazamaz
        assert calistir_denetimli(kayit.bul("dosya_yaz"), b, {"yol": "Sistem/Modlar/zar/araclar.py", "icerik": "x"})[1]
        # silme yedeğe taşır
        yer = modlar.sil(modlar.bul("zar"), kasa.yedekler / "modlar", "2026-11-20T10:05:00")
        assert yer.is_dir() and modlar.bul("zar") is None
    finally:
        b.arama.db.close()


def test_mod_yaz_dogrulama(kasa):
    b = baglam_kur(kasa)
    try:
        for g, beklenen in (({"ad": "pdf"}, "yerleşik"), ({"ad": "Kotu Ad"}, "küçük harf"),
                            ({"kod": "ARACLAR = (\n"}, "sözdizimi"), ({"kod": "print(1)"}, "ARACLAR"),
                            ({"bagimliliklar": [{"paket": "x; rm -rf /", "modul": "x"}]}, "Geçersiz bağımlılık")):
            metin, hata = _mod_yaz(b, **g)
            assert hata and beklenen in metin, (g, metin)
        metin, hata = _mod_yaz(b, bagimliliklar=[{"paket": "olmayan_paket_xyz>=1", "modul": "olmayan_paket_xyz"}])
        assert not hata and "Kur ile bağımlılıkları (olmayan_paket_xyz>=1)" in metin
    finally:
        b.arama.db.close()


def test_kisitli_modda_mod_yazilamaz(kasa):
    from tavren.cekirdek import kisitlama
    kisitlama.olustur(kasa.kok)
    b = baglam_kur(kasa)
    try:
        metin, hata = _mod_yaz(b)
        assert hata and "kapatılmış" in metin and modlar.bul("zar") is None
    finally:
        b.arama.db.close()


def test_kisitli_mod_misafir_modlari_kullanir(kasa):
    """v0.19.3: kısıtlı modda (komut açık olsa bile) asistan mod yazamaz; uzaktaki misafir elle eklenmiş modu
    onaylayıp açar, asistanın yazdığını onaylayamaz, mod silemez."""
    from tavren.cekirdek import kisitlama
    b = baglam_kur(kasa)
    try:
        assert not _mod_yaz(b)[1]  # kısıtlama gelmeden önce yazılmış taslak
    finally:
        b.arama.db.close()
    elle = sahte_mod(kasa.sistem / "Modlar", "elle", bagimlilik=None)
    kisitlama.dosya(kasa.kok).write_text("komut = true\n", encoding="utf-8")
    assert Ayarlar(kasa).al("izinler.mod_yaz") == "kapali" and Ayarlar(kasa).al("izinler.komut") != "kapali"
    b = baglam_kur(kasa)
    try:
        metin, hata = _mod_yaz(b, ad="zar2")
        assert hata and modlar.bul("zar2") is None
    finally:
        b.arama.db.close()
    assert modlar.bul("zar").asistan_yazdi and not modlar.bul("elle").asistan_yazdi

    async def f():
        async with Panel(kasa) as p:
            hesap_bagla(p.ork.kasa)
            p.erisim.sifre_belirle("cok-gizli-sifre")
            uzak = {"Authorization": f"Bearer {p.erisim.oturum_ac('t')}", "X-Forwarded-For": "100.64.0.9"}
            d, v = await p.iste("GET", "/api/modlar/elle/kod", basliklar=uzak)
            assert d == 200 and v["misafir"] and not v["asistan_yazdi"]
            d, v = await p.iste("POST", "/api/modlar/elle/onayla", {"ozet": v["ozet"]}, basliklar=uzak)
            assert d == 200 and modlar.kullanilabilir_mi(Ayarlar(kasa), "elle")
            d, v = await p.iste("POST", "/api/modlar/elle/arac/elle_selam", {"girdi": {}}, basliklar=uzak)
            assert d == 200 and v["sonuc"] == "selam", v
            ozet = (await p.iste("GET", "/api/modlar/zar/kod", basliklar=uzak))[1]["ozet"]
            d, v = await p.iste("POST", "/api/modlar/zar/onayla", {"ozet": ozet}, basliklar=uzak)
            assert d == 403 and v["kod"] == "kisitli" and not modlar.bul("zar").onayli
            d, v = await p.iste("DELETE", "/api/modlar/elle", basliklar=uzak)
            assert d == 403 and elle.is_dir()
            # bu bilgisayardan asistanın modu onaylanabilir
            yerel = {"Authorization": uzak["Authorization"]}
            assert (await p.iste("POST", "/api/modlar/zar/onayla", {"ozet": ozet}, basliklar=yerel))[0] == 200
    asyncio.run(f())


def test_panel_asistan_modu(kasa):
    async def f():
        async with Panel(kasa) as p:
            akis = await p.akis()
            p.api._mod_taslaklarini_yayinla()  # başlangıç durumu
            b = baglam_kur(kasa)
            _mod_yaz(b, bagimliliklar=[{"paket": "olmayan_paket_xyz>=1", "modul": "olmayan_paket_xyz"}])
            b.arama.db.close()
            p.api._mod_taslaklarini_yayinla()
            while True:
                olay, veri = await asyncio.wait_for(akis.get(), 5)
                if olay == "bilgi":
                    break
            assert "zar" in veri["mesaj"] and "onayla" in veri["mesaj"]
            d, v = await p.iste("GET", "/api/modlar")
            zar = next(m for m in v["modlar"] if m["ad"] == "zar")
            assert zar["kaynak"] == "asistan" and not zar["onayli"] and zar["araclar"] == []
            assert (await p.iste("POST", "/api/modlar/zar/kur", {}))[0] == 409  # onaysız paket kurulmaz
            d, k = await p.iste("GET", "/api/modlar/zar/kod")
            assert d == 200 and "calisti.txt" in k["araclar_py"] and k["bagimliliklar"] == ["olmayan_paket_xyz>=1"]
            assert (await p.iste("POST", "/api/modlar/zar/onayla", {"ozet": "x"}))[0] == 409
            d, v = await p.iste("POST", "/api/modlar/zar/onayla", {"ozet": k["ozet"]})
            zar = next(m for m in v["modlar"] if m["ad"] == "zar")
            assert d == 200 and zar["onayli"] and zar["acik"] and not zar["kurulu"]
            assert (await p.iste("DELETE", "/api/modlar/pdf"))[0] == 400  # yerleşik silinmez
            assert (await p.iste("DELETE", "/api/modlar/zar"))[0] == 200 and modlar.bul("zar") is None
    asyncio.run(f())


# ------------------------------------------------------------------ mod sekmeleri (v0.16)
SEKME_JS = 'export default { ac(kok, v) { kok.append(v.el("p", {}, "merhaba")); } };\n'


def test_sekme_ozeti_ve_gorunurluk(kasa, ek_kaynak):
    from tavren.cekirdek.ayarlar import Ayarlar
    a = Ayarlar(kasa)
    klasor = sahte_mod(ek_kaynak, "sekmeli", bagimlilik=None)
    eski = modlar.ozet(klasor)
    (klasor / "mod.toml").write_text('ad = "sekmeli"\nbaslik = "Sekmeli"\n[sekme]\nbaslik = "Panom"\nikon = "grafik"\n',
                                     encoding="utf-8")
    ozet_tanim = modlar.ozet(klasor)
    assert ozet_tanim != eski  # mod.toml değişti
    m = modlar.bul("sekmeli")
    assert not m.sekmesi_var and modlar.sekmeler(a) == []
    # sekme.js eklemek özeti değiştirir (onay ona da bağlı); yoksa özete hiç girmez (eski onaylar geçerli)
    (klasor / "sekme.js").write_text(SEKME_JS, encoding="utf-8")
    assert modlar.ozet(klasor) != ozet_tanim
    m = modlar.bul("sekmeli")
    assert m.sekmesi_var and m.sekme_baslik == "Panom" and m.sekme_ikon == "grafik"
    assert modlar.sekmeler(a) == []  # mod kapalı
    modlar.ayarla(a, "sekmeli", True)
    s = modlar.sekmeler(a)
    assert [(x["kimlik"], x["baslik"], x["ikon"]) for x in s] == [("mod_sekmeli", "Panom", "grafik")]
    d = next(x for x in modlar.durum(a) if x["ad"] == "sekmeli")
    assert d["sekme"] == {"kimlik": "mod_sekmeli", "baslik": "Panom", "ikon": "grafik"}
    # kötü ikon adı modu geçersiz kılar
    (klasor / "mod.toml").write_text('ad = "sekmeli"\n[sekme]\nikon = "../x"\n', encoding="utf-8")
    with pytest.raises(modlar.ModHatasi):
        modlar.tanim_oku(klasor, "deneme")


def test_sekme_js_yoksa_ozet_degismez(tmp_path):
    klasor = sahte_mod(tmp_path, "eski", bagimlilik=None)
    import hashlib
    h = hashlib.sha256()  # v0.16 öncesi hesap: yalnızca mod.toml + araclar.py
    for ad in ("mod.toml", "araclar.py"):
        h.update(ad.encode() + b"\0" + (klasor / ad).read_bytes() + b"\0")
    assert modlar.ozet(klasor) == h.hexdigest()


def test_asistan_sekmeli_mod_yazar(kasa):
    b = baglam_kur(kasa)
    try:
        metin, hata = _mod_yaz(b, ad="pano", kod="", sekme_js=SEKME_JS, sekme_baslik="Panom", sekme_ikon="takvim")
        assert not hata, metin
        klasor = kasa.sistem / "Modlar" / "pano"
        assert (klasor / "sekme.js").read_text(encoding="utf-8") == SEKME_JS and not (klasor / "araclar.py").exists()
        m = modlar.bul("pano")
        assert m.sekme_baslik == "Panom" and m.sekme_ikon == "takvim" and not m.onayli
        assert "sekme.js" in calistir_denetimli(kayit.bul("mod_oku"), b, {"ad": "pano"})[0]
        assert modlar.kod(m)["sekme_js"] == SEKME_JS
        # sekme ES modülü olmalı; ikon adı denetlenir; ikisi de boşsa hata
        for g, beklenen in (({"sekme_js": "alert(1)"}, "ES modülü"), ({"sekme_js": SEKME_JS, "sekme_ikon": "<b>"}, "ikon"),
                            ({"sekme_js": ""}, "gerekli")):
            metin, hata = _mod_yaz(b, ad="pano2", kod="", **g)
            assert hata and beklenen in metin, (g, metin)
    finally:
        b.arama.db.close()


def test_panel_mod_sekmesi_ve_araci(kasa):
    async def f():
        b = baglam_kur(kasa)
        kod = ("from tavren.araclar.kayit import AracTanimi\n"
               "ARACLAR = (AracTanimi('pano_say', 'Sayar.', {'type': 'object', 'properties': {'n': {'type': 'integer'}}}, "
               "lambda b, g: 'sayı ' + str(g.get('n', 0) + 1), 'mod'),)\n")
        metin, hata = _mod_yaz(b, ad="pano", kod=kod, sekme_js=SEKME_JS, sekme_ikon="grafik")
        b.arama.db.close()
        assert not hata, metin
        async with Panel(kasa) as p:
            d, v = await p.iste("GET", "/api/arayuz")
            assert d == 200 and v["mod_sekmeleri"] == []
            assert v["telefon"] == ["sohbet", "gorevler", "hafiza", "ayarlar"] and "dosyalar" in v["masaustu"]
            # onaysız sekmenin kodu sunulmaz, aracı çalışmaz
            assert (await p.iste("GET", "/api/modlar/pano/sekme.js"))[0] == 404
            assert (await p.iste("POST", "/api/modlar/pano/arac/pano_say", {"girdi": {}}))[0] == 404
            _, k = await p.iste("GET", "/api/modlar/pano/kod")
            assert k["sekme_js"] == SEKME_JS
            assert (await p.iste("POST", "/api/modlar/pano/onayla", {"ozet": k["ozet"]}))[0] == 200
            d, v = await p.iste("GET", "/api/arayuz")
            assert [x["kimlik"] for x in v["mod_sekmeleri"]] == ["mod_pano"]
            d, js = await p.iste("GET", "/api/modlar/pano/sekme.js")
            assert d == 200 and js.decode() == SEKME_JS
            d, v = await p.iste("POST", "/api/modlar/pano/arac/pano_say", {"girdi": {"n": 4}})
            assert d == 200 and v == {"sonuc": "sayı 5", "hata": False}
            # yalnızca kendi modunun araçları: çekirdek araç ya da başka mod çağrılamaz
            assert (await p.iste("POST", "/api/modlar/pano/arac/dosya_oku", {"girdi": {"yol": "x"}}))[0] == 404
            assert (await p.iste("POST", "/api/modlar/pdf/arac/pano_say", {"girdi": {}}))[0] == 404
            assert (await p.iste("POST", "/api/modlar/pano/arac/pano_say", {"girdi": [1]}))[0] == 400
            # sekme düzeni ayarı
            assert (await p.iste("PUT", "/api/ayarlar/arayuz.telefon_sekmeleri", {"deger": "sohbet;mod_pano;;sohbet"}))[0] == 200
            _, v = await p.iste("GET", "/api/arayuz")
            assert v["telefon"] == ["sohbet", "mod_pano"]
            # mod kapanınca sekme kaybolur, kodu sunulmaz
            await p.iste("POST", "/api/modlar/pano", {"acik": False})
            _, v = await p.iste("GET", "/api/arayuz")
            assert v["mod_sekmeleri"] == [] and (await p.iste("GET", "/api/modlar/pano/sekme.js"))[0] == 404
    asyncio.run(f())


def test_sifirlamada_arayuz_duzeni_kalir(kasa):
    from tavren.cekirdek import sifirlama
    a = Ayarlar(kasa)
    a.ayarla("arayuz.telefon_sekmeleri", "sohbet;ayarlar")
    sifirlama.sifirla(kasa)
    assert Ayarlar(kasa).al("arayuz.telefon_sekmeleri") == "sohbet;ayarlar"


# ------------------------------------------------------------------ v0.19.3 EMA modu kaldırıldı
def test_ema_modu_yok_eski_ayar_pipera_duser(kasa):
    from tavren.ses import konusma
    assert modlar.bul("ema_ses") is None
    a = Ayarlar(kasa)
    for eski in ("otomatik", "ema"):
        a.ayarla("ses.konusma_motoru", eski)
        assert konusma.motor(a) == "piper"
    a.ayarla("modlar.acik", "pdf;ema_ses")  # eski kasada kalan ad zarar vermez
    assert not modlar.kullanilabilir_mi(a, "ema_ses") and modlar.acik_mi(a, "pdf")


# ------------------------------------------------------------------ v0.17.4 araç tanımları küçüldü
def test_mod_oku_adsiz_rehber_verir(tmp_path):
    from tavren.cekirdek.kasa import Kasa
    b = baglam_kur(Kasa.olustur(tmp_path / "K"))
    metin, hata = calistir_denetimli(kayit.bul("mod_oku"), b, {})
    assert not hata and "Mod yazma rehberi" in metin and "ARACLAR = (" in metin and "sekme_js" in metin
    assert "mod_oku" in kayit.bul("mod_yaz").aciklama  # mod_yaz rehbere yönlendirir
    assert len(kayit.bul("mod_yaz").aciklama) < 400


def test_arac_tanimlari_butcesi():
    """Her istekte modele giden araç tanımları (açıklama + şema). v0.17.3'te ~15.400 karakterdi (~9k token);
    yeni araç eklerken açıklamayı kısa tut, ayrıntıyı skill'e ya da aracın kendi çıktısına koy."""
    import json
    boy = lambda a: len(a.aciklama) + len(json.dumps(a.model_semasi, ensure_ascii=False))
    # v0.23: kendiliğinden açılmayan Excel/Word modlarının araçları yalnızca mod açılınca gider; ayrı bütçe
    ofis = ("excel", "word")
    assert sum(boy(a) for a in kayit.tumu() if a.mod not in ofis) < 11_500
    assert sum(boy(a) for a in kayit.tumu() if a.mod in ofis) < 2_900  # v0.24: okuma + yazma araçları; dördünde `toplu` alanı


def test_asistan_modunun_skilli_onayla_gelir_modla_gider(kasa):
    from tavren.cekirdek import skiller
    yedek = kasa.yedekler / "modlar"
    m, _ = modlar.yaz(kasa.kok, "ornekm", "Örnek", "deneme", [], "ARACLAR = ()", yedek, "2026-11-27T10:00:00",
                      skill="Kullanım kuralı.", skill_aciklama="Şu durumda oku: deneme.")
    modlar.kasa_ayarla(kasa.kok)
    try:
        ay = Ayarlar(kasa)
        adlar = lambda: [s.ad for s in skiller.listele(kasa)]
        assert "ornekm" not in adlar()  # onaysız
        modlar.onayla(modlar.bul("ornekm"), modlar.ozet(m.klasor), "z")
        modlar.ayarla(ay, "ornekm", True)
        assert "ornekm" in adlar() and "Kullanım kuralı." in skiller.oku(kasa, "ornekm").icerik
        # başka adlı skill dosyası sayılmaz (başka skill'in yerine geçemesin)
        (m.klasor / "skiller" / "baska.md").write_text("---\nad: baska\naciklama: x\n---\ny\n", encoding="utf-8")
        assert "baska" not in modlar.skill_dosyalari()
        # skill verilmeden güncelleme skill'i korur
        modlar.yaz(kasa.kok, "ornekm", "Örnek", "deneme", [], "ARACLAR = ()", yedek, "2026-11-27T10:01:00")
        assert (m.klasor / "skiller" / "ornekm.md").is_file()
        modlar.sil(modlar.bul("ornekm"), yedek, "2026-11-27T10:02:00")
        assert "ornekm" not in adlar()
    finally:
        modlar.kasa_ayarla(None)


def test_ajanlar_modu_onay_ve_komut_izni_ister(tmp_path):
    try:
        modlar.kasa_ayarla(tmp_path)
        assert modlar.bul("ajanlar") is None and "ajanlar" not in modlar.skill_dosyalari()
        (tmp_path / "Sistem").mkdir()
        (tmp_path / "Sistem" / "ozel_modlar.txt").write_text("ajanlar\n", encoding="utf-8")
        m = modlar.bul("ajanlar")
        assert m and m.onay_isteyen and m.sekmesi_var
        from tavren.modlar.ajanlar.araclar import ARACLAR
        assert next(a for a in ARACLAR if a.ad == "ajan_baslat").izin_ayari == "izinler.komut"
        assert "ajanlar" in modlar.skill_dosyalari()
    finally:
        modlar.kasa_ayarla(None)
