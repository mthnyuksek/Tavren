"""v0.9: hatırlatmalar ve zamanlanmış görevler (kayıt, tekrar, zamanlayıcı, araçlar, panel, Telegram, CLI)."""

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from test_panel import Panel, Sahte as PanelSahte
from test_telegram import BEN, Ortam, Sahte as TgSahte, bekle

from tavren.araclar import kayit
from tavren.araclar.kayit import AracBaglami
from tavren.cekirdek import yetenekler
from tavren.cekirdek.ayarlar import Ayarlar
from tavren.cekirdek.gorevler import GorevHatasi, Gorevler, sonraki, tekrar_coz, tekrar_metni, utc_iso, yerel
from tavren.cekirdek.kasa import Kasa
from tavren.cekirdek.orkestrator import Orkestrator
from tavren.cekirdek.zamanlayici import Zamanlayici
from tavren.depolama import veritabani
from tavren.istemciler import cli
from tavren.saglayicilar.temel import Yetenekler


@pytest.fixture
def kasa(tmp_path):
    k = Kasa.olustur(tmp_path / "K")
    a = Ayarlar(k)
    a.ayarla("telegram.yoklama_saniye", 1)
    a.ayarla("telegram.duzenleme_saniye", 0.5)
    return k


def _yerel_simdi(dk=0):
    return (datetime.now(timezone.utc) + timedelta(minutes=dk)).astimezone().replace(tzinfo=None, microsecond=0)


def kos(f):
    return asyncio.run(f())


# ------------------------------------------------------------------ tekrar kuralı
def test_tekrar_coz():
    assert tekrar_coz("") == "" and tekrar_coz("yok") == ""
    assert tekrar_coz("Günlük") == "gunluk"
    assert tekrar_coz("hafta içi") == "haftaici"
    assert tekrar_coz("haftalik:Cuma,pzt,çar,pzt") == "haftalik:pzt,car,cum"
    assert tekrar_coz("aralik:90") == "aralik:90"
    for bozuk in ("her saniye", "haftalik:xyz", "haftalik:", "aralik:2", "aralik:abc"):
        with pytest.raises(GorevHatasi):
            tekrar_coz(bozuk)
    assert tekrar_metni("haftalik:pzt,per") == "her Pazartesi, Perşembe"
    assert tekrar_metni("aralik:120") == "her 2 saatte bir"
    assert tekrar_metni("aralik:45") == "her 45 dakikada bir"


def test_sonraki_zaman():
    cuma = datetime(2026, 11, 20, 8, 0)  # 20 Kasım 2026 Cuma
    assert cuma.weekday() == 4
    assert sonraki("", cuma, cuma, cuma) is None
    assert sonraki("gunluk", cuma, cuma, cuma) == datetime(2026, 11, 21, 8, 0)
    assert sonraki("haftaici", cuma, cuma, cuma) == datetime(2026, 11, 23, 8, 0)  # pazartesi
    assert sonraki("haftalik", cuma, cuma, cuma) == datetime(2026, 11, 27, 8, 0)
    assert sonraki("haftalik:pzt,per", cuma, cuma, cuma) == datetime(2026, 11, 23, 8, 0)
    # kaçırılanlar atlanır: üç gün kapalı kaldıysa bir sonraki gelecekteki zamana
    assert sonraki("gunluk", cuma, cuma, datetime(2026, 11, 23, 12, 0)) == datetime(2026, 11, 24, 8, 0)
    # aylık: 31'i kısa ayda son güne, sonra yine 31'e
    ocak31 = datetime(2027, 1, 31, 9, 30)
    subat = sonraki("aylik", ocak31, ocak31, ocak31)
    assert subat == datetime(2027, 2, 28, 9, 30)
    assert sonraki("aylik", ocak31, subat, subat) == datetime(2027, 3, 31, 9, 30)
    # aralık
    assert sonraki("aralik:90", cuma, cuma, cuma) == datetime(2026, 11, 20, 9, 30)
    assert sonraki("aralik:60", cuma, cuma, datetime(2026, 11, 20, 10, 15)) == datetime(2026, 11, 20, 11, 0)


