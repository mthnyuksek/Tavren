"""Claude API: `claude_api:<model>`. Claude aboneliğiyle aynı düzenek (Claude Code süreci, araçlar), tek
farkı kullanımın API anahtarına yazılması: anahtar ortam değişkeninden okunup yalnızca claude sürecine verilir."""

from __future__ import annotations

import shutil
from typing import TYPE_CHECKING

from tavren.saglayicilar.claude_cli import MODELLER, ClaudeCLI
from tavren.saglayicilar.kayit import kaydet
from tavren.saglayicilar.ortak import anahtar_durumu, ortam_anahtari
from tavren.saglayicilar.temel import Katalog

if TYPE_CHECKING:
    from tavren.cekirdek.ayarlar import Ayarlar
    from tavren.cekirdek.kasa import Kasa

_AYAR = "claude_api.anahtar_degiskeni"


@kaydet("claude_api")
class ClaudeAPI(ClaudeCLI):
    etiket = "Claude API (anahtarla)"
    aciklama = ("Anthropic API anahtarıyla, kullandıkça ödenir. Claude Code kurulu olmalı; anahtar bilgisayarda "
                "ANTHROPIC_API_KEY ortam değişkeninde durur.")

    @classmethod
    def ayarlardan(cls, model: str, ayarlar: "Ayarlar", kasa: "Kasa | None") -> "ClaudeAPI":
        anahtar = ortam_anahtari(ayarlar.al(_AYAR), _AYAR, "Claude API")
        saglayici = super().ayarlardan(model, ayarlar, kasa)
        saglayici.ortam_ek = {"ANTHROPIC_API_KEY": anahtar}
        return saglayici

    @classmethod
    def katalog(cls, ayarlar: "Ayarlar") -> Katalog:
        if shutil.which(ayarlar.al("claude_cli.komut")) is None:
            return Katalog(False, "Claude Code bulunamadı (API anahtarıyla da gerekir).", MODELLER)
        if neden := anahtar_durumu(ayarlar.al(_AYAR), _AYAR, "Claude API"):
            return Katalog(False, neden, MODELLER)
        return Katalog(True, "Anahtar tanımlı. Kullanım API faturana yazılır.", MODELLER)

    @classmethod
    def uyarilar(cls, ayarlar: "Ayarlar", yerler: tuple[str, ...]) -> tuple[str, ...]:
        return ()
