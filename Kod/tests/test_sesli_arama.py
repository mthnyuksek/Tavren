"""v0.14: sesli arama (v0.15: ayrı oturum). Sahte ses motorları (tests/sahte_ses.py) + sahte sağlayıcı: model indirmez, abonelik harcamaz."""

import asyncio
import base64

import pytest

import sahte_ses
from test_panel import Panel
from tavren.cekirdek.ayarlar import Ayarlar
from tavren.cekirdek.kasa import Kasa
from tavren.cekirdek.orkestrator import Orkestrator
from tavren.saglayicilar.temel import Bitti, MetinParcasi, Saglayici, Yetenekler
from tavren.ses import arama

av = pytest.importorskip("av")


@pytest.fixture
def kasa(tmp_path):
    return Kasa.olustur(tmp_path / "K")


class AkanSahte(Saglayici):
    """Cevabı parça parça akıtır (cümleler parçaların ortasında biter)."""

    def __init__(self, parcalar=("Merhaba Metehan, buradayım", ". Bugün hava güzel", "! Başka bir şey?")):
        self.parcalar, self.istekler = parcalar, []
        self.yetenekler = Yetenekler()

    @classmethod
    def ayarlardan(cls, model, ayarlar, kasa):
        raise NotImplementedError

    async def sohbet(self, istek):
        self.istekler.append(istek)
        for p in self.parcalar:
            yield MetinParcasi(p)
            await asyncio.sleep(0)
        yield Bitti("".join(self.parcalar), "sahte")


def test_cumlelere_bol():
    c, kalan = arama.cumlelere_bol("Merhaba Metehan! Bugün hava çok güzel. Saat 3.5 gibi çık")
    assert c == ["Merhaba Metehan!", "Bugün hava çok güzel."] and kalan == "Saat 3.5 gibi çık"
    # kısa parça bir sonrakine eklenir (kesik ses olmasın)
    c, kalan = arama.cumlelere_bol("Evet. Tamam, hemen bakıyorum. ")
    assert c == ["Evet. Tamam, hemen bakıyorum."] and kalan == ""
    assert arama.cumlelere_bol("Son cümle", son=True) == (["Son cümle"], "")
    assert arama.cumlelere_bol("  ", son=True) == ([], "")
    assert arama.cumlelere_bol("Birinci satır burada\nİkinci satır") == (["Birinci satır burada"], "İkinci satır")


def test_cumle_seslendirici_sirali_ve_son_isareti(kasa):
    a = sahte_ses.kur(kasa)
    sahte_ses.SahteSeslendirici.metinler = []
    gelenler = []

    async def calis():
        s = arama.CumleSeslendirici(kasa, a, gelenler.append)
        s.ekle("İlk cümle burada")
        s.ekle(". **İkinci** cümle de")
        for _ in range(200):
            if gelenler:
                break
            await asyncio.sleep(0.01)
        assert [g.metin for g in gelenler] == ["İlk cümle burada."]  # cevap bitmeden ilk cümle sese döndü
        s.ekle(" burada! Üçüncü kalan")
        await s.bitir()
    asyncio.run(calis())
    assert [g.sira for g in gelenler] == [0, 1, 2, 3]
    assert [g.son for g in gelenler] == [False, False, False, True]
    assert all(g.ses[:4] == b"OggS" for g in gelenler[:3]) and gelenler[3].ses is None
    assert sahte_ses.SahteSeslendirici.metinler == ["İlk cümle burada.", "İkinci cümle de burada!", "Üçüncü kalan"]


def test_cumle_seslendirici_azami_karakter_ve_bos(kasa):
    a = sahte_ses.kur(kasa)
    a.ayarla("ses.azami_karakter", 100)
    gelenler = []

    async def calis():
        s = arama.CumleSeslendirici(kasa, a, gelenler.append)
        s.ekle("Bu cümle yeterince uzun bir cümledir. " * 10)
        await s.bitir()
        bos = []
        s2 = arama.CumleSeslendirici(kasa, a, bos.append)
        await s2.bitir()
        return bos
    bos = asyncio.run(calis())
    assert 1 < len([g for g in gelenler if g.ses]) < 10 and gelenler[-1].son
    assert len(bos) == 1 and bos[0].son and bos[0].ses is None


