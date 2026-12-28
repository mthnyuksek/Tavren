"""Bölümler (hafıza katmanı 2): tek sonsuz sohbetin içeride parçalara ayrılması.

Kullanıcı bölüm görmez. Bir bölüm, uzun sessizlik (`hafiza.bolum_sessizlik_dakika`) ya da
boyut sınırı (`hafiza.bolum_azami_token`) ile kapanır; kapanan bölüm arka planda özetlenir
(`sikistirma.py`). Biriken bölüm özetleri uzun vadeli özete katlanır.

Durumlar: acik -> kapali -> ozetlendi -> katlandi
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta

from tavren.cekirdek.ayarlar import Ayarlar
from tavren.hafiza.arsiv import zaman_metni

_SUTUNLAR = "id, durum, baslangic, bitis, kapanis_sebebi, ozet, ozet_modeli"


@dataclass(frozen=True)
class Bolum:
    id: int
    durum: str
    baslangic: str
    bitis: str
    kapanis_sebebi: str | None
    ozet: str | None
    ozet_modeli: str | None


@dataclass(frozen=True)
class UzunOzet:
    id: int
    zaman: str
    icerik: str
    son_bolum: int | None


class Bolumler:
    def __init__(self, baglanti: sqlite3.Connection, ayarlar: Ayarlar):
        self.db = baglanti
        self.ayarlar = ayarlar

    # ------------------------------------------------------------------ okuma
    def _bir(self, sql: str, args: tuple = ()) -> Bolum | None:
        s = self.db.execute(f"SELECT {_SUTUNLAR} FROM bolumler {sql}", args).fetchone()
        return Bolum(*s) if s else None

    def _cok(self, sql: str, args: tuple = ()) -> list[Bolum]:
        return [Bolum(*s) for s in self.db.execute(f"SELECT {_SUTUNLAR} FROM bolumler {sql}", args)]

    def al(self, bolum_id: int) -> Bolum | None:
        return self._bir("WHERE id = ?", (bolum_id,))

    def acik(self) -> Bolum | None:
        return self._bir("WHERE durum = 'acik' ORDER BY id DESC LIMIT 1")

    def ozetlenecekler(self) -> list[Bolum]:
        return self._cok("WHERE durum = 'kapali' ORDER BY id")

    def etiketlenecekler(self) -> list[Bolum]:
        """Özetlenmiş ama etiketlenmemiş bölümler (v0.2'den kalanlar ya da etiketi alınamamış olanlar)."""
        return self._cok("WHERE durum IN ('ozetlendi', 'katlandi') AND etiketlendi = 0 ORDER BY id")

    def ozetliler(self) -> list[Bolum]:
        """Henüz uzun özete katlanmamış özetli bölümler, eskiden yeniye."""
        return self._cok("WHERE durum = 'ozetlendi' ORDER BY id")

    def liste(self, adet: int = 50) -> list[Bolum]:
        return list(reversed(self._cok("ORDER BY id DESC LIMIT ?", (adet,))))

    def sayilar(self) -> dict[str, int]:
        return dict(self.db.execute("SELECT durum, COUNT(*) FROM bolumler GROUP BY durum").fetchall())

    def token(self, bolum_id: int) -> int:
        """Bölümdeki mesajların yaklaşık token toplamı."""
        karakter, adet = self.db.execute(
            "SELECT COALESCE(SUM(LENGTH(icerik)), 0), COUNT(*) FROM mesajlar WHERE bolum_id = ?",
            (bolum_id,),
        ).fetchone()
        return (karakter + 2 * adet) // 3  # tahmini_token ile aynı ölçü

    # ------------------------------------------------------------------ bölümleme
    @property
    def _sessizlik(self) -> timedelta:
        return timedelta(minutes=self.ayarlar.al("hafiza.bolum_sessizlik_dakika"))

    @property
    def _boyut_esigi(self) -> int:
        return min(self.ayarlar.al("hafiza.bolum_azami_token"), self.ayarlar.al("hafiza.ham_token_butcesi"))

    def ata(self, mesaj_id: int) -> int:
        """Mesajı açık bölüme ekler; sessizlik uzunsa önce eskisini kapatıp yenisini açar.
        Asistan mesajından sonra bölüm boyut sınırını aştıysa bölümü kapatır. Bölüm id'sini döndürür."""
        zaman, rol = self.db.execute("SELECT zaman, rol FROM mesajlar WHERE id = ?", (mesaj_id,)).fetchone()
        acik = self.acik()
        if acik is not None and _an(zaman) - _an(acik.bitis) > self._sessizlik:
            self.kapat(acik.id, "sessizlik")
            acik = None
        if acik is None:
            bolum_id = self.db.execute(
                "INSERT INTO bolumler (baslangic, bitis) VALUES (?, ?)", (zaman, zaman)
            ).lastrowid
        else:
            bolum_id = acik.id
            self.db.execute("UPDATE bolumler SET bitis = ? WHERE id = ?", (zaman, bolum_id))
        self.db.execute("UPDATE mesajlar SET bolum_id = ? WHERE id = ?", (bolum_id, mesaj_id))
        self.db.commit()
        if rol == "asistan" and self.token(bolum_id) > self._boyut_esigi:
            self.kapat(bolum_id, "boyut")
        return bolum_id

    def kapat(self, bolum_id: int, sebep: str) -> None:
        self.db.execute(
            "UPDATE bolumler SET durum = 'kapali', kapanis_sebebi = ? WHERE id = ? AND durum = 'acik'",
            (sebep, bolum_id),
        )
        self.db.commit()

    def yetis(self, simdi: datetime | None = None) -> int:
        """Bölümsüz mesajları (v0.1'den kalan arşiv) sırayla bölümlere yerleştirir; `simdi`
        verilirse sessizlik süresini aşmış açık bölümü kapatır. Yerleştirilen mesaj sayısını döndürür."""
        bekleyen = [s[0] for s in self.db.execute("SELECT id FROM mesajlar WHERE bolum_id IS NULL ORDER BY id")]
        for mesaj_id in bekleyen:
            self.ata(mesaj_id)
        acik = self.acik()
        if simdi is not None and acik is not None and simdi - _an(acik.bitis) > self._sessizlik:
            self.kapat(acik.id, "sessizlik")
        return len(bekleyen)

    # ------------------------------------------------------------------ özetler
    def ozet_yaz(self, bolum_id: int, ozet: str, model: str | None) -> bool:
        """Bölüm hâlâ 'kapali' ise özeti yazar. False: başka bir süreç (ör. aynı anda açık terminal
        ve panel) bu bölümü zaten özetlemiş; çağıran olguları tekrar eklememeli."""
        imlec = self.db.execute(
            "UPDATE bolumler SET durum = 'ozetlendi', ozet = ?, ozet_modeli = ? WHERE id = ? AND durum = 'kapali'",
            (ozet, model, bolum_id),
        )
        self.db.commit()
        return imlec.rowcount > 0

    def uzun_ozet(self) -> UzunOzet | None:
        s = self.db.execute(
            "SELECT id, zaman, icerik, son_bolum FROM uzun_ozetler ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return UzunOzet(*s) if s else None

    def katla(self, bolum_idleri: list[int], yeni_uzun_ozet: str, zaman: datetime) -> None:
        """Yeni uzun özeti yazar ve bölümleri 'katlandi' yapar (tek işlemde)."""
        with self.db:
            self.db.execute(
                "INSERT INTO uzun_ozetler (zaman, icerik, son_bolum) VALUES (?, ?, ?)",
                (zaman_metni(zaman), yeni_uzun_ozet, max(bolum_idleri)),
            )
            self.db.executemany(
                "UPDATE bolumler SET durum = 'katlandi' WHERE id = ? AND durum = 'ozetlendi'",
                [(i,) for i in bolum_idleri],
            )


def _an(metin: str) -> datetime:
    return datetime.fromisoformat(metin)
