"""oturumu_kapat (mod oturum_guvenligi): yalnızca izinli kasada görünür; kapı ve panel oturumlarını cevap
bittikten sonra kapatır; başka kasaya dokunmaz. Tüm oturumlar geçici klasörlerdedir."""

import asyncio
import os

import pytest

from tavren import modlar
from tavren.araclar import kayit, mcp_sunucu
from tavren.cekirdek.ayarlar import Ayarlar
from tavren.cekirdek.kasa import Kasa
from tavren.istemciler.panel import oturum_kapatma
from tavren.kapi.ayarlar import KapiAyarlari
from tavren.kapi.hesaplar import Hesaplar
from tavren.saglayicilar.temel import Bitti, MetinParcasi
from test_kapi import PAROLA, Ortam, giris, iste
from test_panel import Panel, Sahte, _bekle

ARAC = "oturumu_kapat"


def kos(f):
    return asyncio.run(f())


@pytest.fixture(autouse=True)
def yalitim(tmp_path, monkeypatch):
    """Kapı klasörü = tmp_path/kapi: gerçek oturumlara asla dokunulmaz."""
    monkeypatch.setenv("ASISTAN_YAPILANDIRMA", str(tmp_path))
    yield
    modlar.kasa_ayarla(None)


def izin_ver(kasa, gecikme=1):
    (kasa.sistem / "ozel_modlar.txt").write_text("oturum_guvenligi\n", encoding="utf-8")
    modlar.kasa_ayarla(kasa.kok)
    a = Ayarlar(kasa)
    modlar.ayarla(a, "oturum_guvenligi", True)
    a.ayarla("panel.oturum_kapatma_gecikme_saniye", gecikme)


def arac_cagir(kasa):
    b = mcp_sunucu.baglam_kur(kasa)
    try:
        return kayit.calistir_denetimli(kayit.bul(ARAC), b, {"gerekce": "izinsiz aldım"})
    finally:
        b.arama.db.close()


class Kapatan(Sahte):
    """Cevap verirken gerçek köprüden (MCP sürecinin yaptığı gibi) aracı çağırır."""

    def __init__(self, kasa):
        super().__init__(arac=True)
        self.kasa, self.sonuclar = kasa, []

    async def sohbet(self, istek):
        self.istekler.append(istek)
        assert ARAC in istek.araclar
        ortam = dict(istek.arac_ortami)

        def cagir():
            eski = dict(os.environ)
            os.environ.update(ortam)
            try:
                return arac_cagir(self.kasa)
            finally:
                os.environ.clear()
                os.environ.update(eski)

        self.sonuclar.append(await asyncio.to_thread(cagir))
        yield MetinParcasi("Kapatıyorum.")
        yield Bitti("Kapatıyorum.", "sahte")


def test_yalniz_izinli_kasada_gorunur(tmp_path):
    k = Kasa.olustur(tmp_path / "K")
    modlar.kasa_ayarla(k.kok)
    assert modlar.bul("oturum_guvenligi") is None and kayit.bul(ARAC) is None
    assert "oturum_guvenligi" not in modlar.skill_dosyalari()
    izin_ver(k)
    m = modlar.bul("oturum_guvenligi")
    assert m and not m.sekmesi_var and not m.onay_isteyen and modlar.kullanilabilir_mi(Ayarlar(k), m.ad)
    t = kayit.bul(ARAC)
    assert t.mod == m.ad and t.gunlukle and "İZİNSİZ" in t.aciklama
    assert "oturum_guvenligi" in modlar.skill_dosyalari(Ayarlar(k))
    metin, hata = arac_cagir(k)
    assert hata and "panel" in metin  # köprü yok (terminal)


def test_kapi_oturumlari_cevaptan_sonra_kapanir_baska_kasaya_dokunmaz(tmp_path):
    async def senaryo():
        async with Ortam(tmp_path) as o:
            izin_ver(o.k1)
            o.p1.ork.ayarlar = Ayarlar(o.k1)
            saglayici = Kapatan(o.k1)
            o.p1.saglayici = saglayici
            _, _, _, telefon = await giris(o.port, "metehan", PAROLA)
            _, _, _, bilgisayar = await giris(o.port, "metehan", PAROLA)
            _, _, _, misafir = await giris(o.port, "misafir", PAROLA)
            db = o.p1.api.bildirici.db
            db.execute("INSERT INTO bildirim_abonelikleri (endpoint, p256dh, auth, olusturma) "
                       "VALUES ('https://x.example', 'a', 'b', 'z')")
            db.commit()

            r, w = await asyncio.open_connection("127.0.0.1", o.port)
            w.write(f"GET /api/akis HTTP/1.1\r\nHost: 127.0.0.1:{o.port}\r\nCookie: {bilgisayar}\r\n\r\n".encode())
            await w.drain()
            await asyncio.wait_for(r.readuntil(b"event: merhaba"), 5)

            d, _, _ = await iste(o.port, "POST", "/api/mesaj", {"metin": "telefonu izinsiz aldım, sahibi değilim"},
                                 {"Cookie": telefon})
            assert d in (200, 202)
            await asyncio.wait_for(r.readuntil(b"event: bitti"), 10)
            assert saglayici.sonuclar and not saglayici.sonuclar[0][1], saglayici.sonuclar
            # cevap göründü, oturum henüz açık
            d, _, _ = await iste(o.port, "GET", "/api/durum", basliklar={"Cookie": telefon})
            assert d == 200

            veri = await asyncio.wait_for(r.read(), 10)  # akış sunucudan kapanır
            assert b"event: oturum_kapandi" in veri
            w.close()
            for c in (telefon, bilgisayar):
                d, _, g = await iste(o.port, "GET", "/api/durum", basliklar={"Cookie": c})
                assert d == 401 and g["kod"] == "kapi_giris"
                d, _, _ = await iste(o.port, "GET", "/api/akis", basliklar={"Cookie": c})
                assert d == 401
            d, _, _ = await iste(o.port, "GET", "/api/durum", basliklar={"Cookie": misafir})
            assert d == 200
            assert o.p1.api.bildirici.abonelikler() == []
            # parolayla yeniden girilir
            d, _, _, yeni = await giris(o.port, "metehan", PAROLA)
            assert d == 200 and yeni
            d, _, _ = await iste(o.port, "GET", "/api/durum", basliklar={"Cookie": yeni})
            assert d == 200

    kos(senaryo)


