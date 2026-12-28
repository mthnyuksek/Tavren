"""Hatırlatmalar ve zamanlanmış görevler (v0.9): kayıt, tekrar kuralı, zaman çözme.

İki tür var:
- `hatirlatma`: zamanı gelince metin olduğu gibi kullanıcıya gider (model çalışmaz, abonelik harcamaz).
  Metni Asistan kurarken kendi üslubuyla yazar.
- `gorev`: zamanı gelince metin, Asistan'ya "zamanlanmış görev" etiketli bir mesaj olarak verilir; Asistan
  araçlarını kullanarak yapar ve cevabı kullanıcıya gider (ör. "hava durumuna bak, kısaca söyle").

Kayıtlar kasadaki veritabanında (`gorevler` tablosu). Görevi Asistan'nın araçları (MCP süreci), panel ya da
CLI ekler; çalıştıran `cekirdek/zamanlayici.py`'dir (panel sürecinde). Zamanlar UTC saklanır, tekrar
kuralı yerel saatle hesaplanır.

Tekrar kuralları: "" (bir kez) · gunluk · haftaici · haftalik (ilk günün haftanın günü) ·
haftalik:pzt,car,cum · aylik (ilk günün ayın günü; kısa ayda son gün) · aralik:<dakika> (en az 5).
"""

from __future__ import annotations

import calendar
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta

from tavren.depolama.metin import normallestir
from tavren.hafiza.arsiv import zaman_metni

TURLER = ("hatirlatma", "gorev")
DURUMLAR = ("bekliyor", "bitti", "iptal", "kacirildi")
GUN_KISALTMALARI = ("pzt", "sal", "car", "per", "cum", "cmt", "paz")
_GUN_ESLER = {"cts": "cmt", "pts": "pzt", "pazartesi": "pzt", "sali": "sal", "carsamba": "car",
              "persembe": "per", "cuma": "cum", "cumartesi": "cmt", "pazar": "paz"}
_GUN_ADLARI = ("Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar")
_AYLAR = ("Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran",
          "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık")
EN_KISA_ARALIK = 5  # dakika
_SUTUNLAR = ("id, tur, metin, zaman, ilk_zaman, tekrar, durum, kaynak, olusturma, son_calisma, "
             "calisma_sayisi, son_hata, telegram")


class GorevHatasi(ValueError):
    """Kullanıcının/modelin düzeltebileceği hata (geçmiş zaman, bozuk tekrar...)."""


@dataclass(frozen=True)
class Gorev:
    id: int
    tur: str
    metin: str
    zaman: str               # bir sonraki çalışma (UTC ISO)
    ilk_zaman: str
    tekrar: str
    durum: str
    kaynak: str
    olusturma: str
    son_calisma: str | None
    calisma_sayisi: int
    son_hata: str | None
    telegram: bool = True    # v0.10.1: sonucu Telegram'a da gitsin mi (gorevler.telegram açıkken)

    @property
    def tekrar_metni(self) -> str:
        return tekrar_metni(self.tekrar)

    def sozluk(self) -> dict:
        from dataclasses import asdict
        return asdict(self) | {"zaman_metni": insan_zamani(self.zaman), "tekrar_metni": self.tekrar_metni}


# ---------------------------------------------------------------------- zaman yardımcıları
def yerel(iso: str) -> datetime:
    """UTC ISO -> yerel saat (tz'siz)."""
    return datetime.fromisoformat(iso).astimezone().replace(tzinfo=None)


def utc_iso(yerel_an: datetime) -> str:
    """Yerel (tz'siz) an -> UTC ISO."""
    return zaman_metni(yerel_an.astimezone())


def insan_zamani(iso: str) -> str:
    """'20 Kasım 2026 Perşembe 08:00'."""
    an = yerel(iso)
    return f"{an.day} {_AYLAR[an.month - 1]} {an.year} {_GUN_ADLARI[an.weekday()]} {an:%H:%M}"


def zaman_coz(metin: str) -> datetime:
    """'2026-11-20 08:00' (yerel; 'T' ve saniye de olur) -> yerel tz'siz an."""
    s = str(metin or "").strip().replace("T", " ")
    for bicim in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(s, bicim)
        except ValueError:
            pass
    try:  # saat dilimli ISO da kabul (yerel saate çevrilir)
        an = datetime.fromisoformat(s)
        return an.astimezone().replace(tzinfo=None) if an.tzinfo else an
    except ValueError:
        raise GorevHatasi(f"Zaman anlaşılamadı: {metin!r}. Biçim: YYYY-AA-GG SS:DD (yerel saat).") from None