def test_kayit_ekle_ilerlet_iptal(kasa):
    db = veritabani.ac(kasa.veritabani_yolu)
    g = Gorevler(db)
    simdi = datetime.now(timezone.utc)
    with pytest.raises(GorevHatasi, match="geçmişte"):
        g.ekle("hatirlatma", "geç", _yerel_simdi(-10), simdi)
    with pytest.raises(GorevHatasi):
        g.ekle("baska", "x", _yerel_simdi(10), simdi)
    with pytest.raises(GorevHatasi):
        g.ekle("hatirlatma", "  ", _yerel_simdi(10), simdi)

    # haftaici kuralına uymayan güne kurulan görev ilk hafta içi gününe kayar
    cumartesi = _yerel_simdi(60 * 24 * 7)
    while cumartesi.weekday() != 5:
        cumartesi += timedelta(days=1)
    h = g.ekle("gorev", "rapor", cumartesi, simdi, "haftaici")
    assert yerel(h.zaman).weekday() == 0

    tek = g.ekle("hatirlatma", "su iç", _yerel_simdi(5), simdi)
    tekrarli = g.ekle("hatirlatma", "ilaç", _yerel_simdi(5), simdi, "gunluk")
    assert [x.id for x in g.bekleyenler()] == [tek.id, tekrarli.id, h.id]
    sonra = simdi + timedelta(minutes=6)
    assert [x.id for x in g.zamani_gelenler(sonra)] == [tek.id, tekrarli.id]

    assert g.ilerlet(tek, sonra, calisti=True).durum == "bitti"
    assert g.ilerlet(tek, sonra, calisti=True) is None  # ikinci kez alınamaz
    yeni = g.ilerlet(tekrarli, sonra, calisti=True)
    assert yeni.durum == "bekliyor" and yerel(yeni.zaman) == yerel(tekrarli.zaman) + timedelta(days=1)
    assert yeni.calisma_sayisi == 1

    assert g.iptal(h.id) and not g.iptal(h.id)
    assert {x.durum for x in g.gecmis()} == {"bitti", "iptal"}
    db.close()


# ------------------------------------------------------------------ zamanlayıcı
def test_zamanlayici_gecikme_kurallari(kasa):
    async def f():
        db = veritabani.ac(kasa.veritabani_yolu)
        g = Gorevler(db)
        olusturma = datetime.now(timezone.utc) - timedelta(days=2)
        an = olusturma.astimezone().replace(tzinfo=None, microsecond=0) + timedelta(minutes=1)
        eski_hatirlatma = g.ekle("hatirlatma", "eski", an, olusturma)
        eski_gorev = g.ekle("gorev", "hava", an, olusturma)
        eski_tekrarli = g.ekle("hatirlatma", "her gün", an, olusturma, "gunluk")
        yeni = g.ekle("hatirlatma", "şimdi", _yerel_simdi(), datetime.now(timezone.utc))

        calisanlar = []

        async def calistir(gorev, gecikme):
            calisanlar.append((gorev.metin, gecikme))
            return "olmadı" if gorev.metin == "şimdi" else None

        z = Zamanlayici(db, Ayarlar(kasa).al, calistir)
        assert await z.tur() == 2
        assert [m for m, _ in calisanlar] == ["eski", "şimdi"]
        assert calisanlar[0][1] > timedelta(days=1)
        assert g.al(eski_hatirlatma.id).durum == "bitti"
        assert g.al(eski_gorev.id).durum == "kacirildi"
        t = g.al(eski_tekrarli.id)
        assert t.durum == "bekliyor" and t.calisma_sayisi == 0 and yerel(t.zaman) > _yerel_simdi()
        assert g.al(yeni.id).son_hata == "olmadı"
        assert await z.tur() == 0
        db.close()
    kos(f)


# ------------------------------------------------------------------ araçlar
def _baglam(kasa):
    from tavren.araclar.mcp_sunucu import arama_kur
    return AracBaglami(kasa=kasa, arama=arama_kur(kasa))


