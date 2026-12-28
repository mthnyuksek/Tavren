"""Yönetim panelinin tek kopya çalışması, çalışan kopyaya komut gönderme ve oturum açılışında otomatik başlatma (v0.22).

- Tek kopya: `<kapı klasörü>/yonetim.kilit` üzerinde işletim sistemi kilidi (süreç ölünce kendiliğinden bırakılır;
  eski pid dosyası sorunu yok). Kilidi tutan kopya `yonetim.json`'a portunu ve bir **denetim anahtarı** yazar.
- İkinci başlatma kilidi alamaz; denetim anahtarıyla çalışan kopyaya `POST /_denetim/ac` gönderir, çalışan kopya
  tarayıcıyı **tek kullanımlık bilet** ile kendisi açar. Panelin giriş anahtarı diske hiç yazılmaz. Denetim anahtarıyla
  yalnızca "tarayıcıyı aç" ve "kapat" yapılabilir (hesap/kısıtlama değiştirilemez).
- Oturum açılışında başlatma (varsayılan kapalı, panelden açılıp kapanır): Windows'ta kullanıcının Başlangıç
  klasörüne kısayol (.lnk, pythonw → pencere yok), Linux'ta `~/.config/autostart/*.desktop`. Kayıt defterine ve
  zamanlanmış görevlere dokunulmaz. `ASISTAN_BASLANGIC_KLASORU` ortam değişkeni klasörü ezer (testler).
- Kısayolun eski adı "Asistan Yonetim" idi: panel açılırken `baslangic_tasi` onu yeni ada taşır.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from tavren.cekirdek import platform

log = logging.getLogger(__name__)
KILIT = "yonetim.kilit"
BILGI = "yonetim.json"
KISAYOL_ADI = "Tavren Yonetim"
ESKI_KISAYOL_ADI = "Asistan Yonetim"  # yalnızca Windows'ta dosya adı; Linux'ta dosya adı komuttan gelir, aynı kaldı
KISAYOL_ACIKLAMASI = "Tavren yonetim paneli (penceresiz)"
IKON_DOSYASI = Path(__file__).resolve().parents[2] / "paketleme" / "asistan.ico"  # exe de bununla derlenir


# ------------------------------------------------------------------ tek kopya
class TekKopya:
    def __init__(self, klasor: Path):
        self.klasor = Path(klasor)
        self._f = None

    @property
    def bilgi_dosyasi(self) -> Path:
        return self.klasor / BILGI

    def al(self) -> bool:
        self.klasor.mkdir(parents=True, exist_ok=True)
        f = open(self.klasor / KILIT, "a+b")
        try:
            if platform.WINDOWS:
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            f.close()
            return False
        self._f = f
        return True

    def bilgi_yaz(self, veri: dict[str, Any]) -> None:
        gecici = self.bilgi_dosyasi.with_name(BILGI + ".tmp")
        gecici.write_text(json.dumps(veri), encoding="utf-8")
        if not platform.WINDOWS:
            os.chmod(gecici, 0o600)
        gecici.replace(self.bilgi_dosyasi)

    def birak(self) -> None:
        if self._f is None:
            return
        with contextlib.suppress(OSError):
            self.bilgi_dosyasi.unlink(missing_ok=True)
        with contextlib.suppress(OSError):
            if platform.WINDOWS:
                import msvcrt
                self._f.seek(0)
                msvcrt.locking(self._f.fileno(), msvcrt.LK_UNLCK, 1)
        with contextlib.suppress(OSError):
            self._f.close()
        self._f = None


def calisan_kopya(klasor: Path) -> dict[str, Any] | None:
    """Çalışan yönetim panelinin bilgisi (port, denetim anahtarı); çalışmıyorsa None."""
    k = TekKopya(klasor)
    if k.al():  # kilit alınabildi → kimse çalışmıyor
        k._f.close()  # type: ignore[union-attr]
        k._f = None
        return None
    try:
        v = json.loads((Path(klasor) / BILGI).read_text(encoding="utf-8"))
        return v if isinstance(v, dict) and v.get("port") and v.get("denetim") else None
    except (OSError, ValueError):
        return None


def denetim_istegi(bilgi: dict[str, Any], islem: str, govde: dict | None = None, zaman_asimi: float = 60) -> dict:
    """Çalışan kopyaya komut: "ac" (tarayıcıda aç), "kapat" ({"hepsi": bool}), "durum"."""
    istek = urllib.request.Request(
        f"http://127.0.0.1:{int(bilgi['port'])}/_denetim/{islem}", data=json.dumps(govde or {}).encode(),
        method="POST", headers={"Content-Type": "application/json", "X-Yonetim-Denetim": str(bilgi["denetim"])})
    with urllib.request.urlopen(istek, timeout=zaman_asimi) as c:  # noqa: S310 (yalnızca 127.0.0.1)
        return json.loads(c.read() or b"{}")


# ------------------------------------------------------------------ penceresiz uyarı
def uyari(mesaj: str, baslik: str = "Tavren yönetim paneli", simge: int = 0x40) -> None:
    """Konsol yoksa (pythonw) Windows ileti kutusu, varsa stderr."""
    if sys.stderr is not None and getattr(sys.stderr, "isatty", lambda: False)():
        print(mesaj, file=sys.stderr)
        return
    penceresiz = Path(sys.executable).name.lower() == "pythonw.exe" or os.environ.get("ASISTAN_PENCERESIZ")
    if platform.WINDOWS and penceresiz and not os.environ.get("ASISTAN_UYARI_YOK"):
        with contextlib.suppress(Exception):
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, mesaj, baslik, simge)
            return
    with contextlib.suppress(Exception):
        print(mesaj, file=sys.stderr)


# ------------------------------------------------------------------ oturum açılışında başlatma
def baslangic_klasoru() -> Path:
    if (ortam := os.environ.get("ASISTAN_BASLANGIC_KLASORU")):
        return Path(ortam)
    if platform.WINDOWS:
        return (Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
                / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup")
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "autostart"


def baslangic_dosyasi() -> Path:
    return baslangic_klasoru() / (f"{KISAYOL_ADI}.lnk" if platform.WINDOWS else "asistan-yonetim.desktop")


def _eski_kisayol() -> Path | None:
    d = baslangic_klasoru() / f"{ESKI_KISAYOL_ADI}.lnk"
    return d if platform.WINDOWS and d.is_file() else None


def _powershell(betik: str, degerler: dict[str, str]) -> subprocess.CompletedProcess:
    """WScript.Shell kısayol işleri; değerler ortam değişkeniyle geçer (tırnak/enjeksiyon sorunu yok)."""
    ps = platform.kabuk_komutu("")[0]
    return subprocess.run([ps, "-NoProfile", "-NonInteractive", "-Command", betik], env={**os.environ, **degerler},
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
                          stdin=subprocess.DEVNULL, **platform.pencere_yok())


def baslangic_tasi() -> None:
    """Eski adlı başlangıç kısayolunu yeni ada taşır; hedef ve argümanlar korunur. Hedef eski adlı exe ise ve
    yanında yenisi derlenmişse ona çevrilir. Kısayol yoksa bir şey oluşturmaz; hata paneli durdurmaz."""
    if not platform.WINDOWS:
        return
    yeni = baslangic_dosyasi()
    try:
        tasindi = False
        if (eski := _eski_kisayol()) is not None:
            if yeni.is_file():
                eski.unlink()  # ikisi birden kalmasın
            else:
                eski.replace(yeni)
                tasindi = True
        # Exe sonradan derlenmiş olabilir: yeni exe açılışında kısayolu kendine çevirir.
        if not yeni.is_file() or not (tasindi or platform.DONMUS):
            return
        betik = ("$k=(New-Object -ComObject WScript.Shell).CreateShortcut($env:A_DOSYA);"
                 "$k.Description=$env:A_ACIKLAMA;$h=$k.TargetPath;"
                 "if($h -and (Split-Path -Leaf $h) -eq 'Asistan Paneli.exe'){"
                 "$y=Join-Path (Split-Path -Parent (Split-Path -Parent $h)) 'Tavren Paneli\\Tavren Paneli.exe';"
                 "if(Test-Path -LiteralPath $y){$k.TargetPath=$y}};$k.Save()")
        s = _powershell(betik, {"A_DOSYA": str(yeni), "A_ACIKLAMA": KISAYOL_ACIKLAMASI})
        if s.returncode != 0:
            log.warning("Başlangıç kısayolu güncellenemedi: %s", (s.stderr or s.stdout).strip()[-400:])
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("Eski başlangıç kısayolu taşınamadı: %s", e)


def baslangic_komutu(klasor: Path) -> tuple[str, list[str]]:
    """(program, argümanlar): oturum açılışında penceresiz, tarayıcı açmadan başlat."""
    if platform.DONMUS:  # tepsili exe kendini başlatır
        return sys.executable, ["--tarayicisiz", "--klasor", str(Path(klasor).resolve())]
    return platform.penceresiz_python(), ["-m", "tavren", "yonetim", "baslat", "--tarayicisiz",
                                          "--klasor", str(Path(klasor).resolve())]


def baslangic_durumu() -> dict[str, Any]:
    d = baslangic_dosyasi()
    if not d.is_file() and (eski := _eski_kisayol()) is not None:  # henüz taşınmadı ama açılışta çalışıyor
        d = eski
    return {"acik": d.is_file(), "dosya": str(d)}


def baslangic_ac(klasor: Path) -> dict[str, Any]:
    program, arguman = baslangic_komutu(klasor)
    d = baslangic_dosyasi()
    d.parent.mkdir(parents=True, exist_ok=True)
    if platform.WINDOWS:
        betik = ("$k=(New-Object -ComObject WScript.Shell).CreateShortcut($env:A_DOSYA);"
                 "$k.TargetPath=$env:A_PROGRAM;$k.Arguments=$env:A_ARG;$k.WorkingDirectory=$env:A_KLASOR;"
                 "$k.WindowStyle=7;$k.Description=$env:A_ACIKLAMA;"
                 "if($env:A_IKON){$k.IconLocation=$env:A_IKON};$k.Save()")
        # Exe kendi ikonunu taşır; pythonw hedefli kısayol Python simgesiyle görünmesin.
        ikon = "" if platform.DONMUS or not IKON_DOSYASI.is_file() else f"{IKON_DOSYASI},0"
        s = _powershell(betik, {"A_DOSYA": str(d), "A_PROGRAM": program, "A_KLASOR": str(Path(klasor).resolve()),
                                "A_ARG": subprocess.list2cmdline(arguman), "A_ACIKLAMA": KISAYOL_ACIKLAMASI,
                                "A_IKON": ikon})
        if s.returncode != 0 or not d.is_file():
            raise OSError("Başlangıç kısayolu oluşturulamadı: " + (s.stderr or s.stdout).strip()[-400:])
        if (eski := _eski_kisayol()) is not None:  # yenisi hazır olmadan silinmez
            eski.unlink()
    else:
        import shlex
        d.write_text("[Desktop Entry]\nType=Application\nName=Tavren Yonetim\nNoDisplay=true\nTerminal=false\n"
                     f"Exec={shlex.join([program, *arguman])}\n", encoding="utf-8")
    return baslangic_durumu()


def baslangic_kapat() -> dict[str, Any]:
    for d in (baslangic_dosyasi(), _eski_kisayol()):
        if d is not None:
            d.unlink(missing_ok=True)
    return baslangic_durumu()


# ------------------------------------------------------------------ GUI giriş noktası
def main() -> int:
    """`asistan-yonetim` (penceresiz exe, pyproject gui-scripts): yönetim panelini açar ya da açık olanı öne getirir."""
    os.environ.setdefault("ASISTAN_PENCERESIZ", "1")
    from tavren.istemciler import cli
    return cli.main(["yonetim", "baslat", *sys.argv[1:]])
