"""Gemini sağlayıcısı: yerel sahte sunucuyla; gerçek API çağrılmaz, gerçek anahtar yok."""

import asyncio
import json
import logging
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from tavren.cekirdek.ayarlar import Ayarlar
from tavren.cekirdek.kasa import Kasa
from tavren.cekirdek.orkestrator import Orkestrator, YedegeGecildi
from tavren.istemciler import cli
from tavren.saglayicilar import kayit
from tavren.saglayicilar.gemini import Gemini
from tavren.saglayicilar.temel import (
    Bitti, LimitHatasi, Mesaj, MetinParcasi, SaglayiciHatasi, SohbetIstegi, YapilandirmaHatasi,
)
from test_panel import Panel, Sahte

ANAHTAR = "sahte-test-anahtari"


def _parca(metin="", bitis=None, **ek):
    aday = {"content": {"role": "model", "parts": [{"text": metin}] if metin else []}}
    return {"candidates": [aday | ({"finishReason": bitis} if bitis else {})], "modelVersion": "gemini-x-001", **ek}


NORMAL = [
    {"candidates": [{"content": {"parts": [{"text": "iç ses", "thought": True}]}}]},
    _parca("Mer"),
    _parca("haba", "STOP", usageMetadata={"promptTokenCount": 100, "cachedContentTokenCount": 40,
                                          "candidatesTokenCount": 2, "thoughtsTokenCount": 5}),
]


