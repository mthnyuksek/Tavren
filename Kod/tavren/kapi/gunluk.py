"""Sınırlı büyüyen günlük dosyaları (v0.22): penceresiz çalışan kasa/kapı/yönetim süreçlerinin çıktısı.

- `DonerYazici`: `sys.stdout`/`sys.stderr` yerine geçen, satır satır yazan, dosya `azami` baytı geçince
  `ad.log → ad.log.1 → ad.log.2` diye döndüren metin akışı (süreç içinden; dosyayı yalnızca bu süreç tutar).
- `cikti_yonlendir()`: `ASISTAN_CIKTI_GUNLUGU` ortam değişkeni varsa (yönetim paneli kasayı/kapıyı böyle başlatır)
  print ve hata dökümlerini oraya yönlendirir. Ortam değişkeni yoksa hiçbir şey yapmaz (konsol düzeni aynen kalır).
- `ham_gunluk_ac()`: başlatıcının alt sürecin doğrudan (C düzeyi) çıktısı için açtığı dosya; her başlatmada
  sınırı aşmışsa döndürülür (süreç açıkken Windows dosyayı yeniden adlandırmaya izin vermez).
- `son_satirlar()`: dosyanın sonundan okur (büyük dosyayı belleğe almadan).
"""

from __future__ import annotations

import contextlib
import io
import logging
import logging.handlers
import os
import sys
import threading
from pathlib import Path

ORTAM_DOSYA = "ASISTAN_CIKTI_GUNLUGU"
ORTAM_AZAMI = "ASISTAN_CIKTI_AZAMI"
ORTAM_YEDEK = "ASISTAN_CIKTI_YEDEK"
VARSAYILAN_AZAMI = 2 * 1024 * 1024
VARSAYILAN_YEDEK = 2


def dondur(dosya: Path, yedek: int) -> None:
    """ad.log → ad.log.1 → … → ad.log.<yedek> (en eskisi silinir). Hata olursa sessizce geçer."""
    dosya = Path(dosya)
    with contextlib.suppress(OSError):
        if yedek <= 0:
            dosya.unlink(missing_ok=True)
            return
        en_eski = dosya.with_name(f"{dosya.name}.{yedek}")
        en_eski.unlink(missing_ok=True)
        for n in range(yedek - 1, 0, -1):
            eski = dosya.with_name(f"{dosya.name}.{n}")
            if eski.exists():
                eski.replace(dosya.with_name(f"{dosya.name}.{n + 1}"))
        if dosya.exists():
            dosya.replace(dosya.with_name(f"{dosya.name}.1"))


class DonerYazici(io.TextIOBase):
    """Satır tamponlu, iş parçacığı güvenli, boyutu sınırlı metin akışı."""

    def __init__(self, dosya: Path, azami: int = VARSAYILAN_AZAMI, yedek: int = VARSAYILAN_YEDEK):
        super().__init__()
        self.dosya = Path(dosya)
        self.azami = max(4096, int(azami))
        self.yedek = max(0, int(yedek))
        self._kilit = threading.Lock()
        self.dosya.parent.mkdir(parents=True, exist_ok=True)
        self._f = open(self.dosya, "a", encoding="utf-8", errors="replace", buffering=1)

    @property
    def encoding(self) -> str:  # type: ignore[override]
        return "utf-8"

    def writable(self) -> bool:
        return True

    def isatty(self) -> bool:
        return False

    def fileno(self) -> int:
        return self._f.fileno()

    def write(self, metin: str) -> int:  # type: ignore[override]
        if not isinstance(metin, str):
            metin = str(metin)
        with self._kilit:
            try:
                self._f.write(metin)
                if self._f.tell() >= self.azami:
                    self._dondur()
            except (OSError, ValueError):
                pass
        return len(metin)

    def _dondur(self) -> None:
        self._f.close()
        dondur(self.dosya, self.yedek)
        self._f = open(self.dosya, "a", encoding="utf-8", errors="replace", buffering=1)
        with contextlib.suppress(Exception):
            import faulthandler
            if faulthandler.is_enabled():
                faulthandler.enable(self._f)

    def flush(self) -> None:
        with self._kilit, contextlib.suppress(OSError, ValueError):
            self._f.flush()

    def close(self) -> None:
        with self._kilit, contextlib.suppress(OSError, ValueError):
            self._f.close()
        super().close()


