"""Kasayı sıfırlama (v0.13.1): önce tam yedek, sonra bağlantı ayarları dışında her şey ilk hâline.

Silinen: sohbet (mesajlar, bölümler, özetler, olgular, etiketler), işlem günlüğü, görevler, token kayıtları, skill
geçmişi; `Alan/`, `Asistan_Alani/`, `Ekler/` içerikleri; asistanın modları (`Sistem/Modlar/`); masa oyunları ve oyun
sohbetleri (`Sistem/Mod_Verisi/masa_oyunlari/`); kişilik, profil
fotoğrafı ve bağlantı dışı ayarlar.
Korunan: kasa kimliği (`kasa.toml`), kısıtlı mod (`kisitlama.toml`), panel/Telegram/bildirim ayarları (port, tünel
portu...), panel şifresi ve oturumları (`Sistem/erisim.json`), Telegram eşleştirmesi, Web Push anahtarı ve
abonelikleri, `Sesler/`, `Sistem/Yedekler/` ve `Sistem/Loglar/`.

Yedek: `Sistem/Yedekler/sifirlama_<zaman>.zip` (yedekler ve loglar hariç kasanın tamamı; veritabanı tutarlı
kopyayla). Yedek alınamazsa hiçbir şey silinmez. Çalışan Claude süreçleri önceden kapatılmalı (panel bunu yapar).
"""

from __future__ import annotations

import logging
import shutil
import sqlite3
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from tavren.cekirdek.ayarlar import Ayarlar
from tavren.depolama import veritabani

if TYPE_CHECKING:
    from tavren.cekirdek.kasa import Kasa

log = logging.getLogger(__name__)

KORUNAN_AYARLAR = ("panel.", "telegram.", "bildirim.", "arayuz.")
# Çocuktan ebeveyne (yabancı anahtarlar). bildirim_abonelikleri korunur (telefon bildirimleri kopmasın).
SILINEN_TABLOLAR = ("bolum_etiketleri", "etiket_adlari", "etiketler", "olgular", "uzun_ozetler", "mesajlar",
                    "bolumler", "islemler", "gorevler", "skill_degisiklikleri", "token_kullanimi",
                    "favoriler")
_YEDEK_DISI = ("Yedekler", "Loglar")  # Sistem/ altında yedeğe girmeyenler


class SifirlamaHatasi(Exception):
    pass


def yedek_al(kasa: "Kasa", zaman: datetime) -> Path:
    """Kasanın tamamını (yedekler/loglar hariç) zip'e koyar; veritabanı sqlite yedek API'siyle tutarlı kopyalanır."""
    kasa.yedekler.mkdir(parents=True, exist_ok=True)
    hedef = kasa.yedekler / f"sifirlama_{zaman:%Y%m%d_%H%M%S}.zip"
    gecici = hedef.with_suffix(".zip.yaziliyor")
    db = kasa.veritabani_yolu.resolve()
    atlanan = {db, db.with_name(db.name + "-wal"), db.with_name(db.name + "-shm")}
    try:
        with zipfile.ZipFile(gecici, "w", zipfile.ZIP_DEFLATED) as z:
            for yol in sorted(kasa.kok.rglob("*")):
                goreli = yol.relative_to(kasa.kok)
                if goreli.parts[:1] == ("Sistem",) and goreli.parts[1:2] and goreli.parts[1] in _YEDEK_DISI:
                    continue
                if yol.is_file() and yol.resolve() not in atlanan:
                    z.write(yol, goreli.as_posix())
            if db.is_file():
                with tempfile.TemporaryDirectory() as td:
                    kopya = Path(td) / db.name
                    kaynak, k = sqlite3.connect(db), sqlite3.connect(kopya)
                    try:
                        kaynak.backup(k)
                    finally:
                        k.close()
                        kaynak.close()
                    z.write(kopya, db.relative_to(kasa.kok.resolve()).as_posix())
        gecici.replace(hedef)
    except (OSError, sqlite3.Error, zipfile.BadZipFile) as e:
        gecici.unlink(missing_ok=True)
        raise SifirlamaHatasi(f"Yedek alınamadı, hiçbir şey silinmedi: {e}") from e
    return hedef


def _icini_bosalt(klasor: Path, hatalar: list[str]) -> None:
    if not klasor.is_dir():
        return
    for oge in klasor.iterdir():
        try:
            if oge.is_dir() and not oge.is_symlink():
                shutil.rmtree(oge)
            else:
                oge.unlink()
        except OSError as e:
            hatalar.append(f"{oge}: {e}")


def sifirla(kasa: "Kasa", zaman: datetime | None = None) -> dict:
    """Yedek alır, sonra sıfırlar. {"yedek": yol, "hatalar": [silinemeyenler]} döndürür."""
    zaman = zaman or datetime.now()
    yedek = yedek_al(kasa, zaman)
    log.warning("Kasa sıfırlanıyor: %s (yedek: %s)", kasa.kok, yedek)
    hatalar: list[str] = []

    db = veritabani.ac(kasa.veritabani_yolu)  # kendi bağlantısı: çağıran başka iş parçacığında olabilir
    try:
        with db:
            for tablo in SILINEN_TABLOLAR:
                db.execute(f"DELETE FROM {tablo}")  # noqa: S608 - sabit liste
            db.execute("DELETE FROM mesajlar_fts")  # tetikleyici zaten siler; arta kalan olmasın
        try:
            db.execute("VACUUM")  # silinen sohbet dosyada kalmasın; başka bağlantı meşgulse atlanır
        except sqlite3.OperationalError as e:
            log.info("VACUUM atlandı: %s", e)
    finally:
        db.close()

    ayarlar = Ayarlar(kasa)
    korunan = {a: d for a, d in ayarlar._degisenler.items() if a.startswith(KORUNAN_AYARLAR)}
    for oge in kasa.ayarlar.iterdir() if kasa.ayarlar.is_dir() else []:
        if oge.name not in (Ayarlar.DOSYA_ADI, "BENIOKU.md"):
            try:
                shutil.rmtree(oge) if oge.is_dir() else oge.unlink()
            except OSError as e:
                hatalar.append(f"{oge}: {e}")
    ayarlar._degisenler = korunan
    ayarlar._yaz()

    for klasor in (kasa.alan, kasa.asistan_alani, kasa.ekler, kasa.sistem / "Modlar", kasa.sistem / "claude_cli", kasa.sistem / "codex_cli",
                   kasa.sistem / "gemini_cli", kasa.sistem / "opencode",
                   kasa.sistem / "Mod_Verisi" / "masa_oyunlari"):  # oyun sohbetleri de konuşma
        _icini_bosalt(klasor, hatalar)
    kasa.eksikleri_tamamla()
    if hatalar:
        log.warning("Sıfırlamada silinemeyenler: %s", hatalar)
    return {"yedek": str(yedek), "hatalar": hatalar}
