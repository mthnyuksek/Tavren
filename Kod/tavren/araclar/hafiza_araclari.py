"""Asistan'nın hafıza araçları: model geçmiş konuşmaları kendisi arar ve okur. Tek yazan araç `hafizaya_kaydet`
(v0.15): asistanın kendi kararıyla olgu kaydı. Sesli aramada konuşma özetlenmediği için hatırlanacak şey
yalnızca bununla kalır; kanal MCP sürecinin ortamından (`ASISTAN_KANAL`) gelir."""

from __future__ import annotations

import os

from tavren.araclar.kayit import TOPLU, AracBaglami, AracTanimi
from tavren.hafiza.etiketler import TURLER
from tavren.hafiza.olgular import TURLER as OLGU_TURLERI, Olgular

ORTAM_KANAL = "ASISTAN_KANAL"


def _kaydet(b: AracBaglami, g: dict) -> str:
    metin = " ".join(str(g.get("metin") or "").split())
    if not metin:
        raise ValueError("'metin' boş olamaz")
    if len(metin) > 500:
        raise ValueError("Olgu kısa olmalı (en fazla 500 karakter); tek bir bilgi yaz.")
    kanal = os.environ.get(ORTAM_KANAL) or "sohbet"
    no = Olgular(b.arama.db).ekle(str(g.get("tur") or "bilgi"), metin, bool(g.get("kalici")), b.saat(), kanal=kanal)
    return f"Kaydedildi (olgu #{no}). Kullanıcı panelde Hafıza → Olgular'dan görüp düzeltebilir."

_TARIH = {"type": "string", "description": "YYYY-AA-GG"}

ARACLAR: tuple[AracTanimi, ...] = (
    AracTanimi(
        "hafizada_ara",
        "Geçmiş konuşmalarda ve kayıtlı olgularda (arşiv dahil) arar; bağlamında olmayan geçmiş bir ayrıntı gerekince tahmin etme, ara. Etiket, metin ve tarih birlikte verilebilir (en az biri). Metinde kökü yaz ('martılar' değil 'martı'). Eşleşen olguları, konuşmaların özetini ve mesaj parçalarını döndürür.",
        {
            "type": "object",
            "properties": {
                "etiket": {"type": "string", "description": "tur:ad ya da ad (kisi, yer, konu, proje, olay)"},
                "metin": {"type": "string", "description": "kelime(ler), hepsi geçmeli"},
                "baslangic": _TARIH,
                "bitis": _TARIH,
                "adet": {"type": "integer", "description": "varsayılan 5"},
                "toplu": TOPLU,
            },
        },
        lambda b, g: b.arama.ara_metni(etiket=g.get("etiket"), metin=g.get("metin"), baslangic=g.get("baslangic"),
                                       bitis=g.get("bitis"), adet=int(g.get("adet") or 5)),
        "hafiza",
    ),
    AracTanimi(
        "bolumu_oku",
        "Bir konuşma bölümünün saatli birebir dökümü (numara hafizada_ara / konusmalari_listele sonucundan). Sayfalı.",
        {
            "type": "object",
            "properties": {
                "bolum": {"type": "integer"},
                "sayfa": {"type": "integer", "description": "varsayılan 1"},
                "toplu": TOPLU,
            },
            "required": ["bolum"],
        },
        lambda b, g: b.arama.oku_metni(int(g["bolum"]), int(g.get("sayfa") or 1)),
        "hafiza",
    ),
    AracTanimi(
        "konusmalari_listele",
        "Tarih aralığındaki konuşmaları (tarih, etiketler, kısa özet) listeler ('geçen salı ne konuştuk?'). Tek gün: baslangic = bitis.",
        {
            "type": "object",
            "properties": {"baslangic": _TARIH, "bitis": _TARIH,
                           "adet": {"type": "integer", "description": "varsayılan 30"}},
        },
        lambda b, g: b.arama.listele_metni(baslangic=g.get("baslangic"), bitis=g.get("bitis"),
                                           adet=int(g.get("adet") or 30)),
        "hafiza",
    ),
    AracTanimi(
        "etiketleri_listele",
        "Hafızadaki etiketleri ve kaç konuşmada geçtiklerini listeler.",
        {"type": "object", "properties": {"tur": {"type": "string", "enum": list(TURLER)}}},
        lambda b, g: b.arama.etiketler_metni(g.get("tur")),
        "hafiza",
    ),
)

ARACLAR += (
    AracTanimi(
        "hafizaya_kaydet",
        "Kalıcı hatırlaman gereken TEK bilgiyi olgu olarak kaydeder. Normal sohbette yalnızca kullanıcı 'not al / unutma / kaydet' derse (konuşmalar zaten özetlenir). Sesli aramada konuşma kaydedilmez: plan, tarih, karar, tercih, kişi bilgisini bununla kaydet, sohbeti değil. Bağlamı bilmeyen biri anlasın: tam cümle, mutlak tarih.",
        {"type": "object", "properties": {
            "metin": {"type": "string", "description": "ör. '28 Kasım Cuma 10:00'da diş randevusu var.'"},
            "tur": {"type": "string", "enum": list(OLGU_TURLERI), "description": "varsayılan bilgi"},
            "kalici": {"type": "boolean", "description": "true = değişmeyecek kişisel bilgi; geçici plan için false"},
            "toplu": TOPLU,
        }, "required": ["metin"]},
        _kaydet, "hafiza", gunlukle=True,
    ),
)

ADLAR: tuple[str, ...] = tuple(t.ad for t in ARACLAR)
