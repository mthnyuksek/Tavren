"""Kasanın web oturumlarını sunucu tarafında geçersiz kılma: tek kapı tarafı (mod oturum_guvenligi).

`<kapı klasörü>/oturumlar.json`'dan yalnızca BU kasaya bağlı hesapların oturumları silinir; çalışan kapı dosyayı
değişiklik zamanından yeniden okur (kapıyı yeniden başlatmak gerekmez). Doğrudan panel oturumlarını panel süreci kendi
`Erisim` nesnesiyle kapatır (api.py). Hangi cihazdan yazıldığı izlenmediği için hepsi kapatılır.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from pathlib import Path

from tavren.kapi import hesaplar as kapi_hesaplari
from tavren.kapi.ayarlar import KapiAyarlari, varsayilan_klasor

log = logging.getLogger(__name__)

DENEME = 5
BEKLEME_SANIYE = 0.3


@dataclass(frozen=True)
class KapiSonucu:
    kullanicilar: tuple[str, ...] = ()
    oturum: int = 0
    sorun: str | None = None   # kasa kapıya bağlı görünüyor ama oturumlarına ulaşılamadı


def _kapi(kok: Path, klasor: Path | None) -> tuple[kapi_hesaplari.Hesaplar | None, tuple[str, ...], str | None]:
    """(hesaplar, bu kasanın kullanıcıları, sorun). Kasa kapıya hiç bağlanmamışsa (None, (), None)."""
    klasor = Path(klasor) if klasor else varsayilan_klasor()
    bagli = (Path(kok) / "Sistem" / kapi_hesaplari.KAPI_DOSYASI).is_file()
    sorun = f"Bu kasa tek kapıya bağlı görünüyor ama {klasor} içinde bu kasanın hesabı bulunamadı."
    if not (klasor / "hesaplar.json").is_file():
        return None, (), sorun if bagli else None
    h = kapi_hesaplari.Hesaplar(klasor, KapiAyarlari(klasor))
    adlar = h.kasa_kullanicilari(kok)
    return h, adlar, sorun if bagli and not adlar else None


def kapi_durumu(kok: Path, klasor: Path | None = None) -> KapiSonucu:
    """Kapatmadan sayar."""
    try:
        h, adlar, sorun = _kapi(kok, klasor)
        return KapiSonucu(adlar, h.oturum_sayisi(adlar) if h else 0, sorun)
    except Exception as e:
        log.exception("Kapı oturumları okunamadı")
        return KapiSonucu(sorun=f"Kapı oturumları okunamadı: {e}")


def kapi_oturumlarini_kapat(kok: Path, klasor: Path | None = None) -> KapiSonucu:
    """Bu kasanın kapı kullanıcılarının, şu ana kadar açılmış tüm oturumlarını siler. Kapı aynı dosyaya "son görülme"
    yazarken silineni geri getirebileceği için silinecek bir şey kalmayana kadar yeniden denetler. Hata yükseltmez."""
    once = time.time()
    adlar: tuple[str, ...] = ()
    toplam, hata = 0, None
    for _ in range(DENEME):
        try:
            h, adlar, sorun = _kapi(kok, klasor)
            if h is None or not adlar:
                return KapiSonucu(adlar, toplam, sorun)
            silinen = h.oturumlari_kapat_once(adlar, once)
            if not silinen:
                return KapiSonucu(adlar, toplam)
            toplam = max(toplam, silinen)
        except Exception as e:  # dosya o an kilitli olabilir (Windows): yeniden dene
            hata = e
            log.warning("Kapı oturumları kapatılamadı, yeniden denenecek: %s", e)
        time.sleep(BEKLEME_SANIYE)
    return KapiSonucu(adlar, toplam,
                      "Kapı oturumlarının kapandığı doğrulanamadı" + (f" ({hata})." if hata else "."))
