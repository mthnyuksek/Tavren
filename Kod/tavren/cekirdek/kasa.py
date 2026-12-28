"""Kasa: Asistan'nın bildiği her şeyin durduğu, kendi kendine yeten klasör.

Kod değişir, model değişir, makine değişir; kasa aynı kalır. Taşımak = klasörü kopyalamak.
"""

from __future__ import annotations

import contextlib
import json
import logging
import sqlite3
import tomllib
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from tavren.depolama import veritabani

# 2 — v0.11: Veyra_Alani/ → Asistan_Alani/ (eski Asistan yeni klasörü bilmediği için açmasın)
# 3 — v0.13.2: uygulamanın açtığı gereksiz Alan/Ikinci_Beyin, Asistan_Alani/Gunluk (boşsa) ve BENIOKU'lar kalktı
KASA_SURUMU = 3
KASA_DOSYASI = "kasa.toml"
ASISTAN_ALANI = "Asistan_Alani"
ESKI_ASISTAN_ALANI = "Veyra_Alani"  # v0.11 öncesi ad; açılışta taşınır

log = logging.getLogger(__name__)

# v0.13.2'ye kadar uygulamanın Alan/ ve asistan klasörüne yazdığı tanıtım dosyalarının başlıkları (temizlik için)
_ESKI_BENIOKU_BASLIKLARI = ("# Alan", "# Asistan Alanı", "# Asistan Alanı")

_AYARLAR_BENIOKU = """\
# Ayarlar

Burada yalnızca **varsayılandan farklı** olan ayarlar durur.
Bir dosyayı ya da içindeki bir satırı silmek o ayarı varsayılana döndürür.

- `kisilik.toml` — kişilik alanları (yalnızca değiştirdiklerin)
- `sistem_promptu.md` — varsa, varsayılan sistem promptu şablonunun yerine geçer
"""


class KasaHatasi(Exception):
    pass