def cikti_yonlendir() -> DonerYazici | None:
    """`ASISTAN_CIKTI_GUNLUGU` varsa stdout/stderr'i sınırlı dosyaya yönlendirir; yoksa None."""
    # Ortam değişkenleri hemen silinir: bu sürecin çocukları (claude → komut → asistan ...) devralıp kendi çıktılarını
    # kasanın günlüğüne yazmasın (ör. asistanın çalıştırdığı `asistan kasa yeniden-baslat` çıktısını görebilsin).
    yol = os.environ.pop(ORTAM_DOSYA, None)
    azami_m, yedek_m = os.environ.pop(ORTAM_AZAMI, None), os.environ.pop(ORTAM_YEDEK, None)
    if not yol:
        if sys.stdout is None or sys.stderr is None:  # pythonw: çıktı ve hata dökümleri kaybolmasın
            return _penceresiz_cikti()
        return None
    try:
        y = DonerYazici(Path(yol), int(azami_m or VARSAYILAN_AZAMI), int(yedek_m or VARSAYILAN_YEDEK))
    except (OSError, ValueError):
        return None
    sys.stdout = sys.stderr = y
    with contextlib.suppress(Exception):
        import faulthandler
        faulthandler.enable(y._f)
    return y


def _penceresiz_cikti() -> DonerYazici | None:
    from tavren.cekirdek import yapilandirma
    try:
        y = DonerYazici(yapilandirma.klasor() / "kapi" / "gunlukler" / "penceresiz.log")
    except OSError:
        return None
    if sys.stdout is None:
        sys.stdout = y
    if sys.stderr is None:
        sys.stderr = y
    return y


def ham_gunluk_ac(dosya: Path, azami: int = VARSAYILAN_AZAMI, yedek: int = 1):
    """Alt sürecin C düzeyi çıktısı için ikili dosya (başlatmadan önce sınırı aşmışsa döndürülür)."""
    dosya = Path(dosya)
    dosya.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        if dosya.stat().st_size >= azami:
            dondur(dosya, yedek)
    return open(dosya, "ab")


def dosya_isleyici(dosya: Path, azami: int = VARSAYILAN_AZAMI, yedek: int = VARSAYILAN_YEDEK) -> logging.Handler:
    """logging için dönen dosya işleyicisi (eski düz FileHandler yerine; dosya sınırsız büyümez).

    Windows'ta başka bir süreç aynı dosyayı açık tutuyorsa döndürme başarısız olur; logging bunu stderr'e yazar ve
    aynı dosyaya devam eder (kayıt kaybolmaz)."""
    Path(dosya).parent.mkdir(parents=True, exist_ok=True)
    return logging.handlers.RotatingFileHandler(dosya, maxBytes=max(4096, int(azami)), backupCount=max(0, int(yedek)),
                                                encoding="utf-8", delay=True)


def son_satirlar(dosya: Path, adet: int = 40, azami_bayt: int = 64 * 1024) -> list[str]:
    """Dosyanın son `adet` satırı (dosya yoksa boş liste)."""
    try:
        with open(dosya, "rb") as f:
            f.seek(0, os.SEEK_END)
            boyut = f.tell()
            f.seek(max(0, boyut - azami_bayt))
            veri = f.read()
    except OSError:
        return []
    satirlar = veri.decode("utf-8", "replace").splitlines()
    if boyut > azami_bayt and satirlar:
        satirlar = satirlar[1:]  # yarım kalan ilk satır
    return [s.rstrip("\r") for s in satirlar[-adet:]]
