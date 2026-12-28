"""v0.10: skill hafızası — dosya biçimi, yedek + kayıt, araçlar, sistem promptu (donmuş liste + mesaj notu), panel."""

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from tavren.araclar import kayit
from tavren.araclar.kayit import calistir_denetimli
from tavren.araclar.mcp_sunucu import baglam_kur
from tavren.cekirdek import skiller
from tavren.cekirdek.ayarlar import Ayarlar
from tavren.cekirdek.kasa import Kasa
from tavren.cekirdek.orkestrator import Orkestrator
from tavren.saglayicilar.temel import Bitti, MetinParcasi, Saglayici, Yetenekler

from test_panel import Panel, _bekle, kos

Z = datetime(2026, 11, 19, 10, 0, tzinfo=timezone.utc)
GUNLUK = ("---\nad: gunluk-yazma\naciklama: Şu durumda oku: günlüğe yaz denince.\n---\n\n"
          "# Günlük kuralları\nBirinci ağızdan yaz. GIZLI_ICERIK\n")


@pytest.fixture
def kasa(tmp_path):
    return Kasa.olustur(tmp_path / "K")


@pytest.fixture
def b(kasa):
    baglam = baglam_kur(kasa)
    baglam.saat = lambda: Z
    yield baglam
    baglam.arama.db.close()


def calistir(b, arac, **girdi):
    return calistir_denetimli(kayit.bul(arac), b, girdi)


def dosya(kasa, ad, metin):
    (skiller.klasor(kasa) / f"{ad}.md").write_text(metin, encoding="utf-8")


# ------------------------------------------------------------------ biçim
def test_kasa_klasoru_ve_ayristirma(kasa):
    assert skiller.klasor(kasa).is_dir()  # kasa oluşturulurken
    dosya(kasa, "gunluk-yazma", GUNLUK)
    dosya(kasa, "yabanci-dil", '---\nname: yabanci-dil\ndescription: "Read when: English."\n---\nbody')
    dosya(kasa, "basliksiz", "sadece metin")
    dosya(kasa, "aciklamasiz", "---\nad: aciklamasiz\n---\nmetin")
    (skiller.klasor(kasa) / "Türkçe Ad.md").write_text(GUNLUK, encoding="utf-8")
    iyiler, hatalilar = skiller.tara(kasa)
    assert [s.ad for s in iyiler if s.yerlesik] == ["uygulama-bilgisi"]
    iyiler = [s for s in iyiler if not s.yerlesik]
    assert [s.ad for s in iyiler] == ["gunluk-yazma", "yabanci-dil"]
    assert iyiler[0].aciklama == "Şu durumda oku: günlüğe yaz denince."
    assert iyiler[0].icerik.startswith("# Günlük kuralları") and iyiler[1].aciklama == "Read when: English."
    assert sorted(h.dosya for h in hatalilar) == ["Türkçe Ad.md", "aciklamasiz.md", "basliksiz.md"]
    assert {k: v for k, v in skiller.dizin(kasa).items() if k != "uygulama-bilgisi"} == {"gunluk-yazma": "Şu durumda oku: günlüğe yaz denince.", "yabanci-dil": "Read when: English."}


def test_yaz_yedek_kayit_sil(kasa):
    db = baglam_kur(kasa).arama.db
    s, islem = skiller.yaz(kasa, db, "plan", "Şu durumda oku: plan kurarken.", "ilk", "panel", Z)
    assert islem == "olustur" and s.icerik.strip() == "ilk"
    assert skiller.yaz(kasa, db, "plan", "Şu durumda oku: plan kurarken.", "ilk", "panel", Z)[1] == "ayni"
    s, islem = skiller.yaz(kasa, db, "plan", "Şu durumda oku: plan kurarken.", "ikinci", "asistan", Z)
    assert islem == "degistir"
    yedekler = list(skiller.yedek_klasoru(kasa).glob("plan_*.md"))
    assert len(yedekler) == 1 and "ilk" in yedekler[0].read_text(encoding="utf-8")
    yedek = skiller.sil(kasa, db, "plan", "panel", Z)
    assert not (skiller.klasor(kasa) / "plan.md").exists() and (kasa.kok / yedek).is_file()
    g = skiller.gecmis(db)
    assert [(d.islem, d.kaynak) for d in g] == [("sil", "panel"), ("degistir", "asistan"), ("olustur", "panel")]
    assert "ilk" in g[1].eski and "ikinci" in g[1].yeni and g[1].yedek.startswith("Sistem/Yedekler/skiller/")
    assert g[2].eski is None and g[0].yeni is None

    for ad, ac, ic in (("Büyük Ad", "a", "b"), ("x", "", "b"), ("x", "a" * 301, "b"), ("x", "a", "  ")):
        with pytest.raises(skiller.SkillHatasi):
            skiller.yaz(kasa, db, ad, ac, ic, "panel", Z)
    with pytest.raises(skiller.SkillHatasi):
        skiller.sil(kasa, db, "yok", "panel", Z)
    db.close()


