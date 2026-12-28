"""Bağımlılıksız Telegram Bot API istemcisi.

urllib yerine asyncio akışları: uzun yoklama (getUpdates) bir iş parçacığını bloklamaz ve
panel kapanırken anında iptal edilir. Her istek ayrı bağlantı (Connection: close); gövde JSON,
dosya yüklemede (sendVoice) multipart. Dosya indirme (sesli mesaj) düz GET.
Hata mesajlarına URL yazılmaz (URL'de token var).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import secrets
import ssl
from typing import Any
from urllib.parse import urlsplit

BAGLANTI_ZAMAN_ASIMI = 15
CRLF = "\r\n"


class TelegramHatasi(Exception):
    def __init__(self, mesaj: str, kod: int = 0, bekle: int = 0):
        super().__init__(mesaj)
        self.kod = kod          # Telegram error_code ya da HTTP durumu; 0 = bağlantı hatası
        self.bekle = bekle      # 429'da Telegram'ın istediği bekleme (sn)


def _parcali_coz(govde: bytes) -> bytes:
    cikti = bytearray()
    while govde:
        satir, _, govde = govde.partition(b"\r\n")
        boy = int(satir.split(b";")[0].strip() or b"0", 16)
        if boy == 0:
            break
        cikti += govde[:boy]
        govde = govde[boy + 2:]
    return bytes(cikti)


def cok_parcali(alanlar: dict[str, Any], dosya_alani: str, dosya_adi: str, veri: bytes,
                tur: str) -> tuple[bytes, str]:
    """multipart/form-data gövdesi ve Content-Type."""
    sinir = "asistan" + secrets.token_hex(12)
    parcalar: list[bytes] = []
    for ad, deger in alanlar.items():
        if deger is None:
            continue
        if isinstance(deger, (dict, list)):
            deger = json.dumps(deger, ensure_ascii=False)
        parcalar.append((f"--{sinir}{CRLF}Content-Disposition: form-data; name=\"{ad}\"{CRLF}{CRLF}"
                         f"{deger}{CRLF}").encode("utf-8"))
    parcalar.append((f"--{sinir}{CRLF}Content-Disposition: form-data; name=\"{dosya_alani}\"; "
                     f"filename=\"{dosya_adi}\"{CRLF}Content-Type: {tur}{CRLF}{CRLF}").encode("utf-8")
                    + veri + CRLF.encode())
    parcalar.append(f"--{sinir}--{CRLF}".encode())
    return b"".join(parcalar), f"multipart/form-data; boundary={sinir}"


async def istek(url: str, yontem: str, govde: bytes | None, tur: str | None,
                zaman_asimi: float) -> tuple[int, bytes]:
    """Tek HTTP(S) isteği: (durum, gövde)."""
    u = urlsplit(url)
    https = u.scheme == "https"
    port = u.port or (443 if https else 80)
    baglam = ssl.create_default_context() if https else None
    okuyucu, yazici = await asyncio.wait_for(
        asyncio.open_connection(u.hostname, port, ssl=baglam), BAGLANTI_ZAMAN_ASIMI)
    try:
        yol = (u.path or "/") + (f"?{u.query}" if u.query else "")
        bas = f"{yontem} {yol} HTTP/1.1{CRLF}Host: {u.hostname}{CRLF}User-Agent: asistan{CRLF}"
        if govde is not None:
            bas += f"Content-Type: {tur}{CRLF}Content-Length: {len(govde)}{CRLF}"
        bas += f"Connection: close{CRLF}{CRLF}"
        yazici.write(bas.encode("latin-1") + (govde or b""))
        await yazici.drain()
        ham = await asyncio.wait_for(okuyucu.read(), zaman_asimi)
    finally:
        yazici.close()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(yazici.wait_closed(), 2)
    ust, _, govde = ham.partition(b"\r\n\r\n")
    satirlar = ust.decode("latin-1").split("\r\n")
    try:
        durum = int(satirlar[0].split(" ")[1])
    except (IndexError, ValueError) as e:
        raise TelegramHatasi("bozuk HTTP cevabı") from e
    basliklar = {s.partition(":")[0].strip().lower(): s.partition(":")[2].strip() for s in satirlar[1:]}
    if basliklar.get("transfer-encoding", "").lower() == "chunked":
        govde = _parcali_coz(govde)
    elif "content-length" in basliklar:
        govde = govde[:int(basliklar["content-length"])]
    return durum, govde


async def post_json(url: str, veri: dict[str, Any], zaman_asimi: float) -> tuple[int, bytes]:
    govde = json.dumps(veri, ensure_ascii=False).encode("utf-8")
    return await istek(url, "POST", govde, "application/json", zaman_asimi)


class BotApi:
    def __init__(self, token: str, adres: str = "https://api.telegram.org"):
        self._token = token
        self.adres = adres.rstrip("/")

    async def cagir(self, yontem: str, zaman_asimi: float = 30, **parametreler: Any) -> Any:
        govde = json.dumps(parametreler, ensure_ascii=False).encode("utf-8")
        return await self._gonder(yontem, govde, "application/json", zaman_asimi)

    async def dosya_gonder(self, yontem: str, alan: str, dosya_adi: str, veri: bytes, tur: str,
                           zaman_asimi: float = 60, **parametreler: Any) -> Any:
        """sendVoice gibi dosya yüklenen çağrılar (multipart)."""
        govde, icerik_turu = cok_parcali(parametreler, alan, dosya_adi, veri, tur)
        return await self._gonder(yontem, govde, icerik_turu, zaman_asimi)

    async def dosya_indir(self, dosya_kimligi: str, azami: int = 20 * 1024 * 1024) -> bytes:
        """Kullanıcının gönderdiği dosyayı (sesli mesaj) indirir. Bot API en fazla 20 MB verir."""
        bilgi = await self.cagir("getFile", file_id=dosya_kimligi)
        if int(bilgi.get("file_size") or 0) > azami:
            raise TelegramHatasi("dosya çok büyük")
        try:
            durum, govde = await istek(f"{self.adres}/file/bot{self._token}/{bilgi['file_path']}",
                                       "GET", None, None, 60)
        except asyncio.TimeoutError as e:
            raise TelegramHatasi("dosya indirilirken zaman aşımı") from e
        except (OSError, ssl.SSLError) as e:
            raise TelegramHatasi(f"dosya indirilemedi: {e.__class__.__name__}") from e
        if durum != 200:
            raise TelegramHatasi(f"dosya indirilemedi (HTTP {durum})", durum)
        return govde

    async def _gonder(self, yontem: str, govde: bytes, tur: str, zaman_asimi: float) -> Any:
        url = f"{self.adres}/bot{self._token}/{yontem}"
        try:
            durum, cevap = await istek(url, "POST", govde, tur, zaman_asimi)
        except asyncio.TimeoutError as e:
            raise TelegramHatasi("Telegram'a bağlanırken zaman aşımı") from e
        except (OSError, ssl.SSLError) as e:
            raise TelegramHatasi(f"Telegram'a bağlanılamadı: {e.__class__.__name__}: {e}") from e
        try:
            veri = json.loads(cevap.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            raise TelegramHatasi(f"Telegram'dan geçersiz cevap (HTTP {durum})", durum) from e
        if not veri.get("ok"):
            raise TelegramHatasi(str(veri.get("description", "bilinmeyen hata")), int(veri.get("error_code", durum)),
                                 int((veri.get("parameters") or {}).get("retry_after", 0)))
        return veri.get("result")
