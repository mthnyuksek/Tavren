"""Arşiv: her mesajın birebir, değiştirilmeyen kaydı (hafıza katmanı 1)."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

Saat = Callable[[], datetime]

_SUTUNLAR = "id, zaman, rol, icerik, kanal, model, ek"


def simdi_utc() -> datetime:
    return datetime.now(timezone.utc)


def zaman_metni(an: datetime) -> str:
    return an.astimezone(timezone.utc).isoformat(timespec="milliseconds")


def tahmini_token(metin: str) -> int:
    """Kaba token tahmini: ~1,8 karakter/token. v0.13.2 ölçümü (ana kasa, Claude Sonnet 5.5): 97,5k karakterlik
    Türkçe sistem promptu + döküm ~53,6k token tuttu; eski 3 karakter/token varsayımı her bütçeyi ~1,67 kat
    küçük gösteriyordu (24k "ham bütçe" gerçekte ~40k)."""
    return (len(metin) * 5 + 8) // 9


@dataclass(frozen=True)
class ArsivMesaji:
    id: int
    zaman: str
    rol: str
    icerik: str
    kanal: str
    model: str | None
    ek: dict[str, Any] | None = None   # ör. {"sesli": true} (konuşarak yazıldı), {"sesler": [...]} (sesli cevap)

    def __post_init__(self) -> None:
        if isinstance(self.ek, str):  # veritabanından JSON metni gelir
            try:
                deger = json.loads(self.ek)
            except ValueError:
                deger = None
            object.__setattr__(self, "ek", deger if isinstance(deger, dict) else None)


class Arsiv:
    def __init__(self, baglanti: sqlite3.Connection, saat: Saat = simdi_utc):
        self.db = baglanti
        self.saat = saat

    def ekle(self, rol: str, icerik: str, kanal: str = "cli", model: str | None = None,
             ek: dict[str, Any] | None = None) -> int:
        imlec = self.db.execute(
            "INSERT INTO mesajlar (zaman, rol, icerik, kanal, model, ek) VALUES (?, ?, ?, ?, ?, ?)",
            (
                zaman_metni(self.saat()),
                rol, icerik, kanal, model,
                json.dumps(ek, ensure_ascii=False) if ek else None,
            ),
        )
        self.db.commit()
        return imlec.lastrowid

    def son(self, adet: int, roller: tuple[str, ...] = ("kullanici", "asistan")) -> list[ArsivMesaji]:
        """En yeni `adet` mesaj, eskiden yeniye sıralı."""
        yer = ",".join("?" * len(roller))
        satirlar = self.db.execute(
            f"SELECT {_SUTUNLAR} FROM mesajlar WHERE rol IN ({yer}) ORDER BY id DESC LIMIT ?",
            (*roller, adet),
        ).fetchall()
        return [ArsivMesaji(*s) for s in reversed(satirlar)]

    def ozetlenmis_son_id(self) -> int:
        """v0.18.2: özeti çıkmış (ozetlendi/katlandi) bölümlerdeki en yeni mesajın id'si; yoksa 0. Bölümler sırayla
        özetlendiği için bundan sonraki mesajlar açık ya da henüz özetlenmemiş bölümlerdedir."""
        return self.db.execute(
            "SELECT coalesce(max(m.id), 0) FROM mesajlar m JOIN bolumler b ON b.id = m.bolum_id "
            "WHERE b.durum IN ('ozetlendi', 'katlandi')").fetchone()[0]

    def son_butceli(self, butce: int, roller: tuple[str, ...] = ("kullanici", "asistan")) -> list[ArsivMesaji]:
        """Toplamı `butce` tokeni aşmayan en yeni mesajlar (en az bir mesaj), eskiden yeniye."""
        yer = ",".join("?" * len(roller))
        secilen: list[ArsivMesaji] = []
        toplam = 0
        for s in self.db.execute(
            f"SELECT {_SUTUNLAR} FROM mesajlar WHERE rol IN ({yer}) ORDER BY id DESC", roller
        ):
            m = ArsivMesaji(*s)
            toplam += tahmini_token(m.icerik)
            if secilen and toplam > butce:
                break
            secilen.append(m)
        return list(reversed(secilen))

    def sayfa(self, once: int | None = None, adet: int = 50,
              roller: tuple[str, ...] = ("kullanici", "asistan")) -> list[ArsivMesaji]:
        """`once` numaralı mesajdan önceki en yeni `adet` mesaj (yoksa en sonlar), eskiden yeniye."""
        yer = ",".join("?" * len(roller))
        kosul, args = (f"rol IN ({yer})", list(roller))
        if once is not None:
            kosul += " AND id < ?"
            args.append(once)
        satirlar = self.db.execute(
            f"SELECT {_SUTUNLAR} FROM mesajlar WHERE {kosul} ORDER BY id DESC LIMIT ?", (*args, adet)).fetchall()
        return [ArsivMesaji(*s) for s in reversed(satirlar)]

    def sonrakiler(self, sonra: int, roller: tuple[str, ...] = ("kullanici", "asistan")) -> list[ArsivMesaji]:
        yer = ",".join("?" * len(roller))
        return [ArsivMesaji(*s) for s in self.db.execute(
            f"SELECT {_SUTUNLAR} FROM mesajlar WHERE id > ? AND rol IN ({yer}) ORDER BY id", (sonra, *roller))]

    def al(self, kimlik: int) -> ArsivMesaji | None:
        s = self.db.execute(f"SELECT {_SUTUNLAR} FROM mesajlar WHERE id = ?", (kimlik,)).fetchone()
        return ArsivMesaji(*s) if s else None

    # --- favoriler (v0.13.2) ---
    def favori_ayarla(self, mesaj_id: int, favori: bool) -> None:
        if favori:
            if not self.db.execute("SELECT 1 FROM mesajlar WHERE id = ?", (mesaj_id,)).fetchone():
                raise KeyError(mesaj_id)
            self.db.execute("INSERT OR IGNORE INTO favoriler (mesaj_id, zaman) VALUES (?, ?)",
                            (mesaj_id, zaman_metni(self.saat())))
        else:
            self.db.execute("DELETE FROM favoriler WHERE mesaj_id = ?", (mesaj_id,))
        self.db.commit()

    def favori_kimlikleri(self, kimlikler: list[int]) -> set[int]:
        if not kimlikler:
            return set()
        yer = ",".join("?" * len(kimlikler))
        return {s[0] for s in self.db.execute(f"SELECT mesaj_id FROM favoriler WHERE mesaj_id IN ({yer})", kimlikler)}

    def favoriler(self) -> list[ArsivMesaji]:
        """Favori mesajlar, en son favorilenen önce."""
        sutunlar = ", ".join("m." + s.strip() for s in _SUTUNLAR.split(","))
        return [ArsivMesaji(*s) for s in self.db.execute(
            f"SELECT {sutunlar} FROM favoriler f JOIN mesajlar m ON m.id = f.mesaj_id ORDER BY f.zaman DESC")]

    def son_id(self) -> int:
        return self.db.execute("SELECT COALESCE(MAX(id), 0) FROM mesajlar").fetchone()[0]

    def bolum_mesajlari(self, bolum_id: int) -> list[ArsivMesaji]:
        satirlar = self.db.execute(
            f"SELECT {_SUTUNLAR} FROM mesajlar WHERE bolum_id = ? ORDER BY id", (bolum_id,)
        ).fetchall()
        return [ArsivMesaji(*s) for s in satirlar]

    def sayi(self) -> int:
        return self.db.execute("SELECT COUNT(*) FROM mesajlar").fetchone()[0]
