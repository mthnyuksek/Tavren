"""Klasör adları Tavren oldu: eski paket adı ve eski veri klasörleri çalışmaya devam eder."""

import subprocess
import sys
from pathlib import Path

from tavren.cekirdek.platform import uygulama_klasoru

KOD = Path(__file__).resolve().parents[1]


def test_eski_adli_klasor_yalnizca_yenisi_yoksa_kullanilir(tmp_path):
    assert uygulama_klasoru(tmp_path, "Tavren", "Asistan") == tmp_path / "Tavren"  # yeni kurulum
    (tmp_path / "Asistan").mkdir()
    assert uygulama_klasoru(tmp_path, "Tavren", "Asistan") == tmp_path / "Asistan"  # henüz taşınmadı
    (tmp_path / "Tavren").mkdir()
    assert uygulama_klasoru(tmp_path, "Tavren", "Asistan") == tmp_path / "Tavren"


def test_eski_paket_adi_ayni_modulleri_verir():
    """Kasadaki modlar `from asistan...` yazar; sınıflar kopyalanmamalı (isinstance, AracHatasi yakalama)."""
    kod = (
        "import asistan\n"
        "from asistan import modlar\n"
        "from asistan.araclar.kayit import AracBaglami, AracHatasi, AracTanimi\n"
        "from asistan.araclar.dosya_araclari import Politika\n"
        "import asistan.cekirdek.kasa\n"
        "import tavren.araclar.kayit, tavren.modlar, tavren.cekirdek.kasa\n"
        "assert asistan is tavren and modlar is tavren.modlar\n"
        "assert AracHatasi is tavren.araclar.kayit.AracHatasi\n"
        "assert asistan.cekirdek.kasa is tavren.cekirdek.kasa\n"
        "assert tavren.araclar.kayit.__name__ == tavren.araclar.kayit.__spec__.name == 'tavren.araclar.kayit'\n"
    )
    s = subprocess.run([sys.executable, "-c", kod], cwd=KOD, capture_output=True, text=True)
    assert s.returncode == 0, s.stderr


def test_eski_komut_satiri_calisir():
    s = subprocess.run([sys.executable, "-m", "asistan", "--help"], cwd=KOD, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    assert s.returncode == 0 and "Tavren" in s.stdout, s.stderr
