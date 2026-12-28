"""v0.10.2: token kullanımı — adım adım döküm (Claude CLI), kayıt/özet, orkestratör ve hafıza işleri,
araç sonucunun tahmini boyutu, panel İşlemler akışı + filtre, Asistan'nın token_kullanimi aracı."""

import asyncio
import sys
from datetime import datetime, timezone

import pytest

from tavren.araclar import kayit
from tavren.araclar.kayit import calistir_denetimli
from tavren.araclar.mcp_sunucu import baglam_kur
from tavren.cekirdek import tokenler
from tavren.cekirdek.kasa import Kasa
from tavren.cekirdek.orkestrator import Orkestrator
from tavren.saglayicilar.claude_cli import ClaudeCLI
from tavren.saglayicilar.temel import Adim, Bitti, Kullanim, MetinParcasi, Saglayici, SohbetIstegi, Yetenekler

from test_panel import Panel, _bekle, kos as panel_kos
from test_saglayicilar import SAHTE, a as _a, k, kos, topla

Z = datetime(2026, 11, 19, 10, 0, tzinfo=timezone.utc)


@pytest.fixture
def kasa(tmp_path):
    return Kasa.olustur(tmp_path / "K")


# ------------------------------------------------------------------ Claude CLI: adımlar
def test_claude_cli_adimlar_toplam_ve_baglam(tmp_path):
    # azami bağlam: turun toplamı (5+5000+3600+120 = 8725) aşar ama son adımın bağlamı (3+4000+600+70 = 4673) aşmaz
    claude = ClaudeCLI("sonnet", [sys.executable, str(SAHTE)], tmp_path / "c", cevap_zaman_asimi=10, azami_baglam=5000)

    async def senaryo():
        b = await topla(claude, SohbetIstegi("S", (k("ADIMLI"),)))
        assert not claude._taze_gerek  # eskiden toplamla karşılaştırıp gereksiz yere taze süreç açıyordu
        b2 = await topla(claude, SohbetIstegi("S", (k("ADIMLI"), _a(b.metin), k("ADIMLI"))))
        return b, b2, claude.durum()

    b, b2, durum = kos(claude, senaryo)
    assert b2.maliyet_usd == 0.0123  # süreçte birikmiş 0.0246; tur başına fark (v0.10.3 düzeltmesi)
    assert b.kullanim == Kullanim(girdi=5, cikti=120, onbellek_okuma=5000, onbellek_yazma=3600, dusunme=20)
    assert b.adimlar == (Adim(Kullanim(2, 50, 1000, 3000), ("hafizada_ara",)),
                         Adim(Kullanim(3, 70, 4000, 600, 20), ()))
    assert b.maliyet_usd == 0.0123 and durum["baglam_token"] == 4673


# ------------------------------------------------------------------ kayıt + özet
def test_kayit_ozet_ve_metin(kasa):
    db = baglam_kur(kasa).arama.db
    assert tokenler.kaydet(db, Z, "sohbet", "m", Kullanim()) is None  # sayı yoksa kayıt yok
    tokenler.kaydet(db, Z, "sohbet", "claude_cli:sonnet", Kullanim(10, 100, 9000, 1000),
                    (Adim(Kullanim(5, 40, 4000, 1000), ("dosya_oku",)), Adim(Kullanim(5, 60, 5000, 0))),
                    mesaj_id=7, kanal="panel", maliyet_usd=0.02)
    tokenler.kaydet(db, Z, "hafiza", "claude_cli:haiku", Kullanim(2000, 300), ayrinti="ozet")
    from tavren.araclar import islem_gunlugu
    islem_gunlugu.ekle(db, Z, "dosya_oku", {"yol": "x"}, "...", "serbest", 3, 4200)
    islem_gunlugu.ekle(db, Z, "dosya_oku", {"yol": "y"}, "...", "serbest", 3, 800)

    k1 = tokenler.mesajin(db, 7)
    assert k1.toplam_girdi == 10010 and round(k1.onbellek_orani, 3) == 0.899 and k1.adimlar[0]["araclar"] == ["dosya_oku"]
    o = tokenler.ozet(db, Z, 7)
    assert o["toplam"]["adet"] == 2 and o["toplam"]["toplam_girdi"] == 12010 and o["toplam"]["adim"] == 3
    assert set(o["turler"]) == {"sohbet", "hafiza:ozet"} and o["sohbet_ortalama_girdi"] == 10010
    assert o["araclar"] == [{"arac": "dosya_oku", "adet": 2, "toplam": 5000, "en_buyuk": 4200}]
    assert tokenler.ozet(db, datetime(2027, 1, 1, tzinfo=timezone.utc), 7)["toplam"]["adet"] == 0

    m = tokenler.ozet_metni(db, Z, 7)
    assert "önbellekten 9.000" in m and "hafiza:ozet" in m and "dosya_oku: 2 kez, toplam ~5.000" in m
    assert "~$0.02" in m and "2 adım" in m
    db.close()


