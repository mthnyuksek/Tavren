"""Panel sürecinde mod koduna verilen yürütücü (v0.29): `AracBaglami.yurutucu`.

Mod uzun süren işini (ör. asistanın oyun hamlesi) sekme isteğini bekletmeden arka plan iş parçacığında yapar ve
asistana ana sohbete yazmayan ayrı bir oturumdan sorar. Telegram'a, panel sohbetine ya da bildirime hiçbir şey gitmez.

`asistan_sor` / `hafiza_sor` bloklar: yalnızca iş parçacığından çağrılır (olay döngüsünden değil).
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import logging
import threading
from collections.abc import Callable, Coroutine
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from tavren.araclar.kayit import AracBaglami
    from tavren.istemciler.panel.api import PanelApi

log = logging.getLogger(__name__)

_BEKLEME_PAYI = 120  # sn; sağlayıcının kendi tur süresi sınırının üstüne (sırada bekleyen başka istek için)


class ModIsiIptal(BaseException):
    """Panel kapanıyor: süren iş sessizce bırakılır (mod bunu hata sayıp kayda yazmasın; sonra kaldığı yerden sürer).
    `BaseException`: modun `except Exception`ı yakalamaz."""


class ModIsleri:
    """Panel başına bir tane: süren mod işleri (anahtar başına tek) ve kapanışta iptal."""

    def __init__(self, api: "PanelApi", dongu: asyncio.AbstractEventLoop):
        self.api = api
        self.dongu = dongu
        self.kapaniyor = False
        self._kilit = threading.Lock()
        self._suren: set[tuple[str, str]] = set()

    def yurutucu(self, mod: str) -> "ModYurutucu":
        return ModYurutucu(self, mod)

    def baslat(self, mod: str, anahtar: str, fn: Callable[["AracBaglami"], None]) -> bool:
        with self._kilit:
            if self.kapaniyor or (mod, anahtar) in self._suren:
                return False
            self._suren.add((mod, anahtar))
        self.dongu.call_soon_threadsafe(self._gorev_ac, mod, anahtar, fn)
        return True

    def suruyor(self, mod: str, anahtar: str) -> bool:
        with self._kilit:
            return (mod, anahtar) in self._suren

    def _gorev_ac(self, mod: str, anahtar: str, fn: Callable) -> None:
        self._izle(asyncio.ensure_future(self._calistir(mod, anahtar, fn)))

    def _izle(self, gorev: asyncio.Task) -> None:
        self.api._gorevler.add(gorev)
        gorev.add_done_callback(self.api._gorevler.discard)

    async def _calistir(self, mod: str, anahtar: str, fn: Callable) -> None:
        def calistir() -> None:
            try:
                baglam = self.api._mod_baglami(mod, "arka_plan")
                try:
                    fn(baglam)
                except ModIsiIptal:
                    log.info("Mod işi panel kapanırken bırakıldı (%s, %s)", mod, anahtar)
                finally:
                    baglam.arama.db.close()
            finally:
                with self._kilit:
                    self._suren.discard((mod, anahtar))
        try:
            await asyncio.to_thread(calistir)
        except Exception:
            log.exception("Mod işi hata verdi (%s, %s)", mod, anahtar)

    def bekle(self, kur: Callable[[], Coroutine], zaman_asimi: float) -> Any:
        """İş parçacığından: korutini panelin olay döngüsünde çalıştırıp sonucunu bekler."""
        try:
            dongude = asyncio.get_running_loop() is self.dongu
        except RuntimeError:  # iş parçacığında döngü yok: beklenen durum
            dongude = False
        if dongude:
            raise RuntimeError("Mod yürütücüsü olay döngüsünden çağrılamaz.")

        async def sar() -> Any:
            self._izle(asyncio.current_task())  # panel kapanırken iptal edilsin
            if self.kapaniyor:
                raise asyncio.CancelledError
            return await kur()

        if self.kapaniyor or self.dongu.is_closed():
            raise ModIsiIptal
        gelecek = asyncio.run_coroutine_threadsafe(sar(), self.dongu)
        try:
            return gelecek.result(zaman_asimi)
        except concurrent.futures.CancelledError:
            raise ModIsiIptal from None
        except concurrent.futures.TimeoutError:
            gelecek.cancel()
            from tavren.saglayicilar.temel import SaglayiciHatasi
            raise SaglayiciHatasi(f"Model {zaman_asimi:.0f} sn içinde cevap vermedi.") from None


class ModYurutucu:
    def __init__(self, isler: ModIsleri, mod: str):
        self._isler = isler
        self.mod = mod

    def _sure(self) -> float:
        return float(self._isler.api.ork.ayarlar.al("claude_cli.tur_azami_sure")) + _BEKLEME_PAYI

    def asistan_sor(self, metin: str, sistem_eki: str, gecmis_mesaj: int = 0, model: str = "",
                    kanal: str = "oyun") -> str:
        ork = self._isler.api.ork
        return self._isler.bekle(lambda: ork.yan_oturum(metin, sistem_eki, gecmis_mesaj, model, kanal), self._sure())

    def hafiza_sor(self, sistem: str, metin: str) -> str:
        ork = self._isler.api.ork
        return self._isler.bekle(lambda: ork.hafiza_sor(sistem, metin, self.mod[:20]), self._sure())

    def program_notu(self, satir: str) -> None:
        self._isler.dongu.call_soon_threadsafe(self._isler.api.ork.program_notu, satir)

    def arka_planda(self, anahtar: str, fn: Callable[["AracBaglami"], None]) -> bool:
        return self._isler.baslat(self.mod, anahtar, fn)

    def suruyor(self, anahtar: str) -> bool:
        return self._isler.suruyor(self.mod, anahtar)
