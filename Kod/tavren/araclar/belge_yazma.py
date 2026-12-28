"""Office belgelerine yazma için ortak akış (v0.24, Excel ve Word modları).

- Yol `dosya_yaz` ile aynı yazma politikasından geçer (`Politika.coz(yazma=True)`: Asistan_Alani +
  `dosyalar.yazma_klasorleri`; kısıtlı modda dış klasörler kilitli; Sistem/Ayarlar/Skiller asla). İzin ve onay
  araç tanımındaki `izinler.dosya_yaz` ile (dosya_yaz ile aynı).
- Var olan belge değiştirilmeden önce okuma araçlarının güvenlik denetiminden geçer (boyut, zip bombası, DTD) ve
  her zaman (Asistan_Alani içinde de) `Sistem/Yedekler/dosyalar/`e yedeklenir.
- Dosya açık/kilitliyse (Office kilit dosyası `~$ad`, LibreOffice `.~lock.ad#`, ya da Windows paylaşım kilidi)
  anlaşılır hata verilir.
- Kayıt atomiktir: aynı klasörde geçici dosyaya yazılır, kütüphaneyle yeniden açılıp doğrulanır, sonra yerine
  konur. Doğrulama ya da yer değiştirme başarısızsa asıl dosyaya dokunulmaz.
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable
from pathlib import Path

from tavren.araclar.belge_guvenligi import dosya_denetle
from tavren.araclar.dosya_araclari import Politika
from tavren.araclar.kayit import AracBaglami, AracHatasi


def _kilit_mesaji(pol: Politika, p: Path) -> str:
    return (f"{pol.gorunen(p)} şu an başka bir programda açık görünüyor (Excel/Word/LibreOffice). Kullanıcı dosyayı "
            "kapatıp yeniden denemeli; açıkken yazarsam değişiklik ya da onun kaydettikleri kaybolur.")


def kilit_denetle(pol: Politika, p: Path) -> None:
    adaylar = {f"~${p.name}", f"~${p.name[2:]}", f".~lock.{p.name}#"}
    if any((p.parent / ad).exists() for ad in adaylar):
        raise AracHatasi(_kilit_mesaji(pol, p))
    try:
        with p.open("r+b"):
            pass
    except PermissionError as e:
        raise AracHatasi(_kilit_mesaji(pol, p)) from e
    except OSError as e:
        raise AracHatasi(f"Dosya yazmak için açılamadı: {e}") from e


def hedef_coz(b: AracBaglami, yol: str | None, uzantilar: tuple[str, ...], ayar_onek: str,
              yeni: bool) -> tuple[Politika, Path]:
    """Yazma politikası + uzantı. yeni=True: dosya olmamalı; yeni=False: olmalı, güvenlik + kilit denetimi."""
    pol = Politika(b)
    p = pol.coz(yol, yazma=True)
    if p.suffix.lower() not in uzantilar:
        raise AracHatasi(f"Bu araç yalnızca {', '.join(uzantilar)} yazar ({p.suffix or 'uzantısız'} verildi).")
    if yeni:
        if p.exists():
            raise AracHatasi(f"{pol.gorunen(p)} zaten var; üzerine yeni dosya yazmam. Var olanı değiştirmek için "
                             "yazma aracını kullan ya da başka ad ver.")
        return pol, p
    if not p.is_file():
        raise AracHatasi(f"Dosya yok: {pol.gorunen(p)} (yeni dosya için oluşturma aracını kullan).")
    dosya_denetle(b, p, ayar_onek)
    kilit_denetle(pol, p)
    return pol, p


def yedekle(b: AracBaglami, pol: Politika, p: Path) -> Path:
    pol.yedek.mkdir(parents=True, exist_ok=True)
    hedef = pol.yedek / f"{b.saat().astimezone():%Y%m%d_%H%M%S}_{p.name}"
    sira = 1
    while hedef.exists():
        hedef = pol.yedek / f"{b.saat().astimezone():%Y%m%d_%H%M%S}_{sira}_{p.name}"
        sira += 1
    shutil.copy2(p, hedef)
    return hedef


def kaydet(pol: Politika, p: Path, yaz: Callable[[Path], None], dogrula: Callable[[Path], None]) -> None:
    """`yaz(gecici_yol)` belgeyi kaydeder, `dogrula(gecici_yol)` yeniden açıp denetler (hata = AracHatasi)."""
    p.parent.mkdir(parents=True, exist_ok=True)
    gecici = p.with_name(f".{p.stem}.asistan_yazim{p.suffix}")
    try:
        yaz(gecici)
        dogrula(gecici)
        try:
            os.replace(gecici, p)
        except PermissionError as e:
            raise AracHatasi(_kilit_mesaji(pol, p)) from e
    except AracHatasi:
        raise
    except Exception as e:  # kütüphane hatası: asıl dosya değişmedi
        raise AracHatasi(f"Belge kaydedilemedi ({e.__class__.__name__}: {e}); asıl dosya değişmedi.") from e
    finally:
        gecici.unlink(missing_ok=True)
