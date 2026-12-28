"""`Tavren.exe`: dağıtım paketinin ince başlatıcısı (PyInstaller; derleme: launcher_build.py).

Uygulama kodu exe'ye gömülmez: her açılışta yanındaki `baslat.bat` çalışır (kurulum, kasa seçimi, tepsi). Kod
değişince exe'yi yeniden derlemek gerekmez. Burada yalnızca bat'ın yapamadıkları var: kurulu bilgisayarda konsolu
gizlemek, ilk kurulumda Python eksikse kurulum betiğini önermek, sohbet aracı yoksa kurulum klasörünü göstermek,
anlaşılır hata kutusu.
Sunucunun tek kopya olması ve pencere açma işi `tavren/kapi/tepsi.py`'dedir. Yalnızca standart kütüphane.
"""

from __future__ import annotations

import ctypes
import glob
import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

TITLE = "Tavren"
PYTHON_URL = "https://www.python.org/downloads/windows/"
CHAT_TOOLS = ("claude", "codex", "gemini", "opencode")
# Sürüm yeterliyse yorumlayıcının yolunu yazar.
PROBE = "import sys; sys.exit(1) if sys.version_info < (3, 11) else print(sys.executable)"
TEXTS = {
    "incomplete": ("Uygulama dosyaları bulunamadı.\n\nZip'i açıp bütün klasörü bir yere çıkar (sağ tık → Tümünü "
                   "ayıkla) ve Tavren.exe'yi o klasörün içinden çalıştır.",
                   "Application files not found.\n\nExtract the whole zip first (right click → Extract All) and run "
                   "Tavren.exe from inside that folder."),
    "busy": ("Tavren kurulumu zaten sürüyor. Açık olan kurulum penceresine bak.",
             "Tavren setup is already running. Check the open setup window."),
    "python": ("Tavren için Python 3.11 ya da yenisi gerekiyor ve bu bilgisayarda bulunamadı.\n\nŞimdi kurulsun mu? "
               "(İnternet gerekir, birkaç dakika sürer.)",
               "Tavren needs Python 3.11 or newer, which was not found on this computer.\n\nInstall it now? "
               "(Needs internet, takes a few minutes. The installer window is in Turkish.)"),
    "python_failed": (f"Python kurulamadı ya da bulunamadı.\n\n{PYTHON_URL} adresinden kur (\"Add python.exe to "
                      "PATH\" işaretli olsun), sonra Tavren.exe'yi yeniden aç.",
                      f"Python could not be installed or found.\n\nInstall it from {PYTHON_URL} (tick \"Add "
                      "python.exe to PATH\"), then start Tavren.exe again."),
    "tools": ("Sohbet aracı bulunamadı (Claude Code, Codex, Gemini CLI, opencode). Tavren yine de açılacak.\n\n"
              "Kurulum dosyaları:\n{folder}\n\nSonra Ayarlar → Modeller'den bağlantını seç. API bağlantısı "
              "kullanacaksan kurulum gerekmez.",
              "No chat tool was found (Claude Code, Codex, Gemini CLI, opencode). Tavren will still open.\n\n"
              "Setup files (in Turkish):\n{folder}\n\nThen pick your connection under Settings → Models. API "
              "connections need no install."),
    "failed": ("Tavren başlatılamadı.\n\nNe olduğunu görmek için kurulum penceresiyle yeniden denensin mi?",
               "Tavren could not start.\n\nTry again in a visible window to see what went wrong?"),
}


def text(key: str) -> str:
    turkish = ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF == 0x1F
    return TEXTS[key][0 if turkish else 1]


def message(key: str, question: bool = False, folder: Path | str = "") -> bool:
    """İleti kutusu; soruysa "Evet" True döndürür."""
    flags = (0x04 | 0x20 if question else 0x30) | 0x10000  # YESNO|QUESTION ya da WARNING; öne gelsin
    return ctypes.windll.user32.MessageBoxW(None, text(key).replace("{folder}", str(folder)), TITLE, flags) == 6


def app_dir() -> Path | None:
    here = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
    return here if (here / "tavren" / "__main__.py").is_file() and (here / "baslat.bat").is_file() else None


