"""Yapılacaklar Listesi modu: görünürlük ve onay, kart/kategori işlemleri, başlatmanın yalnızca panelden ve bir kez olması."""

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from test_panel import Panel, Sahte

from tavren import modlar
from tavren.araclar import kayit
from tavren.araclar.mcp_sunucu import baglam_kur
from tavren.cekirdek.ayarlar import Ayarlar
from tavren.cekirdek.kasa import Kasa
from tavren.modlar.yapilacaklar import araclar as yp

IC_ARACLAR = {f"yapilacaklar_{a}" for a in ("panel", "tasi", "kategori_tasi", "sil", "baslat")}


@pytest.fixture
def kasa(tmp_path):
    k = Kasa.olustur(tmp_path / "K")
    (k.sistem / "ozel_modlar.txt").write_text("yapilacaklar\n", encoding="utf-8")
    modlar.kasa_ayarla(k.kok)
    modlar.onayla(modlar.bul("yapilacaklar"), modlar.kod(modlar.bul("yapilacaklar"))["ozet"], "z")
    modlar.ayarla(Ayarlar(k), "yapilacaklar", True)
    yield k
    modlar.kasa_ayarla(None)


class Taraf:
    """Araçları gerçek denetim yolundan (kayit.calistir_denetimli) çağırır; uyandırmaları biriktirir."""

    def __init__(self, kasa, kaynak):
        self.b = baglam_kur(kasa)
        self.b.kaynak, self.uyanma, self.ret = kaynak, [], None
        self.b.uyandirici = self._uyandir

    def _uyandir(self, metin, telegram, kaynak):
        if self.ret:
            raise kayit.AracHatasi(self.ret)
        self.uyanma.append(metin)
        return "tamam"

    def dene(self, ad, /, **g):
        sonuc, hata = kayit.calistir_denetimli(kayit.bul(f"yapilacaklar_{ad}"), self.b, g)
        return str(sonuc), hata

    def __call__(self, ad, /, **g):
        sonuc, hata = self.dene(ad, **g)
        assert not hata, sonuc
        return sonuc

    def pano(self):
        return json.loads(self("panel"))

    def kart(self, no):
        return next(k for k in self.pano()["kartlar"] if k["id"] == no)

    def basla(self, *nolar):
        return self.dene("baslat", kartlar=[{"id": n, "imza": self.kart(n)["imza"]} for n in nolar])


@pytest.fixture
def taraflar(kasa):
    k, a = Taraf(kasa, "kullanici"), Taraf(kasa, "asistan")
    yield k, a
    k.b.arama.db.close()
    a.b.arama.db.close()


# ------------------------------------------------------------------ görünürlük
def test_yalnizca_listedeki_kasada_ve_onayla(tmp_path):
    try:
        modlar.kasa_ayarla(tmp_path)
        assert modlar.bul("yapilacaklar") is None and "yapilacaklar" not in modlar.skill_dosyalari()
        assert "yapilacaklar" in modlar.OZEL_MODLAR  # paylaşım paketi bu kümeyi dışarıda bırakır
        (tmp_path / "Sistem").mkdir()
        (tmp_path / "Sistem" / "ozel_modlar.txt").write_text("ajanlar\nyapilacaklar\n", encoding="utf-8")
        m = modlar.bul("yapilacaklar")
        assert m and m.onay_isteyen and not m.onayli and m.sekmesi_var and "yapilacaklar" in modlar.skill_dosyalari()
        assert modlar.araclari(m) == ()  # onaysız kod çalışmaz
    finally:
        modlar.kasa_ayarla(None)


def test_modele_yalnizca_genel_araclar_gider(kasa):
    async def f():
        async with Panel(kasa, Sahte(arac=True)) as p:
            verilen = {a for a in p.ork.araclar(p.saglayici) if a.startswith("yapilacaklar_")}
            assert verilen == {f"yapilacaklar_{a}" for a in ("listele", "ekle", "duzenle", "tamamla", "kategori")}
            assert {t.ad for t in yp.ARACLAR if t.grup == "ic"} == IC_ARACLAR
    asyncio.run(f())


