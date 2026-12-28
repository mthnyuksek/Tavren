"""Gemini CLI ve opencode sohbet bağlantıları: kilitler, gizlilik, olaylar, hatalar (sahte programla)."""

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest

from tavren.cekirdek.ayarlar import Ayarlar
from tavren.cekirdek import orkestrator
from tavren.cekirdek.kasa import Kasa
from tavren.cekirdek.orkestrator import Orkestrator
from tavren.saglayicilar import gemini_cli, kayit, opencode
from tavren.saglayicilar.gemini_cli import GeminiCLI
from tavren.saglayicilar.opencode import OpenCode
from tavren.saglayicilar.temel import (AracCagrisi, Bitti, LimitHatasi, Mesaj, MetinParcasi, SaglayiciHatasi,
                                        SohbetIstegi, YapilandirmaHatasi)

KOMUT = [sys.executable, str(Path(__file__).parent / "sahte_cli_sohbet.py")]
MODEL = {GeminiCLI: "flash", OpenCode: "opencode/a-free"}
IKISI = pytest.mark.parametrize("sinif", [GeminiCLI, OpenCode])


@pytest.fixture(autouse=True)
def yalitim(monkeypatch, tmp_path):
    for ad in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "SAHTE_CLI_KIP"):
        monkeypatch.delenv(ad, raising=False)
    monkeypatch.setenv("SAHTE_CLI_KAYIT", str(tmp_path / "cagri.json"))
    monkeypatch.setenv("GEMINI_CLI_HOME", str(tmp_path / "ev"))
    opencode._liste.clear()


def _topla(sinif, tmp_path, araclar=("dosya_oku", "hafizada_ara"), **kw):
    s = sinif(MODEL[sinif], KOMUT, tmp_path / "is", tmp_path, tur_azami_sure=kw.pop("sure", 30))
    s.anahtar = kw.pop("anahtar", None)
    istek = SohbetIstegi("Sen Deneme'sin.", (Mesaj("kullanici", "eski"), Mesaj("asistan", "cevap"),
                                             Mesaj("kullanici", "/oku @C:/gizli.txt")),
                         araclar=araclar, arac_ortami=(("ASISTAN_ONAY_ANAHTAR", "gizli-kopru"),))

    async def f():
        try:
            return [o async for o in s.sohbet(istek)]
        finally:
            await s.kapat()
    olaylar = asyncio.run(f())
    return olaylar, json.loads((tmp_path / "cagri.json").read_text(encoding="utf-8"))


@IKISI
def test_cevap_araclar_ve_gizlilik(sinif, tmp_path):
    olaylar, cagri = _topla(sinif, tmp_path)
    assert [o for o in olaylar if isinstance(o, AracCagrisi)] == [AracCagrisi("dosya_oku", "Alan/a.md")]
    son = olaylar[-1]
    assert isinstance(son, Bitti) and son.metin.strip() == "Bitti, çğış." and son.durdurma == "bitti"
    assert "".join(o.metin for o in olaylar if isinstance(o, MetinParcasi)) == son.metin
    assert son.kullanim.girdi + son.kullanim.onbellek_okuma >= 30
    satir = " ".join(cagri["argv"])  # sohbet, sistem promptu ve köprü anahtarı komut satırında görünmez
    assert not any(x in satir for x in ("gizli.txt", "gizli-kopru", "Deneme'sin", "eski"))
    assert cagri["ortam"]["ASISTAN_ONAY_ANAHTAR"] == "gizli-kopru" and "eski" in cagri["stdin"]
    # Sistem promptu dosyası iş bitince silinir; kalan dosyalarda köprü anahtarı yoktur.
    kalan = [p for p in (tmp_path / "is").rglob("*") if p.is_file()]
    assert not any("sistem_promptu" in p.name or "gizli-kopru" in p.read_text(encoding="utf-8") for p in kalan)


def test_gemini_kilitleri(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "ortamdaki")
    monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", "http://baska")
    _, cagri = _topla(GeminiCLI, tmp_path)
    kural = cagri["kural"].split("[[rule]]")[1:]  # program toolName'siz kuralı geçersiz sayıp araçları açık bırakıyor
    assert all('toolName = "*"' in k for k in kural)
    assert 'mcpName = "asistan"' in kural[0] and '"allow"' in kural[0] and '"deny"' in kural[1]
    assert int(kural[0].split("priority = ")[1]) > int(kural[1].split("priority = ")[1])
    mcp = cagri["ayar"]["mcpServers"]["asistan"]
    assert mcp["args"][-1] == "dosya_oku,hafizada_ara" and mcp["env"]["ASISTAN_ONAY_ANAHTAR"] == "${ASISTAN_ONAY_ANAHTAR}"
    assert cagri["sistem"] == "Sen Deneme'sin." and cagri["ortam"]["GEMINI_CLI_TRUST_WORKSPACE"] == "true"
    assert "GEMINI_API_KEY" not in cagri["ortam"] and "GOOGLE_GEMINI_BASE_URL" not in cagri["ortam"]
    assert "\\@C:/gizli.txt" in cagri["stdin"] and not cagri["stdin"].startswith("/")


def test_gemini_anahtari_yalniz_surecin_ortaminda(tmp_path):
    _, cagri = _topla(GeminiCLI, tmp_path, anahtar="AIzaDeneme")
    assert cagri["ortam"]["GEMINI_API_KEY"] == "AIzaDeneme" and "AIzaDeneme" not in " ".join(cagri["argv"])
    assert cagri["ayar"]["security"]["auth"]["selectedType"] == "gemini-api-key"
    assert "AIzaDeneme" not in json.dumps(cagri["ayar"])


