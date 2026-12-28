"""Olgular (hafıza katmanı 3) ve profil (katman 4 = kalıcı olgular).

Özetler zamanla ayrıntı kaybeder; tercihler, kararlar, tarihler, kişiler ayrıca olgu olarak
saklanır ve her biri kaynak mesajlara bağlıdır. Olgu silinmez, durumu değişir:
aktif -> eskidi (yerine yenisi geldi) / silindi (kullanıcı sildi) / arsiv (bakım eledi: prompta girmez, aramada
bulunur) / birlesti (bakım başka olgularla birleştirdi; birlesen_id = yeni olgu). Bkz. bakim.py.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime

from tavren.depolama.metin import normallestir
from tavren.hafiza.arsiv import zaman_metni

TURLER = ("tercih", "karar", "tarih", "kisi", "gorev", "bilgi")
_SUTUNLAR = "id, zaman, tur, metin, kalici, durum, bolum_id, kaynak, kanal, onem, kullanim, birlesen_id, arsiv_sebebi"
DURUM_ADLARI = {"aktif": "aktif", "eskidi": "eskidi", "silindi": "silindi", "arsiv": "arşiv", "birlesti": "birleşti"}


@dataclass(frozen=True)
class Olgu:
    id: int
    zaman: str
    tur: str
    metin: str
    kalici: bool
    durum: str
    bolum_id: int | None
    kaynak: tuple[int, ...]
    kanal: str | None = None  # v0.15: asistan hafizaya_kaydet ile kaydettiyse "sohbet" / "arama"
    onem: int | None = None   # v0.18: bakım modelinin önem puanı (1-5)
    kullanim: int = 0         # hafizada_ara'da bulunma sayısı
    birlesen_id: int | None = None
    arsiv_sebebi: str | None = None

    @classmethod
    def satirdan(cls, s) -> "Olgu":
        return cls(s[0], s[1], s[2], s[3], bool(s[4]), s[5], s[6], tuple(json.loads(s[7] or "[]")), s[8],
                   s[9], s[10] or 0, s[11], s[12])


class Olgular:
    def __init__(self, baglanti: sqlite3.Connection):
        self.db = baglanti

    def ekle(self, tur: str, metin: str, kalici: bool, zaman: datetime,
             bolum_id: int | None = None, kaynak: list[int] | tuple[int, ...] = (), kanal: str | None = None) -> int:
        if tur not in TURLER:
            tur = "bilgi"
        imlec = self.db.execute(
            "INSERT INTO olgular (zaman, tur, metin, kalici, bolum_id, kaynak, kanal) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (zaman_metni(zaman), tur, metin.strip(), int(kalici), bolum_id, json.dumps(list(kaynak)), kanal),
        )
        self.db.commit()
        return imlec.lastrowid

    def al(self, olgu_id: int) -> Olgu | None:
        s = self.db.execute(f"SELECT {_SUTUNLAR} FROM olgular WHERE id = ?", (olgu_id,)).fetchone()
        return Olgu.satirdan(s) if s else None

    def aktifler(self, yalniz_kalici: bool = False) -> list[Olgu]:
        """Aktif olgular: kalıcılar önce, her grup içinde yeniden eskiye."""
        kosul = "durum = 'aktif'" + (" AND kalici = 1" if yalniz_kalici else "")
        return [Olgu.satirdan(s) for s in self.db.execute(
            f"SELECT {_SUTUNLAR} FROM olgular WHERE {kosul} ORDER BY kalici DESC, id DESC")]

    def durum_degistir(self, olgu_id: int, durum: str) -> bool:
        imlec = self.db.execute(
            "UPDATE olgular SET durum = ? WHERE id = ? AND durum = 'aktif'", (durum, olgu_id))
        self.db.commit()
        return imlec.rowcount > 0

    def guncelle(self, olgu_id: int, metin: str | None = None, kalici: bool | None = None,
                 tur: str | None = None) -> bool:
        """Kullanıcı düzeltmesi (panel). Yalnızca aktif olgular düzenlenir."""
        alanlar, args = [], []
        if metin is not None:
            if not metin.strip():
                raise ValueError("Olgu metni boş olamaz.")
            alanlar.append("metin = ?"); args.append(metin.strip())
        if kalici is not None:
            alanlar.append("kalici = ?"); args.append(int(kalici))
        if tur is not None:
            if tur not in TURLER:
                raise ValueError(f"Olgu türü şunlardan biri olmalı: {', '.join(TURLER)}")
            alanlar.append("tur = ?"); args.append(tur)
        if not alanlar:
            return False
        imlec = self.db.execute(f"UPDATE olgular SET {', '.join(alanlar)} WHERE id = ? AND durum = 'aktif'",
                                (*args, olgu_id))
        self.db.commit()
        return imlec.rowcount > 0

    def kanaldan(self, kanal: str, sonra: datetime) -> list[Olgu]:
        """Asistanın bir kanalda `sonra`dan beri kendisinin kaydettiği aktif olgular (arama izi için)."""
        return [Olgu.satirdan(s) for s in self.db.execute(
            f"SELECT {_SUTUNLAR} FROM olgular WHERE kanal = ? AND zaman >= ? AND durum = 'aktif' ORDER BY id",
            (kanal, zaman_metni(sonra)))]

    def durumdakiler(self, durum: str, adet: int = 500) -> list[Olgu]:
        """Bir durumdaki olgular, yeniden eskiye (panelde arşiv listesi)."""
        return [Olgu.satirdan(s) for s in self.db.execute(
            f"SELECT {_SUTUNLAR} FROM olgular WHERE durum = ? ORDER BY id DESC LIMIT ?", (durum, adet))]

    def ara(self, metin: str, adet: int = 8) -> list[Olgu]:
        """Metindeki 3+ harfli kelimelerin hepsini içeren olgular (aktif + arşiv + birleşmiş + eskimiş; kullanıcının
        sildikleri hariç), yeniden eskiye. Türkçe harf/ASCII farkı yok sayılır (normallestir)."""
        kelimeler = [k for k in normallestir(metin).split() if len(k) >= 3]
        if not kelimeler:
            return []
        kosul = " AND ".join("instr(normal(metin), ?) > 0" for _ in kelimeler)
        return [Olgu.satirdan(s) for s in self.db.execute(
            f"SELECT {_SUTUNLAR} FROM olgular WHERE durum != 'silindi' AND {kosul} ORDER BY id DESC LIMIT ?",
            (*kelimeler, max(1, adet)))]

    def geri_getir(self, olgu_id: int) -> bool:
        """Arşivdeki ya da birleşmiş olguyu yeniden aktif yapar (panel: Arşiv → Geri getir)."""
        imlec = self.db.execute("UPDATE olgular SET durum = 'aktif', birlesen_id = NULL, arsiv_sebebi = NULL "
                                "WHERE id = ? AND durum IN ('arsiv', 'birlesti')", (olgu_id,))
        self.db.commit()
        return imlec.rowcount > 0

    def kullanim_artir(self, idler: list[int]) -> None:
        if idler:
            self.db.execute(f"UPDATE olgular SET kullanim = kullanim + 1 WHERE durum = 'aktif' AND id IN "
                            f"({','.join('?' * len(idler))})", tuple(idler))
            self.db.commit()

    def sayi(self, durum: str = "aktif") -> int:
        return self.db.execute("SELECT COUNT(*) FROM olgular WHERE durum = ?", (durum,)).fetchone()[0]
