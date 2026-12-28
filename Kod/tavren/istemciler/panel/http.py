"""Bağımlılıksız, küçük bir asyncio HTTP/1.1 sunucusu (yalnızca panelin ihtiyacı kadar).

- İstek: satır + başlıklar + Content-Length gövdesi (üst sınırlı). Her cevaptan sonra bağlantı kapanır.
- Cevap: JSON / metin / dosya, ya da SSE akışı (Server-Sent Events: sunucudan tarayıcıya canlı olaylar).
- Yönlendirme: (yöntem, düzenli ifade) -> eşzamansız işleyici; ifadedeki gruplar parametre olur.

Ağır bir çerçeve (aiohttp vb.) yerine bu: bağımlılık yok, Raspberry Pi'de de aynı çalışır.
İleride gerekirse aynı `Istek`/`Cevap` arayüzü korunarak başka bir sunucuya taşınabilir.
"""

from __future__ import annotations

import asyncio
import contextlib
import gzip
import json
import logging
import mimetypes
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from http import HTTPStatus
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, unquote, urlsplit

# Windows kayıt defteri .js için text/plain diyebiliyor; service worker ve ES modülleri doğru tür ister.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("application/manifest+json", ".webmanifest")

log = logging.getLogger(__name__)

AZAMI_BASLIK = 32 * 1024
AZAMI_GOVDE = 12 * 1024 * 1024  # sesli mesaj (base64) sığsın
GovdeSiniri = Callable[[str, str], int | None]  # (yöntem, yol) -> o istek için bayt sınırı (None: varsayılan)
CANLI_TUT_SANIYE = 15  # SSE'de bağlantı ölmesin diye boş yorum satırı aralığı


class HttpHatasi(Exception):
    def __init__(self, durum: int, mesaj: str, kod: str | None = None):
        super().__init__(mesaj)
        self.durum, self.kod = durum, kod or HTTPStatus(durum).phrase.lower().replace(" ", "_")


