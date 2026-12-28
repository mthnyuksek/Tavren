"""Takvim modu (v0.17): kasa başına onay, araçlar, tekrar/atlama/tamamlama, hatırlatma eşitleme (yetim kalmaz),
zamanlayıcı kancası, kilit + atomik yazma, .ics, mod skill'i, panel sekmesi."""

import asyncio
import json
import threading
from datetime import date, datetime, timedelta

import pytest

from test_panel import Panel
from tavren import modlar
from tavren.araclar import kayit
from tavren.araclar.kayit import calistir_denetimli
from tavren.araclar.mcp_sunucu import baglam_kur
from tavren.cekirdek import skiller
from tavren.cekirdek.ayarlar import SEMA, Ayarlar
from tavren.cekirdek.gorevler import Gorevler, utc_iso
from tavren.cekirdek.kasa import Kasa
from tavren.cekirdek.zamanlayici import Zamanlayici
from tavren.modlar.takvim import araclar as tk

SIMDI = datetime(2026, 11, 21, 10, 0)  # yerel, cumartesi


def yerel_saat(an: datetime):
    return lambda: an.astimezone()


@pytest.fixture
def kasa(tmp_path):
    return Kasa.olustur(tmp_path / "K")


def onayla(kasa):
    modlar.kasa_ayarla(kasa.kok)
    m = modlar.bul("takvim")
    modlar.onayla(m, modlar.ozet(m.klasor), "2026-11-21T10:00:00")
    modlar.ayarla(Ayarlar(kasa), "takvim", True)


@pytest.fixture
def b(kasa):
    onayla(kasa)
    baglam = baglam_kur(kasa)
    baglam.saat = yerel_saat(SIMDI)
    yield baglam
    baglam.arama.db.close()


def cagir(b, ad, **g):
    metin, hata = calistir_denetimli(kayit.bul(ad), b, g)
    assert not hata, metin
    return str(metin)


def takvim_hatirlatmalari(b):
    return [g for g in Gorevler(b.arama.db).bekleyenler() if g.kaynak.startswith("takvim:")]


def veri(b):
    return json.loads((b.kasa.asistan_alani / "Takvim_Mod" / "gorevler.json").read_text(encoding="utf-8"))


# ------------------------------------------------------------------ onay / görünürlük
def test_onaysiz_takvim_calismaz_ve_onay_kasaya_ozel(tmp_path):
    k1, k2 = Kasa.olustur(tmp_path / "A"), Kasa.olustur(tmp_path / "B")
    modlar.kasa_ayarla(k1.kok)
    m = modlar.bul("takvim")
    assert m.kaynak == "yerlesik" and m.onay_gerekli and not m.onayli and m.sekmesi_var
    assert SEMA["mod_takvim.haftanin_ilk_gunu"].secenekler == ("pzt", "paz", "cmt")
    assert SEMA["mod_takvim.telegram"].varsayilan is False
    assert not any(t.mod == "takvim" for t in kayit.tumu())        # onaysız: araçlar yüklenmez bile
    assert "takvim" not in skiller.dizin(k1)
    with pytest.raises(skiller.SkillHatasi, match="mod"):
        skiller.oku(k1, "takvim")
    # yerleşik ad: kasaya aynı adda skill yazılamaz
    with pytest.raises(skiller.SkillHatasi, match="yerleşik"):
        skiller.yaz(k1, None, "takvim", "x", "y", "panel", SIMDI.astimezone())
    a1 = Ayarlar(k1)
    modlar.ayarla(a1, "takvim", True)
    assert not modlar.kullanilabilir_mi(a1, "takvim") and modlar.sekmeler(a1) == []
    k = modlar.kod(m)
    assert "takvim.md" in k["skiller"] and k["sekme_js"] and k["araclar_py"]
    with pytest.raises(modlar.ModHatasi, match="incelerken"):
        modlar.onayla(m, "yanlis", "z")
    modlar.onayla(m, k["ozet"], "z")
    assert (k1.sistem / "Modlar" / "_onaylar" / "takvim.json").is_file()
    assert modlar.bul("takvim").onayli and modlar.kullanilabilir_mi(a1, "takvim")
    assert {t.ad for t in kayit.tumu() if t.mod == "takvim"} >= {"takvim_listele", "takvim_ekle", "takvim_duzenle",
                                                                  "takvim_sil", "takvim_tamamla", "takvim_bugun", "takvim_ics"}
    assert skiller.dizin(k1)["takvim"].startswith("🔒 Şu durumda oku")
    assert "`gorev_kur` ÇAĞIRMA" in skiller.oku(k1, "takvim").icerik
    assert [s["mod"] for s in modlar.sekmeler(a1)] == ["takvim"]
    with pytest.raises(modlar.ModHatasi):
        modlar.sil(modlar.bul("takvim"), tmp_path / "y", "z")     # yerleşik silinmez
    # başka kasa kendi onayını ister
    modlar.kasa_ayarla(k2.kok)
    assert not modlar.bul("takvim").onayli
    modlar.kasa_ayarla(k1.kok)