def test_boyut_uyarisi():
    d = {f"s{i}": "Şu durumda oku: " + "kelime " * 30 for i in range(20)}
    assert skiller.dizin_tokeni(d) > 500
    assert skiller.boyut_uyarisi(d, 100_000) is None and "uyarı sınırı 500" in skiller.boyut_uyarisi(d, 500)


# ------------------------------------------------------------------ araçlar
def test_araclar(kasa, b):
    metin, hata = calistir(b, "skill_listele")
    assert not hata and "1 skill:" in metin and "uygulama-bilgisi" in metin  # yalnızca yerleşik
    metin, hata = calistir(b, "skill_yaz", ad="gunluk-yazma", aciklama="Şu durumda oku: günlük.", icerik="kurallar")
    assert not hata and "oluşturuldu" in metin
    metin, hata = calistir(b, "skill_oku", ad="gunluk-yazma")
    assert not hata and "kurallar" in metin and "Şu durumda oku: günlük." in metin
    metin, hata = calistir(b, "skill_oku", ad="olmayan")
    assert hata and "gunluk-yazma" in metin  # var olanları söyler
    metin, hata = calistir(b, "skill_yaz", ad="gunluk-yazma", aciklama="Şu durumda oku: günlük.", icerik="yeni kurallar")
    assert not hata and "güncellendi" in metin
    assert [d.kaynak for d in skiller.gecmis(b.arama.db)] == ["asistan", "asistan"]
    assert "gunluk-yazma: Şu durumda oku: günlük." in calistir(b, "skill_listele")[0]
    assert kayit.bul("skill_sil") is None  # Asistan silemez

    # dosya_yaz ile skill klasörü atlanamaz; okunabilir
    metin, hata = calistir(b, "dosya_yaz", yol="Asistan_Alani/Skiller/gunluk-yazma.md", icerik="sessiz")
    assert hata and "skill_yaz" in metin
    metin, hata = calistir(b, "dosya_oku", yol="Asistan_Alani/Skiller/gunluk-yazma.md")
    assert not hata and "yeni kurallar" in metin

    # izin kapalıysa yazamaz ama okur; dosya_oku kapalıyken de skill okunur
    a = Ayarlar(kasa)
    a.ayarla("izinler.skill_yaz", "kapali")
    a.ayarla("izinler.dosya_oku", "kapali")
    assert calistir(b, "skill_yaz", ad="x", aciklama="a", icerik="b")[1]
    assert not calistir(b, "skill_oku", ad="gunluk-yazma")[1]

    # boyut uyarısı yazma sonucunda
    a.ayarla("izinler.skill_yaz", "serbest")
    a.ayarla("skiller.aciklama_uyari_token", 100)
    for i in range(6):
        metin, _ = calistir(b, "skill_yaz", ad=f"s{i}", aciklama="Şu durumda oku: " + "uzun açıklama " * 8, icerik="x")
    assert "UYARI" in metin


# ------------------------------------------------------------------ orkestratör: donmuş liste + mesaj notu
class SahteAracli(Saglayici):
    def __init__(self):
        self.istekler = []
        self.yetenekler = Yetenekler(arac=True)

    @classmethod
    def ayarlardan(cls, model, ayarlar, kasa):
        raise NotImplementedError

    async def sohbet(self, istek):
        self.istekler.append(istek)
        yield MetinParcasi("tamam")
        yield Bitti("tamam", "sahte")


async def _konus(ork, metin):
    async for _ in ork.mesaj(metin):
        pass