def bat_command(bat: Path, *args: str) -> str:
    # /s + dış tırnak: yolda boşluk, & ya da parantez olsa da cmd doğru okur.
    return f'cmd.exe /d /s /c ""{bat}" {" ".join(args)}"'


def run_visible(bat: Path, *args: str) -> int:
    return subprocess.run(bat_command(bat, *args), cwd=bat.parent,
                          creationflags=subprocess.CREATE_NEW_CONSOLE).returncode


def run_hidden(bat: Path, *args: str) -> int:
    log = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Tavren" / "Loglar" / "launcher.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "w", encoding="utf-8") as f:
        return subprocess.run(bat_command(bat, *args), cwd=bat.parent, stdin=subprocess.DEVNULL, stdout=f,
                              stderr=f, creationflags=subprocess.CREATE_NO_WINDOW).returncode


def installed(app: Path) -> bool:
    """Kurulum tamam mı ve hâlâ çalışıyor mu (klasör taşınmış ya da Python kaldırılmış olabilir)."""
    python = app / ".venv" / "Scripts" / "python.exe"
    if not (app / ".venv" / "kuruldu").is_file() or not python.is_file():
        return False
    return subprocess.run([python, "-P", "-c", "import tavren"], stdin=subprocess.DEVNULL, capture_output=True,
                          creationflags=subprocess.CREATE_NO_WINDOW).returncode == 0


def find_python() -> str | None:
    """Python 3.11+: PATH'tekiler, sonra olağan kurulum yerleri (yeni kurulan Python bu sürecin PATH'inde yoktur)."""
    candidates = [["py", "-3"], ["python"]]
    for root in (os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Python"),
                 os.environ.get("ProgramFiles", "")):
        candidates += [[p] for p in sorted(glob.glob(os.path.join(glob.escape(root), "Python3*", "python.exe")),
                                           reverse=True)]
    for command in candidates:
        try:
            done = subprocess.run([*command, "-c", PROBE], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                  errors="replace", timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
        except (OSError, subprocess.SubprocessError):
            continue
        if done.returncode == 0 and os.path.isfile(path := done.stdout.strip()):
            return path
    return None


def add_to_path(folder: str) -> None:
    os.environ["PATH"] = folder + os.pathsep + os.environ.get("PATH", "")


def claude_folder() -> Path:
    return Path.home() / ".local" / "bin"  # resmi kurulumun yeri


def prepare(app: Path) -> bool:
    """İlk kurulum öncesi: Python şart. Sohbet araçları kurulmaz; hiçbiri yoksa yalnızca bilgi verilir."""
    python = find_python()
    if python is None:
        if not message("python", question=True):
            return False
        run_visible(app / "setup" / "install-python.bat")
        python = find_python()
        if python is None:
            message("python_failed")
            return False
    add_to_path(os.path.dirname(python))
    if not any(shutil.which(tool) for tool in CHAT_TOOLS):
        message("tools", folder=app / "setup")
    return True


def start(app: Path) -> int:
    bat = app / "baslat.bat"
    if (claude_folder() / "claude.exe").is_file():
        add_to_path(str(claude_folder()))
    if not installed(app):
        return run_visible(bat, "--sohbet") if prepare(app) else 1  # hata olursa bat penceresi açık bekler
    if run_hidden(bat, "--sohbet") == 0:
        return 0
    return run_visible(bat, "--sohbet") if message("failed", question=True) else 1


def main() -> int:
    kernel32 = ctypes.windll.kernel32
    kernel32.SetDllDirectoryW(None)  # PyInstaller'ın DLL klasörü alt süreçlere miras kalmasın
    app = app_dir()
    if app is None:
        message("incomplete")
        return 1
    os.environ["TAVREN_IKON"] = sys.executable  # tepsi simgesi exe'nin ikonu olsun
    # Kurulum sürerken ikinci tıklama aynı .venv'e ikinci pip başlatmasın.
    name = "Local\\TavrenLauncher-" + hashlib.sha256(str(app).lower().encode()).hexdigest()[:16]
    mutex = ctypes.WinDLL("kernel32", use_last_error=True).CreateMutexW(None, False, name)
    if mutex and ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        if not installed(app):
            message("busy")
        return 0  # açılış sürüyor: pencereyi ilk tıklama açacak
    return start(app)


if __name__ == "__main__":
    sys.exit(main())