# ------------------------------------------------------------------ araçlar
def test_ekle_listele_duzenle_hatirlatma(b):
    metin = cagir(b, "takvim_ekle", baslik="Dişçi", tarih="2026-11-22", saat="15:00", sure_dk=30,
                  kategori="kisisel", hatirlatma_dk=30)
    assert "Eklendi: #1 15:00 (30 dk) · Dişçi" in metin and "Hatırlatma" in metin and "kuruldu" in metin
    v = veri(b)
    assert v["gorevler"][0]["olusturan"] == "asistan" and v["sonraki_id"] == 2
    h = takvim_hatirlatmalari(b)
    assert len(h) == 1 and h[0].kaynak == "takvim:1:2026-11-22" and h[0].tur == "hatirlatma"
    assert h[0].zaman == utc_iso(datetime(2026, 11, 22, 14, 30)) and h[0].telegram is False  # varsayılan: Telegram'a gitmez
    assert "Dişçi" in h[0].metin and "15:00" in h[0].metin and "30 dakika kaldı" in h[0].metin
    # varsayılan hatırlatma (10 dk) saatli görevde; tüm gün görevde yok
    cagir(b, "takvim_ekle", baslik="Kod", tarih="2026-11-22", saat="15:15", kategori="kodlama")
    assert veri(b)["gorevler"][1]["hatirlatma_dk"] == 10
    sonuc = cagir(b, "takvim_ekle", baslik="Annemi ara", tarih="2026-11-22")
    assert veri(b)["gorevler"][2]["hatirlatma_dk"] is None and "Dikkat" not in sonuc
    liste = cagir(b, "takvim_listele", baslangic="2026-11-22", bitis="2026-11-22")
    assert "yarın, 22 Kasım Pazar" in liste and liste.index("Annemi ara") < liste.index("Dişçi") < liste.index("Kod")
    # çakışma bildirilir (15:00–15:30 ile 15:15)
    sonuc = cagir(b, "takvim_ekle", baslik="Toplantı", tarih="2026-11-22", saat="15:10", hatirlatma_dk=None)
    assert "çakışıyor" in sonuc and "#1 15:00 Dişçi" in sonuc and "#2 15:15 Kod" in sonuc
    # düzenle: eski hatırlatma iptal, yenisi kurulur (yetim kalmaz)
    eski = takvim_hatirlatmalari(b)[0].id
    cagir(b, "takvim_duzenle", id=1, saat="16:00", hatirlatma_dk=60)
    assert Gorevler(b.arama.db).al(eski).durum == "iptal"
    h1 = [g for g in takvim_hatirlatmalari(b) if g.kaynak.startswith("takvim:1:")]
    assert len(h1) == 1 and h1[0].zaman == utc_iso(datetime(2026, 11, 22, 15, 0)) and "1 saat kaldı" in h1[0].metin
    cagir(b, "takvim_duzenle", id=1, hatirlatma_dk=None)
    assert not [g for g in takvim_hatirlatmalari(b) if g.kaynak.startswith("takvim:1:")]
    # sil: yedek + hatırlatma iptal
    assert len([g for g in takvim_hatirlatmalari(b) if g.kaynak.startswith("takvim:2:")]) == 1
    assert "Silindi: #2 Kod" in cagir(b, "takvim_sil", id=2)
    assert not [g for g in takvim_hatirlatmalari(b) if g.kaynak.startswith("takvim:2:")]
    silinen = json.loads((b.kasa.asistan_alani / "Takvim_Mod" / "silinen.json").read_text(encoding="utf-8"))
    assert silinen[0]["gorev"]["baslik"] == "Kod" and silinen[0]["silen"] == "asistan"
    assert all(g["id"] != 2 for g in veri(b)["gorevler"])