def test_opencode_kilitleri(tmp_path):
    _, cagri = _topla(OpenCode, tmp_path)
    ayar = json.loads(cagri["ortam"]["OPENCODE_CONFIG_CONTENT"])
    ajan = ayar["agent"]["asistan"]
    assert ajan["permission"] == {"*": "deny", "asistan_*": "allow"} == json.loads(cagri["ortam"]["OPENCODE_PERMISSION"])
    assert list(ajan["permission"])[0] == "*"  # son uyan kural geçerli: ret önce, izin sonra
    assert ayar["mcp"]["asistan"]["command"][-1] == "dosya_oku,hafizada_ara"
    assert cagri["ortam"]["OPENCODE_DISABLE_PROJECT_CONFIG"] == "1"
    assert Path(cagri["ortam"]["PWD"]) == Path(cagri["cwd"]) == tmp_path / "is"
    assert "--auto" not in cagri["argv"]


@IKISI
def test_arac_verilmezse_mcp_acilmaz(sinif, tmp_path):
    _, cagri = _topla(sinif, tmp_path, araclar=())
    ayar = cagri["ayar"] if sinif is GeminiCLI else json.loads(cagri["ortam"]["OPENCODE_CONFIG_CONTENT"])
    assert "mcpServers" not in ayar and "mcp" not in ayar


@pytest.mark.parametrize("sinif, kip, hata, iz", [
    (GeminiCLI, "limit", LimitHatasi, "kotası"), (GeminiCLI, "giris", YapilandirmaHatasi, "API anahtarı gerekiyor"),
    (GeminiCLI, "yabanci", SaglayiciHatasi, "run_shell_command"), (GeminiCLI, "kural", YapilandirmaHatasi, "güvenlik kural"),
    (OpenCode, "limit", LimitHatasi, "limiti doldu"), (OpenCode, "giris", YapilandirmaHatasi, "auth login"),
    (OpenCode, "yabanci", SaglayiciHatasi, "bash")])
def test_hatalar(sinif, kip, hata, iz, tmp_path, monkeypatch):
    monkeypatch.setenv("SAHTE_CLI_KIP", kip)
    with pytest.raises(hata, match=iz) as e:
        _topla(sinif, tmp_path)
    assert "gizligizli" not in str(e.value)


def test_opencode_kilitli_veritabaninda_yeniden_dener(tmp_path, monkeypatch):
    monkeypatch.setenv("SAHTE_CLI_KIP", "kilitli")
    olaylar, cagri = _topla(OpenCode, tmp_path)
    assert cagri["sayi"] == 2 and isinstance(olaylar[-1], Bitti)


def test_katalog_ve_uyarilar(tmp_path, monkeypatch):
    kasa = Kasa.olustur(tmp_path / "K")
    a = Ayarlar(kasa)
    monkeypatch.setattr(OpenCode, "program_yolu", classmethod(lambda c, a: KOMUT))
    monkeypatch.setattr(GeminiCLI, "program_yolu", classmethod(lambda c, a: KOMUT))
    assert [m for m, _ in OpenCode.katalog(a).modeller] == ["opencode/a-free", "openrouter/x/y:free", "opencode/ucretli"]
    k = GeminiCLI.katalog(a)
    assert not k.hazir and "GEMINI_API_KEY" in k.durum and k.modeller
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaDeneme")
    assert GeminiCLI.katalog(a).hazir
    assert kayit.olustur("gemini_cli:flash", a, kasa).anahtar == "AIzaDeneme"
    a.ayarla("modeller.sohbet", "opencode:opencode/a-free")
    a.ayarla("modeller.hafiza", "gemini_cli:flash")
    metin = " ".join(kayit.uyarilar(a))
    assert "ücretsiz opencode" in metin and "Gemini CLI seçili" in metin
    with pytest.raises(YapilandirmaHatasi):  # argümana giden ad bayrak olamaz
        kayit.olustur("gemini_cli:--yolo", a, kasa)
    monkeypatch.setattr(OpenCode, "program_yolu", classmethod(lambda c, a: None))
    assert "bulunamadı" in OpenCode.katalog(a).durum


def test_claude_yokken_hafiza_isleri_sohbet_modeliyle(tmp_path, monkeypatch):
    """Dokunulmamış varsayılan hafıza modeli, Claude Code yoksa sohbet modeline düşer; elle seçilen korunur."""
    kasa = Kasa.olustur(tmp_path / "K")
    a = Ayarlar(kasa)
    a.ayarla("modeller.sohbet", "codex_cli:deneme")
    ork = Orkestrator(kasa)
    monkeypatch.setattr(orkestrator.shutil, "which", lambda ad: None)
    assert ork.hafiza_tanimi == "codex_cli:deneme"
    ork.ayarlar.ayarla("modeller.hafiza", "claude_cli:sonnet")
    assert ork.hafiza_tanimi == "claude_cli:sonnet"
    ork.ayarlar.sifirla("modeller.hafiza")
    monkeypatch.setattr(orkestrator.shutil, "which", lambda ad: "claude")
    assert ork.hafiza_tanimi == "claude_cli:haiku"
    asyncio.run(ork.kapat())
