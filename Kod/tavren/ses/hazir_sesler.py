"""Hazır Piper sesleri: Asistan'nın kendi sesi hazır olana kadar (ya da yedek olarak) kullanılır.

Kaynak: rhasspy/piper-voices (Hugging Face). Dosyalar kasadaki `Sesler/` klasörüne iner.
"""

from __future__ import annotations

import shutil
import urllib.request
from pathlib import Path

KAYNAK = "https://huggingface.co/rhasspy/piper-voices/resolve/main"

# ad -> depo içindeki klasör
SESLER = {
    "tr_TR-dfki-medium": "tr/tr_TR/dfki/medium",
    "tr_TR-fahrettin-medium": "tr/tr_TR/fahrettin/medium",
    "tr_TR-fettah-medium": "tr/tr_TR/fettah/medium",
}
VARSAYILAN = "tr_TR-dfki-medium"


def indir(hedef_klasor: Path, ad: str = VARSAYILAN, kaynak: str = KAYNAK) -> Path:
    """Sesi (model + yapılandırma) indirir; zaten varsa dokunmaz. .onnx yolunu döndürür."""
    if ad not in SESLER:
        raise ValueError(f"bilinmeyen hazır ses: {ad} (seçenekler: {', '.join(SESLER)})")
    hedef_klasor.mkdir(parents=True, exist_ok=True)
    model = hedef_klasor / f"{ad}.onnx"
    for dosya in (f"{ad}.onnx.json", f"{ad}.onnx"):  # model en son: yarım inen model "hazır" görünmesin
        yol = hedef_klasor / dosya
        if yol.is_file() and yol.stat().st_size > 0:
            continue
        gecici = yol.with_name(yol.name + ".iniyor")
        istek = urllib.request.Request(f"{kaynak}/{SESLER[ad]}/{dosya}", headers={"User-Agent": "asistan"})
        with urllib.request.urlopen(istek, timeout=60) as cevap, gecici.open("wb") as f:
            shutil.copyfileobj(cevap, f)
        gecici.replace(yol)
    return model
