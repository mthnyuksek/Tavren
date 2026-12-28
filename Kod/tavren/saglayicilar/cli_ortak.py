"""Her cevap için yeni süreç açan CLI sağlayıcılarının (Gemini CLI, opencode) ortak parçası.

Süreç kabuksuz başlar; sohbetin hiçbir metni argümanda yoktur (stdin ya da dosya). Program JSON satırları yazar, alt
sınıf bunları olaya çevirir. Modele programın kendi araçları verilmez, yalnızca Asistan'ın MCP araçları (izin ve onay
aracın kendisinde denetlenir).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import shutil
import sys
import tempfile
import time
from abc import abstractmethod
from collections import deque
from collections.abc import AsyncIterator, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar

from tavren.cekirdek import platform
from tavren.saglayicilar.codex_cli import _dokum
from tavren.saglayicilar.temel import (
    Bitti,
    Kullanim,
    LimitHatasi,
    Olay,
    Saglayici,
    SaglayiciHatasi,
    SohbetIstegi,
    YapilandirmaHatasi,
)

if TYPE_CHECKING:
    from tavren.cekirdek.ayarlar import Ayarlar
    from tavren.cekirdek.kasa import Kasa

log = logging.getLogger(__name__)

SATIR_SINIRI = 32 * 1024 * 1024
MCP = "asistan"  # MCP sunucusunun adı (araç adlarının ön eki buradan gelir)
_LIMIT = re.compile(
    r"\b429\b|\brate[ _-]?limit|too[ _]many[ _]requests|quota|resource[ _]exhausted|payment required|"
    r"\b(?:usage|free|hourly|daily|weekly|monthly|credit|spending|requests?)[ _-]limit|FreeUsageLimit|"
    r"insufficient[ _](?:credit|balance|fund)|credit balance is too low|out of credits", re.IGNORECASE)
_RENK = re.compile(r"\x1b\[[0-9;]*m")
_GIZLI = re.compile(r"AIza[\w-]+|ya29\.[\w.-]+|\bsk-[\w-]{8,}|(?i:bearer)\s+[\w.~+/-]+=*")


def limit_mi(metin: object) -> bool:
    return isinstance(metin, str) and _LIMIT.search(metin) is not None


def temizle(metin: object, sinir: int = 300) -> str:
    """Hata metnindeki anahtar ve jetonlar kullanıcıya ya da günlüğe geçmesin."""
    return _GIZLI.sub("***", " ".join(_RENK.sub("", str(metin)).split()))[:sinir]


def npm_programi(komut: str, kaliplar: Sequence[str]) -> Path | None:
    """Asıl program. Windows'ta npm'in .cmd kabuğu argümanları bozar (cmd.exe kaçışı güvenli değil): paketin içindeki
    dosya bulunur (`kaliplar`: node_modules altına göre)."""
    bulunan = shutil.which(komut)
    if bulunan is None:
        return None
    yol = Path(bulunan)
    if sys.platform != "win32" or yol.suffix.lower() == ".exe":
        return yol
    return next((a for k in kaliplar for a in sorted((yol.parent / "node_modules").glob(k)) if a.is_file()), None)


class CliSaglayici(Saglayici):
    PROGRAM: ClassVar[str] = ""          # kullanıcıya görünen program adı
    MODEL_KALIBI: ClassVar[re.Pattern]   # argümana gider: "-" ile başlayamaz

    def __init__(self, model: str, komut: list[str], calisma_klasoru: Path, kasa_yolu: Path | None = None,
                 tur_azami_sure: float = 900, python: str = sys.executable):
        if not self.MODEL_KALIBI.fullmatch(model):
            raise YapilandirmaHatasi(f"{self.PROGRAM} model adı geçersiz: {model!r}")
        self.model = model
        self.komut = komut
        self.calisma_klasoru = calisma_klasoru.absolute()
        self.kasa_yolu = kasa_yolu
        self.tur_azami_sure = tur_azami_sure
        self.python = python
        self.son_kullanim: Kullanim | None = None
        self._kilit = asyncio.Lock()
        self._surec: asyncio.subprocess.Process | None = None
        self._ek = f"{os.getpid()}_{id(self):x}"
        self._sistem_dosyasi = self.calisma_klasoru / f"sistem_promptu_{self._ek}.md"

    @classmethod
    @abstractmethod
    def program_yolu(cls, ayarlar: "Ayarlar") -> list[str] | None:
        """Programı başlatan komut; kurulu değilse None."""

    @classmethod
    def ayarlardan(cls, model: str, ayarlar: "Ayarlar", kasa: "Kasa | None") -> "CliSaglayici":
        komut = cls.program_yolu(ayarlar)
        if komut is None:
            raise YapilandirmaHatasi(f"{cls.PROGRAM} bulunamadı. Kurulu mu? Ayar: {cls.ad}.komut")
        klasor = kasa.sistem / cls.ad if kasa is not None else Path(tempfile.gettempdir()) / f"asistan_{cls.ad}"
        return cls(model, komut, klasor, kasa.kok if kasa is not None else None,
                   tur_azami_sure=ayarlar.al(f"{cls.ad}.tur_azami_sure"))

    # ------------------------------------------------------------------ alt sınıfın işi
    @abstractmethod
    def _hazirla(self, istek: SohbetIstegi) -> tuple[list[str], dict[str, str], Path]:
        """Gerekli dosyaları yazar; (argümanlar, ortam, sürecin klasörü) döndürür."""

    def _girdi(self, metin: str) -> str:
        return metin

    @abstractmethod
    def _cevir(self, satir: dict[str, Any], tur: "Tur") -> list[Olay]:
        """Programın bir satırını olaylara çevirir. Cevap tamamlanınca `tur.bitti` işaretlenir."""

    def _uyari(self, satir: str) -> SaglayiciHatasi | None:
        """stderr satırı; cevabı bitirmesi gereken bir hataysa SaglayiciHatasi döndürür."""

    # ------------------------------------------------------------------ ortak
    def _mcp_komutu(self, istek: SohbetIstegi) -> list[str]:
        """Asistan'ın MCP sunucusu; verilecek araç yoksa boş."""
        if self.kasa_yolu is None or not istek.araclar:
            return []
        return [self.python, "-m", "tavren.araclar.mcp_sunucu", "--kasa", str(self.kasa_yolu),
                "--araclar", ",".join(istek.araclar)]

    async def sohbet(self, istek: SohbetIstegi) -> AsyncIterator[Olay]:
        if not istek.mesajlar or istek.mesajlar[-1].rol != "kullanici":
            raise SaglayiciHatasi("Son mesaj kullanıcı mesajı olmalı.")
        async with self._kilit:
            self.calisma_klasoru.mkdir(parents=True, exist_ok=True)
            self._sistem_dosyasi.write_text(istek.sistem or ".", encoding="utf-8")
            argumanlar, ortam, klasor = self._hazirla(istek)
            try:
                surec = self._surec = await asyncio.create_subprocess_exec(
                    *self.komut, *argumanlar, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE, cwd=klasor, env=ortam, limit=SATIR_SINIRI,
                    **platform.agac_icin())
            except OSError as e:
                raise YapilandirmaHatasi(f"{self.PROGRAM} süreci başlatılamadı: {e}") from e
            tur = Tur()
            hatalar = asyncio.create_task(self._stderr_oku(surec, tur))
            yazma = asyncio.create_task(_yaz(surec, self._girdi(_dokum(list(istek.mesajlar)))))
            try:
                async for satir in self._satirlar(surec, tur):
                    for olay in self._cevir(satir, tur):
                        yield olay
                    if tur.bitti:
                        break
                if tur.bitti and tur.hata:  # ör. kilit dosyası yüklenmedi: cevap gelse de geçerli sayılmaz
                    raise tur.hata
                if not tur.bitti:
                    await asyncio.wait((hatalar,), timeout=1)  # stderr'in son satırları toplansın
                    raise tur.hata or self._hata(" | ".join(tur.stderr) or "program cevap vermeden kapandı")
                if not tur.metin.strip():
                    raise SaglayiciHatasi(f"{self.PROGRAM} boş cevap verdi.")
            finally:
                yazma.cancel()
                platform.agaci_sonlandir(surec)
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(surec.wait(), 10)
                hatalar.cancel()
                self._surec = None
            self.son_kullanim = tur.adimlar[-1].kullanim if tur.adimlar else tur.kullanim
            yield Bitti(tur.metin, f"{self.ad}:{tur.model or self.model}", tur.kullanim, tur.durdurma,
                        tuple(tur.adimlar), tur.maliyet)

    async def _satirlar(self, surec: asyncio.subprocess.Process, tur: "Tur") -> AsyncIterator[dict[str, Any]]:
        bitis = time.monotonic() + self.tur_azami_sure
        limit = asyncio.create_task(tur.dur.wait())
        try:
            while True:
                okuma = asyncio.create_task(surec.stdout.readline())
                await asyncio.wait((okuma, limit), timeout=max(0.01, bitis - time.monotonic()),
                                   return_when=asyncio.FIRST_COMPLETED)
                if not okuma.done():
                    okuma.cancel()
                    if tur.hata:  # program sınırda sessizce yeniden dener; beklenmez
                        raise tur.hata
                    raise SaglayiciHatasi(f"{self.PROGRAM} cevabı {self.tur_azami_sure:.0f} sn içinde bitmedi; süreç "
                                          f"durduruldu ({self.ad}.tur_azami_sure).")
                if not (ham := okuma.result()):
                    return
                try:
                    satir = json.loads(ham)
                except ValueError:
                    continue  # programın bildirimi
                if isinstance(satir, dict):
                    yield satir
        finally:
            limit.cancel()

    async def _stderr_oku(self, surec: asyncio.subprocess.Process, tur: "Tur") -> None:
        with contextlib.suppress(OSError, ValueError):
            while ham := await surec.stderr.readline():
                if not (metin := temizle(ham.decode("utf-8", "replace"), 8000)):  # kesik satırda hata tanınmaz
                    continue
                tur.stderr.append(metin[:300])
                if tur.hata is None and (hata := self._uyari(metin)):
                    tur.hata = hata
                    tur.dur.set()

    def _hata(self, metin: str) -> SaglayiciHatasi:
        metin = temizle(metin)
        if limit_mi(metin):
            return LimitHatasi(f"{self.PROGRAM} limiti: {metin}")
        return SaglayiciHatasi(f"{self.PROGRAM} hata döndürdü: {metin}")

    async def kapat(self) -> None:
        if self._surec is not None:
            platform.agaci_sonlandir(self._surec)
        with contextlib.suppress(OSError):
            for dosya in self.calisma_klasoru.glob(f"*_{self._ek}.*"):
                dosya.unlink(missing_ok=True)

    def durum(self) -> dict[str, Any]:
        d: dict[str, Any] = {"saglayici": self.ad, "model": self.model}
        if self.son_kullanim:
            d["baglam_token"] = self.son_kullanim.baglam
        return d