def test_arama_ayri_oturum_sohbete_yazilmaz(kasa):
    """v0.15: arama mesajları arşive girmez; ayrı süreç (rol "arama"), taze başlar, son sohbet
    mesajlarını ve arama notunu görür; bitince sohbete tek iz düşer, süreç kapanır."""
    from datetime import timedelta
    from tavren.hafiza.arsiv import simdi_utc
    s = AkanSahte()
    roller = []

    def uret(t, a, k):
        roller.append(t)
        return s
    ork = Orkestrator(kasa, saglayici_uret=uret)
    ork.arsiv.ekle("kullanici", "yarın sınavım var", "panel")
    ork.arsiv.ekle("asistan", "başarılar", "panel")

    async def calis():
        await ork.arama_baslat("c1")
        async for _ in ork.arama_mesaj("c1", "selam"):
            pass
        async for _ in ork.arama_mesaj("c1", "bir şey daha"):
            pass
        assert ork.arsiv.sayi() == 2  # arama sohbete yazılmadı
        ilk, ikinci = s.istekler[0], s.istekler[1]
        assert ilk.taze and not ikinci.taze
        assert "Şu an sesli aramadasın" in ilk.sistem and "hafizaya_kaydet" in ilk.sistem
        assert "not alayım mı" in ilk.sistem  # teyit varsayılan açık
        icerikler = [m.icerik for m in ikinci.mesajlar]
        assert icerikler[0].endswith("yarın sınavım var") and icerikler[1] == "başarılar"
        assert "sesli arama]" in icerikler[2] and icerikler[2].endswith("selam")
        assert ("ASISTAN_KANAL", "arama") in ikinci.arac_ortami
        assert ("arama", ork.sohbet_tanimi) in ork._saglayicilar
        sonuc = await ork.arama_bitir("c1")
        assert sonuc["soz"] == 2 and sonuc["notlar"] == []
        assert ("arama", ork.sohbet_tanimi) not in ork._saglayicilar  # süreç kapandı
        iz = ork.arsiv.son(1)[0]
        assert iz.rol == "asistan" and iz.kanal == "arama" and iz.ek["tur"] == "arama_izi"
        assert iz.icerik.startswith("📞 Sesli arama") and "Not alınan bir şey olmadı" in iz.icerik
        # döküm ayrı tabloda
        kayit = ork.aramalar.liste()[0]
        assert kayit.mesaj_id == iz.id and kayit.soz_sayisi == 2
        assert [d.rol for d in ork.aramalar.dokum(kayit.id)] == ["kullanici", "asistan"] * 2
        # açılıp konuşulmayan arama iz bırakmaz, kaydı da silinir
        await ork.arama_baslat("c2")
        assert await ork.arama_bitir("c2") == {"mesaj_id": None, "notlar": [], "soz": 0}
        assert len(ork.aramalar.liste()) == 1 and ork.arsiv.sayi() == 3
        # zaman aşımı
        await ork.arama_baslat("c3")
        assert ork.arama_zaman_asimi() is None
        ork.arama_oturumu.son = simdi_utc() - timedelta(minutes=11)
        assert ork.arama_zaman_asimi() == "c3"
        await ork.kapat()  # kapanışta açık arama biter
        assert ork.arama_oturumu is None
    asyncio.run(calis())


