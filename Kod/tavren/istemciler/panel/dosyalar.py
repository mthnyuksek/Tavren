"""Panelin Dosyalar sekmesi (v0.11): kasanın Alan/ ve Asistan_Alani/ klasörlerinde gezinme, indirme, yükleme.

- İki kök: `alan` (kullanıcının) ve `asistan` (asistanın). Başka yere çıkılmaz (`..`, mutlak yol, kısayol).
- Yükleme yalnızca Alan/'a: Asistan_Alani/'na yalnızca asistan yazar (kullanıcı kararı). Kısıtlı modda da açık
  (misafir de yükleyebilir). Aynı adda dosya varsa üzerine yazılmaz, "ad (2).uzanti" olur.
- İndirilen dosya tarayıcıda yalnızca güvenli türlerse (resim, PDF, düz yazı) gösterilir; diğerleri (HTML, SVG...)
  her zaman indirilir ve sandbox başlığıyla gider: yüklenen bir HTML dosyası panelin oturumunu çalamaz.
"""

from __future__ import annotations

import mimetypes
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

if TYPE_CHECKING:
    from tavren.cekirdek.kasa import Kasa

KOKLER = ("alan", "asistan")
_GOSTERILEBILIR = ("image/png", "image/jpeg", "image/gif", "image/webp", "application/pdf")
_YAZI_UZANTILARI = {".txt", ".md", ".log", ".csv", ".json", ".toml", ".yaml", ".yml", ".py", ".js", ".css", ".ini"}
_YASAK_KARAKTER = re.compile(r'[\x00-\x1f<>:"/\\|?*]')
_WINDOWS_AYRILMIS = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


class DosyaHatasi(Exception):
    def __init__(self, mesaj: str, durum: int = 400):
        super().__init__(mesaj)
        self.durum = durum


def kok_klasor(kasa: "Kasa", kok: str) -> Path:
    if kok == "alan":
        return kasa.alan
    if kok == "asistan":
        return kasa.asistan_alani
    raise DosyaHatasi("Bilinmeyen klasör (alan ya da asistan olmalı).")


def coz(kasa: "Kasa", kok: str, yol: str | None) -> Path:
    """Kökün içindeki göreli yolu güvenle çözer; kökün dışına çıkan her şey reddedilir."""
    taban = kok_klasor(kasa, kok).resolve()
    goreli = (yol or "").replace("\\", "/").strip("/")
    if goreli and (Path(goreli).is_absolute() or re.match(r"^[A-Za-z]:", goreli)):
        raise DosyaHatasi("Yol göreli olmalı.")
    hedef = (taban / goreli).resolve() if goreli else taban
    if not (hedef == taban or hedef.is_relative_to(taban)):
        raise DosyaHatasi("Bu klasörün dışına çıkılamaz.", 403)
    return hedef


def _goreli(taban: Path, p: Path) -> str:
    return p.relative_to(taban).as_posix() if p != taban else ""


def listele(kasa: "Kasa", kok: str, yol: str | None) -> dict[str, Any]:
    taban = kok_klasor(kasa, kok).resolve()
    klasor = coz(kasa, kok, yol)
    if not klasor.is_dir():
        raise DosyaHatasi("Klasör bulunamadı.", 404)
    ogeler = []
    for p in klasor.iterdir():
        if p.name.startswith("."):  # .obsidian, .git gibi gizli klasörler
            continue
        try:
            st = p.stat()
            gercek = p.resolve()
        except OSError:
            continue
        if not (gercek == taban or gercek.is_relative_to(taban)):
            continue  # dışarı gösteren kısayol
        ogeler.append({
            "ad": p.name, "yol": _goreli(taban, p), "klasor": p.is_dir(),
            "boyut": None if p.is_dir() else st.st_size,
            "degisme": datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(timespec="seconds"),
        })
    ogeler.sort(key=lambda o: (not o["klasor"], o["ad"].casefold()))
    return {"kok": kok, "yol": _goreli(taban, klasor), "ogeler": ogeler, "yuklenebilir": kok == "alan"}


def indirme_bilgisi(kasa: "Kasa", kok: str, yol: str, goster: bool) -> tuple[Path, str, list[tuple[str, str]]]:
    """(dosya, içerik türü, ek başlıklar). Yalnızca güvenli türler tarayıcıda gösterilir."""
    dosya = coz(kasa, kok, yol)
    if not dosya.is_file():
        raise DosyaHatasi("Dosya bulunamadı.", 404)
    tur = mimetypes.guess_type(dosya.name)[0] or "application/octet-stream"
    satir_ici = False
    if goster:
        if tur in _GOSTERILEBILIR:
            satir_ici = True
        elif dosya.suffix.lower() in _YAZI_UZANTILARI or tur.startswith("text/"):
            tur, satir_ici = "text/plain; charset=utf-8", True
    ascii_ad = dosya.name.encode("ascii", "replace").decode().replace("?", "_").replace('"', "_")
    yerlesim = f"{'inline' if satir_ici else 'attachment'}; filename=\"{ascii_ad}\"; filename*=UTF-8''{quote(dosya.name)}"
    return dosya, tur, [("Content-Disposition", yerlesim), ("Content-Security-Policy", "sandbox"),
                        ("Cache-Control", "no-cache")]


def guvenli_ad(ad: str) -> str:
    ad = _YASAK_KARAKTER.sub("_", (ad or "").replace("\\", "/").rsplit("/", 1)[-1]).strip().rstrip(".")
    if not ad or ad.startswith("."):
        raise DosyaHatasi("Geçersiz dosya adı.")
    if ad.split(".", 1)[0].upper() in _WINDOWS_AYRILMIS:
        ad = "_" + ad
    return ad[:200]


def yukle(kasa: "Kasa", kok: str, yol: str | None, ad: str, veri: bytes, azami_bayt: int) -> dict[str, Any]:
    if kok != "alan":
        raise DosyaHatasi("Dosya yalnızca Alan klasörüne yüklenebilir; Asistan alanına yalnızca asistan yazar.", 403)
    if len(veri) > azami_bayt:
        raise DosyaHatasi(f"Dosya çok büyük (en fazla {azami_bayt // (1024 * 1024)} MB; ayar: dosyalar.yukleme_mb).", 413)
    klasor = coz(kasa, kok, yol)
    if not klasor.is_dir():
        raise DosyaHatasi("Klasör bulunamadı.", 404)
    temiz = guvenli_ad(ad)
    hedef = klasor / temiz
    govde, uzanti = Path(temiz).stem, Path(temiz).suffix
    sira = 1
    while hedef.exists():
        sira += 1
        hedef = klasor / f"{govde} ({sira}){uzanti}"
    gecici = hedef.with_name(hedef.name + ".yukleniyor")
    gecici.write_bytes(veri)
    gecici.replace(hedef)
    taban = kok_klasor(kasa, kok).resolve()
    return {"ad": hedef.name, "yol": _goreli(taban, hedef.resolve()), "boyut": len(veri)}
