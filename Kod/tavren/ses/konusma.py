"""Konuşma: yazı -> ses (Ogg/Opus).

Motor `ses.konusma_motoru`: "piper" (varsayılan: Asistan'nın kendi eğitilmiş sesi). EMA Lightning modu v0.19.3'te
kaldırıldı; eski kasalarda kalan "otomatik"/"ema" değeri Piper sayılır. Piper ses modelleri kasadaki `Sesler/` klasöründe ya da
ortak ses klasöründe durur (`<ad>.onnx` + `<ad>.onnx.json`); hangisi `ses.konusma_sesi` ayarında (boşsa ilk bulunan).
Asistan'nın kendi tasarlanmış sesi de buraya bir Piper modeli olarak konur.
Çağrılar bloklayıcıdır; asenkron koddan `asyncio.to_thread` ile çağır.
"""

from __future__ import annotations

import importlib.util
import logging
import re
import threading
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from tavren.ses import donustur

if TYPE_CHECKING:
    from tavren.cekirdek.ayarlar import Ayarlar
    from tavren.cekirdek.kasa import Kasa

log = logging.getLogger(__name__)


class KonusmaHatasi(Exception):
    pass


class Seslendirici(Protocol):
    def seslendir(self, metin: str, hiz: float) -> tuple[bytes, int]:
        """16 bit mono PCM ve örnek hızı."""
        ...


_KAYIT: dict[str, Callable[..., Seslendirici]] = {}
_KUTUPHANE: dict[str, str] = {}
_DOSYASIZ: set[str] = set()  # ses dosyası istemeyen motorlar (yerleşik tek sesli bir motor için)
_ORNEKLER: dict[tuple, Seslendirici] = {}
_KILIT = threading.Lock()


def kaydet(ad: str, kutuphane: str | None = None, dosyasiz: bool = False):
    def sar(fn):
        _KAYIT[ad] = fn
        if kutuphane:
            _KUTUPHANE[ad] = kutuphane
        if dosyasiz:
            _DOSYASIZ.add(ad)
        return fn
    return sar


ESKI_MOTORLAR = ("otomatik", "ema")  # v0.19.3'te kaldırılan EMA modundan kalan değerler -> piper


def motor(ayarlar: "Ayarlar") -> str:
    """Kullanılacak motor."""
    secim = ayarlar.al("ses.konusma_motoru")
    return "piper" if secim in ESKI_MOTORLAR else secim


def ortak_sesler_klasoru() -> Path:
    """Bilgisayardaki tüm kasaların paylaştığı ses klasörü (misafir kasası ayrıca ses kurmadan konuşabilsin)."""
    from tavren.cekirdek.platform import ortak_klasor
    return ortak_klasor() / "Sesler"


def _klasordeki(klasor: Path) -> list[Path]:
    if not klasor.is_dir():
        return []
    return sorted(p for p in klasor.glob("*.onnx") if p.with_name(p.name + ".json").is_file())


def sesler(kasa: "Kasa") -> list[Path]:
    """Kullanılabilir ses modelleri: önce kasanın Sesler/ klasörü, sonra ortak klasör (aynı adda kasadaki geçerli)."""
    liste = _klasordeki(kasa.sesler)
    adlar = {p.stem for p in liste}
    return liste + [p for p in _klasordeki(ortak_sesler_klasoru()) if p.stem not in adlar]


def paylas(kasa: "Kasa", ad: str) -> Path:
    """Kasadaki bir sesi ortak klasöre kopyalar (bu bilgisayardaki diğer kasalar da kullanır)."""
    import shutil
    kaynak = next((p for p in _klasordeki(kasa.sesler) if p.stem == ad.removesuffix(".onnx")), None)
    if kaynak is None:
        raise KonusmaHatasi(f"'{ad}' sesi bu kasanın Sesler/ klasöründe yok")
    hedef = ortak_sesler_klasoru()
    hedef.mkdir(parents=True, exist_ok=True)
    for dosya in (kaynak, kaynak.with_name(kaynak.name + ".json")):
        shutil.copy2(dosya, hedef / dosya.name)
    return hedef / kaynak.name


def secili_ses(kasa: "Kasa", ayarlar: "Ayarlar") -> Path | None:
    ad = ayarlar.al("ses.konusma_sesi").strip()
    liste = sesler(kasa)
    if ad:
        return next((p for p in liste if p.stem == ad.removesuffix(".onnx")), None)
    return liste[0] if liste else None


