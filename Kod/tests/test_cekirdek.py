import asyncio

import pytest

from tavren.cekirdek.ayarlar import SEMA, Ayarlar, AyarHatasi
from tavren.cekirdek.kasa import Kasa
from tavren.cekirdek.orkestrator import Orkestrator, YedegeGecildi
from tavren.saglayicilar.temel import Bitti, MetinParcasi, Saglayici, SaglayiciHatasi


@pytest.fixture
def kasa(tmp_path):
    return Kasa.olustur(tmp_path / "K")


# ------------------------------------------------------------------ ayarlar
def test_ayar_varsayilan_degistir_sifirla(kasa):
    ay = Ayarlar(kasa)
    assert ay.al("hafiza.ham_token_butcesi") == 24000
    ay.ayarla("hafiza.ham_token_butcesi", 6000)
    ay.ayarla("modeller.sohbet", "openai_uyumlu:qwen")
    assert Ayarlar(kasa).al("hafiza.ham_token_butcesi") == 6000  # diske yazıldı

    assert ay.sifirla(sekme="Hafıza") == ["hafiza.ham_token_butcesi"]
    assert Ayarlar(kasa).al("hafiza.ham_token_butcesi") == 24000
    assert Ayarlar(kasa).al("modeller.sohbet") == "openai_uyumlu:qwen"
    ay.sifirla()
    assert not (kasa.ayarlar / "ayarlar.toml").exists()


def test_varsayilana_esit_deger_saklanmaz(kasa):
    ay = Ayarlar(kasa)
    ay.ayarla("hafiza.ham_token_butcesi", 24000)
    assert "hafiza.ham_token_butcesi" not in ay.degisenler()


def test_ayar_dogrulama(kasa):
    ay = Ayarlar(kasa)
    with pytest.raises(AyarHatasi):
        ay.ayarla("hafiza.ham_token_butcesi", 10)  # min 1000
    with pytest.raises(AyarHatasi):
        ay.ayarla("hafiza.ham_token_butcesi", "kırk")
    with pytest.raises(AyarHatasi):
        ay.al("yok.boyle")
    assert SEMA["hafiza.ham_token_butcesi"].metinden("1200") == 1200


def test_bilinmeyen_ayar_acilisi_engellemez(kasa):
    (kasa.ayarlar / "ayarlar.toml").write_text(
        '[eski]\nkaldirilmis = 1\n[hafiza]\nham_token_butcesi = 2000\n', encoding="utf-8")
    assert Ayarlar(kasa).al("hafiza.ham_token_butcesi") == 2000


def test_sema_tutarli():
    for ayar in SEMA.values():
        ayar.dogrula(ayar.varsayilan)  # her varsayılan kendi kuralına uymalı


# ------------------------------------------------------------------ orkestratör
class Sahte(Saglayici):
    def __init__(self, tanim, hata=None):
        self.tanim, self.hata, self.istekler = tanim, hata, []

    @classmethod
    def ayarlardan(cls, model, ayarlar, kasa):
        raise NotImplementedError

    async def sohbet(self, istek):
        self.istekler.append(istek)
        if self.hata:
            raise self.hata
        yield MetinParcasi("ce")
        yield MetinParcasi("vap")
        yield Bitti("cevap", self.tanim)


def _ork(kasa, saglayicilar):
    return Orkestrator(kasa, saglayici_uret=lambda tanim, ay, ks: saglayicilar[tanim])


async def _konus(ork, metin):
    return [o async for o in ork.mesaj(metin)]


def test_orkestrator_arsivler_ve_baglam_kurar(kasa):
    Ayarlar(kasa).ayarla("hafiza.zaman_damgasi", False)
    s = Sahte("claude_cli:sonnet")
    ork = _ork(kasa, {"claude_cli:sonnet": s})

    async def senaryo():
        await _konus(ork, "selam")
        await _konus(ork, "ikinci")
        await ork.kapat()

    asyncio.run(senaryo())
    istek = s.istekler[-1]
    assert [m.icerik for m in istek.mesajlar] == ["selam", "cevap", "ikinci"]
    assert "Asistan" in istek.sistem
    ork2 = Orkestrator(kasa)
    assert [(m.rol, m.model) for m in ork2.arsiv.son(10)] == [
        ("kullanici", None), ("asistan", "claude_cli:sonnet"), ("kullanici", None), ("asistan", "claude_cli:sonnet")]
    asyncio.run(ork2.kapat())


def test_ham_token_butcesi_baglami_sinirlar(kasa):
    Ayarlar(kasa).ayarla("hafiza.ham_token_butcesi", 1000)
    Ayarlar(kasa).ayarla("hafiza.zaman_damgasi", False)
    s = Sahte("claude_cli:sonnet")
    ork = _ork(kasa, {"claude_cli:sonnet": s})
    uzun = "x" * 1500  # ~500 token

    async def senaryo():
        for m in ("1" + uzun, "2" + uzun, "3"):
            await _konus(ork, m)
        await ork.kapat()

    asyncio.run(senaryo())
    assert [m.icerik for m in s.istekler[-1].mesajlar] == ["cevap", "2" + uzun, "cevap", "3"]


def test_yedege_gecis(kasa):
    Ayarlar(kasa).ayarla("modeller.yedek", "openai_uyumlu:yerel")
    ana = Sahte("claude_cli:sonnet", hata=SaglayiciHatasi("limit"))
    yedek = Sahte("openai_uyumlu:yerel")
    ork = _ork(kasa, {"claude_cli:sonnet": ana, "openai_uyumlu:yerel": yedek})

    olaylar = asyncio.run(_konus(ork, "selam"))
    assert isinstance(olaylar[0], YedegeGecildi)
    assert olaylar[-1].model == "openai_uyumlu:yerel"
    assert ork.arsiv.son(1)[0].model == "openai_uyumlu:yerel"
    asyncio.run(ork.kapat())


def test_yedek_yoksa_hata_ama_kullanici_mesaji_arsivde(kasa):
    ana = Sahte("claude_cli:sonnet", hata=SaglayiciHatasi("çöktü"))
    ork = _ork(kasa, {"claude_cli:sonnet": ana})
    with pytest.raises(SaglayiciHatasi):
        asyncio.run(_konus(ork, "kaybolmasın"))
    assert ork.arsiv.son(5)[-1].icerik == "kaybolmasın"
    asyncio.run(ork.kapat())