def test_dogrulama_hatalari(b):
    for g, beklenen in (({"baslik": "", "tarih": "2026-11-22"}, "baslik"), ({"baslik": "x", "tarih": "22.11"}, "YYYY"),
                        ({"baslik": "x", "tarih": "2026-11-22", "saat": "25:00"}, "SS:DD"),
                        ({"baslik": "x", "tarih": "2026-11-22", "kategori": "spor"}, "kategori"),
                        ({"baslik": "x", "tarih": "2026-11-22", "tekrar": "aralik:30"}, "Takvimde tekrar"),
                        ({"baslik": "x", "tarih": "2026-11-22", "tekrar": "gunluk", "tekrar_bitis": "2026-11-01"}, "tekrar_bitis")):
        metin, hata = calistir_denetimli(kayit.bul("takvim_ekle"), b, g)
        assert hata and beklenen in metin, (g, metin)
    metin, hata = calistir_denetimli(kayit.bul("takvim_sil"), b, {"id": 99})
    assert hata and "#99" in metin
    # Türkçe yazılmış seçenekler kabul
    cagir(b, "takvim_ekle", baslik="Yürüyüş", tarih="2026-11-22", kategori="Ekransız", oncelik="Yüksek")
    assert veri(b)["gorevler"][0]["kategori"] == "ekransiz" and veri(b)["gorevler"][0]["oncelik"] == "yuksek"


def test_tekrar_atla_tamamla_ve_hatirlatma_kayar(b):
    # hafta içi + cumartesi verilirse ilk uygun güne (pazartesi) kayar
    cagir(b, "takvim_ekle", baslik="Fizik", tarih="2026-11-21", saat="20:00", sure_dk=45, kategori="ders",
          tekrar="haftaici", hatirlatma_dk=15)
    g = veri(b)["gorevler"][0]
    assert g["tarih"] == "2026-11-23" and g["tekrar"] == "haftaici"
    os_ = tk.ornekler(veri(b), date(2026, 11, 21), date(2026, 11, 30), SIMDI)
    assert [o["tarih"] for o in os_] == ["2026-11-23", "2026-11-24", "2026-11-25", "2026-11-26", "2026-11-27", "2026-11-30"]
    assert [x.kaynak for x in takvim_hatirlatmalari(b)] == ["takvim:1:2026-11-23"]
    # yalnızca pazartesiyi atla → hatırlatma salıya kayar
    cagir(b, "takvim_duzenle", id=1, atla_tarih="2026-11-23")
    assert [x.kaynak for x in takvim_hatirlatmalari(b)] == ["takvim:1:2026-11-24"]
    metin, hata = calistir_denetimli(kayit.bul("takvim_duzenle"), b, {"id": 1, "atla_tarih": "2026-11-22"})
    assert hata and "tekrar günü değil" in metin
    # salıyı önceden tamamla → çarşambaya kayar; süre kaydedilir
    assert "Yapıldı: #1 Fizik (24 Kasım Salı, 25 dk çalışıldı)" in cagir(b, "takvim_tamamla", id=1, tarih="2026-11-24", sure_dk=25)
    assert [x.kaynak for x in takvim_hatirlatmalari(b)] == ["takvim:1:2026-11-25"]
    assert veri(b)["gorevler"][0]["durumlar"]["2026-11-24"]["sure_dk"] == 25
    liste = cagir(b, "takvim_listele", baslangic="2026-11-23", bitis="2026-11-25")
    assert "↷ bu sefer atlandı" in liste and "✓ yapıldı (25 dk)" in liste
    # geri al
    cagir(b, "takvim_duzenle", id=1, geri_al_tarih="2026-11-23")
    cagir(b, "takvim_tamamla", id=1, tarih="2026-11-24", geri_al=True)
    assert [x.kaynak for x in takvim_hatirlatmalari(b)] == ["takvim:1:2026-11-23"]
    # haftalık seçili günler + aylık (kısa ayda son gün)
    cagir(b, "takvim_ekle", baslik="Spor", tarih="2026-11-23", tekrar="haftalik:car,cmt", tekrar_bitis="2026-12-05")
    cagir(b, "takvim_ekle", baslik="Fatura", tarih="2027-01-31", tekrar="aylik")
    v = veri(b)
    assert [d.isoformat() for d in tk.tekrarlar(v["gorevler"][1], date(2026, 11, 1), date(2026, 12, 31))] == \
        ["2026-11-25", "2026-11-28", "2026-12-02", "2026-12-05"]
    assert [d.isoformat() for d in tk.tekrarlar(v["gorevler"][2], date(2027, 1, 1), date(2027, 4, 30))] == \
        ["2027-01-31", "2027-02-28", "2027-03-31", "2027-04-30"]


