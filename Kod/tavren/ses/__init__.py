"""Ses (v0.8): duyma (konuşma -> yazı) ve konuşma (yazı -> ses).

- Duyma: yerel faster-whisper (`duyma.py`). Telegram sesli mesajı ve paneldeki mikrofon buradan geçer;
  çıkan yazı tek sohbete `ek={"sesli": true}` ile girer, Asistan her zaman YAZIYLA cevap verir.
- Konuşma: yerel Piper (`konusma.py`), ses modeli kasadaki `Sesler/*.onnx`. Yalnızca kullanıcı isteyince:
  model `sesli_gonder` aracını çağırır, ses o anki kanala (Telegram / panel) gider.
- Motorlar adaptör arkasında (`@kaydet`), kütüphaneler isteğe bağlı: `pip install -e .[ses]`.
  Kurulu değilse Asistan sessiz çalışmaya devam eder.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class SesDosyasi:
    """Asistan'nın ürettiği ses: kasada `Ekler/Ses/` altında (ogg/opus)."""
    yol: Path
    goreli: str      # kasaya göre yol ("Ekler/Ses/...ogg"), arşivde bu durur
    metin: str       # seslendirilen metin
    sure: float      # saniye