# ------------------------------------------------------------------ kartlar ve kategoriler
def test_ekle_listele_tasi_tamamla(taraflar):
    k, a = taraflar
    k("kategori", islem="ekle", ad="İş")
    a("ekle", baslik="Rapor  yaz", sahip="asistan", kategori="iş", aciklama="Uzun\nmetin")
    k("ekle", baslik="Süt al", sahip="kullanici")
    liste = a("listele")
    assert "Kategoriler: Genel, İş" in liste and "Rapor yaz · bekliyor · açıklaması var" in liste and "Süt al" in liste
    assert "Uzun\nmetin" in a("listele", id=3) and "Süt al" not in a("listele", sahip="asistan")
    assert (k.kart(3)["ekleyen"], k.kart(4)["ekleyen"]) == ("asistan", "kullanici")
    a("duzenle", id=4, kategori="İŞ")
    assert k.kart(4)["kategori"] == 2 and k.kart(4)["baslik"] == "Süt al"
    a("tamamla", id=4)                    # asistan kullanıcının işini de işaretleyebilir
    k("tamamla", id=3, **{"not": "bitti"})
    assert k.kart(3)["durum"] == k.kart(4)["durum"] == "tamam" and "Açık iş yok" in a("listele")
    assert "Süt al · tamamlandı" in a("listele", tamamlananlar=True)
    k("tamamla", id=3, geri_al=True)
    assert k.kart(3)["durum"] == "bekliyor" and not k.kart(3)["bitis"]
    k("sil", id=3)
    assert [x["id"] for x in k.pano()["kartlar"]] == [4]


@pytest.mark.parametrize("ad, g, metin", [
    ("ekle", {"baslik": " ", "sahip": "asistan"}, "boş"), ("ekle", {"baslik": "x"}, "sahip"),
    ("ekle", {"baslik": "x" * 161, "sahip": "asistan"}, "160"),
    ("ekle", {"baslik": "x", "sahip": "asistan", "kategori": "Yok"}, "Var olanlar: Genel"),
    ("duzenle", {"id": 99}, "#99"), ("tamamla", {}, "numarası")])
def test_gecersiz_girdi_bir_sey_yazmaz(taraflar, ad, g, metin):
    sonuc, hata = taraflar[1].dene(ad, **g)
    assert hata and metin in sonuc and taraflar[0].pano()["kartlar"] == []


def test_kategori_silinince_kartlar_kaybolmaz(taraflar):
    k, _ = taraflar
    assert "Son kategori" in k.dene("kategori", islem="sil", kategori=1)[0]
    k("kategori", islem="ekle", ad="Ev")
    k("kategori", islem="ekle", ad="Okul")
    assert k.dene("kategori", islem="ekle", ad="OKUL")[1] and k.dene("kategori", islem="adlandir", kategori=2, ad="okul")[1]
    k("ekle", baslik="Ödev", sahip="kullanici", kategori=3)
    k("ekle", baslik="Temizlik", sahip="asistan", kategori=2)
    k("kategori", islem="adlandir", kategori=3, ad="Ders")
    assert "1 kart 'Ders'" in k("kategori", islem="sil", kategori="Ev", hedef="Ders")
    k("kategori", islem="sil", kategori="Genel")  # hedef yoksa kalan ilk kategori
    assert [x["ad"] for x in k.pano()["kategoriler"]] == ["Ders"]
    assert {x["kategori"] for x in k.pano()["kartlar"]} == {3} and len(k.pano()["kartlar"]) == 2


def test_surukleme_sirasi(taraflar):
    k, _ = taraflar
    for ad in "abc":
        k("ekle", baslik=ad, sahip="kullanici")
    sira = lambda: "".join(x["baslik"] for x in k.pano()["kartlar"])
    k("tasi", id=4, kategori=1, once=2)
    assert sira() == "cab"
    k("tasi", id=4, kategori=1, once=None)
    assert sira() == "abc"
    k("tasi", id=3, kategori=1, once=3)
    assert sira() == "abc"


def test_kategori_sirasi_kalici(taraflar):
    k, a = taraflar
    for ad in ("Ev", "Okul"):
        k("kategori", islem="ekle", ad=ad)
    sira = lambda taraf: [x["ad"] for x in taraf.pano()["kategoriler"]]
    k("kategori_tasi", kategori=3, once=1)
    assert sira(k) == sira(a) == ["Okul", "Genel", "Ev"]  # öbür süreç de dosyadan aynı sırayı okur
    k("kategori_tasi", kategori=3, once=None)
    assert sira(k) == ["Genel", "Ev", "Okul"]
    k("kategori_tasi", kategori=2, once=2)
    assert k.dene("kategori_tasi", kategori=2, once=99)[1] and k.dene("kategori_tasi", kategori=99)[1]
    assert sira(k) == ["Genel", "Ev", "Okul"]


def test_es_zamanli_yazma_kart_kaybetmez(taraflar):
    k, a = taraflar

    def ekle(i):
        return yp._ekle(kayit.replace((k if i % 2 else a).b, mod="yapilacaklar"), {"baslik": f"iş {i}", "sahip": "asistan"})
    with ThreadPoolExecutor(8) as h:
        list(h.map(ekle, range(40)))
    kartlar = k.pano()["kartlar"]
    assert len(kartlar) == 40 and len({x["id"] for x in kartlar}) == 40


