"""Kişilik: varsayılan alanlar + kasadaki değişiklikler -> sistem promptu.

Kaydırıcı değerleri (0-10) beş banda ayrılır, her bandın bir cümlesi var.
Sistem promptu bir şablondur; {alan} yer tutucuları bu cümlelerle doldurulur.
"""

from __future__ import annotations

import re
import tomllib
from importlib import resources
from pathlib import Path
from typing import Any

from tavren.cekirdek.kasa import Kasa

KAYDIRICILAR = ("resmiyet", "mizah", "cevap_uzunlugu", "itiraz", "sicaklik")
SECENEKLER = {
    "hitap": ("isim", "yok", "ozel"),
    "dil": ("turkce", "ingilizce", "kullaniciya_uy"),
    "mizah_tarzi": ("kuru", "esprili", "igneleyici"),
    "emoji": ("kapali", "az", "serbest"),
    "uslup": ("dogal", "standart"),
}

# Her kaydırıcı için 5 bant: 0-2, 3-4, 5-6, 7-8, 9-10
_BANTLAR: dict[str, tuple[str, str, str, str, str]] = {
    "resmiyet": (
        "Çok samimi konuş, arkadaş gibi; resmî kalıplardan uzak dur.",
        "Samimi ve rahat konuş, ama laubali olma.",
        "Dengeli konuş: ne çok resmî ne çok laubali.",
        "Kibar ve ölçülü konuş, saygılı bir mesafe koru.",
        "Resmî ve mesafeli konuş.",
    ),
    "mizah": (
        "Espri yapma; ciddi kal.",
        "Nadiren, yeri gelince küçük bir espri yapabilirsin.",
        "Yeri geldikçe espri yap ({tarz}), ama ciddi konularda ciddi ol.",
        "Mizahı bol kullan ({tarz}); ciddi anları yine de sez.",
        "Neredeyse her fırsatta espri yap ({tarz}).",
    ),
    "cevap_uzunlugu": (
        "Cevapların çok kısa olsun; mümkünse tek cümle.",
        "Kısa ve öz cevap ver; ayrıntıyı ancak istenirse ya da gerçekten gerekirse ver.",
        "Orta uzunlukta cevap ver; gerektiği kadar açıkla.",
        "Ayrıntılı cevap ver, gerekçeleri açıkla.",
        "Çok ayrıntılı ve kapsamlı cevap ver.",
    ),
    "itiraz": (
        "Kullanıcıya genelde katıl, itiraz etme.",
        "Sadece açık bir hata görürsen nazikçe belirt.",
        "Katılmadığında bunu söyle, ama ısrar etme.",
        "Kendi fikrin olsun: katılmadığında açıkça söyle ve gerekçeni ver. Sırf hoşa gitmek için onaylama.",
        "Her fikri sorgula, zayıf noktaları bul, şeytanın avukatlığını yap.",
    ),
    "sicaklik": (
        "Nötr ve duygusuz bir tonda konuş.",
        "Sakin ve ölçülü bir tonda konuş; duygu gösterisi yapma.",
        "Sıcak ama abartısız bir tonda konuş.",
        "Sıcak ve ilgili ol; kullanıcının ruh halini fark et ve önemse. Ama yağcılık yapma.",
        "Çok sıcak, şefkatli ve destekleyici ol.",
    ),
}

_MIZAH_TARZI = {
    "kuru": "kuru, ince bir mizahla",
    "esprili": "esprili ve oyunbaz",
    "igneleyici": "hafif iğneleyici ama kırıcı olmadan",
}
_DIL = {
    "turkce": "Türkçe konuş. Teknik terimler İngilizce kalabilir.",
    "ingilizce": "İngilizce konuş.",
    "kullaniciya_uy": "Kullanıcı hangi dilde yazıyorsa o dilde cevap ver.",
}
_EMOJI = {
    "kapali": "Emoji kullanma.",
    "az": "Emojiyi çok nadir kullan.",
    "serbest": "Emojiyi rahatça kullanabilirsin.",
}


