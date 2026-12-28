import asyncio
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from tavren.cekirdek.ayarlar import Ayarlar
from tavren.saglayicilar import kayit
from tavren.saglayicilar.claude_cli import ClaudeCLI, _sonu_esit
from tavren.saglayicilar.openai_uyumlu import OpenAIUyumlu
from tavren.saglayicilar.temel import (
    Bitti, LimitHatasi, Mesaj, MetinParcasi, SaglayiciHatasi, SohbetIstegi, YapilandirmaHatasi,
)

SAHTE = Path(__file__).with_name("sahte_claude.py")


def k(metin):
    return Mesaj("kullanici", metin)


def a(metin):
    return Mesaj("asistan", metin)


async def topla(saglayici, istek):
    parcalar, bitti = [], None
    async for olay in saglayici.sohbet(istek):
        if isinstance(olay, MetinParcasi):
            parcalar.append(olay.metin)
        elif isinstance(olay, Bitti):
            bitti = olay
    assert bitti is not None and bitti.metin == "".join(parcalar)
    return bitti


@pytest.fixture
def claude(tmp_path):
    return ClaudeCLI("sonnet", [sys.executable, str(SAHTE)], tmp_path / "calisma", cevap_zaman_asimi=10)


def kos(saglayici, senaryo):
    """Senaryoyu çalıştırır ve süreci AYNI olay döngüsünde kapatır."""
    async def sar():
        try:
            return await senaryo()
        finally:
            await saglayici.kapat()
    return asyncio.run(sar())


# ------------------------------------------------------------------ claude_cli
def test_kalici_surec_gecmisi_hatirlar(claude):
    async def senaryo():
        b1 = await topla(claude, SohbetIstegi("S", (k("merhaba"),)))
        b2 = await topla(claude, SohbetIstegi("S", (k("merhaba"), a(b1.metin), k("nasılsın"))))
        return b1, b2

    b1, b2 = kos(claude, senaryo)
    assert b1.metin == "[1] merhaba"
    assert b2.metin == "[2] nasılsın"  # aynı süreç: tur sayacı devam etti, tohum yok
    assert b2.model == "claude_cli:sahte-sonnet"
    assert claude.yeniden_baslatma_sayisi == 1


def test_kayan_pencere_yeniden_baslatmaz(claude):
    async def senaryo():
        b1 = await topla(claude, SohbetIstegi("S", (k("bir"),)))
        b2 = await topla(claude, SohbetIstegi("S", (k("bir"), a(b1.metin), k("iki"))))
        # pencere kaydı: en eski mesaj düştü, süreç yine de devam etmeli
        return await topla(claude, SohbetIstegi("S", (a(b1.metin), k("iki"), a(b2.metin), k("üç"))))

    assert kos(claude, senaryo).metin == "[3] üç"
    assert claude.yeniden_baslatma_sayisi == 1


def test_sistem_degisince_tohumla_yeniden_baslar(claude):
    async def senaryo():
        b1 = await topla(claude, SohbetIstegi("S1", (k("bir"),)))
        return await topla(claude, SohbetIstegi("S2", (k("bir"), a(b1.metin), k("iki"))))

    b = kos(claude, senaryo)
    assert b.metin == "[1] iki (tohumlu)"
    assert claude.yeniden_baslatma_sayisi == 2


def test_on_isitma_ayni_baglamla_sureci_korur(claude):
    async def senaryo():
        await claude.baslat(SohbetIstegi("S", (k("eski"), a("cevap"))))
        return await topla(claude, SohbetIstegi("S", (k("eski"), a("cevap"), k("yeni"))))

    assert kos(claude, senaryo).metin == "[1] yeni (tohumlu)"
    assert claude.yeniden_baslatma_sayisi == 1


def test_cevapsiz_cokmede_bir_kez_tekrar_dener(claude):
    b = kos(claude, lambda: topla(claude, SohbetIstegi("S", (k("COK_BIR_KEZ"),))))
    assert b.metin == "[1] COK_BIR_KEZ"
    assert claude.yeniden_baslatma_sayisi == 2


def test_yarim_cevapta_hata_ve_sonra_toparlanma(claude):
    async def senaryo():
        with pytest.raises(SaglayiciHatasi):
            await topla(claude, SohbetIstegi("S", (k("YARIM"),)))
        return await topla(claude, SohbetIstegi("S", (k("YARIM"), k("tekrar"))))

    assert kos(claude, senaryo).metin == "[1] tekrar (tohumlu)"


def test_hata_ve_limit(claude):
    async def senaryo():
        with pytest.raises(SaglayiciHatasi) as e:
            await topla(claude, SohbetIstegi("S", (k("HATA"),)))
        assert not isinstance(e.value, LimitHatasi)
        with pytest.raises(LimitHatasi):
            await topla(claude, SohbetIstegi("S", (k("LIMIT"),)))

    kos(claude, senaryo)


