"""PDF okuma modunun araçları: `pdf_oku`, `pdf_ara`.

Dosya araçlarının izin kurallarını kullanır (okunabilir klasörler, izinler.dosya_oku). pypdf yalnızca araç
çalışırken içe aktarılır: mod kurulu değilken çekirdek yine açılır.
"""

from __future__ import annotations

import re

from tavren.araclar.dosya_araclari import Politika
from tavren.araclar.kayit import TOPLU, AracBaglami, AracHatasi, AracTanimi
from tavren.depolama.metin import normallestir


def _belge(b: AracBaglami, yol: str | None):
    try:
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError
    except ImportError as e:
        raise AracHatasi("PDF modu kurulu değil (pypdf yok). Kullanıcı panelde Ayarlar → Modlar'dan kurabilir.") from e
    pol = Politika(b)
    p = pol.coz(yol)
    if not p.is_file():
        raise AracHatasi(f"Dosya yok: {pol.gorunen(p)}")
    try:
        okuyucu = PdfReader(p)
        if okuyucu.is_encrypted and not okuyucu.decrypt(""):
            raise AracHatasi("PDF şifreli; şifresiz açılamıyor.")
    except (PdfReadError, ValueError, OSError) as e:
        raise AracHatasi(f"PDF açılamadı: {e}") from e
    return pol, p, okuyucu


def _sayfa_metni(okuyucu, i: int) -> str:
    try:
        return (okuyucu.pages[i].extract_text() or "").strip()
    except Exception as e:  # bozuk sayfa tüm belgeyi düşürmesin
        return f"[bu sayfa okunamadı: {e.__class__.__name__}]"


def sayfa_araligi(metin: str | None, toplam: int) -> list[int]:
    """"3", "2-5", "1,4,7-9" -> 0 tabanlı sıralı sayfa listesi. Boşsa hepsi."""
    if not metin or not str(metin).strip():
        return list(range(toplam))
    secilen: set[int] = set()
    for parca in str(metin).replace(" ", "").split(","):
        if not (m := re.fullmatch(r"(\d+)(?:-(\d+))?", parca)):
            raise AracHatasi(f"Sayfa aralığı anlaşılmadı: {parca!r} (ör. '3', '2-5', '1,4,7-9')")
        bas, son = int(m.group(1)), int(m.group(2) or m.group(1))
        if bas < 1 or son < bas:
            raise AracHatasi(f"Geçersiz aralık: {parca}")
        secilen.update(range(bas - 1, min(son, toplam)))
    if not secilen:
        raise AracHatasi(f"Belgede {toplam} sayfa var; istenen sayfalar yok.")
    return sorted(secilen)


def _oku(b: AracBaglami, g: dict) -> str:
    pol, p, okuyucu = _belge(b, g.get("yol"))
    toplam = len(okuyucu.pages)
    azami = b.ayarlar().al("mod_pdf.azami_karakter")
    parcalar, uzunluk, son = [], 0, None
    sayfalar = sayfa_araligi(g.get("sayfalar"), toplam)
    for i in sayfalar:
        metin = _sayfa_metni(okuyucu, i)
        blok = f"--- sayfa {i + 1} ---\n{metin or '[metin yok]'}"
        if parcalar and uzunluk + len(blok) > azami:
            break
        parcalar.append(blok[:azami])
        uzunluk += len(blok)
        son = i
    ust = f"{pol.gorunen(p)} · {toplam} sayfa"
    if (bilgi := okuyucu.metadata) and bilgi.title:
        ust += f" · başlık: {bilgi.title}"
    kalan = [i for i in sayfalar if son is not None and i > son]
    if kalan:
        ust += f" · sınıra gelindi, devamı için sayfalar='{kalan[0] + 1}-{kalan[-1] + 1}'"
    if all(blok.endswith("[metin yok]") for blok in parcalar):
        ust += " · seçilen sayfalarda metin yok (taranmış/resim PDF olabilir; OCR yok)"
    return ust + "\n\n" + "\n\n".join(parcalar)


def _ara(b: AracBaglami, g: dict) -> str:
    aranan = normallestir(str(g.get("metin") or "")).strip()
    if len(aranan) < 2:
        raise AracHatasi("Aranacak metin en az 2 harf olmalı.")
    pol, p, okuyucu = _belge(b, g.get("yol"))
    bulunan = []
    for i in range(len(okuyucu.pages)):
        metin = _sayfa_metni(okuyucu, i)
        normal = normallestir(metin)
        if (k := normal.find(aranan)) >= 0:
            bas = max(0, k - 120)
            alinti = " ".join(metin[bas:k + len(aranan) + 120].split())
            bulunan.append(f"- sayfa {i + 1} ({normal.count(aranan)} kez): …{alinti}…")
        if len(bulunan) >= 50:
            break
    if not bulunan:
        return f"{pol.gorunen(p)}: '{g.get('metin')}' bulunamadı ({len(okuyucu.pages)} sayfa)."
    return f"{pol.gorunen(p)}: {len(bulunan)} sayfada bulundu\n" + "\n".join(bulunan)


ARACLAR = (
    AracTanimi(
        "pdf_oku",
        "PDF metnini sayfa numaralarıyla okur. Uzun belgede önce pdf_ara, sonra yalnızca o sayfalar.",
        {"type": "object", "properties": {
            "yol": {"type": "string"},
            "sayfalar": {"type": "string", "description": "ör. '3', '2-5', '1,4,7-9'"},
            "toplu": TOPLU,
        }, "required": ["yol"]},
        _oku, "dosya", "izinler.dosya_oku", gunlukle=True),
    AracTanimi(
        "pdf_ara",
        "PDF dosyasında kelime/ifade arar; geçtiği sayfaları ve kısa alıntıyı verir (Türkçe harf duyarsız).",
        {"type": "object", "properties": {
            "yol": {"type": "string"},
            "metin": {"type": "string"},
            "toplu": TOPLU,
        }, "required": ["yol", "metin"]},
        _ara, "dosya", "izinler.dosya_oku", gunlukle=True),
)
