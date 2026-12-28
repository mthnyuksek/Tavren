"""Adaptörlerin ortak parçaları."""

from __future__ import annotations

import os
import re

from tavren.saglayicilar.temel import YapilandirmaHatasi


def ortam_anahtari(degisken: str, ayar: str, hizmet: str) -> str:
    """API anahtarını adı ayarda yazan ortam değişkeninden okur. Anahtar ayarlarda hiç durmaz."""
    degisken = degisken.strip()
    # Ayara yanlışlıkla anahtarın kendisi yapıştırılmış olabilir: değeri mesajda tekrarlama.
    if not re.fullmatch(r"[A-Z_][A-Z0-9_]*", degisken):
        raise YapilandirmaHatasi(
            f"{ayar} bir ortam değişkeninin ADI olmalı (büyük harf, rakam, alt çizgi). Oraya anahtarın kendisini "
            "yazdıysan ayarı varsayılana döndür ve anahtarı yenile.")
    anahtar = (os.environ.get(degisken) or "").strip()
    if not anahtar:
        raise YapilandirmaHatasi(
            f"{hizmet} anahtarı yok: {degisken} ortam değişkeni tanımlı değil. Tanımladıysan Tavren'i (yönetim "
            "paneli dahil) tamamen kapatıp yeniden aç.")
    if not re.fullmatch(r"[!-~]+", anahtar):
        raise YapilandirmaHatasi(f"{degisken} ortam değişkenindeki {hizmet} anahtarı bozuk (boşluk ya da geçersiz harf var).")
    return anahtar


def anahtar_durumu(degisken: str, ayar: str, hizmet: str) -> str | None:
    """Anahtar kullanılamıyorsa nedeni (model listesinde gösterilir), kullanılabiliyorsa None."""
    try:
        ortam_anahtari(degisken, ayar, hizmet)
    except YapilandirmaHatasi as e:
        return str(e)
    return None
