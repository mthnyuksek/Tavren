"""Ses araçları (v0.8): `sesli_gonder`; v0.15.3: `ses_sozlugu` (ses tanıma ipuçları, `ses/sozluk.py`).

Asistan her zaman yazıyla cevap verir; ses yalnızca kullanıcı açıkça isteyince gider. Araç MCP
sürecinde çalışır ama sesi kendisi üretmez: köprüyle ana sürece "şu metni seslendir" der
(`Orkestrator._ses_istegi`), ses orada üretilip o anki kanala (Telegram / panel) gönderilir.
Ses motoru ya da ses modeli yoksa araç modele hiç verilmez.
"""

from __future__ import annotations

from tavren.araclar.kayit import AracBaglami, AracHatasi, AracTanimi


def _gonder(b: AracBaglami, g: dict) -> str:
    metin = str(g.get("metin") or "").strip()
    if not metin:
        raise ValueError("'metin' boş olamaz")
    if b.kopru is None:
        raise AracHatasi("Ses gönderecek bir arayüz bağlı değil.")
    try:
        cevap = b.kopru({"tur": "ses", "metin": metin})
    except (OSError, ValueError) as e:
        raise AracHatasi(f"Asistan'nın ana sürecine ulaşılamadı ({e}).") from e
    if not cevap.get("tamam"):
        raise AracHatasi(str(cevap.get("neden") or "ses gönderilemedi"))
    return str(cevap.get("neden") or "Ses gönderildi.")


def _sozluk(b: AracBaglami, g: dict) -> str:
    from tavren.ses import sozluk
    islem = str(g.get("islem") or "listele")
    ham = g.get("kelimeler") or []
    kelimeler = [str(k) for k in (ham if isinstance(ham, list) else [ham])]
    if islem == "listele":
        liste = sozluk.oku(b.kasa)
        ipucu = sozluk.ipucu_listesi(b.kasa, b.ayarlar())
        return ((f"Ses sözlüğü ({len(liste)}): " + ", ".join(liste)) if liste else "Ses sözlüğü boş.") + \
            ("\nŞu an ses tanımaya giden ipucu: " + ", ".join(ipucu) if ipucu else "\nİpucu kapalı ya da boş.")
    if not kelimeler:
        raise ValueError("'kelimeler' boş olamaz")
    if islem == "ekle":
        yeni = sozluk.ekle(b.kasa, kelimeler)
        return ("Eklendi: " + ", ".join(yeni)) if yeni else "Hepsi zaten sözlükte."
    if islem == "sil":
        silinen = sozluk.sil(b.kasa, kelimeler)
        return ("Silindi: " + ", ".join(silinen)) if silinen else "Sözlükte böyle bir kelime yok."
    raise ValueError("islem ekle, sil ya da listele olmalı")


ARACLAR = (
    AracTanimi(
        "sesli_gonder",
        "Metni kendi sesinle seslendirip kullanıcının yazdığı yere (Telegram / panel) sesli mesaj olarak yollar. YALNIZCA açıkça sesli isterse ('sesli gönder', 'sesli anlat'); sesli mesaj atmış olması istek sayılmaz. Konuşur gibi yaz: Markdown, liste, bağlantı yok; sayıları okunduğu gibi. Sonra aynısını yazıyla tekrarlama.",
        {"type": "object", "properties": {
            "metin": {"type": "string"},
        }, "required": ["metin"]},
        _gonder, "ses", gunlukle=True,
    ),
    AracTanimi(
        "ses_sozlugu",
        "Ses tanıma ipucu sözlüğü: sesli konuşmada yanlış yazılan ya da sık geçen yeni bir isim/özel kelimeyi doğru yazılışıyla ekle. Sıradan kelime ekleme; liste kısa kalsın.",
        {"type": "object", "properties": {
            "islem": {"type": "string", "enum": ["ekle", "sil", "listele"], "description": "varsayılan listele"},
            "kelimeler": {"type": "array", "items": {"type": "string"}},
        }},
        _sozluk, "sistem", gunlukle=True,
    ),
)