# ------------------------------------------------------------------ orkestratör + hafıza işi
class KullanimliSahte(Saglayici):
    def __init__(self):
        self.yetenekler = Yetenekler(arac=False)

    @classmethod
    def ayarlardan(cls, model, ayarlar, kasa):
        raise NotImplementedError

    async def sohbet(self, istek):
        yield MetinParcasi("tamam")
        yield Bitti("tamam", "sahte:model", Kullanim(4, 30, 900, 100),
                    adimlar=(Adim(Kullanim(4, 30, 900, 100)),), maliyet_usd=0.001)


def test_orkestrator_ve_hafiza_isi_kaydeder(kasa):
    ork = Orkestrator(kasa, saglayici_uret=lambda t, a, k: KullanimliSahte())

    async def senaryo():
        async for _ in ork.mesaj("selam", kanal="panel"):
            pass
        await ork.sikistirici._cagir("sistem", "metin", "etiket")
        await ork.kapat()
    asyncio.run(senaryo())

    from tavren.depolama import veritabani
    db = veritabani.ac(kasa.veritabani_yolu)
    sohbet, = tokenler.liste(db, 10, "sohbet")
    hafiza, = tokenler.liste(db, 10, "hafiza")
    mesaj = db.execute("SELECT id, icerik FROM mesajlar WHERE rol = 'asistan'").fetchone()
    assert sohbet.mesaj_id == mesaj[0] and sohbet.kanal == "panel" and sohbet.toplam_girdi == 1004
    assert hafiza.ayrinti == "etiket" and hafiza.mesaj_id is None and hafiza.maliyet_usd == 0.001
    db.close()


# ------------------------------------------------------------------ araçlar
def test_arac_sonucu_tahmini_token_ve_asistan_araci(kasa):
    b = baglam_kur(kasa)
    (kasa.asistan_alani / "uzun.md").write_text("kelime " * 4000, encoding="utf-8")
    calistir_denetimli(kayit.bul("dosya_oku"), b, {"yol": "Asistan_Alani/uzun.md"})
    from tavren.araclar import islem_gunlugu
    i, = islem_gunlugu.liste(b.arama.db, 5)
    assert i.tahmini_token > 5000 and len(i.sonuc) <= 2000  # günlükte kısaltılmış, token tamamından

    metin, hata = calistir_denetimli(kayit.bul("token_kullanimi"), b, {})
    assert not hata and "token kaydı yok" in metin
    tokenler.kaydet(b.arama.db, b.saat(), "sohbet", "m", Kullanim(1, 2, 3, 4), mesaj_id=1, kanal="panel")
    metin, hata = calistir_denetimli(kayit.bul("token_kullanimi"), b, {"gun": 30, "son": 3})
    assert not hata and "Son 30 gün" in metin and "Son 1 cevap" in metin and "dosya_oku" in metin
    b.arama.db.close()


# ------------------------------------------------------------------ panel
def test_panel_islemler_akisi_ve_kullanim(kasa):
    async def senaryo():
        async with Panel(kasa, KullanimliSahte()) as p:
            akis = await p.akis()
            await p.iste("POST", "/api/mesaj", {"metin": "selam"})
            await _bekle(akis, "bitti")
            b = baglam_kur(kasa)
            calistir_denetimli(kayit.bul("dosya_listele"), b, {})
            tokenler.kaydet(b.arama.db, b.saat(), "hafiza", "haiku", Kullanim(100, 10), ayrinti="ozet")
            b.arama.db.close()

            d, g = await p.iste("GET", "/api/islemler")
            turler = [x["tur"] for x in g["islemler"]]
            assert sorted(turler) == ["arka_plan", "calistirma", "mesaj"]
            mesaj = next(x for x in g["islemler"] if x["tur"] == "mesaj")
            assert mesaj["metin"] == "tamam" and mesaj["toplam_girdi"] == 1004 and mesaj["kanal"] == "panel"
            assert [x["tur"] for x in (await p.iste("GET", "/api/islemler?tur=calistirma"))[1]["islemler"]] == ["calistirma"]
            assert [x["tur"] for x in (await p.iste("GET", "/api/islemler?tur=mesaj"))[1]["islemler"]] == ["mesaj"]
            assert [x["tur"] for x in (await p.iste("GET", "/api/islemler?tur=arka_plan"))[1]["islemler"]] == ["arka_plan"]

            d, o = await p.iste("GET", "/api/kullanim?gun=1")
            assert d == 200 and o["toplam"]["adet"] == 2 and o["gun"] == 1 and "sohbet" in o["turler"]
    panel_kos(senaryo)


