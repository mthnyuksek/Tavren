"""v0.8: ses. Sahte ses motorlarıyla (tests/sahte_ses.py): model indirilmez, abonelik harcanmaz."""

import asyncio
import base64
import os
from unittest import mock

import pytest

import sahte_ses
from test_panel import Panel
from tavren.araclar import kayit as arac_kaydi
from tavren.araclar.kayit import AracBaglami
from tavren.cekirdek import onay
from tavren.cekirdek.ayarlar import Ayarlar
from tavren.cekirdek.kasa import Kasa
from tavren.cekirdek.orkestrator import Orkestrator
from tavren.saglayicilar.temel import AracCagrisi, Bitti, MetinParcasi, Saglayici, Yetenekler
from tavren.ses import donustur, duyma, konusma

av = pytest.importorskip("av")


@pytest.fixture
def kasa(tmp_path):
    return Kasa.olustur(tmp_path / "K")


class SesliSahte(Saglayici):
    """`sesli` verilirse cevabın ortasında sesli_gonder aracını gerçek köprü üzerinden çağırır
    (MCP sürecinin yaptığı gibi, ayrı iş parçacığında)."""

    def __init__(self, sesli=None):
        self.sesli, self.istekler, self.arac_sonucu = sesli, [], None
        self.yetenekler = Yetenekler(arac=True)
        self.ork = None

    @classmethod
    def ayarlardan(cls, model, ayarlar, kasa):
        raise NotImplementedError

    def _arac(self):
        with mock.patch.dict(os.environ, self.ork.onay.ortam):
            b = AracBaglami(kasa=self.ork.kasa, arama=None, kopru=onay.ortamdan_kopru())
            return arac_kaydi.calistir_denetimli(arac_kaydi.bul("sesli_gonder"), b, {"metin": self.sesli})

    async def sohbet(self, istek):
        self.istekler.append(istek)
        yield MetinParcasi("tamam")
        if self.sesli:
            yield AracCagrisi("sesli_gonder")
            self.arac_sonucu = await asyncio.to_thread(self._arac)
        yield Bitti("tamam", "sahte")


def _ork(kasa, s):
    ork = Orkestrator(kasa, saglayici_uret=lambda t, a, k: s)
    s.ork = ork
    return ork


# ------------------------------------------------------------------ birimler
def test_temizle_markdown():
    t = konusma.temizle("# Başlık\n**kalın** ve `kod`\n- madde\n[bağ](http://x.y) https://a.b/c\n```py\nx=1\n```")
    assert "#" not in t and "*" not in t and "`" not in t and "x=1" not in t
    assert "Başlık" in t and "kalın ve kod" in t and "madde" in t and "bağ" in t and "bağlantı" in t


def test_duyma_ve_konusma_hazirlik(kasa):
    a = Ayarlar(kasa)
    a.ayarla("ses.duyma_motoru", "yok_boyle")
    assert "bilinmeyen" in duyma.eksik(a)
    a.ayarla("ses.duyma_motoru", "sahte")
    assert duyma.eksik(a) is None
    a.ayarla("ses.duyma", False)
    assert "kapalı" in duyma.eksik(a)
    with pytest.raises(duyma.DuymaHatasi):
        duyma.yaziya_cevir(kasa, a, b"x")

    a.ayarla("ses.konusma_motoru", "sahte")
    assert "ses modeli yok" in konusma.eksik(kasa, a)
    sahte_ses.kur(kasa)
    assert konusma.eksik(kasa, a) is None and konusma.secili_ses(kasa, a).stem == "sahte_ses"
    a.ayarla("ses.konusma_sesi", "baska")
    assert "'baska' sesi" in konusma.eksik(kasa, a)
    a.ayarla("ses.konusma_sesi", "sahte_ses")
    assert konusma.bilgi(kasa, a)["hazir"]