def test_gecmis_tamamlanmamis_isaretlenir_ve_bugun(b):
    cagir(b, "takvim_ekle", baslik="Sabah koşusu", tarih="2026-11-21", saat="07:00", sure_dk=30, hatirlatma_dk=None)
    cagir(b, "takvim_ekle", baslik="Kitap", tarih="2026-11-21", saat="22:00", hatirlatma_dk=5)
    o = tk.ornekler(veri(b), date(2026, 11, 21), date(2026, 11, 21), SIMDI)
    assert [x["gecikti"] for x in o] == [True, False]
    bugun = cagir(b, "takvim_bugun")
    assert "takvimde 2 iş var, 0 tanesi yapıldı" in bugun and "⚠ geçti, yapılmadı" in bugun
    cagir(b, "takvim_tamamla", id=1)
    assert "1 tanesi yapıldı" in cagir(b, "takvim_bugun")


def test_hatirlatma_ani_gecmisse_kurulmaz_tum_gun_ayar_saatinde(b):
    # 10:20'deki işe 30 dk önce = 09:50 → geçmiş, kurulmaz
    sonuc = cagir(b, "takvim_ekle", baslik="Ara", tarih="2026-11-21", saat="10:20", hatirlatma_dk=30)
    assert "anı geçmiş" in sonuc and not takvim_hatirlatmalari(b)
    cagir(b, "takvim_ekle", baslik="Doğum günü", tarih="2026-11-23", hatirlatma_dk=0)
    h = takvim_hatirlatmalari(b)
    assert h[0].zaman == utc_iso(datetime(2026, 11, 23, 9, 0)) and "Doğum günü" in h[0].metin
    Ayarlar(b.kasa).ayarla("mod_takvim.tum_gun_saati", "08:15")
    Ayarlar(b.kasa).ayarla("mod_takvim.telegram", True)
    cagir(b, "takvim_listele")  # okuma eşitlemez
    tk.ZAMANLAYICI(b.kasa, b.arama.db, SIMDI.astimezone())
    h = takvim_hatirlatmalari(b)
    assert len(h) == 1 and h[0].zaman == utc_iso(datetime(2026, 11, 23, 8, 15)) and h[0].telegram is True


def test_zamanlayici_kancasi_sonraki_tekrari_kurar(b, kasa):
    cagir(b, "takvim_ekle", baslik="Ders", tarih="2026-11-21", saat="10:30", tekrar="gunluk", hatirlatma_dk=10)
    assert [x.kaynak for x in takvim_hatirlatmalari(b)] == ["takvim:1:2026-11-21"]
    teslim = []

    async def calistir(g, gecikme):
        teslim.append(g.metin)

    async def f():
        an = [SIMDI + timedelta(minutes=21)]  # 10:21: bugünkü hatırlatma (10:20) gider
        z = Zamanlayici(b.arama.db, Ayarlar(kasa).al, calistir, lambda: an[0].astimezone(),
                        kancalar=lambda: [lambda db, simdi: tk.ZAMANLAYICI(kasa, db, simdi)])
        assert await z.tur() == 1
        assert teslim and "Ders" in teslim[0] and "10 dakika kaldı" in teslim[0]
        # bugünkü ders henüz başlamadı ve hatırlatması gitti: yeni kayıt yok; ders başladıktan sonra yarınki kurulur
        assert takvim_hatirlatmalari(b) == []
        an[0] = SIMDI + timedelta(minutes=35)
        tk._son_esitleme.clear()
        await z.tur()
        assert [x.kaynak for x in takvim_hatirlatmalari(b)] == ["takvim:1:2026-11-22"]
    asyncio.run(f())


def test_elle_iptal_edilen_ya_da_bozuk_hatirlatma_onarilir(b):
    cagir(b, "takvim_ekle", baslik="Dişçi", tarih="2026-11-22", saat="15:00", hatirlatma_dk=30)
    gorevler = Gorevler(b.arama.db)
    # aynı anahtarla fazladan kayıt (ör. iki süreç) → biri kalır; görevi silinmiş yetim kayıt → iptal
    gorevler.ekle("hatirlatma", takvim_hatirlatmalari(b)[0].metin, datetime(2026, 11, 22, 14, 30), SIMDI.astimezone(),
                  "", "takvim:1:2026-11-22", False)
    gorevler.ekle("hatirlatma", "eski", datetime(2026, 11, 25, 9, 0), SIMDI.astimezone(), "", "takvim:42:2026-11-25", False)
    tk.ZAMANLAYICI(b.kasa, b.arama.db, SIMDI.astimezone())
    assert [x.kaynak for x in takvim_hatirlatmalari(b)] == ["takvim:1:2026-11-22"]


