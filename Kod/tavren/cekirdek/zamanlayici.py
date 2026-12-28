"""Zamanlayıcı (v0.9): zamanı gelen hatırlatma/görevleri çalıştırır.

`asistan panel` sürecinde çalışır (Telegram ve panel orada). Görevleri başka süreçler de ekleyebildiği için
(Asistan'nın araçları ayrı MCP sürecinde) veritabanına belli aralıklarla bakar; panelden eklenince `uyandir()`.

Çalıştırmadan önce görev bir sonraki zamana ilerletilir (ya da bitti işaretlenir): çalışma uzun sürse ya da
süreç ortasında çökse bile aynı görev iki kez gitmez. Çalıştırmanın kendisi dışarıdan verilir
(`calistir(gorev, gecikme) -> hata metni | None`, bkz. PanelApi.gorev_calistir).

Asistan kapalıyken zamanı geçenler: tek seferlik hatırlatma geç de olsa iletilir; tolerans içindeki her şey
çalışır; toleransı aşan görevler ve tekrarlı hatırlatmalar atlanır (tekrarlıysa sıradaki zamana geçer).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import sqlite3
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import Any

from tavren.cekirdek.gorevler import Gorev, Gorevler
from tavren.hafiza.arsiv import Saat, simdi_utc

log = logging.getLogger(__name__)

Calistirici = Callable[[Gorev, timedelta], Awaitable["str | None"]]


class Zamanlayici:
    def __init__(self, db: sqlite3.Connection, ayar: Callable[[str], Any], calistir: Calistirici,
                 saat: Saat = simdi_utc, kancalar: Callable[[], list[Callable]] | None = None):
        self.db = db
        self.gorevler = Gorevler(db)
        self._kancalar = kancalar  # v0.17: modların ZAMANLAYICI(db, simdi) işleri (ör. takvim hatırlatma eşitlemesi)
        self._ayar = ayar
        self._calistir = calistir
        self.saat = saat
        self._gorev: asyncio.Task | None = None
        self._uyandir = asyncio.Event()
        self.son_hata: str | None = None

    def baslat(self) -> None:
        if self._gorev is None or self._gorev.done():
            self._gorev = asyncio.create_task(self._dongu())

    def uyandir(self) -> None:
        self._uyandir.set()

    async def kapat(self) -> None:
        if self._gorev is not None and not self._gorev.done():
            self._gorev.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._gorev
        self._gorev = None

    @property
    def calisiyor(self) -> bool:
        return self._gorev is not None and not self._gorev.done()

    async def _dongu(self) -> None:
        while True:
            if self._ayar("gorevler.etkin"):
                try:
                    await self.tur()
                    self.son_hata = None
                except Exception as e:  # döngü ölmesin
                    self.son_hata = str(e)
                    log.exception("Zamanlayıcı turunda hata")
            self._uyandir.clear()
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._uyandir.wait(), self._ayar("gorevler.kontrol_saniye"))

    async def tur(self) -> int:
        """Zamanı gelenleri sırayla çalıştırır; çalıştırılan sayısını döndürür."""
        simdi = self.saat()
        # Kancaları bulmak mod klasörlerini okur: olay döngüsü kilitlenmesin diye ayrı iş parçacığında.
        # Kancaların kendisi burada, döngüde çalışır (veritabanı bağlantısı bu iş parçacığının).
        for kanca in (await asyncio.to_thread(self._kancalar) if self._kancalar else ()):
            try:
                kanca(self.db, simdi)
            except Exception:  # bir modun hatası hatırlatmaları durdurmasın
                log.exception("Mod zamanlayıcı kancası hata verdi")
        tolerans = timedelta(hours=self._ayar("gorevler.gecikme_toleransi_saat"))
        yapilan = 0
        for g in self.gorevler.zamani_gelenler(simdi):
            gecikme = max(simdi - datetime.fromisoformat(g.zaman), timedelta(0))
            if gecikme > tolerans and (g.tur == "gorev" or g.tekrar):
                if self.gorevler.ilerlet(g, simdi, calisti=False) is not None:
                    log.info("Görev #%s atlandı (%s gecikmiş)", g.id, gecikme)
                continue
            if self.gorevler.ilerlet(g, simdi, calisti=True) is None:
                continue  # bu arada iptal edildi ya da başka bir zamanlayıcı aldı
            try:
                hata = await self._calistir(g, gecikme)
            except Exception as e:
                log.exception("Görev #%s çalıştırılamadı", g.id)
                hata = f"beklenmeyen hata: {e}"
            self.gorevler.hata_yaz(g.id, hata)
            yapilan += 1
            simdi = self.saat()
        return yapilan