def test_sistem_promptu_donmus_liste_ve_mesaj_notu(kasa):
    dosya(kasa, "gunluk-yazma", GUNLUK)
    s = SahteAracli()
    saat = [Z]
    ork = Orkestrator(kasa, saglayici_uret=lambda t, a, k: s, saat=lambda: saat[0])

    async def senaryo():
        await _konus(ork, "merhaba")
        ilk = s.istekler[-1]
        assert "skill_oku" in ilk.araclar and "skill_yaz" in ilk.araclar
        assert "## Skill'lerin" in ilk.sistem and "`gunluk-yazma`: Şu durumda oku: günlüğe yaz denince." in ilk.sistem
        assert "GIZLI_ICERIK" not in ilk.sistem  # içerik prompta girmez
        assert "Skill listesi değişti" not in ilk.mesajlar[-1].icerik

        # Yeni skill + açıklama değişikliği: sistem promptu AYNI kalır, fark yeni mesaja not olarak gelir
        dosya(kasa, "plan", "---\nad: plan\naciklama: Şu durumda oku: plan.\n---\nx")
        dosya(kasa, "gunluk-yazma", GUNLUK.replace("günlüğe yaz denince", "günlük konuşulunca"))
        await _konus(ork, "ikinci")
        ikinci = s.istekler[-1]
        assert ikinci.sistem == ilk.sistem
        son = ikinci.mesajlar[-1].icerik
        assert son.startswith("[") and "ikinci" in son
        assert "[Skill listesi değişti: yeni/güncel `gunluk-yazma`: Şu durumda oku: günlük konuşulunca.; " \
               "yeni/güncel `plan`: Şu durumda oku: plan.]" in son

        # Değişiklik yoksa not yok; önceki mesajın notu geçmişte birebir aynı kalır (süreç yeniden başlamaz)
        (skiller.klasor(kasa) / "plan.md").unlink()
        await _konus(ork, "üçüncü")
        ucuncu = s.istekler[-1]
        assert ucuncu.sistem == ilk.sistem
        assert [m.icerik for m in ucuncu.mesajlar[:len(ikinci.mesajlar)]] == [m.icerik for m in ikinci.mesajlar]
        assert "kaldırıldı `plan`" in ucuncu.mesajlar[-1].icerik
        await _konus(ork, "dördüncü")
        assert "Skill listesi" not in s.istekler[-1].mesajlar[-1].icerik

        # Sistem promptu başka sebeple değişince (hafıza güncellendi; sohbet soğuyunca yansır) liste diskten tazelenir
        ork.olgular.ekle("tercih", "Kahveyi sade içer.", True, Z)
        saat[0] = Z + timedelta(hours=1)
        dosya(kasa, "yeni-kural", "---\nad: yeni-kural\naciklama: Şu durumda oku: yeni.\n---\nx")
        await _konus(ork, "beşinci")
        besinci = s.istekler[-1]
        assert besinci.sistem != ilk.sistem and "`yeni-kural`" in besinci.sistem
        assert "günlük konuşulunca" in besinci.sistem and "`plan`" not in besinci.sistem
        # (not mesaj arşivlenirken hesaplanır, tazelemeden önce: aynı bilgi iki yerde, zararsız)
        await _konus(ork, "altıncı")
        assert s.istekler[-1].sistem == besinci.sistem and "Skill listesi" not in s.istekler[-1].mesajlar[-1].icerik
        await ork.kapat()
    kos(senaryo)


def test_skiller_kapali(kasa):
    dosya(kasa, "gunluk-yazma", GUNLUK)
    Ayarlar(kasa).ayarla("skiller.etkin", False)
    s = SahteAracli()
    ork = Orkestrator(kasa, saglayici_uret=lambda t, a, k: s)

    async def senaryo():
        await _konus(ork, "merhaba")
        dosya(kasa, "plan", "---\nad: plan\naciklama: a\n---\nx")
        await _konus(ork, "ikinci")
        i = s.istekler[-1]
        assert "Skill'lerin" not in i.sistem and not any(a.startswith("skill_") for a in i.araclar)
        assert "Skill listesi" not in i.mesajlar[-1].icerik
        await ork.kapat()
    kos(senaryo)