def test_zaman_asimi(tmp_path):
    s = ClaudeCLI("sonnet", [sys.executable, str(SAHTE)], tmp_path / "c", cevap_zaman_asimi=1)

    async def senaryo():
        with pytest.raises(SaglayiciHatasi, match="cevap vermedi"):
            await topla(s, SohbetIstegi("S", (k("SESSIZ"),)))
        return await topla(s, SohbetIstegi("S", (k("SESSIZ"), k("uyan"))))

    assert kos(s, senaryo).metin == "[1] uyan (tohumlu)"


def test_api_yeniden_denemesi_ilerleme_sayilmaz(tmp_path, caplog):
    """v0.19.4: askıda bağlantıda claude api_retry yazmayı sürdürür; tur yine de zaman aşımına düşer."""
    s = ClaudeCLI("sonnet", [sys.executable, str(SAHTE)], tmp_path / "c", cevap_zaman_asimi=1)

    async def senaryo():
        with pytest.raises(SaglayiciHatasi, match="cevap vermedi.*ulaşılamıyordu: deneme"):
            await topla(s, SohbetIstegi("S", (k("YENIDEN_DENE"),)))
        return s.durum()

    with caplog.at_level("WARNING", logger="tavren.saglayicilar.claude_cli"):
        durum = kos(s, senaryo)
    assert "60 sn cevapsız bağlantı" in durum["son_api_yeniden_deneme"]
    assert "yeniden deniyor: deneme 1/10" in caplog.text
    assert "Taze süreçle bir kez yeniden deneniyor" in caplog.text  # hiç ilerleme yoktu: bir kez denendi
    assert s.yeniden_baslatma_sayisi == 2


def test_sessiz_tur_taze_surecle_bir_kez_yeniden_denenir(tmp_path):
    s = ClaudeCLI("sonnet", [sys.executable, str(SAHTE)], tmp_path / "c", cevap_zaman_asimi=1)
    b = kos(s, lambda: topla(s, SohbetIstegi("S", (k("SESSIZ_BIR_KEZ"),))))
    assert b.metin == "[1] SESSIZ_BIR_KEZ"
    assert s.yeniden_baslatma_sayisi == 2


def test_ilerleyen_uzun_tur_zaman_asimina_dusmez(tmp_path):
    s = ClaudeCLI("sonnet", [sys.executable, str(SAHTE)], tmp_path / "c", cevap_zaman_asimi=1)
    b = kos(s, lambda: topla(s, SohbetIstegi("S", (k("YAVAS"),))))  # ~2,4 sn, ama her 0,3 sn'de ilerliyor
    assert b.metin == "........"


def test_tur_azami_suresi_asilinca_durur_ve_arac_tekrarlanmaz(tmp_path):
    s = ClaudeCLI("sonnet", [sys.executable, str(SAHTE)], tmp_path / "c", cevap_zaman_asimi=10, tur_azami_sure=1)

    async def senaryo():
        with pytest.raises(SaglayiciHatasi, match="1 sn içinde bitmedi"):
            await topla(s, SohbetIstegi("S", (k("YAVAS_ARACLI"),)))

    kos(s, senaryo)
    assert s.yeniden_baslatma_sayisi == 1  # araç çağrısı olmuştu: yeniden denenmez


def test_calisan_arac_zaman_asimina_dusmez(tmp_path):
    s = ClaudeCLI("sonnet", [sys.executable, str(SAHTE)], tmp_path / "c", cevap_zaman_asimi=1)

    async def senaryo():
        async for olay in s.sohbet(SohbetIstegi("S", (k("UZUN_ARAC"),))):
            if isinstance(olay, Bitti):
                return olay.metin

    assert kos(s, senaryo) == "bitti"
    assert s.yeniden_baslatma_sayisi == 1


def test_arac_sonrasi_sessizlik_zaman_asimidir(tmp_path):
    s = ClaudeCLI("sonnet", [sys.executable, str(SAHTE)], tmp_path / "c", cevap_zaman_asimi=1)

    async def senaryo():
        with pytest.raises(SaglayiciHatasi, match="cevap vermedi"):
            await topla(s, SohbetIstegi("S", (k("ARAC_SONRASI_SESSIZ"),)))

    kos(s, senaryo)


def test_buyuk_baglam_sonraki_turda_taze_surec(claude):
    async def senaryo():
        b1 = await topla(claude, SohbetIstegi("S", (k("UZUN"),)))
        return await topla(claude, SohbetIstegi("S", (k("UZUN"), a(b1.metin), k("sonra"))))

    assert kos(claude, senaryo).metin == "[1] sonra (tohumlu)"