def test_arama_notlari_ize_duser_ve_dokum_ayari(kasa, monkeypatch):
    """Asistanın aramada hafizaya_kaydet ile aldığı not, sohbetteki ize ve olgulara (kanal arama) düşer.
    Döküm günü 0 ise döküm yazılmaz; eski dökümler temizlenir."""
    from datetime import timedelta
    from tavren.araclar.hafiza_araclari import ARACLAR
    from tavren.araclar.kayit import AracBaglami
    from tavren.hafiza.arama import Arama
    s = AkanSahte()
    a = Ayarlar(kasa)
    a.ayarla("ses.arama_dokum_gun", 0)
    a.ayarla("ses.arama_teyit", False)
    ork = Orkestrator(kasa, saglayici_uret=lambda t, ay, k: s)
    kaydet = next(t for t in ARACLAR if t.ad == "hafizaya_kaydet")

    async def calis():
        await ork.arama_baslat("c1")
        async for _ in ork.arama_mesaj("c1", "cuma dişçim var"):
            pass
        assert "sormadan kaydedebilirsin" in s.istekler[0].sistem
        monkeypatch.setenv("ASISTAN_KANAL", "arama")  # MCP süreci bu ortamla açılır
        b = AracBaglami(kasa, Arama(ork._db, ork.bolumler, ork.etiketler, ork.arsiv))
        assert "Kaydedildi" in kaydet.calistir(b, {"metin": "Metehan'ın Cuma diş randevusu var.", "tur": "tarih"})
        monkeypatch.delenv("ASISTAN_KANAL")
        kaydet.calistir(b, {"metin": "Sohbette alınan not", "kalici": True})
        with pytest.raises(ValueError):
            kaydet.calistir(b, {"metin": "  "})
        sonuc = await ork.arama_bitir("c1")
        assert sonuc["notlar"] == ["Metehan'ın Cuma diş randevusu var."]
        assert "- Metehan'ın Cuma diş randevusu var." in ork.arsiv.son(1)[0].icerik
        kanallar = {o.metin: o.kanal for o in ork.olgular.aktifler()}
        assert kanallar == {"Metehan'ın Cuma diş randevusu var.": "arama", "Sohbette alınan not": "sohbet"}
        no = ork.aramalar.liste()[0].id
        assert ork.aramalar.dokum(no) == []  # döküm kapalı
        # temizleme: eski aramanın dökümü silinir, kaydı kalır
        a.ayarla("ses.arama_dokum_gun", 7)
        await ork.yeniden_baslat()
        await ork.arama_baslat("c2")
        async for _ in ork.arama_mesaj("c2", "merhaba"):
            pass
        no2 = ork.arama_oturumu.no
        await ork.arama_bitir("c2")
        assert len(ork.aramalar.dokum(no2)) == 2
        assert ork.aramalar.temizle(7, ork.saat() + timedelta(days=8)) == 2
        assert ork.aramalar.dokum(no2) == [] and len(ork.aramalar.liste()) == 2
        await ork.kapat()
    asyncio.run(calis())


