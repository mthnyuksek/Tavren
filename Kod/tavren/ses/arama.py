"""Sesli arama (v0.14): akan cevabı cümle cümle seslendirir.

Arayüzden bağımsız: panel (ileride Telegram/telefon) akan metin parçalarını `ekle()` ile verir; bir cümle
tamamlanınca arka planda sese çevrilir ve `teslim` geri çağrısıyla SIRAYLA iletilir. Böylece cevabın tamamı
beklenmeden ilk cümle konuşulmaya başlar. `bitir()` kalan metni de seslendirir ve son parçayı işaretler.
Seslendirme bloklayıcıdır (Piper); ayrı iş parçacığında, tek tek (sıra bozulmasın) yapılır.
"""

from __future__ import annotations

import asyncio
import inspect
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from tavren.ses import konusma

if TYPE_CHECKING:
    from tavren.cekirdek.ayarlar import Ayarlar
    from tavren.cekirdek.kasa import Kasa

log = logging.getLogger(__name__)

# Cümle sonu: . ! ? … ya da satır sonu, ardından boşluk. "3.5", "vb." gibi yerlerde bölmemek için en kısa cümle şartı.
_SON = re.compile(r"(?<=[.!?…:;])\s+|\n+")
EN_KISA = 12  # karakter: bundan kısa parça bir sonrakine eklenir (çok kısa sesler kesik duyulur)


def cumlelere_bol(tampon: str, son: bool = False) -> tuple[list[str], str]:
    """Tamamlanmış cümleler ve kalan (henüz bitmemiş) metin. `son`: kalan da cümle sayılır."""
    cumleler: list[str] = []
    bas = 0
    birikmis = ""
    for m in _SON.finditer(tampon):
        parca = (birikmis + " " + tampon[bas:m.start()]).strip() if birikmis else tampon[bas:m.start()].strip()
        bas = m.end()
        if len(parca) < EN_KISA:
            birikmis = parca
            continue
        cumleler.append(parca)
        birikmis = ""
    kalan = ((birikmis + " ") if birikmis else "") + tampon[bas:]
    if son:
        if kalan.strip():
            cumleler.append(kalan.strip())
        kalan = ""
    return cumleler, kalan


@dataclass(frozen=True)
class SesParcasi:
    sira: int
    metin: str
    ses: bytes | None      # Ogg/Opus; boş metin ya da hata olursa None
    sure: float
    son: bool               # cevap bitti işareti (sesi yok; cümleler önceden gitti)
    hata: str | None = None


Teslim = Callable[[SesParcasi], "Awaitable[None] | None"]


class CumleSeslendirici:
    """Akan metni cümlelere böler, sırayla seslendirir, `teslim`e verir."""

    def __init__(self, kasa: "Kasa", ayarlar: "Ayarlar", teslim: Teslim):
        self.kasa, self.ayarlar, self.teslim = kasa, ayarlar, teslim
        self._tampon = ""
        self._sira = 0
        self._kuyruk: asyncio.Queue[tuple[str, bool] | None] = asyncio.Queue()  # (cümle, _) | None = bitti
        self._isci = asyncio.create_task(self._calis())
        self._toplam = 0

    def ekle(self, parca: str) -> None:
        """Akan cevabın yeni parçası (senkron: cevap dinleyicisinden çağrılır)."""
        self._tampon += parca
        cumleler, self._tampon = cumlelere_bol(self._tampon)
        for c in cumleler:
            self._kuyruk.put_nowait((c, False))

    async def bitir(self) -> None:
        """Kalan metni seslendir, son parçayı işaretle, hepsi teslim edilene kadar bekle."""
        cumleler, self._tampon = cumlelere_bol(self._tampon, son=True)
        for c in cumleler:
            self._kuyruk.put_nowait((c, False))
        self._kuyruk.put_nowait(None)
        await self._isci

    def iptal(self) -> None:
        self._isci.cancel()

    async def _ver(self, p: SesParcasi) -> None:
        try:
            sonuc = self.teslim(p)
            if inspect.isawaitable(sonuc):
                await sonuc
        except Exception:
            log.exception("Arama sesi teslim edilemedi")

    async def _calis(self) -> None:
        azami = self.ayarlar.al("ses.azami_karakter")
        while True:
            oge = await self._kuyruk.get()
            if oge is None:  # cevap bitti: sesi olmayan "son" işareti (cümleler beklemeden gitti)
                await self._ver(SesParcasi(self._sira, "", None, 0.0, True))
                return
            if self._toplam >= azami:
                continue  # uzun cevabın kalanı okunmaz (yazıyla sohbette duruyor)
            self._toplam += len(oge[0])
            await self._seslendir(oge[0])

    async def _seslendir(self, metin: str) -> None:
        sira = self._sira
        self._sira += 1
        try:
            veri, sure = await asyncio.to_thread(konusma.seslendir, self.kasa, self.ayarlar, metin)
            await self._ver(SesParcasi(sira, metin, veri, sure, False))
        except konusma.KonusmaHatasi as e:
            await self._ver(SesParcasi(sira, metin, None, 0.0, False, str(e)))