class _Sunucu(BaseHTTPRequestHandler):
    def do_POST(self):
        s = self.server
        s.gelen.append((self.path, dict(self.headers), json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
        kod, icerik = s.cevap
        if kod == "sessiz":
            time.sleep(1.5)
            return
        self.send_response(kod)
        if kod == 302:
            self.send_header("Location", f"http://localhost:{s.server_port}/baska")
        self.end_headers()
        if kod == 200:
            for x in icerik:
                self.wfile.write(f"data: {json.dumps(x)}\r\n\r\n".encode())
        else:
            self.wfile.write(json.dumps(icerik).encode())

    def do_GET(self):
        self.server.gelen.append((self.path, dict(self.headers), None))

    def log_message(self, *a):
        pass


@pytest.fixture
def sunucu():
    s = ThreadingHTTPServer(("127.0.0.1", 0), _Sunucu)
    s.gelen, s.cevap = [], (200, NORMAL)
    s.adres = f"http://127.0.0.1:{s.server_port}/v1beta"
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s
    s.shutdown()
    s.server_close()


@pytest.fixture
def kasa(tmp_path):
    return Kasa.olustur(tmp_path / "K")


def sor(s, *mesajlar, **kw):
    async def f():
        olaylar = [o async for o in s.sohbet(SohbetIstegi("Sistem", mesajlar or (Mesaj("kullanici", "selam"),), **kw))]
        assert isinstance(olaylar[-1], Bitti)
        assert olaylar[-1].metin == "".join(o.metin for o in olaylar if isinstance(o, MetinParcasi))
        return olaylar[-1]
    return asyncio.run(f())


def hata(sunucu, kod, govde, tur=SaglayiciHatasi):
    sunucu.cevap = (kod, govde)
    with pytest.raises(tur) as e:
        sor(Gemini("gemini-x", sunucu.adres, ANAHTAR))
    assert ANAHTAR not in str(e.value)
    return str(e.value)


def test_akis_ve_istek_bicimi(sunucu):
    b = sor(Gemini("gemini-x", sunucu.adres, ANAHTAR), Mesaj("kullanici", "bir"), Mesaj("kullanici", "iki"),
            Mesaj("asistan", "üç"), Mesaj("asistan", " "), Mesaj("kullanici", "dört"), azami_cikti=50)
    assert b.metin == "Merhaba" and b.model == "gemini:gemini-x-001" and b.durdurma == "bitti"
    k = b.kullanim
    assert (k.girdi, k.onbellek_okuma, k.cikti, k.dusunme) == (60, 40, 7, 5)
    yol, basliklar, govde = sunucu.gelen[0]
    assert yol == "/v1beta/models/gemini-x:streamGenerateContent?alt=sse"  # anahtar adreste yok
    assert {a.lower(): d for a, d in basliklar.items()}["x-goog-api-key"] == ANAHTAR
    assert ANAHTAR not in json.dumps(govde) and "tools" not in govde
    assert [(c["role"], len(c["parts"])) for c in govde["contents"]] == [("user", 2), ("model", 1), ("user", 1)]
    assert govde["systemInstruction"]["parts"][0]["text"] == "Sistem"
    assert govde["generationConfig"] == {"maxOutputTokens": 50}


def test_hatalar_ayri_ve_anlasilir(sunucu):
    kota = {"error": {"status": "RESOURCE_EXHAUSTED", "message": "quota", "details": [
        {"violations": [{"quotaId": "GenerateRequestsPerMinutePerProject"}]}, {"retryDelay": "34s"}]}}
    m = hata(sunucu, 429, kota, LimitHatasi)
    assert "kotası/limiti doldu" in m and "34 sn" in m and "günlük" not in m
    kota["error"]["details"][0]["violations"][0]["quotaId"] = "GenerateRequestsPerDayPerProject-FreeTier"
    assert "günlük kotası" in hata(sunucu, 429, kota, LimitHatasi)

    gecersiz = {"error": {"status": "INVALID_ARGUMENT", "message": "API key not valid.", "details": [{"reason": "API_KEY_INVALID"}]}}
    for kod, govde in ((400, gecersiz), (400, [gecersiz]), (401, {}), (403, {"error": {"message": "Your API key was reported as leaked."}})):
        assert "anahtarı geçersiz" in hata(sunucu, kod, govde, YapilandirmaHatasi)
    assert "izin vermedi" in hata(sunucu, 403, {"error": {"message": f"Consumer 'api_key:{ANAHTAR}' denied"}}, YapilandirmaHatasi)
    assert "model bulunamadı" in hata(sunucu, 404, {}, YapilandirmaHatasi)
    assert "yoğun" in hata(sunucu, 503, "bozuk")
    assert "kabul etmedi (400)" in hata(sunucu, 400, {"error": {"message": f"kötü istek {ANAHTAR}"}})


def test_akis_icindeki_sorunlar(sunucu):
    assert "bitmeden kesildi" in hata(sunucu, 200, [_parca("yarım")])
    assert "içerik kuralları" in hata(sunucu, 200, [{"promptFeedback": {"blockReason": "SAFETY"}}])
    assert "boş cevap" in hata(sunucu, 200, [_parca(bitis="SAFETY")])
    assert "doldu" in hata(sunucu, 200, [_parca("a"), {"error": {"code": 429}}], LimitHatasi)
    sunucu.cevap = (200, [_parca("uzun", "MAX_TOKENS")])
    assert sor(Gemini("m", sunucu.adres, ANAHTAR)).durdurma == "uzunluk"


def test_ag_sorunu(sunucu):
    with pytest.raises(SaglayiciHatasi, match="bağlanılamadı"):
        sor(Gemini("m", "http://127.0.0.1:9/v1beta", ANAHTAR, zaman_asimi=3))
    sunucu.cevap = ("sessiz", None)
    with pytest.raises(SaglayiciHatasi, match="saniye içinde cevap vermedi"):
        sor(Gemini("m", sunucu.adres, ANAHTAR, zaman_asimi=0.3))


def test_yonlendirme_izlenmez(sunucu):
    hata(sunucu, 302, {})
    assert len(sunucu.gelen) == 1  # anahtar başka adrese gitmedi


def test_anahtar_ve_ayar_denetimi(monkeypatch):
    a = Ayarlar()
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(YapilandirmaHatasi, match="GEMINI_API_KEY ortam değişkeni tanımlı değil"):
        kayit.olustur("gemini:gemini-x", a)
    monkeypatch.setenv("GEMINI_API_KEY", f" {ANAHTAR}\n")
    s = kayit.olustur("gemini:gemini-x", a)
    assert isinstance(s, Gemini) and s.model == "gemini-x" and not s.yetenekler.arac
    assert ANAHTAR not in repr(s) and ANAHTAR not in str(s.durum())
    monkeypatch.setenv("GEMINI_API_KEY", "iki parça")
    with pytest.raises(YapilandirmaHatasi) as e:
        kayit.olustur("gemini:gemini-x", a)
    assert "iki parça" not in str(e.value)
    a.ayarla("gemini.anahtar_degiskeni", ANAHTAR)  # ad yerine anahtarın kendisi yapıştırılmış
    with pytest.raises(YapilandirmaHatasi) as e:
        kayit.olustur("gemini:gemini-x", a)
    assert "ADI olmalı" in str(e.value) and ANAHTAR not in str(e.value)
    for model, adres in (("../x", "https://a"), ("m", "http://ornek.com")):
        with pytest.raises(YapilandirmaHatasi):
            Gemini(model, adres, ANAHTAR)


def test_uyarilar():
    a = Ayarlar()
    assert kayit.uyarilar(a) == []
    a.ayarla("modeller.hafiza", "gemini:x")
    (gizlilik,) = kayit.uyarilar(a)
    assert "ücretsiz Gemini anahtarı" in gizlilik and "modeller.hafiza" in gizlilik and "modeller.sohbet" not in gizlilik
    a.ayarla("modeller.sohbet", "gemini:x")
    assert len(kayit.uyarilar(a)) == 2 and "araçları" in kayit.uyarilar(a)[1]
    a.ayarla("gemini.ucretsiz_anahtar", False)
    (arac,) = kayit.uyarilar(a)  # araç notu anahtar türünden bağımsız
    assert "Gemini API yalnızca yazışır" in arac


def test_uyari_terminalde_ve_panelde(kasa, capsys):
    assert cli.main(["ayar", "ayarla", "modeller.sohbet", "gemini:x", "--kasa", str(kasa.kok)]) == 0
    cikti = capsys.readouterr().out
    assert "UYARI: Gizlilik" in cikti and "Gemini API yalnızca yazışır" in cikti

    async def f():
        async with Panel(kasa, Sahte()) as p:
            _, d = await p.iste("GET", "/api/durum")
            assert "Gizlilik" in d["model_uyarisi"] and "Gemini API yalnızca yazışır" in d["model_uyarisi"]
            assert len((await p.iste("GET", "/api/ayarlar"))[1]["model_uyarilari"]) == 2
            assert (await p.iste("PUT", "/api/ayarlar/modeller.sohbet", {"deger": "claude_cli:sonnet"}))[0] == 200
            assert "model_uyarisi" not in (await p.iste("GET", "/api/durum"))[1]
    asyncio.run(f())


def test_sohbette_kota_dolunca_yedege_gecer(kasa, sunucu, caplog):
    a = Ayarlar(kasa)
    a.ayarla("modeller.sohbet", "gemini:gemini-x")
    a.ayarla("modeller.yedek", "claude_cli:sonnet")
    a.ayarla("hafiza.otomatik_sikistirma", False)
    sunucu.cevap = (429, {"error": {"message": ANAHTAR}})
    g, yedek = Gemini("gemini-x", sunucu.adres, ANAHTAR), Sahte(arac=True)

    async def f():
        ork = Orkestrator(kasa, saglayici_uret=lambda t, a, k: g if t.startswith("gemini:") else yedek)
        try:
            return [o async for o in ork.mesaj("selam")]
        finally:
            await ork.kapat()
    with caplog.at_level(logging.DEBUG):
        olaylar = asyncio.run(f())
    assert any(isinstance(o, YedegeGecildi) and "doldu" in o.sebep for o in olaylar) and olaylar[-1].metin == "merhaba"
    assert ANAHTAR not in caplog.text