def eksik(kasa: "Kasa", ayarlar: "Ayarlar") -> str | None:
    """Konuşma kullanılamıyorsa nedeni; kullanılabiliyorsa None."""
    if not ayarlar.al("ses.konusma"):
        return "sesli cevap kapalı (ayar: ses.konusma)"
    secili = motor(ayarlar)
    if secili not in _KAYIT:
        return f"bilinmeyen ses motoru: {secili}"
    motor_adi = secili
    modul = _KUTUPHANE.get(motor_adi)
    if modul and importlib.util.find_spec(modul) is None:
        return "ses kütüphanesi kurulu değil (Kod klasöründe: .venv\\Scripts\\pip install -e .[ses])"
    if importlib.util.find_spec("av") is None:
        return "ses dönüştürücü (PyAV) kurulu değil (pip install -e .[ses])"
    if motor_adi not in _DOSYASIZ and secili_ses(kasa, ayarlar) is None:
        ad = ayarlar.al("ses.konusma_sesi").strip()
        return (f"'{ad}' sesi ne kasanın Sesler/ klasöründe ne ortak ses klasöründe var" if ad
                else "ses modeli yok (asistan ses kur ile hazır ses indirilebilir; başka kasadaki ses "
                     "asistan ses paylas ile ortak klasöre konabilir)")
    return None


_KOD_BLOGU = re.compile(r"```.*?```", re.S)
_BAGLANTI = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_URL = re.compile(r"https?://\S+")


def temizle(metin: str) -> str:
    """Seslendirmeden önce Markdown işaretlerini at (yıldız, diyez okunmasın)."""
    metin = _KOD_BLOGU.sub(" ", metin)
    metin = _BAGLANTI.sub(r"\1", metin)
    metin = _URL.sub("bağlantı", metin)
    metin = re.sub(r"^\s{0,3}(#{1,6}|[-*+]|\d+[.)])\s+", "", metin, flags=re.M)
    metin = re.sub(r"[*_`~>|]", "", metin)
    return re.sub(r"[ \t]+", " ", metin).strip()


def seslendirici(kasa: "Kasa", ayarlar: "Ayarlar") -> Seslendirici:
    if (neden := eksik(kasa, ayarlar)) is not None:
        raise KonusmaHatasi(neden)
    secili = motor(ayarlar)
    yol = None if secili in _DOSYASIZ else secili_ses(kasa, ayarlar)
    anahtar = (secili, str(yol), yol.stat().st_mtime if yol else 0)
    with _KILIT:
        if anahtar not in _ORNEKLER:
            _ORNEKLER[anahtar] = _KAYIT[secili](yol)
        return _ORNEKLER[anahtar]


def seslendir(kasa: "Kasa", ayarlar: "Ayarlar", metin: str) -> tuple[bytes, float]:
    """Bloklayıcı. Ogg/Opus baytları ve süre (sn)."""
    metin = temizle(metin)
    if not metin:
        raise KonusmaHatasi("seslendirilecek metin boş")
    s = seslendirici(kasa, ayarlar)
    try:
        pcm, hiz = s.seslendir(metin, ayarlar.al("ses.konusma_hizi"))
        return donustur.ogg_opus(pcm, hiz), len(pcm) / 2 / hiz
    except Exception as e:
        log.exception("Seslendirme başarısız")
        raise KonusmaHatasi(f"ses üretilemedi: {e.__class__.__name__}: {e}") from e


@kaydet("piper", "piper")
class Piper:
    def __init__(self, yol: Path):
        from piper import PiperVoice
        log.info("Piper sesi yükleniyor: %s", yol.name)
        self.ses = PiperVoice.load(yol)

    def seslendir(self, metin: str, hiz: float) -> tuple[bytes, int]:
        from piper import SynthesisConfig
        ayar = SynthesisConfig(length_scale=1 / max(hiz, 0.1))
        pcm = b"".join(p.audio_int16_bytes for p in self.ses.synthesize(metin, syn_config=ayar))
        return pcm, self.ses.config.sample_rate


def bilgi(kasa: "Kasa", ayarlar: "Ayarlar") -> dict[str, Any]:
    neden = eksik(kasa, ayarlar)
    m = motor(ayarlar)
    secili = None if m in _DOSYASIZ else secili_ses(kasa, ayarlar)
    ses = m if m in _DOSYASIZ else (secili.stem if secili else None)
    return {"hazir": neden is None, "neden": neden, "motor": m, "secim": ayarlar.al("ses.konusma_motoru"),
            "ses": ses, "sesler": [p.stem for p in sesler(kasa)]}