def test_bozuk_dosyanin_uzerine_yazilmaz(taraflar, kasa):
    dosya = kasa.sistem / "Mod_Verisi" / "yapilacaklar" / "liste.json"
    dosya.parent.mkdir(parents=True, exist_ok=True)
    dosya.write_text("{yarım", encoding="utf-8")
    sonuc, hata = taraflar[1].dene("ekle", baslik="x", sahip="asistan")
    assert hata and "okunamadı" in sonuc and dosya.read_text(encoding="utf-8") == "{yarım"


# ------------------------------------------------------------------ başlatma
def test_asistan_kendi_isini_baslatamaz(taraflar):
    k, a = taraflar
    a("ekle", baslik="İş", sahip="asistan")
    sonuc, hata = a.basla(2)  # araç modele verilmiyor; verilseydi de kaynak denetimi durdurur
    assert hata and "yalnızca kullanıcı" in sonuc and not a.uyanma and k.kart(2)["durum"] == "bekliyor"
    for ad, g in (("duzenle", {"id": 2, "durum": "basladi", "beklet": True}), ("tamamla", {"id": 2, "geri_al": True}),
                  ("ekle", {"baslik": "y", "sahip": "asistan", "durum": "basladi"})):
        a(ad, **g)
    assert {x["durum"] for x in k.pano()["kartlar"]} == {"bekliyor"} and not a.uyanma


def test_baslatma_uyandirir_ve_ikinci_kez_baslamaz(taraflar):
    k, a = taraflar
    k("ekle", baslik="Rapor yaz", sahip="asistan")
    k("ekle", baslik="Süt al", sahip="kullanici")
    assert "asistanın işi değil" in k.basla(3)[0]
    sonuc, hata = k.basla(2)
    assert not hata and k.kart(2)["durum"] == "basladi" and k.kart(2)["baslama"]
    (metin,) = k.uyanma
    assert "#2 Rapor yaz" in metin and "claude_limit" in metin and "yapilacaklar_tamamla" in metin
    assert "sırasını" not in metin  # tek iş: sıralama talimatı yok
    sonuc, hata = k.basla(2)
    assert hata and "zaten başlatıldı" in sonuc and len(k.uyanma) == 1
    # başlatılmış kartın metni asistana kapalı; not, taşıma, bekletme ve tamamlama açık
    for g in ({"baslik": "başka"}, {"aciklama": "başka"}, {"sahip": "kullanici"}):
        assert "Önce bekliyora" in a.dene("duzenle", id=2, **g)[0]
    a("duzenle", id=2, beklet=True, **{"not": "limit doldu"})
    assert (k.kart(2)["durum"], k.kart(2)["not"]) == ("bekliyor", "limit doldu")
    assert not k.basla(2)[1] and k.kart(2)["not"] == ""
    a("tamamla", id=2, **{"not": "Rapor hazır."})
    assert (k.kart(2)["durum"], k.kart(2)["not"]) == ("tamam", "Rapor hazır.")
    assert "zaten tamamlandı" in k.basla(2)[0] and len(k.uyanma) == 2


def test_sohbetten_istenen_is_uyandirmadan_isaretlenir(taraflar):
    k, a = taraflar
    a("ekle", baslik="İş", sahip="asistan")
    a("duzenle", id=2, **{"not": "eski not"})
    assert "başlatıldı" in a("duzenle", id=2, yapiliyor=True)
    kart = k.kart(2)
    assert (kart["durum"], kart["not"]) == ("basladi", "") and kart["baslama"]  # düğmeyle aynı görünüm
    a("duzenle", id=2, yapiliyor=True)  # yinelemek zararsız
    assert k.kart(2)["baslama"] == kart["baslama"] and not a.uyanma and not k.uyanma
    assert "zaten başlatıldı" in k.basla(2)[0] and not k.uyanma  # aynı iş ikinci kez tetiklenmez
    assert "Önce bekliyora" in a.dene("duzenle", id=2, baslik="başka")[0]
    a("duzenle", id=2, beklet=True, **{"not": "yarım kaldı"})
    assert (k.kart(2)["durum"], k.kart(2)["baslama"]) == ("bekliyor", "")
    a("duzenle", id=2, yapiliyor=True)
    a("tamamla", id=2)
    assert k.kart(2)["durum"] == "tamam"


@pytest.mark.parametrize("sahip, ek, metin", [
    ("kullanici", {}, "asistanın işi değil"), ("asistan", {"sahip": "kullanici"}, "asistanın işi değil"),
    ("asistan", {"beklet": True}, "birlikte")])
