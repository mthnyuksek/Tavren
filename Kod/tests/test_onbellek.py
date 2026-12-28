"""v0.10.3: önbellek dostu bağlam — hafıza görüntüsü sıcakken donuk, soğuyunca/eşikte tazelenir; bağlam eşiğinde
taze süreç; tek seferlik (hafıza) işlerde Claude önbelleği kapalı."""

import asyncio
import sys
from datetime import datetime, timedelta, timezone

import pytest

from tavren.cekirdek.ayarlar import Ayarlar
from tavren.cekirdek.kasa import Kasa
from tavren.cekirdek.orkestrator import Orkestrator
from tavren.saglayicilar.claude_cli import ClaudeCLI
from tavren.saglayicilar.temel import Adim, Bitti, Kullanim, MetinParcasi, Saglayici, SohbetIstegi, Yetenekler

from test_saglayicilar import SAHTE, a, k, kos, topla

Z = datetime(2026, 11, 19, 10, 0, tzinfo=timezone.utc)


@pytest.fixture
def kasa(tmp_path):
    return Kasa.olustur(tmp_path / "K")


class Sahte(Saglayici):
    """Her turda verilen bağlam büyüklüğünü (son adım) bildiren sahte sağlayıcı."""

    def __init__(self):
        self.istekler = []
        self.baglam = 1000
        self.adim1 = 500
        self.yetenekler = Yetenekler(arac=False)

    @classmethod
    def ayarlardan(cls, model, ayarlar, kasa):
        raise NotImplementedError

    async def sohbet(self, istek):
        self.istekler.append(istek)
        yield MetinParcasi("tamam")
        # turun toplamı büyük olsa da eşik son adıma göre
        yield Bitti("tamam", "sahte", Kullanim(1, 10, self.baglam * 3, 0),
                    adimlar=(Adim(Kullanim(1, 5, self.adim1, 0), ("x",)), Adim(Kullanim(1, 5, self.baglam, 0))))


async def _konus(ork, metin):
    async for _ in ork.mesaj(metin, kanal="panel"):
        pass


def test_hafiza_sicakken_donuk_soguyunca_tazelenir(kasa):
    s = Sahte()
    saat = [Z]
    ork = Orkestrator(kasa, saglayici_uret=lambda t, a_, k_: s, saat=lambda: saat[0])

    async def senaryo():
        await _konus(ork, "bir")
        ilk = s.istekler[-1].sistem
        ork.olgular.ekle("tercih", "Kahveyi sade içer.", True, saat[0])  # arka plan işi bitti gibi
        saat[0] += timedelta(minutes=10)
        await _konus(ork, "iki")
        assert s.istekler[-1].sistem == ilk and not s.istekler[-1].taze  # sıcak: değişmedi, süreç sürer
        saat[0] += timedelta(minutes=56)  # son turdan bu yana 56 dk > 55
        await _konus(ork, "üç")
        assert "Kahveyi sade içer." in s.istekler[-1].sistem
        ork.ayarlar.ayarla("hafiza.tazeleme_bekleme_dk", 0)  # 0 = hemen yansıt (eski davranış)
        ork.olgular.ekle("tercih", "Çayı şekersiz içer.", True, saat[0])
        await _konus(ork, "dört")
        assert "Çayı şekersiz içer." in s.istekler[-1].sistem
        await ork.kapat()
    asyncio.run(senaryo())


def test_baglam_esiginde_hafiza_tazelenir_ve_taze_istenir(kasa):
    Ayarlar(kasa).ayarla("hafiza.baglam_esigi", 20_000)
    Ayarlar(kasa).ayarla("hafiza.baglam_payi", 1_000)
    s = Sahte()
    saat = [Z]
    ork = Orkestrator(kasa, saglayici_uret=lambda t, a_, k_: s, saat=lambda: saat[0])

    async def senaryo():
        s.baglam = 15_000  # toplam 45k ama son adım 15k+6: eşik altında
        await _konus(ork, "bir")
        ilk = s.istekler[-1].sistem
        ork.olgular.ekle("tercih", "Kahveyi sade içer.", True, saat[0])
        s.baglam = 25_000
        await _konus(ork, "iki")
        assert not s.istekler[-1].taze and s.istekler[-1].sistem == ilk
        s.baglam = 3_000
        await _konus(ork, "üç")  # önceki tur eşiği geçti: tazele + taze süreç
        assert s.istekler[-1].taze and "Kahveyi sade içer." in s.istekler[-1].sistem
        await _konus(ork, "dört")
        assert not s.istekler[-1].taze
        await ork.kapat()
    asyncio.run(senaryo())


def test_sabit_kisim_esigi_asinca_her_mesajda_yeniden_baslamaz(kasa):
    """v0.13.2 (ana kasada ölçüldü): sistem promptu + araçlar + tohum tek başına eşiği aşıyordu; her tur eşik
    üstünde bittiği için her mesaj taze süreçle başlıyor, ~53k token her seferinde yeniden önbelleğe yazılıyordu."""
    Ayarlar(kasa).ayarla("hafiza.baglam_esigi", 60_000)
    Ayarlar(kasa).ayarla("hafiza.baglam_payi", 30_000)
    s = Sahte()
    saat = [Z]
    ork = Orkestrator(kasa, saglayici_uret=lambda t, a_, k_: s, saat=lambda: saat[0])

    async def senaryo():
        # ilk adım (taban) 61k: sabit kısım eşiğin üstünde
        s.adim1 = 61_000
        for i, b in enumerate((62_000, 65_000, 80_000, 90_000)):
            s.baglam = b
            await _konus(ork, f"m{i}")
            if i:
                assert not s.istekler[-1].taze, (i, b)  # 61k + 30k = 91k'ya kadar süreç sürer
        assert ork.baglam_esigi() == 91_006  # taban = ilk adımın bağlamı (61k + 6)
        s.baglam = 92_000
        await _konus(ork, "son")   # bu tur 92k > 91k
        await _konus(ork, "sonra")
        assert s.istekler[-1].taze
        await ork.kapat()
    asyncio.run(senaryo())


def test_claude_cli_taze_istekte_tohumlayarak_yeniden_baslar(tmp_path):
    claude = ClaudeCLI("sonnet", [sys.executable, str(SAHTE)], tmp_path / "c", cevap_zaman_asimi=10)

    async def senaryo():
        b1 = await topla(claude, SohbetIstegi("S", (k("bir"),)))
        b2 = await topla(claude, SohbetIstegi("S", (k("bir"), a(b1.metin), k("iki"))))
        b3 = await topla(claude, SohbetIstegi("S", (k("iki"), a(b2.metin), k("üç")), taze=True))
        return b1, b2, b3, claude.yeniden_baslatma_sayisi

    b1, b2, b3, sayi = kos(claude, senaryo)
    assert b1.metin == "[1] bir" and b2.metin == "[2] iki"  # aynı süreç
    assert b3.metin == "[1] üç (tohumlu)" and sayi == 2      # taze süreç, yalnızca verilen mesajlarla


def test_bagimsiz_islerde_onbellek_kapali(tmp_path):
    claude = ClaudeCLI("haiku", [sys.executable, str(SAHTE)], tmp_path / "c", cevap_zaman_asimi=10)

    async def senaryo():
        hafiza = await topla(claude, SohbetIstegi("özetle", (k("döküm"),), bagimsiz=True))
        sohbet = await topla(claude, SohbetIstegi("S", (k("selam"),)))
        return hafiza, sohbet

    hafiza, sohbet = kos(claude, senaryo)
    assert hafiza.metin.endswith("(önbelleksiz)") and "önbelleksiz" not in sohbet.metin
