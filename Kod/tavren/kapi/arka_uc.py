"""Kasa paneli tarafı: kapıdan gelen isteği doğrular.

Kapı her isteğe `X-Asistan-Kapi: <sır>` ve `X-Asistan-Kapi-Kullanici: <ad>` ekler. Panel:
- isteğin loopback'ten geldiğini ve sırrın SHA-256 özetinin `<kasa>/Sistem/kapi.json` ile aynı olduğunu denetler;
- geçerliyse isteği "kapıdan girilmiş" sayar (panel şifresi/oturumu istenmez) ama ASLA yerel saymaz:
  `X-Forwarded-For` başlığı yoksa eklenir; böylece `yerel_mi` ve `/api/uyandir`'ın adres denetimi reddeder;
- başlık var ama geçersizse (kapı kurulmamış, sır yanlış, loopback değil) istek 403 ile reddedilir.
Kapı başlığı taşımayan istek eskisi gibi işlenir (kasa başına port kullanımı bozulmaz).
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
from pathlib import Path

KAPI_BASLIGI = "x-asistan-kapi"
KULLANICI_BASLIGI = "x-asistan-kapi-kullanici"
_onbellek: dict[Path, tuple[int, str | None]] = {}


class KapiReddi(Exception):
    pass


def _beklenen_ozet(sistem: Path) -> str | None:
    dosya = sistem / "kapi.json"
    try:
        m = dosya.stat().st_mtime_ns
    except OSError:
        _onbellek.pop(dosya, None)
        return None
    if (o := _onbellek.get(dosya)) and o[0] == m:
        return o[1]
    try:
        ozet = json.loads(dosya.read_text(encoding="utf-8")).get("ozet")
        ozet = ozet if isinstance(ozet, str) and len(ozet) == 64 else None
    except (OSError, json.JSONDecodeError):
        ozet = None
    _onbellek[dosya] = (m, ozet)
    return ozet


def bagli_mi(sistem: Path) -> bool:
    """Bu kasanın kapıda hesabı var mı? Kapı hesap bağlayınca kapi.json'u yazar, son hesap silinince siler."""
    return _beklenen_ozet(sistem) is not None


def _loopback(ip: str) -> bool:
    try:
        a = ipaddress.ip_address(ip.split("%")[0])
    except ValueError:
        return False
    if getattr(a, "ipv4_mapped", None):
        a = a.ipv4_mapped
    return a.is_loopback


def dogrula(sistem: Path, ip: str, basliklar: dict[str, str]) -> str | None:
    """Kapı başlığı yoksa None. Geçerliyse kullanıcı adı (ve başlıklara X-Forwarded-For eklenir).
    Geçersizse KapiReddi. `basliklar` adları küçük harf; yerinde değiştirilir."""
    sir = basliklar.pop(KAPI_BASLIGI, None)
    kullanici = basliklar.pop(KULLANICI_BASLIGI, None)
    if sir is None:
        return None
    beklenen = _beklenen_ozet(sistem)
    if beklenen is None:
        raise KapiReddi("Bu kasa kapıya bağlı değil (Sistem/kapi.json yok).")
    if not _loopback(ip):
        raise KapiReddi("Kapı başlığı yalnızca bu bilgisayardaki kapıdan kabul edilir.")
    if not hmac.compare_digest(hashlib.sha256(sir.encode("utf-8")).hexdigest(), beklenen):
        raise KapiReddi("Kapı sırrı geçersiz.")
    basliklar.setdefault("x-forwarded-for", "kapi")  # kapıdan gelen istek hiçbir zaman yerel sayılmaz
    return (kullanici or "kapi")[:64]