# ------------------------------------------------------------------ önbellek sağlığı (v0.17.1)
def _tur(db, dakika, okuma, yazma, ilk_okuma=None):
    """Bir sohbet turu: ilk adımda `ilk_okuma` okundu (yeniden başlamada yalnızca sabit ön ek)."""
    from datetime import timedelta
    ilk = okuma if ilk_okuma is None else ilk_okuma
    tokenler.kaydet(db, Z + timedelta(minutes=dakika), "sohbet", "m", Kullanim(5, 50, okuma, yazma),
                    (Adim(Kullanim(5, 50, ilk, okuma + yazma - ilk)),))


def test_onbellek_sagligi_hata_ve_normal(kasa):
    db = baglam_kur(kasa).arama.db
    # v0.13.2 hatası: her mesajda süreç yeniden başlıyor (8k okuma, 53k yazma)
    for n in range(12):
        _tur(db, n * 3, 8_000, 53_000)
    s = tokenler.onbellek_sagligi(db, 20, 0.5, 55)
    assert s["uyari"] and s["tur"] == 11 and s["yeniden_baslama"] == 11 and s["oran"] < 0.2
    assert "baglam_esigi" in s["mesaj"]
    assert not tokenler.onbellek_sagligi(db, 20, 0.0, 55)["uyari"]  # 0 = kapalı


def test_onbellek_sagligi_normal_ve_soguk_turlar_sayilmaz(kasa):
    db = baglam_kur(kasa).arama.db
    # her tur 2 saat arayla: önbellek soğuk, hepsi yazıyor ama bu normal → sıcak tur yok, karar yok
    for n in range(10):
        _tur(db, n * 120, 8_000, 40_000)
    s = tokenler.onbellek_sagligi(db, 20, 0.5, 55)
    assert s["tur"] == 0 and not s["yeterli"] and not s["uyari"]
    # sağlıklı konuşma: bir yeniden başlatma, sonra hep okuma
    _tur(db, 2000, 8_000, 40_000)
    for n in range(1, 12):
        _tur(db, 2000 + n * 4, 42_000 + n * 3_000, 3_000)
    s = tokenler.onbellek_sagligi(db, 20, 0.5, 55)
    assert s["yeterli"] and not s["uyari"] and s["oran"] > 0.8 and s["yeniden_baslama"] == 0


def test_onbellek_sagligi_az_tur_karar_vermez(kasa):
    db = baglam_kur(kasa).arama.db
    for n in range(4):
        _tur(db, n, 8_000, 53_000)
    s = tokenler.onbellek_sagligi(db, 20, 0.5, 55)
    assert s["tur"] == 3 and not s["yeterli"] and not s["uyari"]


class YenidenBaslayanSahte(KullanimliSahte):
    async def sohbet(self, istek):
        yield MetinParcasi("tamam")
        yield Bitti("tamam", "sahte:model", Kullanim(4, 30, 8_000, 50_000),
                    adimlar=(Adim(Kullanim(4, 30, 8_000, 50_000)),))


def test_panel_dusuk_oranda_bir_kez_not_ve_durum(kasa):
    async def senaryo():
        async with Panel(kasa, YenidenBaslayanSahte()) as p:
            akis = await p.akis()
            notlar = []

            async def tur_bitsin():  # bitti'den sonra kilit bırakılır, denetim ondan sonra yapılır
                gordu = False
                while True:
                    olay, veri = await asyncio.wait_for(akis.get(), 5)
                    if olay == "bilgi":
                        notlar.append(veri["mesaj"])
                    gordu = gordu or olay == "bitti"
                    if gordu and olay == "durum" and veri.get("mesgul") is False:
                        return

            for n in range(12):
                await p.iste("POST", "/api/mesaj", {"metin": f"m{n}"})
                await tur_bitsin()
            await asyncio.sleep(0.1)
            while not akis.empty():
                olay, veri = akis.get_nowait()
                if olay == "bilgi":
                    notlar.append(veri["mesaj"])
            d, durum = await p.iste("GET", "/api/durum")
            d2, o = await p.iste("GET", "/api/kullanim?gun=1")
            return notlar, durum, o
    notlar, durum, o = panel_kos(senaryo)
    assert o["onbellek_sagligi"]["uyari"] and o["onbellek_sagligi"]["tur"] == 11
    assert "Önbellek okuma oranı düşük" in durum["onbellek_uyarisi"]
    assert len([x for x in notlar if "Önbellek okuma oranı" in x]) == 1  # bir kez