def test_kilit_ve_es_zamanli_yazma(kasa):
    onayla(kasa)
    hatalar = []

    def isci(n):
        bb = baglam_kur(kasa)
        bb.saat = yerel_saat(SIMDI)
        try:
            for i in range(10):
                metin, hata = calistir_denetimli(kayit.bul("takvim_ekle"), bb,
                                                 {"baslik": f"İş {n}-{i}", "tarih": "2026-11-25", "saat": "09:00"})
                if hata:
                    hatalar.append(metin)
        finally:
            bb.arama.db.close()

    ipler = [threading.Thread(target=isci, args=(n,)) for n in range(4)]
    for t in ipler:
        t.start()
    for t in ipler:
        t.join()
    assert not hatalar
    v = json.loads((kasa.asistan_alani / "Takvim_Mod" / "gorevler.json").read_text(encoding="utf-8"))
    assert len(v["gorevler"]) == 40 and len({g["id"] for g in v["gorevler"]}) == 40
    assert not list((kasa.asistan_alani / "Takvim_Mod").glob("*.kilit")) and not list((kasa.asistan_alani / "Takvim_Mod").glob(".*tmp"))


def test_bayat_kilit_ve_bozuk_dosya(b, monkeypatch):
    k = tk.klasor(b)
    (k / "gorevler.json.kilit").write_text("123")
    import os
    import time
    eski = time.time() - 120
    os.utime(k / "gorevler.json.kilit", (eski, eski))
    cagir(b, "takvim_ekle", baslik="x", tarih="2026-11-22")  # bayat kilit kaldırılır
    (k / "gorevler.json.kilit").write_text("123")
    monkeypatch.setattr(tk, "KILIT_BEKLEME_SN", 0.2)
    metin, hata = calistir_denetimli(kayit.bul("takvim_ekle"), b, {"baslik": "y", "tarih": "2026-11-22"})
    assert hata and "başka bir işlem" in metin
    (k / "gorevler.json.kilit").unlink()
    (k / "gorevler.json").write_text("{bozuk", encoding="utf-8")
    metin, hata = calistir_denetimli(kayit.bul("takvim_ekle"), b, {"baslik": "y", "tarih": "2026-11-22"})
    assert hata and "üzerine yazmıyorum" in metin
    assert (k / "gorevler.json").read_text(encoding="utf-8") == "{bozuk"


def test_klasor_ayari_politikaya_uyar(b):
    Ayarlar(b.kasa).ayarla("mod_takvim.klasor", "Sistem/Takvim")
    metin, hata = calistir_denetimli(kayit.bul("takvim_listele"), b, {})
    assert hata and "erişim yok" in metin
    Ayarlar(b.kasa).ayarla("mod_takvim.klasor", "Asistan_Alani/Benim_Takvimim")
    cagir(b, "takvim_ekle", baslik="x", tarih="2026-11-22")
    assert (b.kasa.asistan_alani / "Benim_Takvimim" / "gorevler.json").is_file()


def test_ics(b):
    cagir(b, "takvim_ekle", baslik="Fizik, bölüm 3; tekrar", tarih="2026-11-23", saat="20:00", sure_dk=45,
          tekrar="haftalik:pzt,car", hatirlatma_dk=15, tekrar_bitis="2026-12-31", **{"not": "Çok uzun bir not " * 8})
    cagir(b, "takvim_duzenle", id=1, atla_tarih="2026-11-25")
    cagir(b, "takvim_ekle", baslik="Doğum günü", tarih="2026-11-28", hatirlatma_dk=0)
    metin = cagir(b, "takvim_ics", bicim="json")
    v = json.loads(metin)
    ics = v["icerik"]
    assert v["dosya"].replace("\\", "/") == "Asistan_Alani/Takvim_Mod/takvim.ics"
    assert ics.startswith("BEGIN:VCALENDAR\r\n") and ics.endswith("END:VCALENDAR\r\n")
    assert "SUMMARY:Fizik\\, bölüm 3\\; tekrar" in ics and "DTSTART:20261123T200000" in ics and "DURATION:PT45M" in ics
    assert "RRULE:FREQ=WEEKLY;BYDAY=MO,WE;UNTIL=20261231T235959" in ics and "EXDATE:20261125T200000" in ics
    assert "TRIGGER:-PT15M" in ics and "DTSTART;VALUE=DATE:20261128" in ics and "TRIGGER:PT9H0M" in ics
    assert all(len(s.encode("utf-8")) <= 75 for s in ics.split("\r\n"))
    assert (b.kasa.asistan_alani / "Takvim_Mod" / "takvim.ics").read_bytes().count(b"BEGIN:VEVENT") == 2


