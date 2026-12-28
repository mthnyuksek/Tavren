"""v0.2 hafıza: bölümleme, sıkıştırma (özet + olgular), katlama, katmanlı bağlam."""

import asyncio
import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from tavren.cekirdek.ayarlar import Ayarlar
from tavren.cekirdek.kasa import Kasa
from tavren.cekirdek.orkestrator import Orkestrator
from tavren.depolama import veritabani
from tavren.hafiza.sikistirma import json_ayikla
from tavren.istemciler import cli
from tavren.saglayicilar.temel import Bitti, MetinParcasi, Saglayici, SaglayiciHatasi


class Saat:
    def __init__(self):
        self.an = datetime(2026, 11, 17, 10, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.an

    def ilerle(self, **kw):
        self.an += timedelta(**kw)


class Sahte(Saglayici):
    """`cevap(istek) -> metin` ile cevap veren sağlayıcı."""

    def __init__(self, cevap=lambda istek: "cevap", hata=None):
        self.cevap, self.hata, self.istekler = cevap, hata, []

    @classmethod
    def ayarlardan(cls, model, ayarlar, kasa):
        raise NotImplementedError

    async def sohbet(self, istek):
        self.istekler.append(istek)
        if self.hata:
            raise self.hata
        metin = self.cevap(istek)
        yield MetinParcasi(metin)
        yield Bitti(metin, "sahte")


@pytest.fixture
def kasa(tmp_path):
    return Kasa.olustur(tmp_path / "K")


@pytest.fixture
def saat():
    return Saat()


def _ork(kasa, saat, sohbet=None, hafiza=None):
    saglayicilar = {"claude_cli:sonnet": sohbet or Sahte(), "claude_cli:haiku": hafiza or Sahte()}
    return Orkestrator(kasa, saglayici_uret=lambda tanim, ay, ks: saglayicilar[tanim], saat=saat)


async def _konus(ork, metin):
    return [o async for o in ork.mesaj(metin)]


def _ozet_cevabi(ozet="Metehan Asistan'yı anlattı.", olgular=(), eskiyen=(), etiketler=()):
    return lambda istek: json.dumps({"ozet": ozet, "olgular": list(olgular), "eskiyen": list(eskiyen),
                                     "etiketler": list(etiketler)}, ensure_ascii=False)


# ------------------------------------------------------------------ göç ve yetişme
def test_v1_veritabani_goc_edilir_ve_eski_arsiv_bolumlenir(tmp_path, kasa):
    yol = tmp_path / "eski.db"
    db = sqlite3.connect(yol)
    db.executescript("BEGIN;" + veritabani.GOCLER[0] + "; PRAGMA user_version = 1; COMMIT;")
    zamanlar = ["2026-11-17T10:00:00.000+00:00", "2026-11-17T10:01:00.000+00:00",
                "2026-11-17T18:00:00.000+00:00", "2026-11-17T18:01:00.000+00:00"]
    for i, z in enumerate(zamanlar):
        db.execute("INSERT INTO mesajlar (zaman, rol, icerik) VALUES (?, ?, ?)",
                   (z, "kullanici" if i % 2 == 0 else "asistan", f"m{i}"))
    db.commit()
    db.close()

    db = veritabani.ac(yol)
    assert veritabani.surum(db) == len(veritabani.GOCLER)
    from tavren.hafiza.bolumler import Bolumler
    b = Bolumler(db, Ayarlar(kasa))
    assert b.yetis(datetime(2026, 11, 18, tzinfo=timezone.utc)) == 4
    assert [x.durum for x in b.liste()] == ["kapali", "kapali"]  # 8 saat sessizlik + bugüne kadar sessizlik
    assert b.liste()[0].kapanis_sebebi == "sessizlik"
    assert db.execute("SELECT COUNT(*) FROM mesajlar WHERE bolum_id IS NULL").fetchone()[0] == 0
    db.close()


# ------------------------------------------------------------------ bölümleme
def test_sessizlik_yeni_bolum_acar(kasa, saat):
    Ayarlar(kasa).ayarla("hafiza.otomatik_sikistirma", False)
    ork = _ork(kasa, saat)

    async def senaryo():
        await _konus(ork, "selam")
        saat.ilerle(minutes=30)
        await _konus(ork, "devam")
        saat.ilerle(hours=4)
        await _konus(ork, "yeni gün")
        await ork.kapat()

    asyncio.run(senaryo())
    ork2 = _ork(kasa, saat)
    bolumler = ork2.bolumler.liste()
    assert [(x.durum, x.kapanis_sebebi) for x in bolumler] == [("kapali", "sessizlik"), ("acik", None)]
    assert len(ork2.arsiv.bolum_mesajlari(bolumler[0].id)) == 4
    asyncio.run(ork2.kapat())


def test_boyut_siniri_bolumu_kapatir(kasa, saat):
    ay = Ayarlar(kasa)
    ay.ayarla("hafiza.otomatik_sikistirma", False)
    ay.ayarla("hafiza.bolum_azami_token", 1000)
    ork = _ork(kasa, saat)

    async def senaryo():
        await _konus(ork, "kısa")
        assert ork.bolumler.acik() is not None
        await _konus(ork, "x" * 3100)  # ~1000 token
        assert ork.bolumler.acik() is None
        await _konus(ork, "sonraki")
        await ork.kapat()

    asyncio.run(senaryo())
    ork2 = _ork(kasa, saat)
    assert [(x.durum, x.kapanis_sebebi) for x in ork2.bolumler.liste()] == [("kapali", "boyut"), ("acik", None)]
    asyncio.run(ork2.kapat())


# ------------------------------------------------------------------ sıkıştırma
def test_kapanan_bolum_ozetlenir_olgular_cikar_baglama_girer(kasa, saat):
    sohbet = Sahte()
    hafiza = Sahte()
    ork = _ork(kasa, saat, sohbet, hafiza)
    eski = ork.olgular.ekle("tercih", "Metehan çayı şekerli içer.", True, saat())

    async def senaryo():
        await _konus(ork, "Artık çayı şekersiz içiyorum.")
        await _konus(ork, "Cuma günü dişçim var.")
        ids = [m.id for m in ork.arsiv.son(10)]
        hafiza.cevap = _ozet_cevabi(
            ozet="Metehan çay alışkanlığını ve dişçi randevusunu anlattı.",
            olgular=[
                {"tur": "tercih", "metin": "Metehan çayı şekersiz içiyor.", "kalici": True, "kaynak": [ids[0], 9999]},
                {"tur": "tarih", "metin": "Metehan'ın 20 Kasım 2026 Cuma dişçi randevusu var.", "kalici": False,
                 "kaynak": [ids[2]]},
                {"tur": "bilgi", "metin": "   "},  # boş: atlanır
            ],
            eskiyen=[eski, 12345],
        )
        saat.ilerle(hours=5)
        await _konus(ork, "Günaydın")  # sessizlik eski bölümü kapatır, iş arka planda başlar
        await ork.isleri_bekle()
        await _konus(ork, "Ne konuşmuştuk?")
        sicak = sohbet.istekler[-1].sistem  # v0.10.3: sohbet sıcakken hafıza görüntüsü donuk (önbellek bozulmasın)
        saat.ilerle(hours=1)                 # tazeleme_bekleme_dk (55) geçti: önbellek zaten soğudu
        await _konus(ork, "Bugün nasılsın?")
        await ork.kapat()
        assert "Metehan çayı şekersiz içiyor." not in sicak and "şekerli" in sicak
        return ids

    ids = asyncio.run(senaryo())

    istek = hafiza.istekler[0]
    assert istek.bagimsiz and len(istek.mesajlar) == 1
    girdi = istek.mesajlar[0].icerik
    assert f"#{ids[0]} " in girdi and "Artık çayı şekersiz" in girdi
    assert f"[{eski}] (tercih) Metehan çayı şekerli içer." in girdi  # bilinen olgular verilir

    ork2 = _ork(kasa, saat)
    ilk = ork2.bolumler.liste()[0]
    assert ilk.durum == "ozetlendi" and "dişçi" in ilk.ozet and ilk.ozet_modeli == "sahte"
    assert ork2.olgular.al(eski).durum == "eskidi"
    aktif = ork2.olgular.aktifler()
    assert [o.metin for o in aktif] == ["Metehan çayı şekersiz içiyor.",
                                        "Metehan'ın 20 Kasım 2026 Cuma dişçi randevusu var."]
    assert aktif[0].kalici and aktif[0].kaynak == (ids[0],) and aktif[0].bolum_id == ilk.id
    assert [o.metin for o in ork2.olgular.aktifler(yalniz_kalici=True)] == ["Metehan çayı şekersiz içiyor."]

    sistem = sohbet.istekler[-1].sistem
    assert "Kullanıcı hakkında bildiklerin" in sistem
    assert "Metehan çayı şekersiz içiyor." in sistem and "şekerli" not in sistem
    assert "Metehan çay alışkanlığını ve dişçi randevusunu anlattı." in sistem
    asyncio.run(ork2.kapat())


def test_json_olmayan_cevap_duz_ozet_olur(kasa, saat):
    ork = _ork(kasa, saat, hafiza=Sahte(lambda istek: "Sadece düz bir özet."))

    async def senaryo():
        await _konus(ork, "selam")
        saat.ilerle(hours=5)
        n = await ork.isleri_simdi_yap()
        await ork.kapat()
        return n

    assert asyncio.run(senaryo()) == 2  # özet + (JSON gelmediği için) ayrı etiketleme denemesi
    ork2 = _ork(kasa, saat)
    assert ork2.bolumler.liste()[0].ozet == "Sadece düz bir özet."
    assert ork2.olgular.sayi() == 0
    asyncio.run(ork2.kapat())


def test_hafiza_hatasi_bolumu_kaybetmez(kasa, saat):
    hafiza = Sahte(hata=SaglayiciHatasi("limit doldu"))
    ork = _ork(kasa, saat, hafiza=hafiza)

    async def senaryo():
        await _konus(ork, "selam")
        saat.ilerle(hours=5)
        await _konus(ork, "yine selam")
        await ork.isleri_bekle()
        assert ork.son_is_hatasi == "limit doldu"
        assert ork.bolumler.liste()[0].durum == "kapali"
        assert "hafiza_hatasi" in ork.durum()

        hafiza.hata, hafiza.cevap = None, _ozet_cevabi("Selamlaştık.")
        await _konus(ork, "bir daha")  # yeniden tetiklenir
        await ork.isleri_bekle()
        assert ork.bolumler.liste()[0].durum == "ozetlendi"
        assert ork.son_is_hatasi is None
        await ork.kapat()

    asyncio.run(senaryo())


def test_katlama_uzun_ozet_uretir(kasa, saat):
    Ayarlar(kasa).ayarla("hafiza.bolum_ozeti_sayisi", 2)
    sayac = iter(range(100))

    def cevap(istek):
        if "uzun vadeli özette birleştirmek" in istek.sistem:
            assert "Bölüm 0 özeti" in istek.mesajlar[0].icerik
            return "Kasım ortasında birçok şey konuşuldu."
        return json.dumps({"ozet": f"Bölüm {next(sayac)} özeti", "olgular": [], "eskiyen": [], "etiketler": []})

    sohbet = Sahte()
    ork = _ork(kasa, saat, sohbet, Sahte(cevap))

    async def senaryo():
        for i in range(3):
            await _konus(ork, f"konu {i}")
            saat.ilerle(hours=5)
        await ork.isleri_simdi_yap()
        await _konus(ork, "son")
        await ork.kapat()

    asyncio.run(senaryo())
    ork2 = _ork(kasa, saat)
    assert [b.durum for b in ork2.bolumler.liste()] == ["katlandi", "katlandi", "ozetlendi", "acik"]
    assert ork2.bolumler.uzun_ozet().icerik == "Kasım ortasında birçok şey konuşuldu."
    sistem = sohbet.istekler[-1].sistem
    assert "Kasım ortasında birçok şey konuşuldu." in sistem
    assert "Bölüm 2 özeti" in sistem and "Bölüm 0 özeti" not in sistem
    asyncio.run(ork2.kapat())


def test_otomatik_sikistirma_kapaliyken_is_yapilmaz(kasa, saat):
    Ayarlar(kasa).ayarla("hafiza.otomatik_sikistirma", False)
    hafiza = Sahte(_ozet_cevabi())
    ork = _ork(kasa, saat, hafiza=hafiza)

    async def senaryo():
        await _konus(ork, "selam")
        saat.ilerle(hours=5)
        await _konus(ork, "selam")
        await ork.isleri_bekle()
        await ork.kapat()

    asyncio.run(senaryo())
    assert hafiza.istekler == []


def test_olgu_butcesi_kalicilari_once_alir(kasa, saat):
    Ayarlar(kasa).ayarla("hafiza.olgu_token_butcesi", 200)
    ork = _ork(kasa, saat)
    for i in range(30):
        ork.olgular.ekle("bilgi", f"Geçici bilgi {i:02d} " + "x" * 30, False, saat())
    ork.olgular.ekle("tercih", "Kalıcı tercih.", True, saat())
    sistem = ork.sistem()
    assert "Kalıcı tercih." in sistem
    assert "Geçici bilgi 29" in sistem and "Geçici bilgi 00" not in sistem
    asyncio.run(ork.kapat())


def test_json_ayikla():
    assert json_ayikla('```json\n{"ozet": "a"}\n```') == {"ozet": "a"}
    with pytest.raises(ValueError):
        json_ayikla("yok")


# ------------------------------------------------------------------ CLI
def test_cli_hafiza_komutlari(kasa, saat, capsys):
    saat.an = datetime.now(timezone.utc)  # CLI gerçek saati kullanır: geçici olgu 30 günü aşmış görünmesin
    ork = _ork(kasa, saat)
    o = ork.olgular.ekle("tercih", "Metehan kahveyi sade içer.", True, saat())
    ork.olgular.ekle("gorev", "Raporu bitir.", False, saat())
    asyncio.run(ork.kapat())

    assert cli.main(["hafiza", "olgular", "--kasa", str(kasa.kok)]) == 0
    cikti = capsys.readouterr().out
    assert "Metehan kahveyi sade içer." in cikti and "Raporu bitir." in cikti
    assert cli.main(["hafiza", "profil", "--kasa", str(kasa.kok)]) == 0
    assert "Raporu bitir." not in capsys.readouterr().out
    assert cli.main(["hafiza", "sil", str(o), "--kasa", str(kasa.kok)]) == 0
    assert "Silindi" in capsys.readouterr().out
    assert cli.main(["hafiza", "profil", "--kasa", str(kasa.kok)]) == 0
    assert "henüz olgu yok" in capsys.readouterr().out
    assert cli.main(["hafiza", "baglam", "--kasa", str(kasa.kok)]) == 0
    assert "Raporu bitir." in capsys.readouterr().out
    assert cli.main(["hafiza", "bolumler", "--kasa", str(kasa.kok)]) == 0


# ------------------------------------------------------------------ v0.18.2 ham pencere
def test_ham_pencere_ozetlenmis_bolumleri_yeniden_gondermez(kasa, saat):
    Ayarlar(kasa).ayarla("hafiza.zaman_damgasi", False)
    Ayarlar(kasa).ayarla("hafiza.ham_asgari_mesaj", 2)
    sohbet, hafiza = Sahte(), Sahte(_ozet_cevabi(ozet="Eski konuşmanın özeti."))
    ork = _ork(kasa, saat, sohbet, hafiza)

    async def senaryo():
        await _konus(ork, "eski bir")
        await _konus(ork, "eski iki")
        saat.ilerle(hours=5)              # sessizlik: eski bölüm kapanır, arka planda özetlenir
        await _konus(ork, "yeni bir")
        await ork.isleri_bekle()
        saat.ilerle(hours=1)              # soğudu: hafıza tazelenir
        await _konus(ork, "yeni iki")

    asyncio.run(senaryo())
    son = sohbet.istekler[-1]
    assert [m.icerik for m in son.mesajlar] == ["yeni bir", "cevap", "yeni iki"]
    assert "Eski konuşmanın özeti." in son.sistem

    Ayarlar(kasa).ayarla("hafiza.ham_asgari_mesaj", 5)   # süreklilik: en az son 5 mesaj (eski bölümün cevabı da)
    ork.ayarlar = Ayarlar(kasa)
    assert [m.icerik for m in ork._gecmis()] == ["cevap", "yeni bir", "cevap", "yeni iki", "cevap"]
    ork.ayarlar.ayarla("hafiza.ham_yalniz_acik_bolum", False)  # eski davranış: bütçe kadar her şey
    assert [m.icerik for m in ork._gecmis()][0] == "eski bir"
    asyncio.run(ork.kapat())
