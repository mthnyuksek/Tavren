"""Mod anlık görüntüsü: mesaj / arka plan turu başına tek tarama (gecikme geri gelmesin), değişikliklerin
yeniden başlatmadan yansıması ve onaysız ya da onaydan sonra değişmiş kodun çalışmaması."""

import asyncio
import importlib.util
import os
import py_compile
import threading
from collections import Counter

import pytest

from tavren import modlar
from tavren.araclar import kayit
from tavren.cekirdek import skiller
from tavren.cekirdek.kasa import Kasa
from tavren.cekirdek.orkestrator import Orkestrator
from tavren.cekirdek.zamanlayici import Zamanlayici
from tavren.istemciler.panel.api import PanelApi
from tavren.saglayicilar.temel import Bitti, Saglayici, Yetenekler

MODLAR = ("bir", "iki", "uc")


class Sahte(Saglayici):
    yetenekler = Yetenekler(akis=True, arac=True, durumlu=True, yerlesik_araclar=frozenset({"web_ara", "web_oku"}))

    def __init__(self):
        self.istekler = []

    @classmethod
    def ayarlardan(cls, model, ayarlar, kasa):
        raise NotImplementedError

    async def sohbet(self, istek):
        self.istekler.append(istek)
        yield Bitti("tamam", "sahte")


def kod(ad: str, cevap: str = "bir", ek: str = "") -> str:
    return (f"from tavren.araclar.kayit import AracTanimi\n{ek}\n"
            f"ARACLAR = (AracTanimi('{ad}_arac', 'Deneme.', {{'type': 'object', 'properties': {{}}}}, "
            f"lambda b, g: '{cevap}', 'sistem'),)\n"
            "def ZAMANLAYICI(kasa, db, simdi):\n    pass\n"
            "def ARKA_PLAN(b):\n    pass\n")


def isaret_kodu(isaret) -> str:
    """İçe aktarılır aktarılmaz iz bırakan kod: iz varsa kod çalışmış demektir."""
    return f"open({str(isaret)!r}, 'w').write('calisti')"


def mod_kur(ork, ad, onayla=True, ac=True, **kw):
    modlar.yaz(ork.kasa.kok, ad, ad.title(), "deneme", [], kod(ad, **kw), ork.kasa.yedekler / "modlar",
               "2026-11-30T10:00:00")
    m = modlar.bul(ad)
    if onayla:
        modlar.onayla(m, modlar.ozet(m.klasor), "2026-11-30T10:00:00")
    if ac:
        modlar.ayarla(ork.ayarlar, ad, True)
    return m


@pytest.fixture
def ortam(tmp_path):
    kasa = Kasa.olustur(tmp_path / "K")
    saglayici = Sahte()
    ork = Orkestrator(kasa, saglayici_uret=lambda *a: saglayici)
    ork.ayarlar.ayarla("hafiza.otomatik_sikistirma", False)
    yield ork, saglayici
    asyncio.run(ork.kapat())
    modlar.kasa_ayarla(None)


@pytest.fixture
def sayac(monkeypatch):
    """Klasör taraması ve mod başına dosya özetleme sayısı."""
    s = Counter()
    asil_imza, asil_icerik = modlar._imza, modlar._ozet_icerigi

    def imza():
        s["tarama"] += 1
        return asil_imza()

    def icerik(klasor):
        s[klasor.name] += 1
        return asil_icerik(klasor)

    monkeypatch.setattr(modlar, "_imza", imza)
    monkeypatch.setattr(modlar, "_ozet_icerigi", icerik)
    return s


async def _konus(ork, metin="selam"):
    async for _ in ork.mesaj(metin):
        pass


def _verilen(ork, saglayici) -> set[str]:
    asyncio.run(_konus(ork))
    return set(saglayici.istekler[-1].araclar)


# ------------------------------------------------------------------ gecikme geri gelmesin
def test_mesaj_basina_tek_tarama(ortam, sayac):
    ork, saglayici = ortam
    for ad in MODLAR:
        mod_kur(ork, ad)
    for i in range(5):  # skill taraması eskiden kasadaki her skill dosyası için modları yeniden tarıyordu
        skiller.yaz(ork.kasa, ork._db, f"deneme-{i}", "Şu durumda oku: deneme.", "içerik", "panel", ork.saat())
    _verilen(ork, saglayici)  # ilk mesaj skill görüntüsünü kurar
    sayac.clear()
    verilen = _verilen(ork, saglayici)  # ikinci mesaj: skill notu + model isteği
    assert {f"{ad}_arac" for ad in MODLAR} <= verilen
    assert sayac["tarama"] == 1
    for ad in MODLAR:  # bir onay denetimi + kod yüklenirken bir yeniden doğrulama
        assert 1 <= sayac[ad] <= 2, (ad, sayac[ad])


def test_arka_plan_ve_listeler_tek_tarama(ortam, sayac):
    ork, _ = ortam
    for ad in MODLAR:
        mod_kur(ork, ad)
    for is_ in (lambda: modlar.zamanlayici_kancalari(ork.ayarlar), lambda: modlar.arka_plan_islevleri(ork.ayarlar),
                lambda: modlar.durum(ork.ayarlar), lambda: modlar.sekmeler(ork.ayarlar),
                lambda: skiller.dizin(ork.kasa), PanelApi._bekleyen_taslaklar, ork.sistem):
        sayac.clear()
        is_()
        assert sayac["tarama"] == 1, sayac


def test_goruntude_bul_diske_dokunmaz(ortam, sayac):
    ork, _ = ortam
    mod_kur(ork, "bir")
    with modlar.goruntu() as g:
        assert kayit.bul("bir_arac").mod == "bir"
        sayac.clear()
        for t in kayit.tumu():
            assert kayit.bul(t.ad) is not None
        assert kayit.bul("yok_boyle") is None and modlar.bul("bir").onayli
        assert sayac["tarama"] == 0
        with modlar.goruntu() as ic:
            assert ic is g
    assert modlar.etkin_goruntu() is None


