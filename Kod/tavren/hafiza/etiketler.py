"""Etiketler (Mimari §6.5): bölümlere atanan türlü varlıklar — kişi, yer, konu, proje, olay.

Her etiketin takma adları olabilir ("kız kardeşim" = "Elif"). Eşleşme normalleştirilmiş adla
yapılır (metin.normallestir), böylece "Martılar" = "martılar" = "MARTILAR".
Etiketleri hafıza modeli bölüm özetlenirken atar; mevcut liste ona verilir ki yenisini
uydurmak yerine önce olandan seçsin.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import datetime

from tavren.depolama.metin import normallestir
from tavren.hafiza.arsiv import zaman_metni

TURLER = ("kisi", "yer", "konu", "proje", "olay")


@dataclass(frozen=True)
class Etiket:
    id: int
    tur: str
    ad: str
    takma_adlar: tuple[str, ...] = field(default=())
    bolum_sayisi: int = 0

    @property
    def gorunen(self) -> str:
        return f"{self.tur}:{self.ad}"


class Etiketler:
    def __init__(self, baglanti: sqlite3.Connection):
        self.db = baglanti

    def bul(self, tur: str, ad: str) -> int | None:
        """Aynı türde adı ya da takma adı eşleşen etiket."""
        s = self.db.execute(
            "SELECT e.id FROM etiketler e JOIN etiket_adlari a ON a.etiket_id = e.id "
            "WHERE e.tur = ? AND a.ad = ? LIMIT 1", (tur, normallestir(ad))).fetchone()
        return s[0] if s else None

    def bul_veya_ekle(self, tur: str, ad: str, zaman: datetime, takma_adlar: list[str] | tuple = ()) -> int | None:
        tur, ad = str(tur).strip().lower(), str(ad).strip()
        if tur not in TURLER or not normallestir(ad):
            return None
        etiket_id = self.bul(tur, ad)
        if etiket_id is None:
            for takma in takma_adlar:  # yeni ad, eski bir etiketin takma adı olabilir
                etiket_id = self.bul(tur, str(takma))
                if etiket_id is not None:
                    break
        if etiket_id is None:
            etiket_id = self.db.execute(
                "INSERT INTO etiketler (tur, ad, zaman) VALUES (?, ?, ?)", (tur, ad, zaman_metni(zaman))
            ).lastrowid
        adlar = {normallestir(ad)} | {normallestir(str(t)) for t in takma_adlar}
        self.db.executemany("INSERT OR IGNORE INTO etiket_adlari (etiket_id, ad) VALUES (?, ?)",
                            [(etiket_id, a) for a in adlar if a])
        self.db.commit()
        return etiket_id

    def bolume_ata(self, bolum_id: int, etiketler: list, zaman: datetime) -> list[int]:
        """`etiketler`: modelden gelen [{"tur", "ad", "takma_adlar"?}, ...]. Bölümü etiketlendi yapar."""
        atanan: list[int] = []
        for e in etiketler or []:
            if not isinstance(e, dict):
                continue
            takma = e.get("takma_adlar") or []
            etiket_id = self.bul_veya_ekle(e.get("tur", ""), e.get("ad", ""), zaman,
                                           takma if isinstance(takma, list) else [])
            if etiket_id is not None and etiket_id not in atanan:
                atanan.append(etiket_id)
        self.db.executemany("INSERT OR IGNORE INTO bolum_etiketleri (bolum_id, etiket_id) VALUES (?, ?)",
                            [(bolum_id, i) for i in atanan])
        self.db.execute("UPDATE bolumler SET etiketlendi = 1 WHERE id = ?", (bolum_id,))
        self.db.commit()
        return atanan

    # ------------------------------------------------------------------ düzenleme (panel)
    def yeniden_adlandir(self, etiket_id: int, yeni_ad: str) -> None:
        """Görünen adı değiştirir; eski ad takma ad olarak kalır (eski konuşmalarda öyle geçiyor)."""
        yeni_ad = yeni_ad.strip()
        if not normallestir(yeni_ad):
            raise ValueError("Etiket adı boş olamaz.")
        tur = self._tur(etiket_id)
        baska = self.bul(tur, yeni_ad)
        if baska is not None and baska != etiket_id:
            raise ValueError(f"Bu adda bir {tur} etiketi zaten var; birleştirmeyi kullan.")
        self.db.execute("UPDATE etiketler SET ad = ? WHERE id = ?", (yeni_ad, etiket_id))
        self.db.execute("INSERT OR IGNORE INTO etiket_adlari (etiket_id, ad) VALUES (?, ?)",
                        (etiket_id, normallestir(yeni_ad)))
        self.db.commit()

    def birlestir(self, kaynak_id: int, hedef_id: int) -> None:
        """`kaynak` etiketini `hedef`e katar: bölümleri ve adları taşınır, kaynak silinir."""
        if kaynak_id == hedef_id:
            raise ValueError("Bir etiket kendisiyle birleştirilemez.")
        self._tur(kaynak_id), self._tur(hedef_id)  # ikisi de var mı
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO bolum_etiketleri (bolum_id, etiket_id) "
                            "SELECT bolum_id, ? FROM bolum_etiketleri WHERE etiket_id = ?", (hedef_id, kaynak_id))
            self.db.execute("INSERT OR IGNORE INTO etiket_adlari (etiket_id, ad) "
                            "SELECT ?, ad FROM etiket_adlari WHERE etiket_id = ?", (hedef_id, kaynak_id))
            self._sil(kaynak_id)

    def sil(self, etiket_id: int) -> None:
        self._tur(etiket_id)
        with self.db:
            self._sil(etiket_id)

    def _sil(self, etiket_id: int) -> None:
        self.db.execute("DELETE FROM bolum_etiketleri WHERE etiket_id = ?", (etiket_id,))
        self.db.execute("DELETE FROM etiket_adlari WHERE etiket_id = ?", (etiket_id,))
        self.db.execute("DELETE FROM etiketler WHERE id = ?", (etiket_id,))

    def _tur(self, etiket_id: int) -> str:
        s = self.db.execute("SELECT tur FROM etiketler WHERE id = ?", (etiket_id,)).fetchone()
        if s is None:
            raise ValueError(f"Etiket yok: {etiket_id}")
        return s[0]

    def _etiketler(self, kosul: str = "", args: tuple = ()) -> list[Etiket]:
        satirlar = self.db.execute(
            "SELECT e.id, e.tur, e.ad, "
            " (SELECT COUNT(*) FROM bolum_etiketleri b WHERE b.etiket_id = e.id) "
            f"FROM etiketler e {kosul} ORDER BY e.tur, e.ad", args).fetchall()
        sonuc = []
        for i, tur, ad, sayi in satirlar:
            takma = tuple(a for (a,) in self.db.execute(
                "SELECT ad FROM etiket_adlari WHERE etiket_id = ? ORDER BY ad", (i,)) if a != normallestir(ad))
            sonuc.append(Etiket(i, tur, ad, takma, sayi))
        return sonuc

    def liste(self, tur: str | None = None) -> list[Etiket]:
        return self._etiketler("WHERE e.tur = ?", (tur,)) if tur else self._etiketler()

    def bolumun(self, bolum_id: int) -> list[Etiket]:
        return self._etiketler(
            "WHERE e.id IN (SELECT etiket_id FROM bolum_etiketleri WHERE bolum_id = ?)", (bolum_id,))

    def eslesenler(self, sorgu: str) -> list[int]:
        """Sorguya uyan etiket id'leri: "tur:ad" ya da yalnız ad. Ad ve takma adlarda ön ek eşleşmesi
        iki yönlü yapılır ("martı" ~ "martılar"); en az 3 harf."""
        tur, ayrac, ad = sorgu.partition(":")
        if not ayrac or tur.strip().lower() not in TURLER:
            tur, ad = "", sorgu
        n = normallestir(ad.strip())
        if len(n) < 3:
            return []
        sql = ("SELECT DISTINCT e.id FROM etiketler e JOIN etiket_adlari a ON a.etiket_id = e.id "
               "WHERE (a.ad = ? OR a.ad LIKE ? || '%' OR (? LIKE a.ad || '%' AND LENGTH(a.ad) >= 3))")
        args: tuple = (n, n, n)
        if tur:
            sql += " AND e.tur = ?"
            args += (tur.strip().lower(),)
        return [i for (i,) in self.db.execute(sql, args)]
