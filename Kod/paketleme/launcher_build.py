"""İnce başlatıcıyı derler (launcher.py → tek dosyalık Tavren.exe) ve içine yol sızmadığını denetler.

Kullanım:  python Kod/paketleme/launcher_build.py  → Builds/launcher/Tavren.exe (git dışı)
Paylaşım zip'ine koymak için: paylasim_derle.py --exe (bu betiği kendisi çağırır).
"""

import getpass
import marshal
import subprocess
import sys
import venv
from pathlib import Path

KOD = Path(__file__).resolve().parents[1]
BUILDS = KOD.parent / "Builds"
ENV = BUILDS / ".derleme_venv"  # exe_derle.py ile ortak derleme ortamı
PY = ENV / "Scripts" / "python.exe"
EXE = BUILDS / "launcher" / "Tavren.exe"


def build() -> Path:
    if not PY.is_file():
        venv.create(ENV, with_pip=True)
    subprocess.run([PY, "-m", "pip", "install", "-q", "--disable-pip-version-check", "pyinstaller==6.*"], check=True)
    work = BUILDS / ".gecici" / "launcher"
    subprocess.run([PY, "-m", "PyInstaller", "--noconfirm", "--clean", "--log-level", "WARN", "--windowed",
                    "--onefile", "--noupx", "--name", "Tavren", "--icon", KOD / "paketleme" / "asistan.ico",
                    "--distpath", EXE.parent, "--workpath", work, "--specpath", work,
                    KOD / "paketleme" / "launcher.py"], check=True)
    subprocess.run([PY, __file__, "--verify", EXE], check=True)
    return EXE


def _strings(code) -> list[str]:
    """Kod nesnesi ağacındaki dosya adları ve metin sabitleri."""
    found = [code.co_filename]
    for c in code.co_consts:
        if isinstance(c, str):
            found.append(c)
        elif hasattr(c, "co_filename"):
            found += _strings(c)
    return found


def verify(exe: Path) -> None:
    """Exe'nin sıkıştırılmış içeriğini de açar: kullanıcı adı, ev klasörü ya da proje yolu geçmemeli.
    PyInstaller'ın okuyucuları gerektiği için derleme ortamının Python'uyla çalışır."""
    from PyInstaller.archive.readers import CArchiveReader

    needles = {n.lower() for n in (str(Path.home()), str(KOD.parent), getpass.getuser()) if len(n) >= 4}
    needles |= {n.replace("\\", "/") for n in needles}
    blobs: dict[str, bytes] = {"<exe>": exe.read_bytes()}
    archive = CArchiveReader(str(exe))
    for name, entry in archive.toc.items():
        if entry[-1] == "z":  # PYZ: modüller ayrıca sıkıştırılmış
            pyz = archive.open_embedded_archive(name)
            for module in pyz.toc:
                if (code := pyz.extract(module)) is not None:
                    blobs[f"{name}:{module}"] = "\n".join(_strings(code)).encode()
            continue
        data = archive.extract(name)
        blobs[name] = data
        if entry[-1] in ("s", "m", "M"):  # betikler: marshal edilmiş kod
            try:
                blobs[name + ":code"] = "\n".join(_strings(marshal.loads(data))).encode()
            except (ValueError, TypeError, EOFError):
                pass
        if name.endswith("base_library.zip"):
            import io
            import zipfile
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                blobs.update({f"{name}:{i}": z.read(i) for i in z.namelist()})
    bad = sorted({f"{n} → {where}" for where, data in blobs.items() for n in needles
                  for form in (n.encode(), n.encode("utf-16-le")) if form in data.lower()})
    if bad:
        raise SystemExit("Exe'ye kişisel yol sızmış:\n  " + "\n  ".join(bad))
    print(f"Exe denetlendi: {len(blobs)} parça, kullanıcı adı/yolu yok.")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--verify"]:
        verify(Path(sys.argv[2]))
    else:
        print("Hazır:", build())