def test_gorev_araclari(kasa):
    b = _baglam(kasa)
    kur, listele, iptal = (kayit.bul(a) for a in ("gorev_kur", "gorevleri_listele", "gorev_iptal"))
    metin, hata = kayit.calistir_denetimli(listele, b, {})
    assert not hata and "yok" in metin

    metin, hata = kayit.calistir_denetimli(kur, b, {"metin": "Çay demlendi, bak istersen.", "dakika_sonra": 10})
    assert not hata and metin.startswith("Kuruldu: #1 [hatırlatma]") and "bir kez" in metin
    zaman = (_yerel_simdi(60 * 24)).strftime("%Y-%m-%d") + " 08:30"
    metin, hata = kayit.calistir_denetimli(kur, b, {"tur": "gorev", "metin": "Hava durumuna bak", "zaman": zaman,
                                                    "tekrar": "haftaici"})
    assert not hata and "[görev]" in metin and "08:30" in metin and "hafta içi" in metin

    for bozuk in ({"metin": "x"}, {"metin": "x", "zaman": "yarın"}, {"metin": "x", "dakika_sonra": -3},
                  {"metin": "x", "zaman": "2020-01-01 10:00"}, {"metin": "x", "dakika_sonra": 5, "tekrar": "bazen"}):
        metin, hata = kayit.calistir_denetimli(kur, b, bozuk)
        assert hata, bozuk

    metin, _ = kayit.calistir_denetimli(listele, b, {})
    assert "#1" in metin and "#2" in metin
    metin, hata = kayit.calistir_denetimli(iptal, b, {"no": 1})
    assert not hata and metin.startswith("İptal edildi: #1")
    assert kayit.calistir_denetimli(iptal, b, {"no": 1})[1]
    assert "#1" not in kayit.calistir_denetimli(listele, b, {})[0]
    assert kayit.calistir_denetimli(iptal, b, {"no": 99})[1]

    Ayarlar(kasa).ayarla("izinler.gorev", "kapali")
    metin, hata = kayit.calistir_denetimli(kur, b, {"metin": "x", "dakika_sonra": 5})
    assert hata and "kapatılmış" in metin
    b.arama.db.close()


def test_araclar_modele_verilir_ve_yeteneklerde(kasa):
    ork = Orkestrator(kasa, saglayici_uret=lambda t, a, k: None)
    s = PanelSahte(arac=True)
    s.yetenekler = Yetenekler(arac=True)
    araclar = ork.araclar(s)
    assert {"gorev_kur", "gorevleri_listele", "gorev_iptal"} <= set(araclar)
    assert "zamanlanmış görev" in ork.sistem(araclar)
    assert f"Araçların ({len(araclar)}) tanımlarıyla" in yetenekler.metin(araclar, "Mete")  # v0.18.3: satır satır değil
    assert ork.durum()["bekleyen_gorev"] == 0
    asyncio.run(ork.kapat())


# ------------------------------------------------------------------ panel + Telegram
def test_hatirlatma_ve_gorev_telegram_ve_sohbete_gider(kasa):
    Ayarlar(kasa).ayarla("gorevler.etkin", False)  # turu testte elle çalıştırıyoruz

    async def f():
        async with Ortam(kasa, TgSahte(("Bugün ", "yağmur yok."))) as o:
            g = Gorevler(o.ork._db)
            simdi = datetime.now(timezone.utc)
            g.ekle("hatirlatma", "Annenle konuşacaktın.", _yerel_simdi(), simdi)
            g.ekle("gorev", "Hava durumuna bak", _yerel_simdi(), simdi)
            assert await o.api.zamanlayici.tur() == 2
            await bekle(lambda: len(o.tg.gonderilen(BEN)) >= 2)
            assert o.tg.gonderilen(BEN) == ["⏰ Annenle konuşacaktın.", "Bugün yağmur yok."]
            son = o.ork.arsiv.son(10)
            assert [(m.rol, m.kanal) for m in son] == [("asistan", "zamanlayici"), ("kullanici", "zamanlayici"),
                                                      ("asistan", "zamanlayici")]
            assert son[0].ek == {"gorev": 1, "tur": "hatirlatma"} and son[1].ek == {"gorev": 2}
            # model görevi etiketli görür, önceki hatırlatmayı da kendi mesajı olarak
            mesajlar = o.saglayici.istekler[-1].mesajlar
            assert mesajlar[-1].icerik.endswith("· zamanlanmış görev] Hava durumuna bak")
            assert mesajlar[-2].rol == "asistan" and mesajlar[-2].icerik == "Annenle konuşacaktın."
            assert [x.durum for x in g.gecmis()] == ["bitti", "bitti"]
    kos(f)