def test_panel_arama(kasa):
    sahte_ses.kur(kasa)
    sahte_ses.SahteSeslendirici.metinler = []

    async def calis():
        s = AkanSahte()
        async with Panel(kasa, s) as p:
            d, g = await p.iste("GET", "/api/arama")
            assert d == 200 and g["hazir"] and g["sessizlik_ms"] == 700 and g["hassasiyet"] == 3.0
            akis = await p.akis()
            assert (await p.iste("POST", "/api/arama/basla", {"oturum": "c1"}))[0] == 200
            ses = base64.b64encode("nasılsın bugün".encode()).decode()
            d, g = await p.iste("POST", "/api/arama/konus", {"arama": "c1:1", "oturum": "c1", "ses": ses})
            assert d == 202 and g["metin"] == "nasılsın bugün"
            parcalar = []
            while not parcalar or not parcalar[-1]["son"]:
                o, v = await asyncio.wait_for(akis.get(), 5)
                if o == "arama_ses":
                    parcalar.append(v)
                assert o != "mesaj"  # v0.15: arama sohbete yazılmaz
            assert all(v["arama"] == "c1:1" for v in parcalar)
            assert [v["sira"] for v in parcalar] == list(range(len(parcalar)))
            sesli = [v for v in parcalar if v["ses"]]
            assert [v["metin"] for v in sesli] == ["Merhaba Metehan, buradayım.", "Bugün hava güzel!", "Başka bir şey?"]
            assert base64.b64decode(sesli[0]["ses"])[:4] == b"OggS"
            for _ in range(50):  # cevap kilidi bıraksın
                if not p.api.mesgul():
                    break
                await asyncio.sleep(0.02)
            assert (await p.iste("GET", "/api/mesajlar"))[1]["mesajlar"] == []
            # anlaşılmayan söz: 422 (arama sürer), bozuk veri 400
            assert (await p.iste("POST", "/api/arama/konus", {"arama": "c1:2", "ses": base64.b64encode(b"  ").decode()}))[0] == 422
            assert (await p.iste("POST", "/api/arama/konus", {"arama": "c1:2", "ses": "%%%"}))[0] == 400
            # kapat: sohbete iz düşer, her cihaza duyurulur
            d, g = await p.iste("POST", "/api/arama/bitir", {"oturum": "c1"})
            assert d == 200 and g["soz"] == 1
            mesajlar = (await p.iste("GET", "/api/mesajlar"))[1]["mesajlar"]
            assert len(mesajlar) == 1 and mesajlar[0]["ek"]["tur"] == "arama_izi"
            olaylar = []
            while "arama_bitti" not in olaylar:
                olaylar.append((await asyncio.wait_for(akis.get(), 5))[0])
            assert "mesaj" in olaylar
            d, g = await p.iste("GET", "/api/aramalar")
            assert d == 200 and g["aramalar"][0]["soz_sayisi"] == 1 and g["dokum_gun"] == 7
            d, g = await p.iste("GET", f"/api/aramalar/{g['aramalar'][0]['id']}")
            assert [x["icerik"] for x in g["dokum"]][0] == "nasılsın bugün"
            assert (await p.iste("POST", "/api/arama/bitir", {"oturum": "c1"}))[1]["soz"] == 0  # ikinci kez: bir şey yapmaz
            assert (await p.iste("POST", "/api/arama/basla", {}))[0] == 400
            # kapalıyken 503
            Ayarlar(kasa).ayarla("ses.arama", False)
            await p.ork.yeniden_baslat()
            d, g = await p.iste("GET", "/api/arama")
            assert not g["hazir"] and "ses.arama" in g["neden"]
            assert (await p.iste("POST", "/api/arama/konus", {"arama": "c1:3", "ses": ses}))[0] == 503
            assert (await p.iste("POST", "/api/arama/basla", {"oturum": "c9"}))[0] == 503
            p._akis_w.close()
    asyncio.run(calis())


def test_goc_sutunu_iki_kez_eklenmez(tmp_path):
    """Göç 11 sütun eklemesi tekrar çalışırsa (kopyalanmış şema) hata vermez."""
    import sqlite3
    from tavren.depolama import veritabani
    yol = tmp_path / "v.db"
    veritabani.ac(yol).close()
    with sqlite3.connect(yol) as db:
        db.execute("PRAGMA user_version = 10")
    db = veritabani.ac(yol)
    assert veritabani.surum(db) == len(veritabani.GOCLER)
    assert sum(1 for s in db.execute("PRAGMA table_info(olgular)") if s[1] == "kanal") == 1
    db.close()


def test_panel_arama_sesi_yoksa_hazir_degil(kasa):
    sahte_ses.kur(kasa, ses_modeli=False)
    Ayarlar(kasa).ayarla("ses.konusma_motoru", "piper")

    async def calis():
        async with Panel(kasa, AkanSahte()) as p:
            d, g = await p.iste("GET", "/api/arama")
            assert d == 200 and not g["hazir"] and g["neden"]
    asyncio.run(calis())


def test_varsayilan_ses_motoru_piper(kasa):
    from tavren.ses import konusma
    a = Ayarlar(kasa)
    assert a.al("ses.konusma_motoru") == "piper" and konusma.motor(a) == "piper"


