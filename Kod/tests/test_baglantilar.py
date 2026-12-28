"""Model bağlantıları: seçici listesi, Claude API, Codex aboneliği / API (sahte codex süreciyle)."""

import asyncio
import json
import sys
import threading
import time
from pathlib import Path

import pytest

from tavren.cekirdek.ayarlar import SEMA, Ayarlar
from tavren.cekirdek.kasa import Kasa
from tavren.saglayicilar import kayit
from tavren.saglayicilar.claude_api import ClaudeAPI
from tavren.saglayicilar.claude_cli import ClaudeCLI
from tavren.saglayicilar.codex_cli import CodexAPI, CodexCLI
from tavren.saglayicilar.gemini_cli import GeminiCLI
from tavren.saglayicilar.openai_uyumlu import OpenAIUyumlu
from tavren.saglayicilar.opencode import OpenCode
from tavren.saglayicilar.temel import (AracCagrisi, Bitti, Katalog, LimitHatasi, Mesaj, MetinParcasi, SaglayiciHatasi,
                                        SohbetIstegi, YapilandirmaHatasi)
from test_panel import Panel

SAHTE = str(Path(__file__).parent / "sahte_codex_sohbet.py")


@pytest.fixture
def kasa(tmp_path):
    return Kasa.olustur(tmp_path / "K")


@pytest.fixture(autouse=True)
def yalitim(monkeypatch, tmp_path):
    """Gerçek anahtarlar, gerçek Codex girişi ve ağ testlere karışmasın."""
    for ad in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "CODEX_API_KEY", "SAHTE_CODEX_KIP"):
        monkeypatch.delenv(ad, raising=False)
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex_ev"))
    for sinif in (GeminiCLI, OpenCode):  # kurulu programlar çalıştırılmasın
        monkeypatch.setattr(sinif, "program_yolu", classmethod(lambda c, a: None))
    monkeypatch.setenv("SAHTE_CODEX_KAYIT", str(tmp_path / "cagri.json"))


def _codex(tmp_path, sinif=CodexCLI, **kw):
    return sinif("gpt-deneme", [sys.executable, SAHTE], tmp_path / "bos", tmp_path, **kw)


async def _topla(saglayici, istek):
    return [o async for o in saglayici.sohbet(istek)]


def _istek(araclar=(), onayli=(), mesajlar=(Mesaj("kullanici", "selam"),)):
    return SohbetIstegi("Sen Deneme'sin.", tuple(mesajlar), araclar=araclar, onayli_araclar=onayli,
                        arac_ortami=(("ASISTAN_ONAY_ANAHTAR", "gizli-kopru"),))


def test_model_ayarlari_semada_var(kasa):
    Ayarlar(kasa)
    assert set(kayit.MODEL_AYARLARI) <= set(SEMA)


def test_liste_tum_baglantilar(kasa, tmp_path):
    a = Ayarlar(kasa)
    a.ayarla("openai_uyumlu.adres", "http://127.0.0.1:1/v1")
    liste = {b["kimlik"]: b for b in kayit.baglantilar(a)}
    assert list(liste) == ["claude_cli", "claude_api", "codex_cli", "codex_api", "gemini_cli", "gemini",
                           "opencode", "openai_uyumlu"]
    assert [m["model"] for m in liste["claude_cli"]["modeller"]][:3] == ["sonnet", "opus", "haiku"]
    for kimlik in ("claude_api", "codex_cli", "codex_api", "gemini_cli", "gemini", "opencode", "openai_uyumlu"):
        assert not liste[kimlik]["hazir"] and liste[kimlik]["durum"], kimlik
    assert liste["codex_cli"]["modeller"] and liste["codex_cli"]["arac"] and not liste["gemini"]["arac"]


def test_codex_model_listesi_onbellekten(kasa, tmp_path):
    ev = tmp_path / "codex_ev"
    ev.mkdir()
    (ev / "models_cache.json").write_text(json.dumps({"models": [
        {"slug": "b", "display_name": "B", "visibility": "list", "priority": 2},
        {"slug": "gizli", "visibility": "hide", "priority": 0},
        {"slug": "a", "display_name": "A", "visibility": "list", "priority": 1}]}), encoding="utf-8")
    assert CodexCLI.katalog(Ayarlar(kasa)).modeller == (("a", "A"), ("b", "B"))