def test_zamanlayici_dongusu_ve_telegram_kapali(kasa):
    Ayarlar(kasa).ayarla("gorevler.kontrol_saniye", 5)
    Ayarlar(kasa).ayarla("gorevler.telegram", False)

    async def f():
        async with Ortam(kasa) as o:
            g = Gorevler(o.ork._db)
            g.ekle("hatirlatma", "kalk", _yerel_simdi(), datetime.now(timezone.utc))
            o.api.zamanlayici.uyandir()
            await bekle(lambda: g.bekleyenler() == [])
            await bekle(lambda: o.ork.arsiv.sayi() == 1)
            await asyncio.sleep(0.2)
            assert o.tg.gonderilen(BEN) == []
    kos(f)


def test_panel_gorev_api(kasa):
    Ayarlar(kasa).ayarla("gorevler.etkin", False)

    async def f():
        async with Panel(kasa) as p:
            d, v = await p.iste("GET", "/api/gorevler")
            assert d == 200 and v["bekleyenler"] == [] and v["calisiyor"] is False
            zaman = _yerel_simdi(120).strftime("%Y-%m-%dT%H:%M")
            d, v = await p.iste("POST", "/api/gorevler", {"tur": "gorev", "metin": "Haberlere bak", "zaman": zaman,
                                                          "tekrar": "gunluk"})
            assert d == 201 and v["gorev"]["kaynak"] == "panel" and v["gorev"]["tekrar_metni"] == "her gün"
            assert (await p.iste("POST", "/api/gorevler", {"metin": "x", "zaman": "2020-01-01T10:00"}))[0] == 400
            assert (await p.iste("POST", "/api/gorevler", {"metin": "x", "zaman": "dün"}))[0] == 400
            d, v = await p.iste("GET", "/api/gorevler")
            assert len(v["bekleyenler"]) == 1 and v["bekleyenler"][0]["zaman_metni"].endswith(zaman[-5:])
            assert (await p.iste("DELETE", "/api/gorevler/1"))[0] == 200
            assert (await p.iste("DELETE", "/api/gorevler/1"))[0] == 404
            d, v = await p.iste("GET", "/api/gorevler")
            assert v["bekleyenler"] == [] and v["gecmis"][0]["durum"] == "iptal"
    kos(f)


def test_panel_hatirlatma_canli_yayin(kasa):
    Ayarlar(kasa).ayarla("gorevler.etkin", False)

    async def f():
        from test_panel import _bekle
        async with Panel(kasa) as p:
            akis = await p.akis()
            Gorevler(p.ork._db).ekle("hatirlatma", "Toplantı 10 dakika sonra.", _yerel_simdi(), datetime.now(timezone.utc))
            await p.api.zamanlayici.tur()
            m = await _bekle(akis, "mesaj")
            assert m["kanal"] == "zamanlayici" and m["ek"]["tur"] == "hatirlatma"
            h = await _bekle(akis, "hatirlatma")
            assert h["metin"] == "Toplantı 10 dakika sonra."
            p._okuyucu.cancel()
    kos(f)


# ------------------------------------------------------------------ CLI
def test_cli_gorev(kasa, capsys):
    zaman = _yerel_simdi(60).strftime("%Y-%m-%d %H:%M")
    assert cli.main(["gorev", "ekle", zaman, "Ekmek al", "--tekrar", "haftalik:pzt", "--kasa", str(kasa.kok)]) == 0
    assert "Kuruldu: #1" in capsys.readouterr().out
    assert cli.main(["gorev", "ekle", "2020-01-01 10:00", "x", "--kasa", str(kasa.kok)]) == 1
    assert cli.main(["gorev", "liste", "--kasa", str(kasa.kok)]) == 0
    assert "Ekmek al" in capsys.readouterr().out
    assert cli.main(["gorev", "iptal", "1", "--kasa", str(kasa.kok)]) == 0
    assert cli.main(["gorev", "iptal", "1", "--kasa", str(kasa.kok)]) == 1
    assert cli.main(["gorev", "liste", "--gecmis", "5", "--kasa", str(kasa.kok)]) == 0
    assert "[iptal]" in capsys.readouterr().out
