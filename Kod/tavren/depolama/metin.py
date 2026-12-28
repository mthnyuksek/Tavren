"""Arama için metin normalleştirme.

SQLite'ın trigram arayıcısı Türkçe büyük/küçük harfi bilmez ("İSTANBUL" ≠ "istanbul",
"MARTI" ≠ "martı"). Bu yüzden hem dizine konan metin hem aranan metin aynı biçime getirilir:
Türkçe kurallarla küçük harf + Türkçe karakterler ASCII'ye ("martı" = "marti" = "MARTI").
"""

from __future__ import annotations

_TR_KUCUK = str.maketrans({"I": "ı", "İ": "i"})
_ASCII = str.maketrans("ıiçğöşüâîû", "iicgosuaiu")


def normallestir(metin: str | None) -> str:
    if not metin:
        return ""
    return metin.translate(_TR_KUCUK).lower().translate(_ASCII)
