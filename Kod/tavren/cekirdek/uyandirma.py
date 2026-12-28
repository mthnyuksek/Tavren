"""Uyandırma (v0.19): asistanı bir olaya bağlı olarak kendiliğinden çalıştırmak.

Zamanlanmış görev sabit saatte çalışır; uyandırma ise dışarıdan gelir: bir modun arka plan işlevi
(`ARKA_PLAN(b)` içinde `b.uyandir(...)`), modun aracı / sekmesi ya da yerel bir script (`POST /api/uyandir`).
Asistan talimatı zamanlanmış görev gibi yapar; cevap sohbete/panele, istenirse Telegram'a gider (PanelApi).

Bu modül yalnızca kuralları tutar (sınır, doğrulama, token, kaynak adresi); çalıştırma panelde:
- **Sınır:** aynı kaynak dakikada en fazla `uyandirma.dakikada_en_fazla`, hepsi birden `uyandirma.dakikada_toplam`.
- **Token:** dış scriptler için ayrı bir anahtar (`asistan uyandirma token`). Diske yalnızca SHA-256 özeti yazılır
  (`<kasa>/Sistem/uyandirma.json`); anahtarın kendisi bir kez gösterilir.
- **Adres:** HTTP ucu yalnızca bu bilgisayardan (127.0.0.1) ve Tailscale ağından (100.64.0.0/10, fd7a:115c:a1e0::/48)
  doğrudan gelen istekleri kabul eder; vekil/tünel (Funnel) başlığı taşıyan istek reddedilir.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import re
import secrets
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path

DOSYA_ADI = "uyandirma.json"
PENCERE_SANIYE = 60.0
TAILSCALE_AGLARI = (ipaddress.ip_network("100.64.0.0/10"), ipaddress.ip_network("fd7a:115c:a1e0::/48"))
VEKIL_BASLIKLARI = ("x-forwarded-for", "forwarded", "x-real-ip", "cf-connecting-ip", "x-forwarded-host",
                    "tailscale-user-login", "tailscale-funnel-request")
_ETIKET_KALIBI = re.compile(r"[^a-z0-9_.:\-]")


class UyandirmaHatasi(ValueError):
    """Kabul edilmeyen uyandırma (boş metin, sınır aşıldı...). Mesajı çağırana gösterilir."""


class SinirAsildi(UyandirmaHatasi):
    """Dakikalık sınır aşıldı (HTTP 429)."""


def kaynak_etiketi(ham: str) -> str:
    """Kaynak adını günlük ve sınır anahtarı için sadeleştirir (küçük harf, en fazla 40 karakter)."""
    return _ETIKET_KALIBI.sub("_", str(ham or "").strip().lower())[:40] or "bilinmiyor"


def metni_dogrula(metin: str, azami: int) -> str:
    metin = str(metin or "").strip()
    if not metin:
        raise UyandirmaHatasi("Uyandırma metni boş olamaz.")
    if len(metin) > azami:
        raise UyandirmaHatasi(f"Uyandırma metni çok uzun ({len(metin)} karakter, en fazla {azami}).")
    return metin


def izinli_adres(ip: str, basliklar: dict[str, str]) -> bool:
    """HTTP ucu: istek bu bilgisayardan ya da Tailscale ağından doğrudan mı geliyor (vekil/tünel değil)?"""
    if any(b in basliklar for b in VEKIL_BASLIKLARI):
        return False
    try:
        adres = ipaddress.ip_address(ip.split("%")[0])
    except ValueError:
        return False
    if getattr(adres, "ipv4_mapped", None):
        adres = adres.ipv4_mapped
    return adres.is_loopback or any(adres in ag for ag in TAILSCALE_AGLARI)


class Sinirlayici:
    """Kayan pencereli sınır: kaynak başına ve toplam, son 60 sn'deki kabul edilen uyandırmalar."""

    def __init__(self, saat: Callable[[], float] = time.monotonic):
        self.saat = saat
        self._kayitlar: dict[str, deque[float]] = {}
        self._toplam: deque[float] = deque()

    def _temizle(self, kuyruk: deque[float], simdi: float) -> None:
        while kuyruk and simdi - kuyruk[0] >= PENCERE_SANIYE:
            kuyruk.popleft()

    def dene(self, kaynak: str, kaynak_basina: int, toplam: int) -> None:
        """Sınır içindeyse kaydeder; değilse `UyandirmaHatasi` (kaç saniye sonra denenebileceğiyle)."""
        simdi = self.saat()
        kuyruk = self._kayitlar.setdefault(kaynak, deque())
        self._temizle(kuyruk, simdi)
        self._temizle(self._toplam, simdi)
        if len(kuyruk) >= kaynak_basina:
            kalan = int(PENCERE_SANIYE - (simdi - kuyruk[0])) + 1
            raise SinirAsildi(f"Sınır: '{kaynak}' dakikada en fazla {kaynak_basina} kez uyandırabilir "
                                  f"({kalan} sn sonra tekrar dene).")
        if len(self._toplam) >= toplam:
            kalan = int(PENCERE_SANIYE - (simdi - self._toplam[0])) + 1
            raise SinirAsildi(f"Sınır: dakikada toplam en fazla {toplam} uyandırma ({kalan} sn sonra tekrar dene).")
        kuyruk.append(simdi)
        self._toplam.append(simdi)


# ------------------------------------------------------------------ token (dış scriptler)
def _yol(sistem: Path) -> Path:
    return sistem / DOSYA_ADI


def _ozet(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _oku(sistem: Path) -> dict:
    try:
        return json.loads(_yol(sistem).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def token_var(sistem: Path) -> bool:
    return bool(_oku(sistem).get("token_ozet"))


def token_olustur(sistem: Path, zaman: str) -> str:
    """Yeni token üretir (eskisi geçersiz olur) ve döndürür; diske yalnızca özeti yazılır."""
    token = "vu_" + secrets.token_urlsafe(32)
    sistem.mkdir(parents=True, exist_ok=True)
    gecici = _yol(sistem).with_suffix(".tmp")
    gecici.write_text(json.dumps({"token_ozet": _ozet(token), "olusturma": zaman}), encoding="utf-8")
    gecici.replace(_yol(sistem))
    return token


def token_dogru(sistem: Path, token: str | None) -> bool:
    kayitli = _oku(sistem).get("token_ozet")
    return bool(token and kayitli) and hmac.compare_digest(_ozet(token), str(kayitli))


def token_kaldir(sistem: Path) -> bool:
    if not _yol(sistem).is_file():
        return False
    _yol(sistem).unlink()
    return True


def token_bilgisi(sistem: Path) -> dict:
    v = _oku(sistem)
    return {"token_var": bool(v.get("token_ozet")), "olusturma": v.get("olusturma")}