def dosyaya_yaz(yol: Path, metin: str) -> None:
    """Kilit/ayar dosyası: aynıysa dokunmaz, değilse tek hamlede değiştirir (o an okuyan süreç yarım dosya görmesin)."""
    with contextlib.suppress(OSError, UnicodeDecodeError):
        if yol.read_text(encoding="utf-8") == metin:
            return
    yol.parent.mkdir(parents=True, exist_ok=True)
    gecici = yol.with_name(f"{yol.name}.{os.getpid()}.tmp")
    gecici.write_text(metin, encoding="utf-8")
    os.replace(gecici, yol)


class Tur:
    """Süren cevabın durumu."""

    def __init__(self) -> None:
        self.metin = ""
        self.model = ""
        self.bitti = False
        self.durdurma = "bitti"
        self.kullanim = Kullanim()
        self.adimlar: list = []
        self.adim_araclari: list[str] = []
        self.arac_adlari: dict[str, str] = {}  # çağrı kimliği → araç
        self.maliyet: float | None = None
        self.hata: SaglayiciHatasi | None = None
        self.dur = asyncio.Event()
        self.stderr: deque[str] = deque(maxlen=8)


async def _yaz(surec: asyncio.subprocess.Process, metin: str) -> None:
    with contextlib.suppress(OSError, RuntimeError):
        surec.stdin.write(metin.encode("utf-8", "replace"))
        await surec.stdin.drain()
        surec.stdin.close()