def test_claude_api_anahtari_yalniz_claude_surecine(kasa, monkeypatch):
    a = Ayarlar(kasa)
    a.ayarla("claude_cli.komut", sys.executable)
    with pytest.raises(YapilandirmaHatasi, match="ANTHROPIC_API_KEY"):
        kayit.olustur("claude_api:sonnet", a, kasa)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-deneme")
    s = kayit.olustur("claude_api:sonnet", a, kasa)
    assert isinstance(s, ClaudeAPI) and s.ortam_ek == {"ANTHROPIC_API_KEY": "sk-ant-deneme"}
    assert s.durum()["saglayici"] == "claude_api"
    # Abonelik seçiliyken tanımlı anahtar ücret yazar: kullanıcı uyarılır (davranış değişmez).
    (uyari,) = kayit.uyarilar(a)
    assert "ANTHROPIC_API_KEY" in uyari
    a.ayarla("modeller.sohbet", "claude_api:sonnet")
    a.ayarla("modeller.hafiza", "claude_api:haiku")
    assert kayit.uyarilar(a) == []
    assert kayit.olustur("claude_cli:sonnet", a, kasa).ortam_ek == {}


def test_claude_abonelik_ortami_degismedi(kasa):
    a = Ayarlar(kasa)
    a.ayarla("claude_cli.komut", sys.executable)
    s = kayit.olustur("claude_cli:opus", a, kasa)
    assert type(s) is ClaudeCLI and s.ad == "claude_cli" and s.ortam_ek == {}


