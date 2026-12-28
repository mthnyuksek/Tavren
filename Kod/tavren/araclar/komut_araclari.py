"""Komut çalıştırma: bilgisayarda kabuk komutu (Windows: PowerShell, Linux/Pi: bash/sh).

Varsayılan izin "onay": her komut çalışmadan önce kullanıcıya tam hâliyle gösterilir.
Zaman aşımı `komut.zaman_asimi`; çıktı kısaltılır.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from tavren.araclar.kayit import AracBaglami, AracHatasi, AracTanimi
from tavren.cekirdek import platform

AZAMI_CIKTI = 20_000


def _kisalt(metin: str) -> str:
    if len(metin) <= AZAMI_CIKTI:
        return metin
    return metin[:AZAMI_CIKTI // 2] + f"\n… ({len(metin) - AZAMI_CIKTI} karakter atlandı) …\n" + metin[-AZAMI_CIKTI // 2:]


def _klasor(b: AracBaglami, g: dict) -> Path:
    if not g.get("klasor"):
        b.kasa.asistan_alani.mkdir(parents=True, exist_ok=True)
        return b.kasa.asistan_alani
    p = Path(str(g["klasor"])).expanduser()
    if not p.is_absolute():
        p = b.kasa.kok / p
    if not p.is_dir():
        raise AracHatasi(f"Klasör yok: {p}")
    return p


def _calistir(b: AracBaglami, g: dict) -> str:
    komut = str(g.get("komut") or "").strip()
    if not komut:
        raise AracHatasi("Komut boş.")
    zaman_asimi = b.ayarlar().al("komut.zaman_asimi")
    try:
        s = subprocess.run(platform.kabuk_komutu(komut), cwd=_klasor(b, g), capture_output=True,
                           timeout=zaman_asimi, stdin=subprocess.DEVNULL, **platform.pencere_yok())
    except subprocess.TimeoutExpired:
        raise AracHatasi(f"Komut {zaman_asimi} sn içinde bitmedi, durduruldu.") from None
    cikti = s.stdout.decode("utf-8", "replace").strip()
    hata = s.stderr.decode("utf-8", "replace").strip()
    parcalar = [f"Çıkış kodu: {s.returncode}"]
    if cikti:
        parcalar.append("Çıktı:\n" + _kisalt(cikti))
    if hata:
        parcalar.append("Hata çıktısı:\n" + _kisalt(hata))
    return "\n\n".join(parcalar)


def _ozet(g: dict) -> tuple[str, str]:
    klasor = g.get("klasor") or "Asistan_Alani"
    return f"Komut çalıştırma ({platform.kabuk_adi()})", f"{g.get('komut', '')}\n\nKlasör: {klasor}"


ARACLAR: tuple[AracTanimi, ...] = (
    AracTanimi(
        "komut_calistir",
        "Bilgisayarda kabuk komutu çalıştırır (Windows'ta PowerShell). Onaydan geçer: ne yapacağını kısaca açıkla, tek iş yap, yıkıcı komuttan kaçın. Girdi bekleyen komut çalışmaz.",
        {"type": "object", "properties": {
            "komut": {"type": "string"},
            "klasor": {"type": "string", "description": "varsayılan Asistan_Alani"}},
         "required": ["komut"]},
        _calistir, "komut", "izinler.komut", ozetle=_ozet, gunlukle=True),
)