def test_ortak_ses_klasoru(tmp_path, monkeypatch):
    """Misafir kasasında ses yokken ortak klasördeki ses kullanılır (v0.10.6); kısıtlı modda da."""
    from tavren.cekirdek import kisitlama
    monkeypatch.setenv("ASISTAN_ORTAK", str(tmp_path / "ortak"))
    ana, misafir = Kasa.olustur(tmp_path / "Ana"), Kasa.olustur(tmp_path / "Misafir")
    kisitlama.olustur(misafir.kok)
    sahte_ses.kur(ana)
    am = sahte_ses.kur(misafir, ses_modeli=False)
    assert "ses modeli yok" in konusma.eksik(misafir, am)
    with pytest.raises(konusma.KonusmaHatasi):
        konusma.paylas(ana, "yok_boyle")
    yol = konusma.paylas(ana, "sahte_ses")
    assert yol.parent == tmp_path / "ortak" / "Sesler" and yol.with_name(yol.name + ".json").is_file()
    assert konusma.eksik(misafir, am) is None
    assert konusma.secili_ses(misafir, am) == yol
    assert konusma.bilgi(misafir, am)["sesler"] == ["sahte_ses"]
    # aynı adda ses kasada da varsa kasadaki geçerli, liste tekrarsız
    sahte_ses.kur(misafir)
    assert konusma.secili_ses(misafir, am).parent == misafir.sesler
    assert konusma.bilgi(misafir, am)["sesler"] == ["sahte_ses"]


def test_yaziya_cevir_ipucu_adlar(kasa):
    a = sahte_ses.kur(kasa)
    assert duyma.yaziya_cevir(kasa, a, " merhaba ".encode()) == "merhaba"
    assert "Asistan" in sahte_ses.SahteDuyucu.son_ipucu


def test_ogg_opus():
    veri = donustur.ogg_opus(b"\x00\x00" * 22050, 22050)
    assert veri[:4] == b"OggS"
    import io
    with av.open(io.BytesIO(veri)) as kap:
        assert kap.streams.audio[0].codec_context.name == "opus"
        assert 0.9 < float(kap.duration / 1_000_000) < 1.2


# ------------------------------------------------------------------ orkestratör + araç köprüsü
def test_sesli_etiketi_ve_arac_listesi(kasa):
    a = Ayarlar(kasa)
    a.ayarla("ses.konusma_motoru", "sahte")
    s = SesliSahte()
    ork = _ork(kasa, s)

    async def senaryo():
        [o async for o in ork.mesaj("selam")]
        assert "sesli_gonder" not in s.istekler[-1].araclar   # ses modeli yok: araç verilmez
        sahte_ses.kur(kasa)
        [o async for o in ork.mesaj("konuşarak yazdım", kanal="telegram", ek={"sesli": True})]
        await ork.kapat()

    asyncio.run(senaryo())
    istek = s.istekler[-1]
    assert "sesli_gonder" in istek.araclar
    assert istek.mesajlar[2].icerik.endswith(" · Telegram · sesli] konuşarak yazdım")
    assert "sesli" not in istek.mesajlar[0].icerik
    assert Orkestrator(kasa).arsiv.son(2)[0].ek == {"sesli": True}


def test_sesli_gonder_koprusu(kasa):
    sahte_ses.kur(kasa)
    s = SesliSahte(sesli="**Merhaba**, sesimi duyuyor musun?")
    ork = _ork(kasa, s)
    gelenler = []

    async def senaryo():
        [o async for o in ork.mesaj("terminalden")]               # hedef yok: araç hata döner
        terminal = s.arac_sonucu
        [o async for o in ork.mesaj("sesli söyle", ses_hedefi=gelenler.append)]
        await ork.kapat()
        return terminal

    terminal = asyncio.run(senaryo())
    assert terminal[1] and "terminal" in terminal[0]
    assert s.arac_sonucu == ("Ses gönderildi (1 sn).", False)
    assert len(gelenler) == 1 and gelenler[0].yol.read_bytes()[:4] == b"OggS"
    assert gelenler[0].goreli.startswith("Ekler/Ses/") and gelenler[0].sure == pytest.approx(1.0)
    assert sahte_ses.SahteSeslendirici.metinler[-1] == "Merhaba, sesimi duyuyor musun?"
    son = Orkestrator(kasa).arsiv.son(1)[0]
    assert son.rol == "asistan" and son.ek == {"sesler": [gelenler[0].goreli]}


