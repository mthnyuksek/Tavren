"""Platforma özel küçük şeyler tek yerde (Windows / Linux-Raspberry Pi)."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path

WINDOWS = sys.platform == "win32"
DONMUS = bool(getattr(sys, "frozen", False))  # PyInstaller exe'si (Tavren Paneli.exe)


def kabuk_komutu(komut: str) -> list[str]:
    """Bir kabuk komutunu çalıştırılabilir argüman listesine çevirir.
    Windows: PowerShell (çıktı UTF-8'e zorlanır). Linux/Pi: /bin/sh (bash varsa bash)."""
    if WINDOWS:
        ps = shutil.which("pwsh") or shutil.which("powershell") or "powershell"
        return [ps, "-NoProfile", "-NonInteractive", "-Command",
                "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; " + komut]
    kabuk = shutil.which("bash") or "/bin/sh"
    return [kabuk, "-c", komut]


def uygulama_klasoru(taban: Path, ad: str, eski: str) -> Path:
    """`taban` altındaki uygulama klasörü. Yeniden adlandırılmamış kurulumda eski adlı klasör kullanılmaya devam
    eder (hiçbir şey kendiliğinden taşınmaz); ikisi de yoksa yeni ad."""
    yeni = taban / ad
    return taban / eski if not yeni.exists() and (taban / eski).is_dir() else yeni


def ortak_klasor() -> Path:
    """Bu bilgisayardaki tüm kasaların ortak kullandığı klasör (ör. sesler: misafir kasası da aynı sesle konuşur).
    Windows: %LOCALAPPDATA%/Tavren · Linux/Pi: $XDG_DATA_HOME/tavren (~/.local/share/tavren); eski adlar: `uygulama_klasoru`.
    ASISTAN_ORTAK ortam değişkeni bunu ezer (testler, taşınabilir kurulum)."""
    if (ortam := os.environ.get("ASISTAN_ORTAK")):
        return Path(ortam)
    if WINDOWS:
        return uygulama_klasoru(Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"), "Tavren", "Asistan")
    return uygulama_klasoru(Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"), "tavren", "asistan")


def kabuk_adi() -> str:
    return "PowerShell" if WINDOWS else os.path.basename(shutil.which("bash") or "/bin/sh")


def tailscale_yolu() -> str | None:
    """Tailscale komut satırı aracı (PATH'te yoksa bilinen kurulum yerleri)."""
    if (yol := shutil.which("tailscale")):
        return yol
    adaylar = [r"C:\Program Files\Tailscale\tailscale.exe"] if WINDOWS else ["/usr/bin/tailscale", "/usr/local/bin/tailscale"]
    if WINDOWS and (servis := _tailscale_servis_klasoru()):
        adaylar.insert(0, os.path.join(servis, "tailscale.exe"))
    return next((a for a in adaylar if os.path.isfile(a)), None)


def _tailscale_servis_klasoru() -> str | None:
    """Windows: Tailscale servisinin kayıtlı yolu (özel klasöre kurulduysa ve PATH henüz yenilenmediyse)."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Services\Tailscale") as k:
            komut = str(winreg.QueryValueEx(k, "ImagePath")[0])
    except OSError:
        return None
    exe = komut.split('"')[1] if komut.startswith('"') else komut.split(" ")[0]
    return os.path.dirname(os.path.expandvars(exe)) or None


# ------------------------------------------------------------------ penceresiz alt süreçler (v0.22)
CREATE_NO_WINDOW = 0x08000000
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_BREAKAWAY_FROM_JOB = 0x01000000


def pencere_yok() -> dict:
    """subprocess/asyncio alt süreç çağrılarına eklenecek argümanlar: Windows'ta konsol penceresi açılmasın.

    CREATE_NO_WINDOW alt sürece penceresi olmayan bir konsol verir; onun başlattığı konsol programları (claude.exe →
    MCP sunucusu, PowerShell) aynı görünmez konsolu devralır, kendi pencerelerini açmaz. Linux'ta boş."""
    return {"creationflags": CREATE_NO_WINDOW} if WINDOWS else {}


def agac_icin() -> dict:
    """`agaci_sonlandir` ile alt süreçleriyle birlikte durdurulacak süreç için Popen argümanları (penceresiz)."""
    return {"creationflags": CREATE_NO_WINDOW} if WINDOWS else {"start_new_session": True}


def agaci_sonlandir(surec) -> None:
    """`agac_icin()` ile başlatılmış süreci ve çocuklarını (ör. indirici → ffmpeg/node) öldürür."""
    def bitti() -> bool:  # subprocess.Popen ya da asyncio süreci
        return (surec.poll() if hasattr(surec, "poll") else surec.returncode) is not None

    if bitti():
        return
    try:
        if WINDOWS:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(surec.pid)], capture_output=True, timeout=10,
                           stdin=subprocess.DEVNULL, **pencere_yok())
        else:
            os.killpg(surec.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass
    if not bitti():
        surec.kill()


def konsol_python(yol: str | None = None) -> str:
    """Alt süreçler için konsol Python'u. pythonw.exe'nin konsolu yoktur: onun konsol çocukları (claude.exe, PowerShell)
    kendi pencerelerini açar. Bu yüzden kasalar/kapı daima python.exe + CREATE_NO_WINDOW ile başlatılır."""
    if yol is None and DONMUS:
        return _proje_python()
    yol = yol or sys.executable
    p = Path(yol)
    if WINDOWS and p.name.lower() == "pythonw.exe" and (p.parent / "python.exe").is_file():
        return str(p.parent / "python.exe")
    return yol


def _proje_python() -> str:
    """Exe'den çalışırken kasaları başlatacak Python: projenin sanal ortamı (modların/sesin paketleri orada kurulu).
    Exe'nin bulunduğu klasörden yukarı doğru `Kod/.venv` aranır; `ASISTAN_PYTHON` ortam değişkeni bunu ezer."""
    if (ortam := os.environ.get("ASISTAN_PYTHON")):
        return ortam
    for k in Path(sys.executable).resolve().parents:
        if (p := k / "Kod" / ".venv" / "Scripts" / "python.exe").is_file():
            return str(p)
    raise FileNotFoundError("Kasaları başlatacak Python bulunamadı (Kod\\.venv). Exe proje klasörünün içinde durmalı; "
                            "başka yerden çalıştırmak için kısayol kullan.")


def penceresiz_python(yol: str | None = None) -> str:
    """Konsolsuz (GUI) Python: Windows'ta pythonw.exe (varsa), Linux'ta aynı yorumlayıcı."""
    yol = yol or sys.executable
    p = Path(yol)
    if WINDOWS and p.name.lower() == "python.exe" and (p.parent / "pythonw.exe").is_file():
        return str(p.parent / "pythonw.exe")
    return yol