@dataclass(frozen=True)
class Kasa:
    kok: Path
    ad: str
    kimlik: str
    surum: int
    olusturulma: str

    # --- yollar ---
    @property
    def alan(self) -> Path:
        return self.kok / "Alan"

    @property
    def asistan_alani(self) -> Path:
        yeni = self.kok / ASISTAN_ALANI
        eski = self.kok / ESKI_ASISTAN_ALANI
        if not yeni.exists() and eski.is_dir():  # taşıma yapılamadıysa (ör. içinde açık dosya) eski yerde devam
            return eski
        return yeni

    @property
    def ayarlar(self) -> Path:
        return self.kok / "Ayarlar"

    @property
    def ekler(self) -> Path:
        return self.kok / "Ekler"

    @property
    def sesler(self) -> Path:
        return self.kok / "Sesler"

    @property
    def sistem(self) -> Path:
        return self.kok / "Sistem"

    @property
    def veritabani_yolu(self) -> Path:
        return self.sistem / "asistan.db"

    @property
    def yedekler(self) -> Path:
        return self.sistem / "Yedekler"

    @property
    def loglar(self) -> Path:
        return self.sistem / "Loglar"

    # --- oluşturma / açma ---
    @classmethod
    def olustur(cls, yol: Path | str, ad: str | None = None) -> "Kasa":
        kok = Path(yol).expanduser().resolve()
        if kok.exists() and any(kok.iterdir()):
            raise KasaHatasi(f"Klasör boş değil, kasa oluşturulmadı: {kok}")

        kasa = cls(
            kok=kok,
            ad=ad or kok.name,
            kimlik=str(uuid.uuid4()),
            surum=KASA_SURUMU,
            olusturulma=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        )

        kasa.eksikleri_tamamla()
        veritabani.ac(kasa.veritabani_yolu).close()  # şemayı kurar
        # Yeni kurulumlar yeni arayüzle açılır. Şema varsayılanı bilerek "eski" kalır: eski kasalarda "eski" seçimi
        # dosyada hiç yazmaz (varsayılana eşit ayar saklanmaz), varsayılan değişseydi seçimleri ezilirdi.
        from tavren.cekirdek.ayarlar import Ayarlar
        Ayarlar(kasa).ayarla("arayuz.tasarim", "yeni")
        kasa._kasa_dosyasini_yaz()  # en son: yarım kalan kasa geçerli sayılmaz
        return kasa

    @classmethod
    def ac(cls, yol: Path | str) -> "Kasa":
        kok = Path(yol).expanduser().resolve()
        dosya = kok / KASA_DOSYASI
        if not dosya.is_file():
            raise KasaHatasi(f"Burada kasa yok ({KASA_DOSYASI} bulunamadı): {kok}")
        try:
            veri = tomllib.loads(dosya.read_text(encoding="utf-8"))["kasa"]
            kasa = cls(
                kok=kok,
                ad=veri["ad"],
                kimlik=veri["kimlik"],
                surum=int(veri["surum"]),
                olusturulma=veri["olusturulma"],
            )
        except (tomllib.TOMLDecodeError, KeyError, ValueError) as e:
            raise KasaHatasi(f"{dosya} bozuk: {e}") from e
        if kasa.surum > KASA_SURUMU:
            raise KasaHatasi(
                f"Kasa sürümü {kasa.surum}, bu Tavren en fazla {KASA_SURUMU} destekliyor. Tavren'i güncelle."
            )
        if kasa.surum < KASA_SURUMU:
            kasa = kasa._yukselt()
        kasa.eksikleri_tamamla()  # eski sürümde kurulmuş kasaya yeni klasörleri ekler
        return kasa

    def _yukselt(self) -> "Kasa":
        """Eski sürüm kasayı bugünkü düzene getirir; kasa dosyasındaki sürüm en son yazılır."""
        if self.surum < 2 and not self._asistan_alani_gocu():
            return self  # taşınamadı: sürüm yükseltilmez, bir sonraki açılışta yeniden denenir
        if self.surum < 3:
            self._varsayilan_kalintilari_temizle()
        yeni = Kasa(self.kok, self.ad, self.kimlik, KASA_SURUMU, self.olusturulma)
        yeni._kasa_dosyasini_yaz()
        return yeni

    def _asistan_alani_gocu(self) -> bool:
        """v0.11: Veyra_Alani/ → Asistan_Alani/. Önce veritabanı yedeklenir; skill dosyalarındaki eski yollar
        düzeltilir (bekleyen görev metinleri veritabanı göçü 9'da). Başarılıysa (ya da gerek yoksa) True."""
        eski, yeni = self.kok / ESKI_ASISTAN_ALANI, self.kok / ASISTAN_ALANI
        if not eski.is_dir():
            return True
        if yeni.exists():
            log.warning("Hem %s hem %s var; taşınmadı, elle birleştirilmeli.", eski, yeni)
            return False
        if self.veritabani_yolu.is_file():
            self.yedekler.mkdir(parents=True, exist_ok=True)
            hedef = self.yedekler / f"asistan_asistan_alani_gocu_{datetime.now():%Y-%m-%d_%H%M%S}.db"
            with sqlite3.connect(self.veritabani_yolu) as kaynak, sqlite3.connect(hedef) as yedek:
                kaynak.backup(yedek)
        try:
            eski.rename(yeni)
        except OSError as e:
            log.warning("%s taşınamadı (%s); eski adla devam ediliyor.", eski, e)
            return False
        self._eski_adi_duzelt(yeni)
        log.info("%s → %s taşındı.", eski.name, yeni.name)
        return True

    def _eski_adi_duzelt(self, klasor: Path) -> None:
        """Taşımadan sonra asistanın kendi metinlerinde (skill'ler, notlar, plan) ve etkin olgularda eski adı
        yenisiyle değiştirir (v0.14.3: önceden yalnızca Skiller/). Yedek klasörlerine ve arşive dokunulmaz."""
        for dosya in klasor.rglob("*"):
            goreli = dosya.relative_to(klasor).parts
            if (not dosya.is_file() or dosya.suffix.lower() not in (".md", ".txt")
                    or any(p.lower().startswith("yedek") or p.startswith(".") for p in goreli[:-1])):
                continue
            try:
                metin = dosya.read_text(encoding="utf-8")
                if ESKI_ASISTAN_ALANI in metin:
                    dosya.write_text(metin.replace(ESKI_ASISTAN_ALANI, ASISTAN_ALANI), encoding="utf-8")
            except (OSError, UnicodeDecodeError) as e:
                log.warning("%s düzeltilemedi: %s", dosya, e)
        if self.veritabani_yolu.is_file():
            try:
                with contextlib.closing(sqlite3.connect(self.veritabani_yolu)) as db, db:
                    db.execute("UPDATE olgular SET metin = replace(metin, ?, ?) WHERE metin LIKE ?",
                               (ESKI_ASISTAN_ALANI, ASISTAN_ALANI, f"%{ESKI_ASISTAN_ALANI}%"))
            except sqlite3.Error as e:
                log.warning("Olgulardaki eski klasör adı düzeltilemedi: %s", e)

    def _varsayilan_kalintilari_temizle(self) -> None:
        """v0.13.2 (kullanıcı isteği): eski sürümlerin açtığı Alan/Ikinci_Beyin ve asistan klasöründeki Gunluk/
        yalnızca BOŞSA, BENIOKU.md yalnızca uygulamanın yazdığı başlıkla başlıyorsa silinir. Kullanıcının
        koyduğu hiçbir şeye dokunulmaz."""
        for klasor in (self.alan / "Ikinci_Beyin", self.asistan_alani / "Gunluk"):
            try:
                if klasor.is_dir() and not any(klasor.iterdir()):
                    klasor.rmdir()
            except OSError as e:
                log.warning("%s silinemedi: %s", klasor, e)
        for dosya in (self.alan / "BENIOKU.md", self.asistan_alani / "BENIOKU.md"):
            try:
                if dosya.is_file() and dosya.stat().st_size < 2048:
                    ilk = dosya.read_text(encoding="utf-8").lstrip().splitlines()[:1]
                    if ilk and ilk[0].strip() in _ESKI_BENIOKU_BASLIKLARI:
                        dosya.unlink()
            except (OSError, UnicodeDecodeError) as e:
                log.warning("%s silinemedi: %s", dosya, e)

    def eksikleri_tamamla(self) -> None:
        """Standart klasörleri ve tanıtım dosyalarını, yoksa oluşturur. Var olana dokunmaz."""
        for klasor in (
            self.alan,
            self.asistan_alani / "Skiller",  # v0.10 skill hafızası (cekirdek/skiller.py)
            self.ayarlar,
            self.ekler,
            self.sesler,
            self.yedekler,
            self.loglar,
        ):
            klasor.mkdir(parents=True, exist_ok=True)
        for dosya, metin in (
            (self.ayarlar / "BENIOKU.md", _AYARLAR_BENIOKU),
        ):
            if not dosya.exists():
                dosya.write_text(metin, encoding="utf-8")

    def _kasa_dosyasini_yaz(self) -> None:
        # Basit değerler: JSON dize kaçışları TOML temel dizeleriyle uyumlu.
        metin = (
            "# Tavren kasası. Elle düzenleme.\n"
            "[kasa]\n"
            f"ad = {json.dumps(self.ad, ensure_ascii=False)}\n"
            f"kimlik = {json.dumps(self.kimlik)}\n"
            f"surum = {self.surum}\n"
            f"olusturulma = {json.dumps(self.olusturulma)}\n"
        )
        (self.kok / KASA_DOSYASI).write_text(metin, encoding="utf-8")
