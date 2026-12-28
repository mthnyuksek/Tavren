"""Kasaları kendiliğinden bulma: kullanıcı klasör yolu yazmak zorunda kalmasın.

Bütün disk taranmaz. İki tür yere, sınırlı derinlik, klasör sayısı ve süreyle bakılır:
- bilinen kasalar (listedekiler, hesabı olanlar, etkin, daha önce açılanlar): kendileri ve yanlarındaki klasörler;
- olağan yerler: uygulamanın yanı, ev klasörü, belgeler, masaüstü.
Arama yalnızca okur; bulunan kasa listeye kendiliğinden girmez, hesap almaz, dışarıya açılmaz.

`ASISTAN_KASA_ARAMA` ortam değişkeni olağan yerlerin yerine geçer (yol ayırıcıyla ayrılmış klasörler, boş = hiçbiri).
"""

from __future__ import annotations

import contextlib
import os
import sys
import time
from collections import deque
from collections.abc import Iterable
from pathlib import Path

from tavren.kapi.hesaplar import kasa_anahtari, kasa_bilgisi

AZAMI_KLASOR = 4000        # bir aramada içine bakılan en çok klasör
AZAMI_GIRDI = 2000         # bir klasörde bakılan en çok girdi
AZAMI_SANIYE = 5.0
AZAMI_SONUC = 50
_ATLA = {"appdata", "application data", "node_modules", "venv", "__pycache__", "site-packages", "windows",
         "program files", "program files (x86)", "programdata", "library"}


def olagan_yerler() -> list[tuple[Path, int]]:
    """(klasör, kaç kat aşağı bakılacağı)."""
    if (ortam := os.environ.get("ASISTAN_KASA_ARAMA")) is not None:
        return [(Path(y), 2) for y in ortam.split(os.pathsep) if y]
    # Kurulum klasörü: paketin bir üstü (exe'de çalışan dosyanın klasörü) ve onun yanı.
    uygulama = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[2]
    yerler = [(uygulama, 2)]
    if uygulama.parent != Path(uygulama.anchor):
        yerler.append((uygulama.parent, 1))
    ev = Path.home()
    yerler.append((ev, 1))
    kokler = [ev]
    if bulut := os.environ.get("OneDrive"):  # Windows: belgeler ve masaüstü buraya taşınmış olabilir
        kokler.append(Path(bulut))
    yerler += [(k / ad, 2) for k in kokler for ad in ("Documents", "Desktop")]
    return yerler


def _alt_klasorler(klasor: Path, son: float) -> list[Path]:
    sonuc: list[Path] = []
    with contextlib.suppress(OSError), os.scandir(klasor) as girdiler:
        for sira, g in enumerate(girdiler):
            if sira >= AZAMI_GIRDI or time.monotonic() > son:
                break
            if g.name.startswith((".", "$")) or g.name.lower() in _ATLA:
                continue
            with contextlib.suppress(OSError):
                if g.is_dir(follow_symlinks=False):
                    sonuc.append(Path(g.path))
    return sorted(sonuc, key=lambda p: p.name.lower())


def bul(bilinen: Iterable[Path], haric: Iterable[str] = ()) -> list[dict[str, str]]:
    """Bulunan kasalar [{"kok", "ad"}]; `haric`: atlanacak kasa anahtarları (listede olanlar)."""
    son = time.monotonic() + AZAMI_SANIYE
    haric = set(haric)
    bulunan: dict[str, dict[str, str]] = {}
    gorulen: dict[str, int] = {}  # klasör → orada kaç kat aşağı bakıldı

    def kasa_mi(klasor: Path) -> bool:
        try:
            if not (klasor / "kasa.toml").is_file():
                return False
            anahtar = kasa_anahtari(klasor)
            if anahtar not in haric and anahtar not in bulunan and len(bulunan) < AZAMI_SONUC:
                kb = kasa_bilgisi(klasor)
                bulunan[anahtar] = {"kok": kb["kok"], "ad": str(kb["ad"])}
        except (OSError, ValueError, TypeError, AttributeError):  # okunamayan ya da bozuk kasa.toml
            pass
        return True

    # Önce bilinen kasalar ve yanları: süre ya da sınır dolsa da bunlar listede olsun.
    bilinen = list(dict.fromkeys(Path(y) for y in bilinen))
    kuyruk = deque((y, 0) for y in bilinen)
    kuyruk.extend((y, 1) for y in dict.fromkeys(y.parent for y in bilinen))
    kuyruk.extend(olagan_yerler())
    bakilan = 0
    while kuyruk and bakilan < AZAMI_KLASOR and time.monotonic() <= son:
        klasor, derinlik = kuyruk.popleft()
        anahtar = os.path.normcase(str(klasor))
        if gorulen.get(anahtar, -1) >= derinlik:
            continue
        gorulen[anahtar] = derinlik
        bakilan += 1
        if kasa_mi(klasor) or derinlik <= 0:  # kasanın içine inilmez
            continue
        kuyruk.extend((alt, derinlik - 1) for alt in _alt_klasorler(klasor, son))
    return list(bulunan.values())
