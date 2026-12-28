"""İşlem günlüğü: Asistan'nın dünyaya dokunan her işlemi (dosya, komut, web) ve izin kararları.

Kullanıcı panelde ve `asistan islemler` ile görür: "Asistan dosyamı okudu mu, hangi komutu çalıştırdı?"
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime

from tavren.hafiza.arsiv import zaman_metni

DURUMLAR = ("serbest", "onaylandi", "reddedildi", "kapali", "hata", "yerlesik")
_SONUC_SINIRI = 2000


@dataclass(frozen=True)
class Islem:
    id: int
    zaman: str
    arac: str
    girdi: dict
    sonuc: str
    durum: str
    sure_ms: int | None
    tahmini_token: int | None = None   # v0.10.2: sonucun modele eklediği yaklaşık token


def ekle(db: sqlite3.Connection, zaman: datetime, arac: str, girdi: dict | None, sonuc: str,
         durum: str, sure_ms: int | None = None, tahmini_token: int | None = None) -> int:
    imlec = db.execute(
        "INSERT INTO islemler (zaman, arac, girdi, sonuc, durum, sure_ms, tahmini_token) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (zaman_metni(zaman), arac, json.dumps(girdi or {}, ensure_ascii=False),
         (sonuc or "")[:_SONUC_SINIRI], durum, sure_ms, tahmini_token))
    db.commit()
    return imlec.lastrowid


def liste(db: sqlite3.Connection, adet: int = 100) -> list[Islem]:
    return [Islem(s[0], s[1], s[2], json.loads(s[3] or "{}"), s[4], s[5], s[6], s[7]) for s in db.execute(
        "SELECT id, zaman, arac, girdi, sonuc, durum, sure_ms, tahmini_token FROM islemler ORDER BY id DESC LIMIT ?",
        (adet,))]
