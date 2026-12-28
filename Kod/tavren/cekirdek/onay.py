"""Onay: Asistan "onay" seviyesindeki bir işlemi yapmadan önce kullanıcıya sorar.

Araçlar ayrı bir süreçte (MCP sunucusu) çalıştığı için soru bir köprüyle ana sürece gelir:
    MCP sunucusu --(127.0.0.1, rastgele port, gizli anahtar)--> OnayYoneticisi --> arayüz(ler)
Arayüz (terminal ya da panel) `dinle()` ile abone olur, kullanıcı karar verince `karar()` çağrılır.
Hiç arayüz yoksa ya da süre dolarsa cevap "hayır"dır (güvenli varsayılan).

Köprü yalnızca loopback'te dinler ve her istekte süreç başına üretilen anahtarı ister.
Köprü onaydan başka istekleri de taşır (`tur` alanı): ör. `sesli_gonder` aracı sesi ana süreçte
ürettirip o anki kanala gönderir (`isleyiciler["ses"]`).
"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import itertools
import json
import logging
import os
import secrets
import socket
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

log = logging.getLogger(__name__)

ORTAM_PORT = "ASISTAN_ONAY_PORT"
ORTAM_ANAHTAR = "ASISTAN_ONAY_ANAHTAR"
ORTAM_ZAMAN_ASIMI = "ASISTAN_ONAY_ZAMAN_ASIMI"


@dataclass
class OnayIstegi:
    kimlik: int
    arac: str
    ozet: str
    ayrinti: str
    gelecek: asyncio.Future = field(repr=False)

    def sozluk(self) -> dict:
        return {"kimlik": self.kimlik, "arac": self.arac, "ozet": self.ozet, "ayrinti": self.ayrinti}


Dinleyici = Callable[[OnayIstegi], None]


class OnayYoneticisi:
    def __init__(self, zaman_asimi: Callable[[], int]):
        self._zaman_asimi = zaman_asimi
        self._dinleyiciler: list[Dinleyici] = []
        self._kapaninca: list[Callable[[int], None]] = []
        self.bekleyenler: dict[int, OnayIstegi] = {}
        self._sayac = itertools.count(1)
        self._sunucu: asyncio.Server | None = None
        self._anahtar = secrets.token_urlsafe(24)
        self.port: int | None = None
        # Onay dışındaki köprü istekleri: tür -> işleyici (istek sözlüğü -> cevap sözlüğü)
        self.isleyiciler: dict[str, Callable[[dict], Awaitable[dict]]] = {}

    # ------------------------------------------------------------------ arayüz tarafı
    def dinle(self, fn: Dinleyici, kapaninca: Callable[[int], None] | None = None) -> None:
        """`fn` yeni bir soru gelince çağrılır; `kapaninca(kimlik)` soru cevaplanınca/süresi dolunca."""
        self._dinleyiciler.append(fn)
        if kapaninca:
            self._kapaninca.append(kapaninca)

    def birak(self, fn: Dinleyici) -> None:
        with contextlib.suppress(ValueError):
            self._dinleyiciler.remove(fn)

    def karar(self, kimlik: int, onay: bool, neden: str = "") -> bool:
        istek = self.bekleyenler.get(kimlik)
        if istek is None or istek.gelecek.done():
            return False
        istek.gelecek.set_result((onay, neden or ("kullanıcı onayladı" if onay else "kullanıcı reddetti")))
        return True

    async def iste(self, arac: str, ozet: str, ayrinti: str) -> tuple[bool, str]:
        if not self._dinleyiciler:
            return False, "onay verecek bir arayüz bağlı değil"
        istek = OnayIstegi(next(self._sayac), arac, ozet, ayrinti, asyncio.get_running_loop().create_future())
        self.bekleyenler[istek.kimlik] = istek
        try:
            for fn in list(self._dinleyiciler):
                with contextlib.suppress(Exception):
                    fn(istek)
            return await asyncio.wait_for(asyncio.shield(istek.gelecek), self._zaman_asimi())
        except asyncio.TimeoutError:
            return False, f"{self._zaman_asimi()} sn içinde cevap gelmedi"
        finally:
            self.bekleyenler.pop(istek.kimlik, None)
            for fn in list(self._kapaninca):
                with contextlib.suppress(Exception):
                    fn(istek.kimlik)

    # ------------------------------------------------------------------ köprü (MCP sunucusu buraya bağlanır)
    async def baslat(self) -> None:
        if self._sunucu is not None and self._sunucu.get_loop() is asyncio.get_running_loop():
            return
        self._sunucu = None  # başka (kapanmış) bir olay döngüsünden kalmış olabilir
        self._sunucu = await asyncio.start_server(self._baglanti, "127.0.0.1", 0)
        self.port = self._sunucu.sockets[0].getsockname()[1]

    @property
    def ortam(self) -> dict[str, str]:
        """Araç sürecine verilecek ortam değişkenleri (köprü kapalıysa boş)."""
        if self.port is None:
            return {}
        return {ORTAM_PORT: str(self.port), ORTAM_ANAHTAR: self._anahtar,
                ORTAM_ZAMAN_ASIMI: str(self._zaman_asimi())}

    async def _baglanti(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            istek = json.loads(await reader.readline())
            tur = str(istek.get("tur") or "onay")
            if not hmac.compare_digest(str(istek.get("anahtar", "")), self._anahtar):
                cevap = {"onay": False, "tamam": False, "neden": "geçersiz anahtar"}
            elif tur != "onay":
                fn = self.isleyiciler.get(tur)
                cevap = await fn(istek) if fn else {"tamam": False, "neden": f"bu arayüz '{tur}' isteğini desteklemiyor"}
            else:
                onay, neden = await self.iste(str(istek.get("arac")), str(istek.get("ozet")), str(istek.get("ayrinti")))
                cevap = {"onay": onay, "neden": neden}
            writer.write((json.dumps(cevap, ensure_ascii=False) + "\n").encode("utf-8"))
            await writer.drain()
        except Exception:
            log.exception("Onay köprüsünde hata")
        finally:
            with contextlib.suppress(Exception):
                writer.close()

    async def kapat(self) -> None:
        for istek in list(self.bekleyenler.values()):
            if not istek.gelecek.done():
                istek.gelecek.set_result((False, "Tavren kapanıyor"))
        if self._sunucu is not None:
            if self._sunucu.get_loop() is asyncio.get_running_loop():
                self._sunucu.close()
                with contextlib.suppress(Exception):
                    await self._sunucu.wait_closed()
            self._sunucu = None
            self.port = None


def ortamdan_kopru():
    """Araç sürecinde (MCP sunucusu): köprüye istek gönderen fonksiyon (sözlük -> sözlük).
    Köprü bilgisi yoksa None. Bağlantı hatası OSError/ValueError olarak yükselir."""
    port, anahtar = os.environ.get(ORTAM_PORT), os.environ.get(ORTAM_ANAHTAR)
    if not port or not anahtar:
        return None
    zaman_asimi = int(os.environ.get(ORTAM_ZAMAN_ASIMI) or 120) + 10

    def cagir(istek: dict) -> dict:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=zaman_asimi) as s:
            s.sendall((json.dumps({**istek, "anahtar": anahtar}, ensure_ascii=False) + "\n").encode("utf-8"))
            veri = b""
            while not veri.endswith(b"\n"):
                parca = s.recv(65536)
                if not parca:
                    break
                veri += parca
        return json.loads(veri.decode("utf-8"))

    return cagir


def ortamdan_isteyici():
    """Araç sürecinde (MCP sunucusu): köprü üzerinden onay isteyici.
    Köprü bilgisi yoksa None (araçlar 'onay verecek arayüz yok' der)."""
    kopru = ortamdan_kopru()
    if kopru is None:
        return None

    def iste(arac: str, ozet: str, ayrinti: str) -> tuple[bool, str]:
        try:
            cevap = kopru({"tur": "onay", "arac": arac, "ozet": ozet, "ayrinti": ayrinti})
            return bool(cevap.get("onay")), str(cevap.get("neden") or "")
        except (OSError, ValueError) as e:
            return False, f"onay kanalına ulaşılamadı ({e})"

    return iste
