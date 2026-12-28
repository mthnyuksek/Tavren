"""Tek kullanımlık giriş bileti: bu bilgisayarda kasanın klasörüne yazabilen (yönetim paneli, `asistan panel
ac`) tarayıcıyı `/?bilet=...` ile açar; kasa paneli bileti oturuma çevirir.

Bilet diske yalnızca SHA-256 özetiyle yazılır: `<kasa>/Sistem/Giris_Biletleri/<özet>`, içinde son geçerlilik anı. Bilet
başına ayrı dosya olduğu için iki süreç kilitsiz çalışır. Bileti `<özet>.kullanildi` dosyasını oluşturabilen istek
kullanmış olur: silmek yetmez, Windows'ta aynı dosyayı aynı anda silen birkaç istek de başarılı döner.
"""

from __future__ import annotations

import contextlib
import hashlib
import secrets
import time
from pathlib import Path

KLASOR = "Giris_Biletleri"
OMUR_SANIYE = 120.0


def _dosya(sistem: Path, bilet: str) -> Path:
    return sistem / KLASOR / hashlib.sha256(bilet.encode("utf-8")).hexdigest()


def _son(dosya: Path) -> float:
    try:
        return float(dosya.read_text(encoding="ascii"))
    except (OSError, ValueError):
        return 0.0


def uret(sistem: Path, sure: float = OMUR_SANIYE) -> str:
    klasor = sistem / KLASOR
    klasor.mkdir(parents=True, exist_ok=True)
    simdi = time.time()
    for d in klasor.iterdir():  # kullanılmadan süresi dolanlar
        if _son(d) <= simdi and d.stat().st_mtime < simdi - 1:  # yenisi başka süreçte tam şu an yazılıyor olabilir
            with contextlib.suppress(OSError):
                d.unlink()
    bilet = secrets.token_urlsafe(32)
    _dosya(sistem, bilet).write_text(str(simdi + sure), encoding="ascii")
    return bilet


def kullan(sistem: Path, bilet: str) -> bool:
    dosya = _dosya(sistem, bilet)
    son = _son(dosya)
    if son <= time.time():
        return False
    try:
        with open(dosya.with_name(dosya.name + ".kullanildi"), "x", encoding="ascii") as f:
            f.write(str(son))  # biletin süresi dolana kadar durur, sonra `uret` temizler
    except OSError:  # başka istek kullandı
        return False
    with contextlib.suppress(OSError):
        dosya.unlink()
    return son > time.time()


def adres(sistem: Path, port: int) -> str:
    return f"http://localhost:{int(port)}/?bilet={uret(sistem)}"