def test_dogrudan_panel_sifreli(tmp_path):
    k = Kasa.olustur(tmp_path / "K")
    izin_ver(k, gecikme=0)

    async def senaryo():
        s = Kapatan(k)
        async with Panel(k, s) as p:
            p.erisim.sifre_belirle("panel-sifresi-1")
            p.cerez = f"{p.api.cerez_adi}={p.erisim.oturum_ac('telefon')}"
            p.erisim.oturum_ac("tablet")
            kuyruk = await p.akis()
            d, _ = await p.iste("POST", "/api/mesaj", {"metin": "izinsiz aldım"})
            assert d in (200, 202)
            await _bekle(kuyruk, "oturum_kapandi", 10)
            assert not s.sonuclar[0][1]
            assert p.erisim.oturumlar() == []
            d, g = await p.iste("GET", "/api/durum")
            assert d == 401 and g["kod"] == "giris_gerekli"

    kos(senaryo)


def test_sifresiz_dogrudan_panelde_kapatilacak_oturum_yok(tmp_path):
    k = Kasa.olustur(tmp_path / "K")
    izin_ver(k, gecikme=0)

    async def senaryo():
        s = Kapatan(k)
        async with Panel(k, s) as p:
            await p.api.cevapla("izinsiz aldım")
            metin, hata = s.sonuclar[0]
            assert hata and "Kapatılacak oturum yok" in metin
            assert p.api._kapatma_bekliyor is None

    kos(senaryo)


def test_yazan_yoksa_reddedilir_ve_panel_kapanirken_uygulanir(tmp_path):
    k = Kasa.olustur(tmp_path / "K")
    izin_ver(k, gecikme=60)

    async def senaryo():
        async with Panel(k) as p:
            p.erisim.sifre_belirle("panel-sifresi-1")
            p.erisim.oturum_ac("telefon")
            for kanal, tur in ((None, None), (None, "zamanlayici"), (None, "uyandirma"), ("sessiz", "panel"),
                               ("arama", None)):
                p.ork._tur_kanal = tur
                c = await p.api._oturum_kapat_koprusu({"kanal": kanal})
                assert not c["tamam"], (kanal, tur)
            assert p.api._kapatma_bekliyor is None and len(p.erisim.oturumlar()) == 1
            p.ork._tur_kanal = "telegram"
            c = await p.api._oturum_kapat_koprusu({})
            assert c["tamam"] and "Telegram" in c["neden"]
            assert len(p.erisim.oturumlar()) == 1  # henüz uygulanmadı
        assert p.erisim.oturumlar() == []          # panel kapanırken kaybolmadı

    kos(senaryo)


def test_kapi_tarafi(tmp_path):
    k1, k2 = Kasa.olustur(tmp_path / "A"), Kasa.olustur(tmp_path / "B")
    assert oturum_kapatma.kapi_oturumlarini_kapat(k1.kok) == oturum_kapatma.KapiSonucu()  # kapı hiç yok
    h = Hesaplar(tmp_path / "kapi", KapiAyarlari(tmp_path / "kapi"))
    h.ekle("ali", PAROLA, k1.kok)
    h._hesapsiz_olmali = lambda kok: None  # eski sürümden kalan ikinci hesap (yenisi eklenemez)
    h.ekle("ayse", PAROLA, k1.kok)
    h.ekle("veli", PAROLA, k2.kok)
    a, b, c = h.oturum_ac("ali"), h.oturum_ac("ayse"), h.oturum_ac("veli")
    s = oturum_kapatma.kapi_oturumlarini_kapat(k1.kok)
    assert s == oturum_kapatma.KapiSonucu(("ali", "ayse"), 2)
    assert h.oturum(a) is None and h.oturum(b) is None and h.oturum(c) == "veli"
    yeni = h.oturum_ac("ali")
    assert h.oturumlari_kapat_once(("ali",), 0) == 0 and h.oturum(yeni) == "ali"  # sonraki giriş kalır
    # kasa kapıya bağlı ama kapı klasörü başka yerde: sessizce "tamam" demez
    s = oturum_kapatma.kapi_oturumlarini_kapat(k1.kok, tmp_path / "baska")
    assert s.sorun and not s.oturum
    # bozuk dosya: hata yükseltmez, sorun bildirir
    (tmp_path / "kapi" / "oturumlar.json").write_text("{bozuk", encoding="utf-8")
    assert oturum_kapatma.kapi_oturumlarini_kapat(k1.kok).sorun