@dataclass
class Istek:
    yontem: str
    yol: str
    sorgu: dict[str, str]
    basliklar: dict[str, str]          # adlar küçük harf
    govde: bytes
    istemci_ip: str
    parametreler: dict[str, str] = field(default_factory=dict)
    oturum: Any = None                 # erişim katmanının koyduğu bilgi
    istemci_port: int = 0              # bağlantının kaynak portu (karşı uçtaki süreç bununla bulunur)
    sunucu_port: int = 0               # bağlantının geldiği port (0: gerçek bağlantı değil)

    def json(self) -> dict[str, Any]:
        if not self.govde:
            return {}
        try:
            veri = json.loads(self.govde.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            raise HttpHatasi(400, f"Gövde geçerli JSON değil: {e}") from e
        if not isinstance(veri, dict):
            raise HttpHatasi(400, "Gövde bir JSON nesnesi olmalı.")
        return veri

    def cerez(self, ad: str) -> str | None:
        for parca in self.basliklar.get("cookie", "").split(";"):
            anahtar, _, deger = parca.strip().partition("=")
            if anahtar == ad:
                return deger
        return None


@dataclass
class Cevap:
    durum: int = 200
    govde: bytes = b""
    tur: str = "application/json; charset=utf-8"
    basliklar: list[tuple[str, str]] = field(default_factory=list)
    etag: str | None = None               # v0.16.1: statik dosyalar; If-None-Match aynıysa 304
    onbellek: tuple | None = None         # v0.16.1: sıkıştırılmış hâlin önbellek anahtarı (dosya, mtime, boyut)

    @classmethod
    def json(cls, veri: Any, durum: int = 200) -> "Cevap":
        return cls(durum, json.dumps(veri, ensure_ascii=False, default=str).encode("utf-8"))

    @classmethod
    def hata(cls, durum: int, mesaj: str, kod: str | None = None) -> "Cevap":
        return cls.json({"hata": mesaj, "kod": kod or HTTPStatus(durum).phrase.lower().replace(" ", "_")}, durum)

    @classmethod
    def dosya(cls, yol: Path) -> "Cevap":
        tur = mimetypes.guess_type(yol.name)[0] or "application/octet-stream"
        if tur.startswith("text/") or tur in ("application/javascript", "application/json"):
            tur += "; charset=utf-8"
        st = yol.stat()
        return cls(200, yol.read_bytes(), tur, [("Cache-Control", "no-cache")],
                   etag=f'"{st.st_mtime_ns:x}-{st.st_size:x}"', onbellek=(str(yol), st.st_mtime_ns, st.st_size))


class SSEAkisi:
    """İşleyici bunu döndürürse bağlantı açık kalır; `kuyruk`a konan (olay, veri) çiftleri gönderilir.
    `None` konursa akış kapanır. Bağlantı kopunca `kapaninca` çağrılır."""

    def __init__(self, kuyruk: asyncio.Queue, kapaninca: Callable[[], None] | None = None):
        self.kuyruk, self.kapaninca = kuyruk, kapaninca


Isleyici = Callable[[Istek], Awaitable["Cevap | SSEAkisi"]]


class Yonlendirici:
    def __init__(self) -> None:
        self._yollar: list[tuple[str, re.Pattern, Isleyici]] = []

    def ekle(self, yontem: str, desen: str) -> Callable[[Isleyici], Isleyici]:
        def sar(fn: Isleyici) -> Isleyici:
            self._yollar.append((yontem, re.compile(f"^{desen}$"), fn))
            return fn
        return sar

    def bul(self, yontem: str, yol: str) -> tuple[Isleyici, dict[str, str]]:
        yol_var = False
        for y, desen, fn in self._yollar:
            if (m := desen.match(yol)):
                yol_var = True
                if y == yontem:
                    return fn, m.groupdict()
        if yol_var:
            raise HttpHatasi(405, "Bu yöntem desteklenmiyor.")
        raise HttpHatasi(404, "Bulunamadı.")


async def _istek_oku(reader: asyncio.StreamReader, ip: str, govde_siniri: GovdeSiniri | None = None) -> Istek | None:
    try:
        bas = await reader.readuntil(b"\r\n\r\n")
    except asyncio.IncompleteReadError:
        return None
    except asyncio.LimitOverrunError as e:
        raise HttpHatasi(431, "Başlıklar çok büyük.") from e
    satirlar = bas.decode("latin-1").split("\r\n")
    try:
        yontem, hedef, _ = satirlar[0].split(" ", 2)
    except ValueError as e:
        raise HttpHatasi(400, "Bozuk istek satırı.") from e
    basliklar: dict[str, str] = {}
    for satir in satirlar[1:]:
        if ":" in satir:
            ad, _, deger = satir.partition(":")
            basliklar[ad.strip().lower()] = deger.strip()
    uzunluk = int(basliklar.get("content-length") or 0)
    sinir = AZAMI_GOVDE
    if govde_siniri is not None:  # ör. dosya yükleme yolu daha büyük gövde kabul eder (ayardan)
        yol = urlsplit(hedef).path
        sinir = govde_siniri(yontem.upper(), unquote(yol)) or AZAMI_GOVDE
    if uzunluk > sinir:
        raise HttpHatasi(413, "Gövde çok büyük.")
    govde = await reader.readexactly(uzunluk) if uzunluk else b""
    # Tarayıcılar yüzde kodlar; ama kodlanmamış UTF-8 gelirse de doğru okunsun.
    hedef = hedef.encode("latin-1").decode("utf-8", "replace")
    parca = urlsplit(hedef)
    return Istek(yontem.upper(), unquote(parca.path), dict(parse_qsl(parca.query)), basliklar, govde, ip)


# --- v0.16.1 uzaktan hız: sıkıştırma + önbellek doğrulaması (internetten erişimde her bayt ve tur pahalı)
SIKISTIRILABILIR = ("text/", "application/json", "application/javascript", "application/manifest+json", "image/svg+xml")
SIKISTIRMA_ESIGI = 1024
_gzip_onbellegi: dict[tuple, bytes] = {}


def _sikistir(c: Cevap) -> bytes:
    if c.onbellek is not None and (v := _gzip_onbellegi.get(c.onbellek)) is not None:
        return v
    v = gzip.compress(c.govde, compresslevel=6, mtime=0)
    if c.onbellek is not None:
        if len(_gzip_onbellegi) > 200:
            _gzip_onbellegi.clear()
        _gzip_onbellegi[c.onbellek] = v
    return v


def hazirla(c: Cevap, istek: Istek | None) -> tuple[int, bytes, list[tuple[str, str]]]:
    """Gönderilecek (durum, gövde, ek başlıklar): ETag eşleşirse 304; istemci kabul ediyorsa gzip."""
    ek: list[tuple[str, str]] = []
    if c.etag:
        ek.append(("ETag", c.etag))
        if istek is not None and c.durum == 200 and c.etag in istek.basliklar.get("if-none-match", ""):
            return 304, b"", ek
    govde = c.govde
    if (istek is not None and c.durum == 200 and len(govde) >= SIKISTIRMA_ESIGI and c.tur.startswith(SIKISTIRILABILIR)
            and "gzip" in istek.basliklar.get("accept-encoding", "")):
        govde = _sikistir(c)
        ek += [("Content-Encoding", "gzip"), ("Vary", "Accept-Encoding")]
    return c.durum, govde, ek


async def _cevap_yaz(writer: asyncio.StreamWriter, c: Cevap, istek: Istek | None = None) -> None:
    durum, govde, ek = hazirla(c, istek)
    satirlar = [f"HTTP/1.1 {durum} {HTTPStatus(durum).phrase}",
                f"Content-Type: {c.tur}", f"Content-Length: {len(govde)}", "Connection: close",
                "X-Content-Type-Options: nosniff", "Referrer-Policy: no-referrer"]
    satirlar += [f"{a}: {d}" for a, d in c.basliklar + ek]
    writer.write(("\r\n".join(satirlar) + "\r\n\r\n").encode("latin-1") + govde)
    await writer.drain()


async def _sse_yaz(writer: asyncio.StreamWriter, akis: SSEAkisi) -> None:
    writer.write(("HTTP/1.1 200 OK\r\nContent-Type: text/event-stream; charset=utf-8\r\n"
                  "Cache-Control: no-cache\r\nConnection: keep-alive\r\nX-Accel-Buffering: no\r\n\r\n"
                  "retry: 3000\n\n").encode("utf-8"))
    await writer.drain()
    try:
        while True:
            try:
                oge = await asyncio.wait_for(akis.kuyruk.get(), CANLI_TUT_SANIYE)
            except asyncio.TimeoutError:
                writer.write(b": canli\n\n")
                await writer.drain()
                continue
            if oge is None:
                return
            olay, veri = oge
            writer.write(f"event: {olay}\ndata: {json.dumps(veri, ensure_ascii=False, default=str)}\n\n".encode("utf-8"))
            await writer.drain()
    finally:
        if akis.kapaninca:
            akis.kapaninca()


def sunucu_baglanti_isleyicisi(isleyici: Isleyici, govde_siniri: GovdeSiniri | None = None):
    async def baglanti(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        karsi = writer.get_extra_info("peername") or ("?", 0)
        ip = karsi[0]
        istek = None
        try:
            try:
                istek = await _istek_oku(reader, ip, govde_siniri)
                if istek is None:
                    return
                istek.istemci_port = karsi[1]
                istek.sunucu_port = (writer.get_extra_info("sockname") or ("?", 0))[1]
                sonuc = await isleyici(istek)
            except HttpHatasi as e:
                sonuc = Cevap.hata(e.durum, str(e), e.kod)
            except Exception:
                log.exception("İstek işlenirken hata")
                sonuc = Cevap.hata(500, "Sunucu hatası (log'a bak).")
            if isinstance(sonuc, SSEAkisi):
                await _sse_yaz(writer, sonuc)
            else:
                await _cevap_yaz(writer, sonuc, istek)
        except (ConnectionError, asyncio.IncompleteReadError):
            pass  # istemci gitti
        finally:
            with contextlib.suppress(Exception):
                writer.close()
                await writer.wait_closed()
    return baglanti


async def baslat(adres: str, port: int, isleyici: Isleyici, govde_siniri: GovdeSiniri | None = None) -> asyncio.Server:
    return await asyncio.start_server(sunucu_baglanti_isleyicisi(isleyici, govde_siniri), adres, port,
                                      limit=AZAMI_BASLIK)
