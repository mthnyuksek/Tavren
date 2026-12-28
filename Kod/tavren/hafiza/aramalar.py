"""Sesli aramaların kaydı (v0.15).

Arama mesajları tek sohbetin arşivine girmez (bölümlenmez, özetlenmez, olgu çıkarılmaz). Burada yalnızca
aramanın başı/sonu, sohbete düşen iz mesajı ve isteğe bağlı döküm durur. Döküm `ses.arama_dokum_gun` gün
tutulur (0 = hiç yazılmaz); yanlış anlaşılmaları sonradan görmek içindir, hafıza araçları onu aramaz.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta

from tavren.hafiza.arsiv import zaman_metni


@dataclass(frozen=True)
class AramaKaydi:
    id: int
    kimlik: str
    baslangic: str
    bitis: str | None
    mesaj_id: int | None
    soz_sayisi: int


@dataclass(frozen=True)
class DokumSatiri:
    zaman: str
    rol: str
    icerik: str


class Aramalar:
    def __init__(self, db: sqlite3.Connection):
        self.db = db

    def baslat(self, kimlik: str, zaman: datetime) -> int:
        imlec = self.db.execute("INSERT INTO aramalar (kimlik, baslangic) VALUES (?, ?)", (kimlik, zaman_metni(zaman)))
        self.db.commit()
        return imlec.lastrowid

    def dokum_ekle(self, arama_id: int, rol: str, icerik: str, zaman: datetime) -> None:
        self.db.execute("INSERT INTO arama_dokumu (arama_id, zaman, rol, icerik) VALUES (?, ?, ?, ?)",
                        (arama_id, zaman_metni(zaman), rol, icerik))
        self.db.commit()

    def bitir(self, arama_id: int, zaman: datetime, mesaj_id: int | None) -> None:
        self.db.execute("UPDATE aramalar SET bitis = ?, mesaj_id = ? WHERE id = ?", (zaman_metni(zaman), mesaj_id, arama_id))
        self.db.commit()

    def sil(self, arama_id: int) -> None:
        self.db.execute("DELETE FROM aramalar WHERE id = ?", (arama_id,))
        self.db.commit()

    def temizle(self, gun: int, simdi: datetime) -> int:
        """`gun`den eski aramaların dökümünü siler (kayıt satırı kalır: sohbetteki iz ona bağlı)."""
        imlec = self.db.execute(
            "DELETE FROM arama_dokumu WHERE arama_id IN (SELECT id FROM aramalar WHERE baslangic < ?)",
            (zaman_metni(simdi - timedelta(days=max(0, gun))),))
        self.db.commit()
        return imlec.rowcount

    def liste(self, adet: int = 50) -> list[AramaKaydi]:
        return [AramaKaydi(*s) for s in self.db.execute(
            "SELECT a.id, a.kimlik, a.baslangic, a.bitis, a.mesaj_id, "
            "(SELECT COUNT(*) FROM arama_dokumu d WHERE d.arama_id = a.id AND d.rol = 'kullanici') "
            "FROM aramalar a ORDER BY a.id DESC LIMIT ?", (adet,))]

    def dokum(self, arama_id: int) -> list[DokumSatiri]:
        return [DokumSatiri(*s) for s in self.db.execute(
            "SELECT zaman, rol, icerik FROM arama_dokumu WHERE arama_id = ? ORDER BY id", (arama_id,))]
