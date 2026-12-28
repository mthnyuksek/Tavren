"""Makineye özel küçük yapılandırma: hangi kasanın etkin olduğu.

Kasanın kendisi taşınabilir; "bu makinede hangi kasa açılır" bilgisi kasanın dışında,
kullanıcının yapılandırma klasöründe durur:
  Windows: %APPDATA%\\Tavren\\yapilandirma.toml
  Linux:   $XDG_CONFIG_HOME/tavren/yapilandirma.toml  (yoksa ~/.config/tavren/)
Eski adlı klasör (Asistan/asistan) duruyor ve yenisi yoksa o kullanılır.
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
import tomllib
from pathlib import Path

from tavren.cekirdek.platform import uygulama_klasoru


GECMIS, GECMIS_AZAMI = "gecmis_kasalar.json", 20


def klasor() -> Path:
    ortam = os.environ.get("ASISTAN_YAPILANDIRMA")  # testler ve taşınabilir kurulum için
    if ortam:
        return Path(ortam)
    if sys.platform == "win32":
        return uygulama_klasoru(Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")), "Tavren", "Asistan")
    return uygulama_klasoru(Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")), "tavren", "asistan")


def _dosya() -> Path:
    return klasor() / "yapilandirma.toml"


def etkin_kasa() -> Path | None:
    dosya = _dosya()
    if not dosya.is_file():
        return None
    yol = tomllib.loads(dosya.read_text(encoding="utf-8")).get("etkin_kasa")
    return Path(yol) if yol else None


def gecmis_kasalar() -> list[Path]:
    """Bu makinede daha önce açılan ya da listeye eklenen kasalar (en yenisi başta)."""
    try:
        v = json.loads((klasor() / GECMIS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [Path(y) for y in v if isinstance(y, str) and y] if isinstance(v, list) else []


def kasa_hatirla(yol: str | Path) -> None:
    """Kasayı geçmişe yazar; kasa arama sonradan yanlarına da bakabilsin. Yazılamazsa sessizce geçilir."""
    yeni = [str(yol), *(str(y) for y in gecmis_kasalar() if str(y) != str(yol))][:GECMIS_AZAMI]
    with contextlib.suppress(OSError):
        klasor().mkdir(parents=True, exist_ok=True)
        (klasor() / GECMIS).write_text(json.dumps(yeni, ensure_ascii=False), encoding="utf-8")


def etkin_kasayi_ayarla(yol: Path) -> None:
    dosya = _dosya()
    dosya.parent.mkdir(parents=True, exist_ok=True)
    dosya.write_text(
        f"etkin_kasa = {json.dumps(str(yol), ensure_ascii=False)}\n", encoding="utf-8"
    )
