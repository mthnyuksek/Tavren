"""`Tavren.exe` başlatıcısı (paketleme/launcher.py): hangi durumda ne çalışır. Bat, Python ve ileti kutusu sahte."""

import subprocess
import sys
from pathlib import Path

import pytest

from tavren.cekirdek import platform

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "paketleme"))
import launcher  # noqa: E402

pytestmark = pytest.mark.skipif(not platform.WINDOWS, reason="başlatıcı yalnızca Windows'ta")


@pytest.fixture
def fake(monkeypatch, tmp_path):
    """Çağrıları kaydeder; `answers`: soru anahtarı → Evet/Hayır."""
    state = {"calls": [], "asked": [], "answers": {}, "installed": False, "pythons": ["C:/py/python.exe"],
             "hidden": 0, "tools": {"claude"}, "folders": []}
    monkeypatch.setenv("PATH", "x")
    monkeypatch.setattr(launcher, "installed", lambda app: state["installed"])
    monkeypatch.setattr(launcher, "find_python", lambda: state["pythons"].pop(0))
    monkeypatch.setattr(launcher, "claude_folder", lambda: tmp_path / "none")
    monkeypatch.setattr(launcher.shutil, "which", lambda name: name if name in state["tools"] else None)
    monkeypatch.setattr(launcher, "message", lambda key, question=False, folder="": state["asked"].append(key)
                        or state["folders"].append(folder) or state["answers"].get(key, False))
    monkeypatch.setattr(launcher, "run_visible", lambda bat, *a: state["calls"].append(("visible", bat.name, a)) or 0)
    monkeypatch.setattr(launcher, "run_hidden", lambda bat, *a: state["calls"].append(("hidden", bat.name, a))
                        or state["hidden"])
    return state


def test_kuruluysa_gizli_calisir(fake, tmp_path):
    fake["installed"] = True
    assert launcher.start(tmp_path) == 0
    assert fake["calls"] == [("hidden", "baslat.bat", ("--sohbet",))] and not fake["asked"]


def test_ilk_kurulum_gorunur(fake, tmp_path):
    assert launcher.start(tmp_path) == 0
    assert fake["calls"] == [("visible", "baslat.bat", ("--sohbet",))] and not fake["asked"]


def test_python_eksikse_kurulum_betigi(fake, tmp_path):
    fake.update(pythons=[None, "C:/py/python.exe"], answers={"python": True})
    assert launcher.start(tmp_path) == 0
    assert [c[1] for c in fake["calls"]] == ["install-python.bat", "baslat.bat"]


def test_hic_arac_yoksa_bilgi_verilir_kurulum_yapilmaz(fake, tmp_path):
    fake["tools"] = set()
    assert launcher.start(tmp_path) == 0
    assert fake["asked"] == ["tools"] and fake["folders"] == [tmp_path / "setup"]
    assert [c[1] for c in fake["calls"]] == ["baslat.bat"]


@pytest.mark.parametrize("tool", launcher.CHAT_TOOLS)
def test_herhangi_bir_arac_yeter(fake, tmp_path, tool):
    fake["tools"] = {tool}
    assert launcher.start(tmp_path) == 0 and not fake["asked"]


def test_python_reddedilirse_hicbir_sey_calismaz(fake, tmp_path):
    fake["pythons"] = [None]
    assert launcher.start(tmp_path) == 1
    assert fake["asked"] == ["python"] and not fake["calls"]


def test_python_kurulamazsa_soylenir(fake, tmp_path):
    fake.update(pythons=[None, None], answers={"python": True})
    assert launcher.start(tmp_path) == 1
    assert fake["asked"] == ["python", "python_failed"]


def test_gizli_calisma_hata_verirse_gorunur_dener(fake, tmp_path):
    fake.update(installed=True, hidden=1, answers={"failed": True})
    assert launcher.start(tmp_path) == 0
    assert [c[0] for c in fake["calls"]] == ["hidden", "visible"]


def test_bat_yolunda_ozel_karakter(tmp_path):
    folder = tmp_path / "A & B (1)"
    folder.mkdir()
    bat = folder / "x.bat"
    bat.write_text('@echo off\r\necho %1> "%~dp0out.txt"\r\n', encoding="ascii")
    subprocess.run(launcher.bat_command(bat, "--sohbet"), check=True)
    assert (folder / "out.txt").read_text().strip() == "--sohbet"


def test_gercek_python_bulunur():
    assert Path(launcher.find_python()).is_file()


def test_metinler_iki_dilli():
    assert all(len(v) == 2 for v in launcher.TEXTS.values())
