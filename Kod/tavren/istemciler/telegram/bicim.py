"""Telegram'a giden metnin biçimi.

- Telegram tek mesajda en fazla 4096 karakter kabul eder: uzun cevap satır sonlarından bölünür.
- Model bazen Markdown yazar; Telegram'ın Markdown modu yarım işaretlerde mesajı reddettiği için
  basit bir Markdown -> HTML çevirisi yapılır (kod bloğu, satır içi kod, kalın, başlık). Yalnızca
  kapanmış işaretler çevrilir; akış sırasında yarım kalan metin de güvenle gönderilir.
"""

from __future__ import annotations

import html as _html
import re

AZAMI = 4000  # 4096'nın altında: HTML etiketleri için pay

_BLOK = re.compile(r"```[^\n`]*\n?(.*?)```", re.S)
_SATIR_ICI_KOD = re.compile(r"(`[^`\n]+`)")
_KALIN = re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*")
_BASLIK = re.compile(r"^#{1,6}\s+(.+)$", re.M)


def bol(metin: str, azami: int = AZAMI) -> list[str]:
    parcalar: list[str] = []
    kalan = metin.strip()
    while len(kalan) > azami:
        kesim = kalan.rfind("\n", 0, azami)
        if kesim < azami // 2:
            kesim = kalan.rfind(" ", 0, azami)
        if kesim < azami // 2:
            kesim = azami
        parcalar.append(kalan[:kesim].rstrip())
        kalan = kalan[kesim:].lstrip()
    if kalan:
        parcalar.append(kalan)
    return parcalar


def _satir_ici(metin: str) -> str:
    cikti = []
    for i, parca in enumerate(_SATIR_ICI_KOD.split(metin)):
        if i % 2:
            cikti.append(f"<code>{_html.escape(parca[1:-1], quote=False)}</code>")
        else:
            p = _html.escape(parca, quote=False)
            p = _BASLIK.sub(r"<b>\1</b>", p)
            cikti.append(_KALIN.sub(r"<b>\1</b>", p))
    return "".join(cikti)


def html(metin: str) -> str:
    parcalar, son = [], 0
    for b in _BLOK.finditer(metin):
        parcalar.append(_satir_ici(metin[son:b.start()]))
        parcalar.append(f"<pre>{_html.escape(b.group(1).rstrip(), quote=False)}</pre>")
        son = b.end()
    parcalar.append(_satir_ici(metin[son:]))
    return "".join(parcalar)