# ---------------------------------------------------------------------- tekrar kuralı
def tekrar_coz(metin: str | None) -> str:
    """Tekrar kuralını doğrular ve tek biçime getirir. Bozuksa GorevHatasi."""
    s = normallestir(metin or "").replace(" ", "")
    if s in ("", "yok", "birkez", "tek"):
        return ""
    if s in ("gunluk", "hergun"):
        return "gunluk"
    if s in ("haftaici", "hafta_ici"):
        return "haftaici"
    if s in ("aylik", "herau"):
        return "aylik"
    if s == "haftalik":
        return "haftalik"
    if s.startswith("haftalik:"):
        gunler = []
        for g in s.split(":", 1)[1].split(","):
            g = _GUN_ESLER.get(g, g)
            if g not in GUN_KISALTMALARI:
                raise GorevHatasi(f"Bilinmeyen gün: {g!r}. Günler: {', '.join(GUN_KISALTMALARI)}")
            if g not in gunler:
                gunler.append(g)
        if not gunler:
            raise GorevHatasi("haftalik: sonrasına en az bir gün yaz (ör. haftalik:pzt,per).")
        gunler.sort(key=GUN_KISALTMALARI.index)
        return "haftalik:" + ",".join(gunler)
    if s.startswith("aralik:"):
        try:
            dk = int(s.split(":", 1)[1])
        except ValueError:
            raise GorevHatasi("aralik: sonrasına dakika yaz (ör. aralik:90).") from None
        if dk < EN_KISA_ARALIK:
            raise GorevHatasi(f"Tekrar aralığı en az {EN_KISA_ARALIK} dakika olmalı.")
        return f"aralik:{dk}"
    raise GorevHatasi(f"Bilinmeyen tekrar: {metin!r}. Seçenekler: (boş) / gunluk / haftaici / haftalik / "
                      "haftalik:pzt,car / aylik / aralik:<dakika>")


def tekrar_metni(tekrar: str) -> str:
    if not tekrar:
        return "bir kez"
    if tekrar == "gunluk":
        return "her gün"
    if tekrar == "haftaici":
        return "hafta içi her gün"
    if tekrar == "haftalik":
        return "her hafta"
    if tekrar == "aylik":
        return "her ay"
    if tekrar.startswith("haftalik:"):
        gunler = [_GUN_ADLARI[GUN_KISALTMALARI.index(g)] for g in tekrar.split(":", 1)[1].split(",")]
        return "her " + ", ".join(gunler)
    if tekrar.startswith("aralik:"):
        dk = int(tekrar.split(":", 1)[1])
        return f"her {dk // 60} saatte bir" if dk % 60 == 0 else f"her {dk} dakikada bir"
    return tekrar


def _gun_kumesi(tekrar: str, ilk: datetime) -> set[int]:
    if tekrar == "gunluk":
        return set(range(7))
    if tekrar == "haftaici":
        return {0, 1, 2, 3, 4}
    if tekrar == "haftalik":
        return {ilk.weekday()}
    return {GUN_KISALTMALARI.index(g) for g in tekrar.split(":", 1)[1].split(",")}