def test_ses_sozlugu_ve_ipucu(kasa):
    """v0.15.3: Whisper ipucu = isimler + ses sözlüğü + sık etiketler (karakter sınırıyla); asistan aracı ve panel."""
    from datetime import datetime, timezone
    from tavren.araclar import kayit
    from tavren.araclar.kayit import AracBaglami
    from tavren.cekirdek import kisilik
    from tavren.depolama import veritabani
    from tavren.hafiza.etiketler import Etiketler
    from tavren.ses import duyma, sozluk
    a = sahte_ses.kur(kasa)
    kisilik.kaydet(kasa, {"ad": "Krayen", "kullanici_adi": "Metehan"})
    db = veritabani.ac(kasa.veritabani_yolu)
    z = datetime(2026, 11, 21, tzinfo=timezone.utc)
    e = Etiketler(db)
    db.execute("INSERT INTO bolumler (id, baslangic, bitis, durum) VALUES (1, ?, ?, 'ozetlendi'), (2, ?, ?, 'ozetlendi')",
               (z.isoformat(),) * 4)
    elif_ = e.bul_veya_ekle("kisi", "Elif", z)
    e.bul_veya_ekle("yer", "Kadıköy", z)
    e.bul_veya_ekle("duygu", "Mutlu", z)  # bu tür ipucuna girmez
    db.execute("INSERT INTO bolum_etiketleri (bolum_id, etiket_id) VALUES (1, ?), (2, ?)", (elif_, elif_))
    db.commit()
    db.close()
    assert sozluk.oku(kasa) == []
    assert sozluk.ekle(kasa, ["Syncthing", "syncthing", " Obsidian ", ""]) == ["Syncthing", "Obsidian"]
    assert sozluk.ekle(kasa, ["Obsidian"]) == []
    assert sozluk.oku(kasa) == ["Syncthing", "Obsidian"]
    assert sozluk.ipucu_listesi(kasa, a) == ["Krayen", "Metehan", "Syncthing", "Obsidian", "Elif", "Kadıköy"]
    # karakter sınırı önceliği korur, etiketler kapatılabilir
    a.ayarla("ses.ipucu_karakter", 50)
    assert sozluk.ipucu_listesi(kasa, a) == ["Krayen", "Metehan", "Syncthing", "Obsidian", "Elif"]
    a.ayarla("ses.ipucu_etiketler", False)
    assert sozluk.ipucu_listesi(kasa, a) == ["Krayen", "Metehan", "Syncthing", "Obsidian"]
    # tanımaya gerçekten gider (önbellek sözlük değişince boşalır)
    sozluk.sil(kasa, ["obsidian"])
    assert duyma.yaziya_cevir(kasa, a, "merhaba".encode()) == "merhaba"
    assert sahte_ses.SahteDuyucu.son_ipucu == "Krayen, Metehan, Syncthing."
    a.ayarla("ses.ipucu", False)
    sozluk.yaz(kasa, sozluk.oku(kasa))  # önbelleği boşalt
    duyma.yaziya_cevir(kasa, a, b"x")
    assert sahte_ses.SahteDuyucu.son_ipucu == ""
    a.ayarla("ses.ipucu", True)
    # asistan aracı
    b = AracBaglami(kasa=kasa, arama=None)
    arac = kayit.bul("ses_sozlugu")
    assert arac.calistir(b, {"islem": "ekle", "kelimeler": ["Tailscale"]}) == "Eklendi: Tailscale"
    assert "Hepsi zaten" in arac.calistir(b, {"islem": "ekle", "kelimeler": ["tailscale"]})
    assert "Tailscale" in arac.calistir(b, {}) and "ipucu" in arac.calistir(b, {"islem": "listele"})
    assert arac.calistir(b, {"islem": "sil", "kelimeler": ["Syncthing"]}) == "Silindi: Syncthing"
    with pytest.raises(ValueError):
        arac.calistir(b, {"islem": "ekle"})
    assert sozluk.dosya(kasa).read_text(encoding="utf-8").startswith("# Ses sözlüğü")

    async def panel():
        async with Panel(kasa, AkanSahte()) as p:
            d, g = await p.iste("GET", "/api/ses/sozluk")
            assert d == 200 and g["kelimeler"] == ["Tailscale"] and g["ipucu"][:2] == ["Krayen", "Metehan"]
            d, g = await p.iste("PUT", "/api/ses/sozluk", {"kelimeler": ["Kadıköy", "", "kadıköy", "Moda"]})
            assert d == 200 and g["kelimeler"] == ["Kadıköy", "Moda"]
            assert (await p.iste("PUT", "/api/ses/sozluk", {"kelimeler": "x"}))[0] == 400
    asyncio.run(panel())