def test_isaretlenemeyen_kart_degismez(taraflar, sahip, ek, metin):
    k, a = taraflar
    a("ekle", baslik="İş", sahip=sahip)
    once = k.kart(2)
    sonuc, hata = a.dene("duzenle", id=2, yapiliyor=True, **ek)
    assert hata and metin in sonuc and k.kart(2) == once and not a.uyanma


def test_tamamlanmis_kart_isaretlenmez(taraflar):
    k, a = taraflar
    a("ekle", baslik="İş", sahip="asistan")
    a("tamamla", id=2)
    sonuc, hata = a.dene("duzenle", id=2, yapiliyor=True)
    assert hata and "zaten tamamlandı" in sonuc and k.kart(2)["durum"] == "tamam"


def test_ayni_anda_iki_basis_tek_uyandirma(taraflar):
    k, _ = taraflar
    k("ekle", baslik="İş", sahip="asistan")
    g = {"kartlar": [{"id": 2, "imza": k.kart(2)["imza"]}]}
    b = kayit.replace(k.b, mod="yapilacaklar")

    def bas(_):
        try:
            return yp._baslat(b, g)
        except kayit.AracHatasi as e:
            return str(e)
    with ThreadPoolExecutor(6) as h:
        sonuclar = list(h.map(bas, range(6)))
    assert sonuclar.count("1 iş başlatıldı.") == 1 and len(k.uyanma) == 1


def test_gorulenden_farkli_metin_baslamaz(taraflar):
    k, a = taraflar
    k("ekle", baslik="Bir", sahip="asistan")
    k("ekle", baslik="İki", sahip="asistan")
    gorulen = [{"id": x["id"], "imza": x["imza"]} for x in k.pano()["kartlar"]]
    a("duzenle", id=3, aciklama="sonradan eklenen talimat")
    sonuc, hata = k.dene("baslat", kartlar=gorulen)
    assert hata and "#3" in sonuc and "değişmiş" in sonuc and not k.uyanma
    assert {x["durum"] for x in k.pano()["kartlar"]} == {"bekliyor"}  # seçilenlerin hiçbiri başlamadı


def test_uyandirma_olmazsa_kart_bekliyora_doner(taraflar):
    k, _ = taraflar
    k("ekle", baslik="Eski", sahip="asistan")
    k("ekle", baslik="Yeni", sahip="asistan")
    assert not k.basla(2)[1]
    k.ret = "Sınır: dakikada en fazla 2"
    sonuc, hata = k.basla(3)
    assert hata and "Sınır" in sonuc
    assert (k.kart(2)["durum"], k.kart(3)["durum"]) == ("basladi", "bekliyor")  # öncekine dokunulmaz


def test_toplu_talimat_sinira_sigar(taraflar, kasa):
    k, _ = taraflar
    for i in range(yp.AZAMI_BASLATMA + 1):
        k("ekle", baslik=f"{i} " + "ş" * 157, sahip="asistan")
    nolar = [x["id"] for x in k.pano()["kartlar"]]
    assert "en fazla" in k.basla(*nolar)[0]
    assert not k.basla(*nolar[:-1])[1]
    assert "sırasını kalan limite göre" in k.uyanma[0]
    assert len(k.uyanma[0]) <= Ayarlar(kasa).al("uyandirma.azami_karakter")


def test_panelden_basilinca_asistan_uyanir(kasa):
    async def f():
        async with Panel(kasa) as p:
            async def arac(ad, **g):
                d, v = await p.iste("POST", f"/api/modlar/yapilacaklar/arac/yapilacaklar_{ad}", {"girdi": g})
                assert d == 200, v
                return v["sonuc"], v["hata"]
            await arac("ekle", baslik="Rapor yaz", sahip="asistan")
            pano = json.loads((await arac("panel"))[0])
            g = {"kartlar": [{"id": 2, "imza": pano["kartlar"][0]["imza"]}]}
            sonuclar = await asyncio.gather(arac("baslat", **g), arac("baslat", **g))  # çift basış
            assert sorted(h for _, h in sonuclar) == [False, True], sonuclar
            for _ in range(100):
                if p.ork.arsiv.sayi() >= 2:
                    break
                await asyncio.sleep(0.05)
            assert len(p.saglayici.istekler) == 1
            assert "#2 Rapor yaz" in p.saglayici.istekler[0].mesajlar[-1].icerik
            assert json.loads((await arac("panel"))[0])["kartlar"][0]["durum"] == "basladi"
            yeni = json.loads((await arac("panel"))[0])["surum"]
            assert (await arac("panel", surum=yeni))[0] == "{}"  # değişiklik yoksa boş
    asyncio.run(f())