def sonraki(tekrar: str, ilk: datetime, onceki: datetime, simdi: datetime) -> datetime | None:
    """`onceki`den sonraki, `simdi`den sonra düşen ilk çalışma zamanı (yerel). Tekrarsızsa None.
    Kaçırılan aradaki tekrarlar atlanır."""
    if not tekrar:
        return None
    if tekrar.startswith("aralik:"):
        adim = timedelta(minutes=int(tekrar.split(":", 1)[1]))
        if onceki > simdi:
            return onceki + adim
        return onceki + adim * ((simdi - onceki) // adim + 1)
    if tekrar == "aylik":
        yil, ay = onceki.year, onceki.month
        for _ in range(1200):
            ay += 1
            if ay > 12:
                yil, ay = yil + 1, 1
            gun = min(ilk.day, calendar.monthrange(yil, ay)[1])
            aday = datetime(yil, ay, gun, ilk.hour, ilk.minute, ilk.second)
            if aday > simdi and aday > onceki:
                return aday
        return None
    gunler = _gun_kumesi(tekrar, ilk)
    aday = onceki
    for _ in range(3700):
        aday += timedelta(days=1)
        aday = aday.replace(hour=ilk.hour, minute=ilk.minute, second=ilk.second)
        if aday.weekday() in gunler and aday > simdi:
            return aday
    return None


def ilk_uygun(tekrar: str, istenen: datetime) -> datetime:
    """Haftalık/hafta içi kuralda istenen gün kurala uymuyorsa (ör. haftaici + cumartesi) ilk uygun güne kaydırır."""
    if tekrar in ("haftaici",) or tekrar.startswith("haftalik:"):
        gunler = _gun_kumesi(tekrar, istenen)
        for _ in range(8):
            if istenen.weekday() in gunler:
                return istenen
            istenen += timedelta(days=1)
    return istenen


# ---------------------------------------------------------------------- kayıt
class Gorevler:
    def __init__(self, db: sqlite3.Connection):
        self.db = db

    def _satir(self, s) -> Gorev:
        s = tuple(s)
        return Gorev(*s[:-1], bool(s[-1]))

    def ekle(self, tur: str, metin: str, zaman: datetime, simdi: datetime, tekrar: str = "",
             kaynak: str = "asistan", telegram: bool = True) -> Gorev:
        """`zaman` yerel (tz'siz); `simdi` gerçek an (tz'li). Geçmiş zaman (1 dk tolerans) reddedilir."""
        if tur not in TURLER:
            raise GorevHatasi(f"Tür '{tur}' olamaz: {' / '.join(TURLER)}")
        metin = str(metin or "").strip()
        if not metin:
            raise GorevHatasi("Metin boş olamaz.")
        tekrar = tekrar_coz(tekrar)
        simdi_yerel = simdi.astimezone().replace(tzinfo=None)
        zaman = ilk_uygun(tekrar, zaman.replace(microsecond=0))
        if zaman < simdi_yerel - timedelta(minutes=1):
            raise GorevHatasi(f"Bu zaman geçmişte kaldı ({zaman:%Y-%m-%d %H:%M}; şu an {simdi_yerel:%Y-%m-%d %H:%M}).")
        iso = utc_iso(zaman)
        imlec = self.db.execute(
            "INSERT INTO gorevler (tur, metin, zaman, ilk_zaman, tekrar, kaynak, olusturma, telegram) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (tur, metin, iso, iso, tekrar, kaynak, zaman_metni(simdi), int(bool(telegram))))
        self.db.commit()
        return self.al(imlec.lastrowid)  # type: ignore[return-value]

    def al(self, kimlik: int) -> Gorev | None:
        s = self.db.execute(f"SELECT {_SUTUNLAR} FROM gorevler WHERE id = ?", (kimlik,)).fetchone()
        return self._satir(s) if s else None

    def bekleyenler(self) -> list[Gorev]:
        return [self._satir(s) for s in self.db.execute(
            f"SELECT {_SUTUNLAR} FROM gorevler WHERE durum = 'bekliyor' ORDER BY zaman, id")]

    def gecmis(self, adet: int = 50) -> list[Gorev]:
        """Bitmiş / iptal / kaçırılmış olanlar, en yeni önce."""
        return [self._satir(s) for s in self.db.execute(
            f"SELECT {_SUTUNLAR} FROM gorevler WHERE durum != 'bekliyor' "
            "ORDER BY COALESCE(son_calisma, olusturma) DESC, id DESC LIMIT ?", (adet,))]

    def zamani_gelenler(self, simdi: datetime) -> list[Gorev]:
        return [self._satir(s) for s in self.db.execute(
            f"SELECT {_SUTUNLAR} FROM gorevler WHERE durum = 'bekliyor' AND zaman <= ? ORDER BY zaman, id",
            (zaman_metni(simdi),))]

    def iptal(self, kimlik: int) -> bool:
        imlec = self.db.execute("UPDATE gorevler SET durum = 'iptal' WHERE id = ? AND durum = 'bekliyor'", (kimlik,))
        self.db.commit()
        return imlec.rowcount > 0

    def ilerlet(self, g: Gorev, simdi: datetime, calisti: bool) -> Gorev | None:
        """Bir çalışma (ya da atlama) sonrası: tekrarlıysa sonraki zamana, değilse bitti/kaçırıldı.
        Yalnızca hâlâ aynı zamanda bekliyorsa günceller (iki zamanlayıcı aynı görevi iki kez almasın).
        Güncellendiyse yeni hâlini, başkası almışsa None döndürür."""
        simdi_yerel = simdi.astimezone().replace(tzinfo=None)
        yeni = sonraki(g.tekrar, yerel(g.ilk_zaman), yerel(g.zaman), simdi_yerel)
        if yeni is not None:
            durum, zaman = "bekliyor", utc_iso(yeni)
        else:
            durum, zaman = ("bitti" if calisti else "kacirildi"), g.zaman
        artis = 1 if calisti else 0
        imlec = self.db.execute(
            "UPDATE gorevler SET durum = ?, zaman = ?, son_calisma = CASE WHEN ? THEN ? ELSE son_calisma END, "
            "calisma_sayisi = calisma_sayisi + ? WHERE id = ? AND durum = 'bekliyor' AND zaman = ?",
            (durum, zaman, artis, zaman_metni(simdi), artis, g.id, g.zaman))
        self.db.commit()
        return self.al(g.id) if imlec.rowcount else None

    def telegram_ayarla(self, kimlik: int, telegram: bool) -> bool:
        """Bekleyen bir görevin sonucunun Telegram'a gidip gitmeyeceği."""
        imlec = self.db.execute("UPDATE gorevler SET telegram = ? WHERE id = ? AND durum = 'bekliyor'",
                                (int(bool(telegram)), kimlik))
        self.db.commit()
        return imlec.rowcount > 0

    def hata_yaz(self, kimlik: int, hata: str | None) -> None:
        self.db.execute("UPDATE gorevler SET son_hata = ? WHERE id = ?", (hata, kimlik))
        self.db.commit()


def ozet_satiri(g: Gorev) -> str:
    """Modelin/CLI'nın gördüğü tek satır."""
    tur = "hatırlatma" if g.tur == "hatirlatma" else "görev"
    tg = "" if g.telegram else " [Telegram'a gitmez]"
    return f"#{g.id} [{tur}] {insan_zamani(g.zaman)} ({g.tekrar_metni}){tg}: {g.metin}"