def test_yarida_birakilan_akis_sonraki_tura_karismaz(claude):
    async def senaryo():
        akis = claude.sohbet(SohbetIstegi("S", (k("bir"),)))
        await akis.__anext__()  # ilk olayı al, gerisini dinleme
        await akis.aclose()
        return await topla(claude, SohbetIstegi("S", (k("bir"), k("iki"))))

    assert kos(claude, senaryo).metin == "[1] iki (tohumlu)"


def test_durum_limit_bilgisi(claude):
    async def senaryo():
        await topla(claude, SohbetIstegi("S", (k("x"),)))
        return claude.durum()

    d = kos(claude, senaryo)
    assert d["limit_five_hour"] == "%25" and d["surec"] == "açık"


def test_bagimsiz_istek_taze_surecte_calisir(claude):
    async def senaryo():
        await topla(claude, SohbetIstegi("S", (k("sohbet"),)))
        b1 = await topla(claude, SohbetIstegi("S", (k("iş 1"),), bagimsiz=True))
        b2 = await topla(claude, SohbetIstegi("S", (k("iş 2"),), bagimsiz=True))
        return b1, b2

    b1, b2 = kos(claude, senaryo)
    # her iş taze süreçte, geçmiş taşımaz; tek seferlik olduğu için önbelleksiz (v0.10.3)
    assert b1.metin == "[1] iş 1 (önbelleksiz)" and b2.metin == "[1] iş 2 (önbelleksiz)"
    assert claude.yeniden_baslatma_sayisi == 3
    assert not list((claude.calisma_klasoru).glob("sistem_promptu_*.md"))  # kapatınca silinir


def test_sonu_esit():
    assert _sonu_esit([k("1"), a("2"), k("3")], [a("2"), k("3")])
    assert _sonu_esit([k("1")], [])
    assert not _sonu_esit([k("1")], [k("0"), k("1")])
    assert not _sonu_esit([k("1"), a("2")], [k("1")])


# ------------------------------------------------------------------ kayıt
def test_kayit_ve_tanim_hatalari():
    assert {"claude_cli", "openai_uyumlu"} <= set(kayit.kayitlilar())
    with pytest.raises(YapilandirmaHatasi):
        kayit.olustur("modelsiz", Ayarlar())
    with pytest.raises(YapilandirmaHatasi):
        kayit.olustur("yok_boyle:model", Ayarlar())
    s = kayit.olustur("openai_uyumlu:qwen", Ayarlar())
    assert isinstance(s, OpenAIUyumlu) and s.model == "qwen"


# ------------------------------------------------------------------ openai_uyumlu
class _SahteSunucu(BaseHTTPRequestHandler):
    gelen: list = []

    def do_POST(self):
        govde = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _SahteSunucu.gelen.append(govde)
        if govde["model"] == "kota":
            self.send_response(429)
            self.end_headers()
            self.wfile.write(b"too many")
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for parca in ("Mer", "haba"):
            olay = {"model": "yerel-1", "choices": [{"delta": {"content": parca}}]}
            self.wfile.write(f"data: {json.dumps(olay)}\n\n".encode())
        son = {"choices": [], "usage": {"prompt_tokens": 7, "completion_tokens": 2}}
        self.wfile.write(f"data: {json.dumps(son)}\n\ndata: [DONE]\n\n".encode())

    def log_message(self, *a):
        pass


@pytest.fixture
def sunucu():
    s = HTTPServer(("127.0.0.1", 0), _SahteSunucu)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    _SahteSunucu.gelen = []
    yield f"http://127.0.0.1:{s.server_port}/v1"
    s.shutdown()


def test_openai_uyumlu_akis(sunucu):
    s = OpenAIUyumlu("m", sunucu)
    b = asyncio.run(topla(s, SohbetIstegi("Sistem", (k("selam"), a("hey"), k("naber")))))
    assert b.metin == "Merhaba" and b.model == "openai_uyumlu:yerel-1"
    assert b.kullanim.girdi == 7
    roller = [m["role"] for m in _SahteSunucu.gelen[0]["messages"]]
    assert roller == ["system", "user", "assistant", "user"]


def test_openai_uyumlu_hatalar(sunucu):
    with pytest.raises(LimitHatasi):
        asyncio.run(topla(OpenAIUyumlu("kota", sunucu), SohbetIstegi("", (k("x"),))))
    with pytest.raises(SaglayiciHatasi, match="bağlanılamadı"):
        asyncio.run(topla(OpenAIUyumlu("m", "http://127.0.0.1:9/v1", zaman_asimi=2), SohbetIstegi("", (k("x"),))))
