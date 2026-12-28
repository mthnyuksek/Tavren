"""Office belgeleri (docx/xlsx/xlsm) için ortak güvenlik denetimi (v0.23, Word ve Excel modları).

Belgeler güvenilmeyen girdidir. Ayrıştırıcıya (openpyxl / python-docx) vermeden önce:
- Yol dosya araçlarının okuma politikasından geçer (`Politika.coz`: yalnızca izinli klasörler, Sistem/Ayarlar asla).
- Uzantı beklenenlerden biri olmalı; eski ikili biçimler (.doc/.xls) açıkça reddedilir.
- Dosya boyutu sınırı (`azami_mb`).
- Zip denetimi: imza, kayıt sayısı, açılmış toplam boyut (`azami_acik_mb`; zip bombası). Python'un zipfile'ı bir kaydı
  bildirilen `file_size`dan fazla açmaz, bu yüzden bildirilen boyutların toplamı gerçek üst sınırdır.
- XML kayıtlarında DOCTYPE/ENTITY yasak (Office dosyaları DTD kullanmaz; "billion laughs" ve XXE'yi ayrıştırıcıdan
  bağımsız keser).
Makro çalıştırılmaz: .xlsm yalnızca hücre verisi olarak okunur (VBA kodu yüklenmez).
"""

from __future__ import annotations

import zipfile
from pathlib import Path

from tavren.araclar.dosya_araclari import Politika
from tavren.araclar.kayit import AracBaglami, AracHatasi

AZAMI_ZIP_KAYDI = 5000
_XML_BASI = 4096
_ESKI_BICIMLER = {".doc": ".docx", ".xls": ".xlsx", ".dot": ".docx", ".xlt": ".xlsx"}


def _xml_dtd_var(bas: bytes) -> bool:
    if bas.startswith((b"\xff\xfe", b"\xfe\xff")):
        bas = bas.decode("utf-16", errors="ignore").encode("utf-8", errors="ignore")
    bas = bas.upper()
    return b"<!DOCTYPE" in bas or b"<!ENTITY" in bas


def zip_denetle(p: Path, azami_acik_mb: int) -> None:
    """Zip yapısını açmadan denetler; sorun varsa AracHatasi."""
    try:
        with zipfile.ZipFile(p) as z:
            kayitlar = z.infolist()
            if len(kayitlar) > AZAMI_ZIP_KAYDI:
                raise AracHatasi(f"Belge çok fazla parça içeriyor ({len(kayitlar)}); güvenlik için açılmadı.")
            toplam = sum(k.file_size for k in kayitlar)
            if toplam > azami_acik_mb * 1024 * 1024:
                raise AracHatasi(f"Belge açılınca çok büyük ({toplam / 1048576:.0f} MB, en fazla {azami_acik_mb} MB); "
                                 "güvenlik için açılmadı (zip bombası olabilir).")
            for k in kayitlar:
                if k.flag_bits & 0x1:
                    raise AracHatasi("Belge şifreli; şifresiz açılamıyor.")
                if k.filename.lower().endswith((".xml", ".rels", ".vml")):
                    with z.open(k) as f:
                        if _xml_dtd_var(f.read(_XML_BASI)):
                            raise AracHatasi("Belgede izin verilmeyen XML yapısı (DOCTYPE/ENTITY) var; güvenlik için açılmadı.")
    except zipfile.BadZipFile as e:
        raise AracHatasi("Dosya geçerli bir Office belgesi değil (zip yapısı bozuk). Parola korumalı belgeler de "
                         "böyle görünür; şifresiz kaydedilmesi gerekir.") from e
    except (OSError, RuntimeError, NotImplementedError) as e:
        raise AracHatasi(f"Belge açılamadı: {e}") from e


def belge_yolu(b: AracBaglami, yol: str | None, uzantilar: tuple[str, ...], ayar_onek: str) -> tuple[Politika, Path]:
    """Okuma politikası + uzantı + boyut + zip denetimi. `ayar_onek` ör. "mod_excel" (azami_mb, azami_acik_mb)."""
    pol = Politika(b)
    p = pol.coz(yol)
    if not p.is_file():
        raise AracHatasi(f"Dosya yok: {pol.gorunen(p)}")
    uzanti = p.suffix.lower()
    if uzanti in _ESKI_BICIMLER:
        raise AracHatasi(f"Eski {uzanti} biçimi desteklenmiyor; kullanıcı dosyayı {_ESKI_BICIMLER[uzanti]} olarak "
                         "kaydedip yeniden verebilir.")
    if uzanti not in uzantilar:
        raise AracHatasi(f"Bu araç yalnızca {', '.join(uzantilar)} okur ({p.suffix or 'uzantısız'} verildi).")
    dosya_denetle(b, p, ayar_onek)
    return pol, p


def dosya_denetle(b: AracBaglami, p: Path, ayar_onek: str) -> None:
    """Var olan belgede boyut + PK imzası + zip denetimi (okuma ve yazma araçları ortak)."""
    a = b.ayarlar()
    azami_mb = int(a.al(f"{ayar_onek}.azami_mb"))
    boyut = p.stat().st_size
    if boyut > azami_mb * 1024 * 1024:
        raise AracHatasi(f"Dosya çok büyük ({boyut / 1048576:.1f} MB, en fazla {azami_mb} MB; mod ayarından değişir).")
    with p.open("rb") as f:
        if f.read(4) != b"PK\x03\x04":
            raise AracHatasi("Dosyanın içeriği uzantısıyla uyuşmuyor (Office belgesi değil ya da parola korumalı).")
    zip_denetle(p, int(a.al(f"{ayar_onek}.azami_acik_mb")))


def kirp(metin: str, azami: int) -> str:
    metin = " ".join(str(metin).split())
    return metin if len(metin) <= azami else metin[:azami - 1] + "…"