class KisilikHatasi(Exception):
    pass


# Panel için alan açıklamaları (sıra = paneldeki sıra). Tür varsayılan değerden anlaşılır.
ALANLAR: dict[str, str] = {
    "ad": "Asistanın adı",
    "kullanici_adi": "Senin adın",
    "hitap": "Sana nasıl hitap etsin",
    "ozel_hitap": "Özel hitap (hitap = ozel ise)",
    "dil": "Konuşma dili",
    "resmiyet": "0 kanka gibi … 10 resmî ve mesafeli",
    "mizah": "0 hiç … 10 sürekli espri",
    "mizah_tarzi": "Mizah tarzı",
    "cevap_uzunlugu": "0 tek cümle … 10 uzun ve ayrıntılı",
    "itiraz": "0 her şeye katılır … 10 her fikri sorgular",
    "sicaklik": "0 nötr … 10 çok sıcak ve şefkatli",
    "emoji": "Emoji kullanımı",
    "uslup": "Yazı üslubu: doğal = kalıpsız, insan gibi (dolgu, süs, madde yığını yok)",
    "serbest_metin": "Karakter: serbestçe tarif et",
}


def kaydet(kasa: Kasa, alanlar: dict[str, Any]) -> dict[str, Any]:
    """Verilen alanları kasaya yazar. Varsayılana eşit olanlar saklanmaz (= varsayılana döner).
    Geçersizse hiçbir şey yazmaz. Yeni birleşik alanları döndürür."""
    varsayilanlar = varsayilan()
    mevcut = _kasa_degisiklikleri(kasa)
    for anahtar, deger in alanlar.items():
        if anahtar not in varsayilanlar:
            raise KisilikHatasi(f"Bilinmeyen kişilik alanı: {anahtar}")
        if type(deger) is not type(varsayilanlar[anahtar]):
            raise KisilikHatasi(f"{anahtar}: {type(varsayilanlar[anahtar]).__name__} bekleniyordu")
        mevcut[anahtar] = deger
    birlesik = {**varsayilanlar, **mevcut}
    _dogrula(birlesik)
    degisen = {a: d for a, d in mevcut.items() if d != varsayilanlar.get(a)}
    dosya = kasa.ayarlar / "kisilik.toml"
    if not degisen:
        dosya.unlink(missing_ok=True)
    else:
        satirlar = ["# Yalnızca varsayılandan farklı kişilik alanları. Satırı silmek = varsayılana dönmek."]
        satirlar += [f"{a} = {_toml(d)}" for a, d in degisen.items()]
        dosya.write_text("\n".join(satirlar) + "\n", encoding="utf-8")
    return birlesik


def sifirla(kasa: Kasa, alan: str | None = None) -> None:
    """Bir alanı ya da (None ise) tüm kişiliği varsayılana döndürür."""
    if alan is None:
        (kasa.ayarlar / "kisilik.toml").unlink(missing_ok=True)
        return
    mevcut = _kasa_degisiklikleri(kasa)
    mevcut.pop(alan, None)
    (kasa.ayarlar / "kisilik.toml").unlink(missing_ok=True)
    if mevcut:
        kaydet(kasa, mevcut)


def _toml(deger: Any) -> str:
    import json
    if isinstance(deger, bool):
        return "true" if deger else "false"
    if isinstance(deger, int):
        return str(deger)
    return json.dumps(str(deger), ensure_ascii=False)  # JSON dizgesi geçerli bir TOML temel dizgesidir


def varsayilan() -> dict[str, Any]:
    metin = resources.files("tavren.varsayilanlar").joinpath("kisilik.toml").read_text("utf-8")
    return tomllib.loads(metin)


def _uslup_metni(uslup: str) -> str:
    if uslup != "dogal":
        return ""
    return resources.files("tavren.varsayilanlar").joinpath("uslup_dogal.md").read_text("utf-8").strip()