def test_codex_olaylar_ve_guvenlik(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-baska")
    s = _codex(tmp_path)
    gecmis = [Mesaj("kullanici", "eski soru"), Mesaj("asistan", "eski cevap"), Mesaj("kullanici", "yeni soru")]
    olaylar = asyncio.run(_topla(s, _istek(("dosya_oku", "web_ara", "web_oku"), mesajlar=gecmis)))
    assert [o.ad for o in olaylar if isinstance(o, AracCagrisi)] == ["dosya_oku", "web_ara"]
    assert "".join(o.metin for o in olaylar if isinstance(o, MetinParcasi)) == "Bakıyorum.\n\nMerhaba."
    son = olaylar[-1]
    assert isinstance(son, Bitti) and son.metin == "Bakıyorum.\n\nMerhaba." and son.model == "codex_cli:gpt-deneme"
    assert (son.kullanim.girdi, son.kullanim.onbellek_okuma, son.kullanim.cikti) == (40, 60, 7)

    cagri = json.loads((tmp_path / "cagri.json").read_text(encoding="utf-8"))
    argv = cagri["argv"]
    assert argv[argv.index("--sandbox") + 1] == "read-only"
    assert [argv[i + 1] for i, x in enumerate(argv) if x == "--disable"] == ["shell_tool", "unified_exec"]
    assert {"--ignore-user-config", "--ignore-rules", "--ephemeral"} <= set(argv)
    assert 'approval_policy="never"' in argv and 'web_search="live"' in argv
    assert any(x.startswith("mcp_servers.asistan.args=") and '"dosya_oku"' in x and "web" not in x for x in argv)
    assert "gizli-kopru" not in " ".join(argv)  # köprü anahtarı komut satırında değil, ortamda
    assert cagri["ortam"]["ASISTAN_ONAY_ANAHTAR"] == "gizli-kopru"
    assert "OPENAI_API_KEY" not in cagri["ortam"]  # abonelik: anahtar kullanılmaz
    assert "eski cevap" in cagri["stdin"] and cagri["stdin"].rstrip().endswith("yeni soru")
    talimat = s._dosya.read_text(encoding="utf-8")  # araçlar adıyla yazılır, web izinleri listede yok
    assert talimat.startswith("Sen Deneme'sin.") and "VAR: dosya_oku." in talimat


@pytest.mark.parametrize("araclar, onayli", [(("web_ara",), ()), (("web_ara", "web_oku"), ("web_oku",)), ((), ())])
def test_codex_web_yalniz_iki_izin_serbestse(tmp_path, araclar, onayli):
    s = _codex(tmp_path)
    asyncio.run(_topla(s, _istek(araclar, onayli)))
    assert s._dosya.read_text(encoding="utf-8") == "Sen Deneme'sin."  # araç yoksa talimata ek de yok
    argv = json.loads((tmp_path / "cagri.json").read_text(encoding="utf-8"))["argv"]
    assert 'web_search="disabled"' in argv
    assert not any(x.startswith("mcp_servers.") for x in argv)  # araç yoksa MCP sunucusu da yok


def test_codex_api_anahtari(tmp_path, kasa, monkeypatch):
    a = Ayarlar(kasa)
    a.ayarla("codex_cli.komut", sys.executable)
    with pytest.raises(YapilandirmaHatasi, match="OPENAI_API_KEY"):
        kayit.olustur("codex_api:gpt-x", a, kasa)
    s = _codex(tmp_path, CodexAPI, anahtar="sk-deneme")
    asyncio.run(_topla(s, _istek(("dosya_oku",))))
    cagri = json.loads((tmp_path / "cagri.json").read_text(encoding="utf-8"))
    assert 'model_provider="asistan_openai"' in cagri["argv"]
    assert "sk-deneme" not in " ".join(cagri["argv"])
    assert cagri["ortam"]["OPENAI_ANAHTARI_ASISTAN"] == "sk-deneme"
    # Araçların süreci anahtarı almaz: yalnızca iletilecek ortam ADLARI sayılır.
    (adlar,) = [x for x in cagri["argv"] if x.startswith("mcp_servers.asistan.env_vars=")]
    assert "OPENAI_ANAHTARI_ASISTAN" not in adlar and "ASISTAN_ONAY_ANAHTAR" in adlar


@pytest.mark.parametrize("kip, hata, iz", [("limit", LimitHatasi, "limit"), ("kapan", SaglayiciHatasi, "bozuldu")])
def test_codex_hatalari(tmp_path, monkeypatch, kip, hata, iz):
    monkeypatch.setenv("SAHTE_CODEX_KIP", kip)
    with pytest.raises(hata, match=iz):
        asyncio.run(_topla(_codex(tmp_path), _istek()))


def test_codex_takilan_tur_kesilir(tmp_path, monkeypatch):
    monkeypatch.setenv("SAHTE_CODEX_KIP", "takil")
    with pytest.raises(SaglayiciHatasi, match="bitmedi"):
        asyncio.run(_topla(_codex(tmp_path, tur_azami_sure=1.5), _istek()))


def test_panel_model_listesi_ve_secici_isareti(kasa):
    Ayarlar(kasa).ayarla("openai_uyumlu.adres", "http://127.0.0.1:1/v1")

    async def f():
        async with Panel(kasa) as p:
            durum, cevap = (await p.iste("GET", "/api/modeller"))[:2]
            assert durum == 200 and [b["kimlik"] for b in cevap["baglantilar"]][:2] == ["claude_cli", "claude_api"]
            sekmeler = (await p.iste("GET", "/api/ayarlar"))[1]["sekmeler"]
            secici = {a["anahtar"]: a["model_secici"] for s in sekmeler for a in s["ayarlar"] if a["model_secici"]}
            assert secici["modeller.sohbet"] == {"tur": "tam"} and secici["mod_ingilizce.model"] == {"tur": "claude"}
            yollar = {a["anahtar"] for s in sekmeler for a in s["ayarlar"] if a["yollar"]}
            assert yollar == {"dosyalar.okuma_klasorleri", "dosyalar.yazma_klasorleri"}  # panelde satır satır

    asyncio.run(f())


def test_yavas_baglanti_listeyi_bekletmez(kasa, monkeypatch):
    """Kapalı yerel sunucu 4 sn'de cevap verir: liste onu beklemez, sonucu sonraki istekte gelir."""
    a = Ayarlar(kasa)
    a.ayarla("openai_uyumlu.adres", "http://yavas.invalid/v1")
    birak, sayac = threading.Event(), []

    def yavas(cls, ayarlar):
        sayac.append(1)
        birak.wait(10)
        return Katalog(True, "açık", (("m1", "m1"),))

    monkeypatch.setattr(OpenAIUyumlu, "katalog", classmethod(yavas))
    bas = time.monotonic()
    liste = {b["kimlik"]: b for b in kayit.baglantilar(a, 0.3)}
    kayit.baglantilar(a, 0.05)  # süren soruya katılır, ikinci kez sormaz
    assert time.monotonic() - bas < 3 and len(sayac) == 1
    assert liste["openai_uyumlu"]["bekliyor"] and liste["openai_uyumlu"]["modeller"] == []
    assert liste["claude_cli"]["modeller"] and not liste["claude_cli"]["bekliyor"]
    birak.set()
    yerel = {b["kimlik"]: b for b in kayit.baglantilar(a, 5)}["openai_uyumlu"]
    assert yerel["hazir"] and not yerel["bekliyor"] and yerel["modeller"] == [{"model": "m1", "ad": "m1"}]
    # Adres değişince eski sunucunun modelleri gösterilmez.
    birak.clear()
    a.ayarla("openai_uyumlu.adres", "http://baska.invalid/v1")
    yerel = {b["kimlik"]: b for b in kayit.baglantilar(a, 0.05)}["openai_uyumlu"]
    assert yerel["bekliyor"] and yerel["modeller"] == []
    birak.set()