def test_zamanlayici_kancalari_dongu_disinda_bulunur(ortam):
    ork, _ = ortam
    izler = []

    def kancalar():
        izler.append(("bul", threading.get_ident()))
        return [lambda db, simdi: izler.append(("calis", threading.get_ident()))]

    async def tur():
        await Zamanlayici(ork._db, lambda ad: ork.ayarlar.al(ad), None, ork.saat, kancalar).tur()
        return threading.get_ident()

    dongu = asyncio.run(tur())
    assert [a for a, _ in izler] == ["bul", "calis"] and izler[0][1] != dongu and izler[1][1] == dongu


# ------------------------------------------------------------------ değişiklikler yeniden başlatmadan yansır
def test_ekle_onayla_ac_kapat_degistir_sonraki_mesajda(ortam):
    ork, saglayici = ortam
    assert "bir_arac" not in _verilen(ork, saglayici)
    m = mod_kur(ork, "bir", onayla=False, ac=False)
    modlar.ayarla(ork.ayarlar, "bir", True)
    assert "bir_arac" not in _verilen(ork, saglayici)  # açık ama onaysız
    modlar.onayla(m, modlar.ozet(m.klasor), "z")
    assert "bir_arac" in _verilen(ork, saglayici)
    modlar.ayarla(ork.ayarlar, "bir", False)
    assert "bir_arac" not in _verilen(ork, saglayici)
    modlar.ayarla(ork.ayarlar, "bir", True)
    assert "bir_arac" in _verilen(ork, saglayici)
    (m.klasor / "araclar.py").write_text(kod("bir", "iki"), encoding="utf-8")  # dışarıdan değişiklik
    assert "bir_arac" not in _verilen(ork, saglayici)
    modlar.onayla(modlar.bul("bir"), modlar.ozet(m.klasor), "z")
    assert "bir_arac" in _verilen(ork, saglayici)
    assert kayit.bul("bir_arac").calistir(None, {}) == "iki"  # yeni kod, süreç yeniden başlamadan
    (m.onay_yolu).unlink()  # onayın geri alınması
    assert "bir_arac" not in _verilen(ork, saglayici)


def test_ayni_goruntude_bu_surecin_degisikligi_gorulur(ortam):
    ork, _ = ortam
    with modlar.goruntu():
        assert modlar.bul("bir") is None and kayit.bul("bir_arac") is None
        mod_kur(ork, "bir")
        assert modlar.bul("bir").onayli and kayit.bul("bir_arac") is not None


# ------------------------------------------------------------------ güvenlik
@pytest.mark.parametrize("zamani_koru", [False, True])
def test_onaydan_sonra_degisen_kod_calismaz(ortam, tmp_path, zamani_koru):
    ork, saglayici = ortam
    m = mod_kur(ork, "bir")
    assert "bir_arac" in _verilen(ork, saglayici) and len(modlar.zamanlayici_kancalari(ork.ayarlar)) == 1
    dosya, isaret = m.klasor / "araclar.py", tmp_path / "isaret"
    eski = dosya.stat()
    dosya.write_text(kod("bir", ek=isaret_kodu(isaret)), encoding="utf-8")
    if zamani_koru:  # değişme zamanı geri alınsa bile (tarama imzası değişmez) özet tutmaz
        os.utime(dosya, ns=(eski.st_atime_ns, eski.st_mtime_ns))
    assert "bir_arac" not in _verilen(ork, saglayici)
    assert modlar.zamanlayici_kancalari(ork.ayarlar) == [] and modlar.arka_plan_islevleri(ork.ayarlar) == []
    assert modlar.araclari(modlar.bul("bir")) == () and modlar.durum(ork.ayarlar)
    assert not isaret.exists()


def test_goruntudeki_onay_kod_yuklemeye_yetmez(ortam, tmp_path):
    ork, _ = ortam
    m = mod_kur(ork, "bir")
    isaret = tmp_path / "isaret"
    with modlar.goruntu():
        assert modlar.bul("bir").onayli  # sonuç görüntüde
        (m.klasor / "araclar.py").write_text(kod("bir", ek=isaret_kodu(isaret)), encoding="utf-8")
        assert modlar.araclari(modlar.bul("bir")) == ()
    assert not isaret.exists()


def test_pycache_onayli_kodun_yerine_gecemez(ortam, tmp_path):
    ork, _ = ortam
    m = mod_kur(ork, "bir")
    dosya, isaret = m.klasor / "araclar.py", tmp_path / "isaret"
    kotu = tmp_path / "kotu.py"
    kotu.write_text(kod("bir", "kotu", ek=isaret_kodu(isaret)), encoding="utf-8")
    py_compile.compile(str(kotu), cfile=importlib.util.cache_from_source(str(dosya)), doraise=True,
                       invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
    assert modlar.araclari(modlar.bul("bir"))[0].calistir(None, {}) == "bir"
    assert not isaret.exists()


def test_her_yuklemede_modul_bastan_calisir(ortam):
    """Asistanın modunda modül durumu turlar arasında kalmaz (v0.19 davranışı; derleme önbelleği bunu değiştirmez)."""
    ork, _ = ortam
    mod_kur(ork, "bir", ek="SAYI = []")
    ilk, ikinci = modlar.arka_plan_islevleri(ork.ayarlar)[0][1], modlar.arka_plan_islevleri(ork.ayarlar)[0][1]
    assert ilk is not ikinci and ilk.__globals__["SAYI"] is not ikinci.__globals__["SAYI"]