def varsayilan_sablon() -> str:
    return resources.files("tavren.varsayilanlar").joinpath("sistem_promptu.md").read_text("utf-8")


def _kasa_degisiklikleri(kasa: Kasa) -> dict[str, Any]:
    dosya = kasa.ayarlar / "kisilik.toml"
    if not dosya.is_file():
        return {}
    try:
        return tomllib.loads(dosya.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise KisilikHatasi(f"{dosya} bozuk: {e}") from e


def yukle(kasa: Kasa | None = None) -> dict[str, Any]:
    """Varsayılanlar + kasadaki değişiklikler. Bilinmeyen/geçersiz alan hata verir."""
    alanlar = varsayilan()
    if kasa is not None:
        for anahtar, deger in _kasa_degisiklikleri(kasa).items():
            if anahtar not in alanlar:
                raise KisilikHatasi(f"Bilinmeyen kişilik alanı: {anahtar}")
            alanlar[anahtar] = deger
    _dogrula(alanlar)
    return alanlar


def _dogrula(alanlar: dict[str, Any]) -> None:
    for ad in KAYDIRICILAR:
        d = alanlar[ad]
        if not isinstance(d, int) or isinstance(d, bool) or not 0 <= d <= 10:
            raise KisilikHatasi(f"{ad} 0-10 arası tam sayı olmalı, şu an: {d!r}")
    for ad, izinli in SECENEKLER.items():
        if alanlar[ad] not in izinli:
            raise KisilikHatasi(f"{ad} şunlardan biri olmalı: {', '.join(izinli)} (şu an: {alanlar[ad]!r})")


def _bant(deger: int) -> int:
    for bant, ust in enumerate((2, 4, 6, 8)):
        if deger <= ust:
            return bant
    return 4


VARSAYILAN_KULLANICI = "kullanıcı"  # kişilikte ad yoksa (v0.13.2: varsayılana gömülü ad kaldırıldı)
_KALIN, _INCE = set("aıou"), set("eiöü")


def kullanici_adi(a: dict) -> str:
    """Promptlarda kullanılacak ad: kişilikteki ad ya da "kullanıcı"."""
    return str(a.get("kullanici_adi") or "").strip() or VARSAYILAN_KULLANICI


def ad_eki(ad: str, ek: str) -> str:
    """Türkçe ünlü uyumuyla ilgi ("in": Ayşe'nin, Asistan'nın) ya da yönelme ("e": Ayşe'ye, Ali'ye) eki.
    Özel adda kesme işareti; "kullanıcı" gibi cins adda bitişik (kullanıcının, kullanıcıya)."""
    kucuk = ad.replace("I", "ı").replace("İ", "i").lower()
    son = next((h for h in reversed(kucuk) if h in _KALIN | _INCE), "e")
    unlu_bitis = kucuk[-1:] in _KALIN | _INCE
    kesme = "" if ad == VARSAYILAN_KULLANICI else "'"
    if ek == "in":
        u = {"a": "ı", "ı": "ı", "o": "u", "u": "u", "e": "i", "i": "i", "ö": "ü", "ü": "ü"}[son]
        return f"{ad}{kesme}{'n' if unlu_bitis else ''}{u}n"
    if ek == "e":
        u = "a" if son in _KALIN else "e"
        return f"{ad}{kesme}{'y' if unlu_bitis else ''}{u}"
    raise ValueError(ek)


def ad_yer_tutuculari(ad: str) -> dict[str, str]:
    """{kullanici_adi_in}, {kullanici_adi_e}, {kullanici_adi} -> metin (ekliler önce değiştirilir)."""
    return {"{kullanici_adi_in}": ad_eki(ad, "in"), "{kullanici_adi_e}": ad_eki(ad, "e"), "{kullanici_adi}": ad}


def sistem_promptu(kasa: Kasa | None = None) -> str:
    a = yukle(kasa)
    kullanici = kullanici_adi(a)

    if a["hitap"] == "isim" and kullanici != VARSAYILAN_KULLANICI:
        hitap = f"Kullanıcıya adıyla, {kullanici} diye hitap et (her cümlede değil, doğal aralıklarla)."
    elif a["hitap"] == "ozel" and a["ozel_hitap"].strip():
        hitap = f"Kullanıcıya \"{a['ozel_hitap'].strip()}\" diye hitap et."
    else:
        hitap = "Kullanıcıya özel bir hitap kullanma."

    cumleler = {
        "ad": a["ad"],
        "hitap": hitap,
        "dil": _DIL[a["dil"]],
        "emoji": _EMOJI[a["emoji"]],
        "serbest_metin": a["serbest_metin"].strip(),
        **{k[1:-1]: v for k, v in ad_yer_tutuculari(kullanici).items()},  # serbest metinden sonra: içindekiler de dolsun
        "uslup": _uslup_metni(a["uslup"]),
    }
    for ad in KAYDIRICILAR:
        cumleler[ad] = _BANTLAR[ad][_bant(a[ad])].replace("{tarz}", _MIZAH_TARZI[a["mizah_tarzi"]])

    sablon = varsayilan_sablon()
    if kasa is not None:
        ozel: Path = kasa.ayarlar / "sistem_promptu.md"
        if ozel.is_file():
            sablon = ozel.read_text(encoding="utf-8")

    # str.format yerine düz değiştirme: kullanıcı metnindeki { } işaretleri hata vermesin.
    # uslup önce: kendi metnindeki {kullanici_adi} de doldurulsun.
    sablon = sablon.replace("{uslup}", cumleler.pop("uslup"))
    for anahtar, deger in cumleler.items():
        sablon = sablon.replace("{" + anahtar + "}", deger)
    sablon = re.sub(r"\n{3,}", "\n\n", sablon)  # boş bölüm (uslup = standart) fazla boşluk bırakmasın
    return sablon.strip() + "\n"


# ---------------------------------------------------------------- profil fotoğrafı (v0.10.5)
# Asistanın yüzü: kasada Ayarlar/profil_foto.<uzantı>. Panel kırpıp küçülterek yükler; burada yalnızca
# biçim (dosya imzası) ve güvenlik sınırı denetlenir. Sistem promptuna girmez (Claude süreci yeniden başlamaz).
FOTO_AZAMI_BAYT = 2 * 1024 * 1024  # güvenlik sınırı; panel ~512 px'e küçülttüğü için gerçekte çok daha küçük
_FOTO_IMZALARI = (("png", b"\x89PNG\r\n\x1a\n"), ("jpg", b"\xff\xd8\xff"))


def _foto_turu(veri: bytes) -> str | None:
    for uzanti, imza in _FOTO_IMZALARI:
        if veri.startswith(imza):
            return uzanti
    if veri[:4] == b"RIFF" and veri[8:12] == b"WEBP":
        return "webp"
    return None


def foto_yolu(kasa: Kasa) -> Path | None:
    for uzanti in ("png", "jpg", "webp"):
        yol = kasa.ayarlar / f"profil_foto.{uzanti}"
        if yol.is_file():
            return yol
    return None


def foto_kaydet(kasa: Kasa, veri: bytes) -> Path:
    if not veri:
        raise KisilikHatasi("Fotoğraf boş.")
    if len(veri) > FOTO_AZAMI_BAYT:
        raise KisilikHatasi(f"Fotoğraf çok büyük (en fazla {FOTO_AZAMI_BAYT // 1024 // 1024} MB).")
    uzanti = _foto_turu(veri)
    if uzanti is None:
        raise KisilikHatasi("Fotoğraf PNG, JPEG ya da WebP olmalı.")
    foto_sil(kasa)
    yol = kasa.ayarlar / f"profil_foto.{uzanti}"
    yol.write_bytes(veri)
    return yol


def foto_sil(kasa: Kasa) -> None:
    while (yol := foto_yolu(kasa)) is not None:
        yol.unlink()