# ------------------------------------------------------------------ panel
def test_panel_takvim_sekmesi(kasa):
    gun = (date.today() + timedelta(days=7)).isoformat()  # panel gerçek saati kullanır: geçmiş güne hatırlatma kurulmaz

    async def f():
        async with Panel(kasa) as p:
            _, v = await p.iste("GET", "/api/modlar")
            t = next(m for m in v["modlar"] if m["ad"] == "takvim")
            assert t["onay_gerekli"] and not t["onayli"] and t["sekme"]["ikon"] == "takvim"
            assert (await p.iste("GET", "/api/modlar/takvim/sekme.js"))[0] == 404
            _, k = await p.iste("GET", "/api/modlar/takvim/kod")
            assert k["kaynak"] == "yerlesik" and k["onay_gerekli"] and "takvim.md" in k["skiller"]
            assert (await p.iste("POST", "/api/modlar/takvim/onayla", {"ozet": k["ozet"]}))[0] == 200
            _, v = await p.iste("GET", "/api/arayuz")
            assert [x["kimlik"] for x in v["mod_sekmeleri"]] == ["mod_takvim"]
            d, js = await p.iste("GET", "/api/modlar/takvim/sekme.js")
            assert d == 200 and b"export default" in js
            girdi = {"baslik": "Panelden", "tarih": gun, "saat": "09:30", "hatirlatma_dk": 5, "bicim": "json"}
            d, c = await p.iste("POST", "/api/modlar/takvim/arac/takvim_ekle", {"girdi": girdi})
            assert d == 200 and not c["hata"] and json.loads(c["sonuc"])["id"] == 1
            d, c = await p.iste("POST", "/api/modlar/takvim/arac/takvim_listele",
                                {"girdi": {"baslangic": gun, "bitis": gun, "bicim": "json"}})
            v = json.loads(c["sonuc"])
            assert v["ornekler"][0]["baslik"] == "Panelden" and v["ornekler"][0]["olusturan"] == "kullanici"
            assert v["ayarlar"]["ders_blogu_dk"] == 25 and v["ayarlar"]["haftanin_ilk_gunu"] == "pzt"
            assert "1" in v["hatirlatmalar"]
            # yoklama: değişmediyse kısa cevap
            _, c = await p.iste("POST", "/api/modlar/takvim/arac/takvim_listele", {"girdi": {"bicim": "json", "surum": v["surum"]}})
            assert json.loads(c["sonuc"])["degismedi"] is True
            # asistanın düzenlemesi panelde "değiştiren: asistan" görünür ve sürüm değişir
            bb = baglam_kur(kasa)
            try:
                cagir(bb, "takvim_duzenle", id=1, saat="10:00")
            finally:
                bb.arama.db.close()
            _, c = await p.iste("POST", "/api/modlar/takvim/arac/takvim_listele",
                                {"girdi": {"baslangic": gun, "bitis": gun, "bicim": "json", "surum": v["surum"]}})
            v2 = json.loads(c["sonuc"])
            assert v2["ornekler"][0]["degistiren"] == "asistan" and v2["ornekler"][0]["saat"] == "10:00"
            # Görevler listesinde takvim kaynaklı hatırlatma görünür (Telegram'a gitmez)
            _, g = await p.iste("GET", "/api/gorevler")
            tg = [x for x in g["bekleyenler"] if x["kaynak"].startswith("takvim:")]
            assert len(tg) == 1 and tg[0]["telegram"] is False and "10:00" in tg[0]["metin"]
            # izin kapalıysa panel de yazamaz
            assert (await p.iste("PUT", "/api/ayarlar/izinler.gorev", {"deger": "kapali"}))[0] == 200
            _, c = await p.iste("POST", "/api/modlar/takvim/arac/takvim_sil", {"girdi": {"id": 1}})
            assert c["hata"] and "kapatılmış" in c["sonuc"]
    asyncio.run(f())