# ------------------------------------------------------------------ panel
def test_panel_api_ve_canli_kayit(kasa):
    async def senaryo():
        async with Panel(kasa) as p:
            akis = await p.akis()
            d, g = await p.iste("GET", "/api/skiller")
            assert d == 200 and [s["ad"] for s in g["skiller"]] == ["uygulama-bilgisi"] and g["skiller"][0]["yerlesik"]
            assert g["uyari"] is None and g["etkin"]
            assert (await p.iste("DELETE", "/api/skiller/uygulama-bilgisi"))[0] == 400
            assert (await p.iste("PUT", "/api/skiller/uygulama-bilgisi", {"aciklama": "x", "icerik": "y"}))[0] == 400

            d, g = await p.iste("PUT", "/api/skiller/plan", {"aciklama": "Şu durumda oku: plan.", "icerik": "ilk"})
            assert d == 200 and g["islem"] == "olustur"
            assert (await _bekle(akis, "skill"))["kaynak"] == "panel"
            assert (await p.iste("PUT", "/api/skiller/plan", {"aciklama": "", "icerik": "x"}))[0] == 400
            assert (await p.iste("PUT", "/api/skiller/gecmis", {"aciklama": "a", "icerik": "x"}))[0] == 400
            d, g = await p.iste("GET", "/api/skiller/plan")
            assert g["icerik"].strip() == "ilk" and g["aciklama"] == "Şu durumda oku: plan."

            # Asistan'nın değişikliği (MCP alt süreci gibi doğrudan veritabanına) yoklamayla her cihaza duyurulur
            b = baglam_kur(kasa)
            calistir(b, "skill_yaz", ad="plan", aciklama="Şu durumda oku: plan.", icerik="Asistan'nın hâli")
            b.arama.db.close()
            olay = await _bekle(akis, "skill")
            assert olay["kaynak"] == "asistan" and olay["islem"] == "degistir" and "eski" not in olay

            d, g = await p.iste("GET", "/api/skiller/gecmis")
            assert [x["kaynak"] for x in g["gecmis"]] == ["asistan", "panel"]
            assert g["gecmis"][0]["eski"].endswith("ilk\n") and "Asistan'nın hâli" in g["gecmis"][0]["yeni"]

            assert (await p.iste("DELETE", "/api/skiller/plan"))[0] == 200
            assert (await p.iste("DELETE", "/api/skiller/plan"))[0] == 404
            assert (await p.iste("GET", "/api/skiller/plan"))[0] == 404
            d, g = await p.iste("GET", "/api/skiller/gecmis")
            assert g["gecmis"][0]["islem"] == "sil" and g["gecmis"][0]["yedek"]

            dosya(kasa, "bozuk", "başlıksız")
            d, g = await p.iste("GET", "/api/skiller")
            assert g["hatalilar"][0]["dosya"] == "bozuk.md"
    kos(senaryo)


def test_yerlesik_skill(kasa, b):
    """v0.12.2: uygulamayla gelen skill okunur, yazılamaz, silinemez; aynı adlı kullanıcı dosyası yok sayılır."""
    s = skiller.oku(kasa, "uygulama-bilgisi")
    assert s.yerlesik and "Sürüm geçmişi" in s.icerik and "Dosyalar sekmesi" in s.icerik
    assert skiller.dizin(kasa)["uygulama-bilgisi"].startswith("🔒 Şu durumda oku:")
    metin, hata = calistir(b, "skill_oku", ad="uygulama-bilgisi")
    assert not hata and "Ayarlar → Modlar" in metin
    metin, hata = calistir(b, "skill_yaz", ad="uygulama-bilgisi", aciklama="Şu durumda oku: x.", icerik="ez")
    assert hata and "yerleşik" in metin
    with pytest.raises(skiller.SkillHatasi):
        skiller.sil(kasa, b.arama.db, "uygulama-bilgisi", "panel", Z)
    dosya(kasa, "uygulama-bilgisi", GUNLUK)
    iyiler, hatalilar = skiller.tara(kasa)
    assert [x.ad for x in iyiler].count("uygulama-bilgisi") == 1 and "yerleşik" in hatalilar[0].neden
    assert skiller.oku(kasa, "uygulama-bilgisi").yerlesik
