"""Tepsili yönetim paneli exe'sini derler → <proje>/Builds/Tavren Paneli/Tavren Paneli.exe (git dışı).

Kullanım:  python Kod/paketleme/exe_derle.py
PyInstaller uygulamanın ortamına (Kod/.venv) değil, ayrı bir derleme ortamına (Builds/.derleme_venv) kurulur.
Panel kodu (tavren/kapi, tavren/cekirdek) değişince yeniden derlenir; kasalar kodu her zaman Kod/ klasöründen alır.
"""

import subprocess
import sys
import venv
from pathlib import Path

KOD = Path(__file__).resolve().parents[1]
BUILDS = KOD.parent / "Builds"
ORTAM = BUILDS / ".derleme_venv"
PY = ORTAM / "Scripts" / "python.exe"
AD = "Tavren Paneli"
ESKI_AD = "Asistan Paneli"
# Panelin diskten okuduğu dosyalar (dil; sayfa ikonu): kaynak → exe içindeki klasör
VERI = {"tavren/kapi/diller": "tavren/kapi/diller",
        "tavren/istemciler/panel/statik/js/dil.js": "tavren/istemciler/panel/statik/js",
        "tavren/istemciler/panel/statik/ikon-192.png": "tavren/istemciler/panel/statik"}


def main() -> None:
    if not PY.is_file():
        venv.create(ORTAM, with_pip=True)
    subprocess.run([PY, "-m", "pip", "install", "-q", "--disable-pip-version-check", "pyinstaller==6.*"], check=True)
    subprocess.run([PY, "-m", "PyInstaller", "--noconfirm", "--clean", "--log-level", "WARN", "--windowed", "--onedir",
                    "--name", AD, *(f"--add-data={KOD / k};{h}" for k, h in VERI.items()), "--icon", KOD / "paketleme" / "asistan.ico", "--paths", KOD,
                    "--distpath", BUILDS, "--workpath", BUILDS / ".gecici", "--specpath", BUILDS / ".gecici",
                    KOD / "paketleme" / "exe_giris.py"], check=True)
    print("Hazır:", BUILDS / AD / f"{AD}.exe")
    if (BUILDS / ESKI_AD).is_dir():
        # Silinmez: başlangıç kısayolu hâlâ onu gösteriyor olabilir (yeni exe açılınca kendine çevirir).
        print(f"Eski derleme duruyor: {BUILDS / ESKI_AD}. Yeni exe'yi bir kez açtıktan sonra silebilirsin.")


if __name__ == "__main__":
    sys.exit(main())