def test_sesli_gonder_sinirlar(kasa):
    a = sahte_ses.kur(kasa)
    a.ayarla("ses.azami_karakter", 100)
    s = SesliSahte(sesli="uzun " * 30)
    ork = _ork(kasa, s)

    async def senaryo():
        [o async for o in ork.mesaj("x", ses_hedefi=lambda d: None)]
        await ork.kapat()

    asyncio.run(senaryo())
    assert s.arac_sonucu[1] and "çok uzun" in s.arac_sonucu[0]
    assert Orkestrator(kasa).arsiv.son(1)[0].ek is None


# ------------------------------------------------------------------ panel
def test_panel_sesli_mesaj_ve_ses_dosyasi(kasa):
    sahte_ses.kur(kasa)

    async def calis():
        s = SesliSahte(sesli="Dinle beni")
        async with Panel(kasa, s) as p:
            s.ork = p.ork
            d, g = await p.iste("GET", "/api/ses")
            assert d == 200 and g["duyma"]["hazir"] and g["konusma"]["ses"] == "sahte_ses"
            akis = await p.akis()
            ses = base64.b64encode("bunu sesli anlat".encode()).decode()
            d, g = await p.iste("POST", "/api/ses/mesaj", {"ses": ses})
            assert d == 202 and g["metin"] == "bunu sesli anlat"
            olaylar = []
            while not olaylar or olaylar[-1][0] != "bitti":
                olaylar.append(await asyncio.wait_for(akis.get(), 5))
            ses_olayi = next(v for o, v in olaylar if o == "ses")
            assert ses_olayi["url"].startswith("/api/ses/dosya/") and ses_olayi["sure"] == pytest.approx(1.0)
            d, govde = await p.iste("GET", ses_olayi["url"])
            assert d == 200 and govde[:4] == b"OggS"
            d, g = await p.iste("GET", "/api/mesajlar")
            kul, asi = g["mesajlar"][-2:]
            assert kul["ek"] == {"sesli": True} and kul["icerik"] == "bunu sesli anlat"
            assert asi["sesler"] == [ses_olayi["url"]]
            assert (await p.iste("GET", "/api/ses/dosya/..%2Fx.ogg"))[0] == 404
            assert (await p.iste("POST", "/api/ses/mesaj", {"ses": "%%%"}))[0] == 400
            assert (await p.iste("POST", "/api/ses/mesaj", {"ses": base64.b64encode(b"   ").decode()}))[0] == 422
            Ayarlar(kasa).ayarla("ses.duyma", False)
            await p.ork.yeniden_baslat()
            assert (await p.iste("POST", "/api/ses/mesaj", {"ses": ses}))[0] == 503
            p._akis_w.close()
    asyncio.run(calis())


# ------------------------------------------------------------------ CLI
def test_cli_ses_durum_ve_dene(kasa, tmp_path, capsys):
    from tavren.istemciler import cli
    assert cli.main(["ses", "durum", "--kasa", str(kasa.kok)]) == 0
    assert "Kasadaki sesler" not in capsys.readouterr().out
    sahte_ses.kur(kasa)
    hedef = tmp_path / "d.ogg"
    assert cli.main(["ses", "dene", "merhaba", "-o", str(hedef), "--kasa", str(kasa.kok)]) == 0
    assert hedef.read_bytes()[:4] == b"OggS" and "1.0 sn" in capsys.readouterr().out
    (tmp_path / "s.txt").write_text("dosyadaki söz", encoding="utf-8")
    assert cli.main(["ses", "yazi", str(tmp_path / "s.txt"), "--kasa", str(kasa.kok)]) == 0
    assert "dosyadaki söz" in capsys.readouterr().out
    Ayarlar(kasa).ayarla("ses.konusma", False)
    assert cli.main(["ses", "dene", "x", "-o", str(hedef), "--kasa", str(kasa.kok)]) == 1
