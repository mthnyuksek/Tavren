"""Web Push bildirimleri (v0.10.1).

Panel ana ekrana eklenince (iOS 16.4+) ya da tarayıcıda (Android/masaüstü) bildirim izni verilir; tarayıcı
bir push aboneliği (endpoint + anahtarlar) üretir, panel bunu kaydeder. Asistan cevap verdiğinde, hatırlatma
ya da onay sorusu çıktığında, skill değiştiğinde `Bildirici.bildir` aboneliklere şifreli bir ileti yollar.

Protokol (standart, sağlayıcıdan bağımsız):
- Yük şifrelemesi RFC 8291 (ECDH P-256 + HKDF-SHA256 + AES-128-GCM, "aes128gcm" kodlaması, RFC 8188).
  İçerik uçtan uca şifreli: Apple/Google push sunucuları metni okuyamaz.
- Gönderen kimliği RFC 8292 VAPID: ES256 imzalı JWT. Anahtar çifti kasada `Sistem/bildirim.json`.
- İletim: endpoint'e HTTPS POST (stdlib urllib, ayrı iş parçacığında). 404/410 = abonelik geçersiz, silinir.

"Önde açıkken bildirim gelmesin": panel her cihazda görünürlüğünü bildirir (`gorunurluk`); bir cihaz son
`GORUNURLUK_SURESI` saniyede "görünür" dediyse ve sonra "gizli" demediyse önde sayılır. `bildirim.onde_iken`
= hepsi ise o an önde olan bir cihaz varsa hiç gönderilmez, cihaz ise yalnızca o cihaz atlanır.

Bağımlılık: `cryptography` (isteğe bağlı `.[bildirim]`). Yoksa özellik "kurulu değil" der, panel çalışır.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import sqlite3
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from tavren.hafiza.arsiv import zaman_metni

log = logging.getLogger(__name__)

GORUNURLUK_SURESI = 75          # sn: panel 30 sn'de bir "buradayım" der
KAYIT_RECORD_SIZE = 4096
AZAMI_YUK_BAYT = 3000           # şifreli ileti ~4 KB sınırının altında kalsın
TTL_SANIYE = 24 * 3600          # cihaz kapalıysa push servisi bir gün saklar
ZAMAN_ASIMI = 15
HATA_SINIRI = 5                 # üst üste bu kadar hatada abonelik silinir


class BildirimHatasi(ValueError):
    pass


def eksik() -> str | None:
    """Özellik kullanılamıyorsa neden; kullanılabiliyorsa None."""
    try:
        import cryptography  # noqa: F401
    except ImportError:
        return "Bildirim paketi kurulu değil: Kod klasöründe '.venv\\Scripts\\pip install -e .[bildirim]', sonra paneli yeniden aç."
    return None


# ------------------------------------------------------------------ base64url
def b64(veri: bytes) -> str:
    return base64.urlsafe_b64encode(veri).rstrip(b"=").decode("ascii")


def b64c(metin: str) -> bytes:
    metin = str(metin or "").strip()
    return base64.urlsafe_b64decode(metin + "=" * (-len(metin) % 4))


def _hkdf(tuz: bytes, ikm: bytes, bilgi: bytes, uzunluk: int) -> bytes:
    prk = hmac.new(tuz, ikm, hashlib.sha256).digest()
    return hmac.new(prk, bilgi + b"\x01", hashlib.sha256).digest()[:uzunluk]  # tek blok yeter (<= 32)


# ------------------------------------------------------------------ RFC 8291 şifreleme
def sifrele(yuk: bytes, p256dh: str, auth: str, *, tuz: bytes | None = None, gecici_ozel=None,
            rs: int = KAYIT_RECORD_SIZE) -> bytes:
    """Tarayıcının anahtarlarıyla tek kayıtlık aes128gcm iletisi. `tuz`/`gecici_ozel` yalnızca test için."""
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    ua_acik = b64c(p256dh)
    auth_sirri = b64c(auth)
    if len(ua_acik) != 65 or len(auth_sirri) < 16:
        raise BildirimHatasi("Abonelik anahtarları geçersiz.")
    if len(yuk) + 17 > rs:
        raise BildirimHatasi("Bildirim metni çok uzun.")
    ua_anahtar = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_acik)
    gecici_ozel = gecici_ozel or ec.generate_private_key(ec.SECP256R1())
    as_acik = gecici_ozel.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    ortak = gecici_ozel.exchange(ec.ECDH(), ua_anahtar)
    ikm = _hkdf(auth_sirri, ortak, b"WebPush: info\x00" + ua_acik + as_acik, 32)
    tuz = tuz or os.urandom(16)
    cek = _hkdf(tuz, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(tuz, ikm, b"Content-Encoding: nonce\x00", 12)
    sifreli = AESGCM(cek).encrypt(nonce, yuk + b"\x02", None)  # 0x02 = son kayıt, dolgu yok
    return tuz + rs.to_bytes(4, "big") + bytes([len(as_acik)]) + as_acik + sifreli


# ------------------------------------------------------------------ VAPID (RFC 8292)
class Anahtarlar:
    """Sunucunun VAPID anahtar çifti; ilk kullanımda üretilip `Sistem/bildirim.json`a yazılır."""

    def __init__(self, dosya: Path):
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

        veri = {}
        if dosya.is_file():
            with contextlib.suppress(ValueError, OSError):
                veri = json.loads(dosya.read_text(encoding="utf-8"))
        if veri.get("ozel"):
            self.ozel = ec.derive_private_key(int.from_bytes(b64c(veri["ozel"]), "big"), ec.SECP256R1())
        else:
            self.ozel = ec.generate_private_key(ec.SECP256R1())
            d = self.ozel.private_numbers().private_value.to_bytes(32, "big")
            dosya.parent.mkdir(parents=True, exist_ok=True)
            dosya.write_text(json.dumps({"ozel": b64(d)}, indent=2), encoding="utf-8")
        self.acik = b64(self.ozel.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint))

    def yetki(self, endpoint: str, konu: str, simdi: float | None = None) -> str:
        """Authorization başlığı: `vapid t=<jwt>, k=<açık anahtar>`."""
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

        u = urlsplit(endpoint)
        def parca(d: dict) -> str:
            return b64(json.dumps(d, separators=(",", ":")).encode())
        govde = (parca({"typ": "JWT", "alg": "ES256"}) + "."
                 + parca({"aud": f"{u.scheme}://{u.netloc}", "exp": int(simdi or time.time()) + 12 * 3600, "sub": konu}))
        r, s = decode_dss_signature(self.ozel.sign(govde.encode(), ec.ECDSA(hashes.SHA256())))
        return f"vapid t={govde}.{b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}, k={self.acik}"


def endpoint_dogrula(endpoint: str) -> str:
    """Yalnızca https ve genel adresler: oturum açmış biri sunucuyu yerel ağa istek attırmasın."""
    u = urlsplit(str(endpoint or "").strip())
    if u.scheme != "https" or not u.hostname:
        raise BildirimHatasi("Abonelik adresi https olmalı.")
    ad = u.hostname.lower()
    if ad == "localhost" or ad.endswith((".local", ".localhost", ".internal")):
        raise BildirimHatasi("Abonelik adresi yerel olamaz.")
    try:
        ip = ipaddress.ip_address(ad)
    except ValueError:
        ip = None  # ad, IP değil
    if ip is not None and not ip.is_global:
        raise BildirimHatasi("Abonelik adresi yerel olamaz.")
    return u.geturl()


_tls: Any = None


def _tls_baglami():
    """Sertifikayı işletim sistemi doğrulasın (truststore): Windows eksik kök sertifikayı kendisi indirir.
    Paket yoksa Python'un varsayılanı (Linux'ta sistem sertifika paketi; sorun yok)."""
    global _tls
    if _tls is None:
        import ssl
        try:
            import truststore
            _tls = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        except ImportError:
            _tls = ssl.create_default_context()
    return _tls


def _gonder(endpoint: str, govde: bytes, yetki: str, aciliyet: str) -> tuple[int, str]:
    acici = urllib.request.build_opener(urllib.request.HTTPSHandler(context=_tls_baglami()))
    istek = urllib.request.Request(endpoint, data=govde, method="POST", headers={
        "TTL": str(TTL_SANIYE), "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream",
        "Authorization": yetki, "Urgency": aciliyet})
    try:
        with acici.open(istek, timeout=ZAMAN_ASIMI) as c:
            return c.status, ""
    except urllib.error.HTTPError as e:
        return e.code, e.read(300).decode("utf-8", "replace")
    except (urllib.error.URLError, OSError, ValueError) as e:
        return 0, str(getattr(e, "reason", e))


# ------------------------------------------------------------------ kayıt + gönderim
@dataclass(frozen=True)
class Abonelik:
    id: int
    endpoint: str
    p256dh: str
    auth: str
    cihaz: str | None
    ad: str | None
    olusturma: str
    son_basari: str | None
    son_hata: str | None
    hata_sayisi: int

    def gorunen(self) -> dict:
        return {"id": self.id, "cihaz": self.cihaz, "ad": self.ad, "olusturma": self.olusturma,
                "son_basari": self.son_basari, "son_hata": self.son_hata,
                "servis": urlsplit(self.endpoint).hostname}


_SUTUNLAR = "id, endpoint, p256dh, auth, cihaz, ad, olusturma, son_basari, son_hata, hata_sayisi"
# tur -> açan ayar
TURLER = {"cevap": "bildirim.cevaplar", "telegram_cevap": "bildirim.telegram_cevaplari",
          "hatirlatma": "bildirim.hatirlatmalar", "onay": "bildirim.onaylar", "skill": "bildirim.skiller",
          "mod": "bildirim.skiller",  # asistanın yazdığı mod onay bekliyor (v0.12.1): skill gibi kendi değişikliği
          "deneme": None}


class Bildirici:
    def __init__(self, db: sqlite3.Connection, anahtar_dosyasi: Path, ayar: Callable[[str], Any],
                 saat: Callable[[], datetime], gonderici: Callable[[str, bytes, str, str], tuple[int, str]] = _gonder):
        self.db = db
        self.anahtar_dosyasi = anahtar_dosyasi
        self.ayar = ayar
        self.saat = saat
        self._gonderici = gonderici
        self._anahtarlar: Anahtarlar | None = None
        self._gorunurluk: dict[str, tuple[bool, float]] = {}   # cihaz -> (görünür mü, monotonic)

    # --- durum
    @property
    def neden(self) -> str | None:
        return eksik()

    def anahtarlar(self) -> Anahtarlar:
        if (n := self.neden) is not None:
            raise BildirimHatasi(n)
        if self._anahtarlar is None:
            self._anahtarlar = Anahtarlar(self.anahtar_dosyasi)
        return self._anahtarlar

    # --- abonelikler
    def abonelikler(self) -> list[Abonelik]:
        return [Abonelik(*s) for s in self.db.execute(f"SELECT {_SUTUNLAR} FROM bildirim_abonelikleri ORDER BY id")]

    def abone_ekle(self, endpoint: str, p256dh: str, auth: str, cihaz: str | None, ad: str | None) -> int:
        if len(b64c(p256dh)) != 65 or len(b64c(auth)) < 16:
            raise BildirimHatasi("Abonelik anahtarları geçersiz.")
        self.db.execute(
            "INSERT INTO bildirim_abonelikleri (endpoint, p256dh, auth, cihaz, ad, olusturma) VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(endpoint) DO UPDATE SET p256dh = excluded.p256dh, auth = excluded.auth, cihaz = excluded.cihaz, "
            "ad = excluded.ad, son_hata = NULL, hata_sayisi = 0",
            (endpoint, p256dh, auth, cihaz, (ad or "")[:80] or None, zaman_metni(self.saat())))
        self.db.commit()
        return self.db.execute("SELECT id FROM bildirim_abonelikleri WHERE endpoint = ?", (endpoint,)).fetchone()[0]

    def abone_sil(self, kimlik: int | None = None, endpoint: str | None = None) -> bool:
        if kimlik is not None:
            imlec = self.db.execute("DELETE FROM bildirim_abonelikleri WHERE id = ?", (kimlik,))
        else:
            imlec = self.db.execute("DELETE FROM bildirim_abonelikleri WHERE endpoint = ?", (endpoint,))
        self.db.commit()
        return imlec.rowcount > 0

    # --- görünürlük
    def gorunurluk(self, cihaz: str, gorunur: bool) -> None:
        if cihaz:
            self._gorunurluk[str(cihaz)[:64]] = (bool(gorunur), time.monotonic())

    def onde_olanlar(self) -> set[str]:
        simdi = time.monotonic()
        return {c for c, (g, t) in self._gorunurluk.items() if g and simdi - t < GORUNURLUK_SURESI}

    def hedefler(self, tur: str) -> list[Abonelik]:
        """Bu bildirimin gideceği abonelikler (ayarlar + önde olan cihazlar hesaba katılarak)."""
        if tur != "deneme":
            if not self.ayar("bildirim.etkin") or (TURLER.get(tur) and not self.ayar(TURLER[tur])):
                return []
        hepsi = self.abonelikler()
        if tur == "deneme":
            return hepsi
        onde = self.onde_olanlar()
        if onde and self.ayar("bildirim.onde_iken") == "hepsi":
            return []
        return [a for a in hepsi if a.cihaz not in onde]

    # --- gönderim
    async def bildir(self, tur: str, baslik: str, govde: str, etiket: str = "asistan", url: str = "/") -> int:
        """Hedeflere gönderir; başarılı gönderim sayısını döndürür. Hata yükseltmez (log'a yazar)."""
        if tur not in TURLER or self.neden is not None:
            return 0
        hedefler = self.hedefler(tur)
        if not hedefler:
            return 0
        azami = int(self.ayar("bildirim.azami_karakter"))
        govde = " ".join(str(govde or "").split())
        if len(govde) > azami:
            govde = govde[: azami - 1].rstrip() + "…"
        yuk = json.dumps({"baslik": baslik[:80], "govde": govde, "etiket": etiket, "url": url, "tur": tur},
                         ensure_ascii=False).encode("utf-8")
        while len(yuk) > AZAMI_YUK_BAYT and govde:  # çok baytlı karakterler için son güvence
            govde = govde[: len(govde) * 3 // 4] + "…"
            yuk = json.dumps({"baslik": baslik[:80], "govde": govde, "etiket": etiket, "url": url, "tur": tur},
                             ensure_ascii=False).encode("utf-8")
        anahtar = self.anahtarlar()
        konu = str(self.ayar("bildirim.vapid_konu"))
        aciliyet = "high" if tur in ("onay", "hatirlatma", "deneme") else "normal"

        async def tek(a: Abonelik) -> tuple[Abonelik, int, str]:
            try:
                ileti = sifrele(yuk, a.p256dh, a.auth)
                return (a, *await asyncio.to_thread(self._gonderici, a.endpoint, ileti, anahtar.yetki(a.endpoint, konu),
                                                    aciliyet))
            except Exception as e:  # bozuk anahtar vb.
                return a, 0, str(e)

        basarili = 0
        for a, durum, neden in await asyncio.gather(*(tek(a) for a in hedefler)):
            if 200 <= durum < 300:
                basarili += 1
                self.db.execute("UPDATE bildirim_abonelikleri SET son_basari = ?, son_hata = NULL, hata_sayisi = 0 "
                                "WHERE id = ?", (zaman_metni(self.saat()), a.id))
            elif durum in (404, 410) or a.hata_sayisi + 1 >= HATA_SINIRI:
                log.info("Bildirim aboneliği siliniyor (%s, %s): %s", a.ad, durum, neden)
                self.db.execute("DELETE FROM bildirim_abonelikleri WHERE id = ?", (a.id,))
            else:
                log.warning("Bildirim gönderilemedi (%s, %s): %s", a.ad, durum, neden)
                self.db.execute("UPDATE bildirim_abonelikleri SET son_hata = ?, hata_sayisi = hata_sayisi + 1 "
                                "WHERE id = ?", (f"{durum}: {neden}"[:300], a.id))
        self.db.commit()
        return basarili
