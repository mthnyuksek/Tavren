"""Paylaşım paketinin baslat.bat'ı: yeni kurulum TavrenKasa açar, eski AsistanKasa aynen kullanılır."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tavren.cekirdek import platform, yapilandirma

pytestmark = pytest.mark.skipif(not platform.WINDOWS, reason="bat yalnızca Windows'ta")
KOD = Path(__file__).resolve().parents[1]


@pytest.fixture
def baslat(tmp_path, monkeypatch):
    """Geçici kullanıcı klasöründe bat'ı çalıştırır; tepsi açılmaz, paket kurulmaz."""
    metin = (KOD / "paketleme" / "paylasim" / "baslat.bat").read_text(encoding="utf-8")
    for eski, yeni in (('set "PY=.venv\\Scripts\\python.exe"', 'set "PY=%DENEME_PY%"'),
                       ('start "" ".venv\\Scripts\\pythonw.exe" -m tavren.kapi.tepsi', "rem tepsi yok")):
        assert eski in metin
        metin = metin.replace(eski, yeni)
    paket = tmp_path / "paket"
    (paket / ".venv").mkdir(parents=True)
    (paket / ".venv" / "kuruldu").touch()
    (paket / "baslat.bat").write_bytes(metin.replace("\n", "\r\n").encode("utf-8"))
    for ad, deger in (("USERPROFILE", tmp_path / "ev"), ("APPDATA", tmp_path / "appdata"),
                      ("DENEME_PY", sys.executable), ("PYTHONPATH", KOD)):
        monkeypatch.setenv(ad, str(deger))
    monkeypatch.delenv("ASISTAN_YAPILANDIRMA", raising=False)
    monkeypatch.delenv("ASISTAN_YENI_KASA", raising=False)
    (tmp_path / "ev").mkdir()

    def calistir():
        s = subprocess.run(["cmd", "/c", str(paket / "baslat.bat")], stdin=subprocess.DEVNULL, capture_output=True,
                           timeout=120)
        assert s.returncode == 0, (s.stdout + s.stderr).decode("utf-8", "replace")
    return calistir


def _kasalar(tmp_path):
    return sorted(k.name for k in (tmp_path / "ev").iterdir())


def test_yeni_kurulum_tavren_kasa(baslat, tmp_path):
    baslat()
    assert _kasalar(tmp_path) == ["TavrenKasa"]
    assert yapilandirma.etkin_kasa().name == "TavrenKasa"


def test_eski_kasa_kullanilmaya_devam_eder(baslat, tmp_path, monkeypatch):
    eski = tmp_path / "ev" / "AsistanKasa"
    monkeypatch.setenv("ASISTAN_YENI_KASA", str(eski))   # eski paketin yaptığı kurulum
    baslat()
    monkeypatch.delenv("ASISTAN_YENI_KASA")
    kimlik = (eski / "kasa.toml").read_bytes()
    baslat()                                              # güncelleme: ayar yerinde
    yapilandirma._dosya().unlink()
    baslat()                                              # ayar kaybolmuş: kasa yine bulunur
    assert _kasalar(tmp_path) == ["AsistanKasa"]
    assert yapilandirma.etkin_kasa().resolve() == eski.resolve()
    assert (eski / "kasa.toml").read_bytes() == kimlik
