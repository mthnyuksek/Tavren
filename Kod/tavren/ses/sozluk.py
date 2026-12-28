"""Ses sözlüğü (v0.15.3): ses tanımaya (Whisper) verilen kelime ipuçları.

Whisper Türkçe isimleri, yer adlarını ve özel kelimeleri sık yanlış yazar ("Krayen" → "kray en"). Tanımaya
`initial_prompt` olarak şu sırayla bir kelime listesi verilir, `ses.ipucu_karakter` sınırına kadar:
1. asistanın ve kullanıcının adı,
2. ses sözlüğü: `Asistan_Alani/Ses_Sozlugu.md` (kullanıcı panelden ya da Obsidian'dan, asistan `ses_sozlugu`
   aracıyla düzenler; her satır "- kelime"),
3. hafızadaki etiketler (kişi, yer, proje, konu, olay adları), en çok konuşmada geçenden başlayarak
   (`ses.ipucu_etiketler`).
Whisper ipucunun yalnızca son ~224 token'ını kullanır; o yüzden liste kısa ve öncelik sıralı tutulur.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from tavren.cekirdek.ayarlar import Ayarlar
    from tavren.cekirdek.kasa import Kasa

DOSYA_ADI = "Ses_Sozlugu.md"
AZAMI_KELIME_UZUNLUGU = 60
_BASLIK = ("# Ses sözlüğü\n\n"
           "Sesli mesajda ve sesli aramada ses tanımaya (Whisper) ipucu olarak verilen kelimeler: isimler, yer adları,\n"
           "sık geçen özel kelimeler. Her satıra bir tane, \"- \" ile başlayarak. Önce yazılanlar önceliklidir.\n\n")
_ETIKET_TURLERI = ("kisi", "yer", "proje", "konu", "olay")
_ONBELLEK: dict[str, tuple[float, str]] = {}
_KILIT = threading.Lock()
ONBELLEK_SANIYE = 60


def dosya(kasa: "Kasa") -> Path:
    return kasa.asistan_alani / DOSYA_ADI


def _temiz(kelime: str) -> str:
    return " ".join(str(kelime).replace(",", " ").split())[:AZAMI_KELIME_UZUNLUGU]


def oku(kasa: "Kasa") -> list[str]:
    yol = dosya(kasa)
    if not yol.is_file():
        return []
    sonuc: list[str] = []
    for satir in yol.read_text(encoding="utf-8").splitlines():
        satir = satir.strip()
        if satir.startswith(("- ", "* ")) and (k := _temiz(satir[2:])) and k.casefold() not in {s.casefold() for s in sonuc}:
            sonuc.append(k)
    return sonuc


def yaz(kasa: "Kasa", kelimeler: list[str]) -> list[str]:
    """Sözlüğü verilen listeyle değiştirir (tekrarlar ve boşlar atılır, sıra korunur)."""
    temiz: list[str] = []
    for k in kelimeler:
        if (k := _temiz(k)) and k.casefold() not in {t.casefold() for t in temiz}:
            temiz.append(k)
    yol = dosya(kasa)
    yol.parent.mkdir(parents=True, exist_ok=True)
    yol.write_text(_BASLIK + "".join(f"- {k}\n" for k in temiz), encoding="utf-8")
    _ONBELLEK.clear()
    return temiz


def ekle(kasa: "Kasa", kelimeler: list[str]) -> list[str]:
    """Yeni kelimeleri ekler; eklenenleri döndürür (zaten olanlar atlanır)."""
    mevcut = oku(kasa)
    bilinen = {m.casefold() for m in mevcut}
    yeni: list[str] = []
    for k in (_temiz(x) for x in kelimeler):
        if k and k.casefold() not in bilinen:
            yeni.append(k)
            bilinen.add(k.casefold())
    if yeni:
        yaz(kasa, mevcut + yeni)
    return yeni


def sil(kasa: "Kasa", kelimeler: list[str]) -> list[str]:
    hedef = {_temiz(k).casefold() for k in kelimeler}
    mevcut = oku(kasa)
    silinen = [m for m in mevcut if m.casefold() in hedef]
    if silinen:
        yaz(kasa, [m for m in mevcut if m.casefold() not in hedef])
    return silinen


def _etiket_adlari(kasa: "Kasa") -> list[str]:
    """Hafızadaki etiket adları, en çok konuşmada geçenden başlayarak (salt okunur bağlantı)."""
    if not kasa.veritabani_yolu.is_file():
        return []
    try:
        with sqlite3.connect(f"file:{kasa.veritabani_yolu.as_posix()}?mode=ro", uri=True, timeout=2) as db:
            return [ad for (ad,) in db.execute(
                "SELECT e.ad FROM etiketler e LEFT JOIN bolum_etiketleri b ON b.etiket_id = e.id "
                f"WHERE e.tur IN ({','.join('?' * len(_ETIKET_TURLERI))}) "
                "GROUP BY e.id ORDER BY COUNT(b.bolum_id) DESC, e.id DESC LIMIT 200", _ETIKET_TURLERI)]
    except sqlite3.Error:
        return []


def ipucu_listesi(kasa: "Kasa", ayarlar: "Ayarlar") -> list[str]:
    """Öncelik sıralı, tekrarsız ipucu kelimeleri (karakter sınırı uygulanmış)."""
    if not ayarlar.al("ses.ipucu"):
        return []
    from tavren.cekirdek import kisilik
    adaylar: list[str] = []
    try:
        k = kisilik.yukle(kasa)
        adaylar += [k.get("ad") or "", k.get("kullanici_adi") or ""]
    except Exception:
        pass
    adaylar += oku(kasa)
    if ayarlar.al("ses.ipucu_etiketler"):
        adaylar += _etiket_adlari(kasa)
    sinir = ayarlar.al("ses.ipucu_karakter")
    secilen: list[str] = []
    gorulen: set[str] = set()
    uzunluk = 0
    for a in adaylar:
        a = _temiz(a)
        if not a or a.casefold() in gorulen:
            continue
        if uzunluk + len(a) + 2 > sinir:
            break
        secilen.append(a)
        gorulen.add(a.casefold())
        uzunluk += len(a) + 2
    return secilen


def ipucu(kasa: "Kasa", ayarlar: "Ayarlar") -> str:
    """Whisper `initial_prompt` metni ("Krayen, Ayşe, Elif, Kadıköy."). Kısa süre önbelleklenir: her sözde
    veritabanı ve dosya okunmasın; sözlük değişince (yaz) önbellek boşalır."""
    anahtar = str(kasa.kok)
    simdi = time.monotonic()
    with _KILIT:
        if (o := _ONBELLEK.get(anahtar)) and simdi - o[0] < ONBELLEK_SANIYE:
            return o[1]
    liste = ipucu_listesi(kasa, ayarlar)
    metin = (", ".join(liste) + ".") if liste else ""
    with _KILIT:
        _ONBELLEK[anahtar] = (simdi, metin)
    return metin
