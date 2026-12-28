"""Skill hafızası (v0.10).

Her skill kasanın `Asistan_Alani/Skiller/` klasöründe bir `.md` dosyasıdır:

    ---
    ad: gunluk-yazma
    aciklama: Şu durumda oku: kullanıcı günlüğe yaz dediğinde ya da bir konu kapandığında.
    ---
    (serbest uzunlukta içerik)

Ad dosya adıdır (başlıktaki `ad` yalnızca bilgi; dosya adı esastır). Modele yalnızca ad + açıklama
gider, içeriği gerektiğinde `skill_oku` ile açar. Dosyalar her seferinde diskten okunur.

Yazma/silme yalnızca buradan geçer: eski hâl `Sistem/Yedekler/skiller/`e kopyalanır (Asistan oraya
erişemez) ve `skill_degisiklikleri` tablosuna kaydedilir; panel bunu gösterir. Asistan silemez,
yalnızca kullanıcı (panel) siler. Klasör yolu kasaya göreli: kuruluma/kullanıcıya bağlı bir şey yok.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from tavren.hafiza.arsiv import tahmini_token, zaman_metni

if TYPE_CHECKING:
    from tavren.cekirdek.kasa import Kasa

KLASOR_ADI = "Skiller"
AZAMI_ICERIK_KARAKTER = 200_000
AD_KALIBI = re.compile(r"^[a-z0-9][a-z0-9_-]{0,59}$")
_BASLIK = re.compile(r"\A---[ \t]*\r?\n(?P<ust>.*?)\r?\n---[ \t]*(?:\r?\n|\Z)(?P<govde>.*)\Z", re.S)
_AD_ANAHTARLARI = ("ad", "name")
_ACIKLAMA_ANAHTARLARI = ("aciklama", "açıklama", "description")


class SkillHatasi(ValueError):
    """Geçersiz ad/açıklama, olmayan skill... (kullanıcıya ve modele gösterilir)."""


@dataclass(frozen=True)
class Skill:
    ad: str
    aciklama: str
    icerik: str
    boyut: int            # bayt
    degisti: str          # dosya değişme zamanı (yerel, "YYYY-AA-GG SS:DD")
    yerlesik: bool = False  # uygulamayla gelen (varsayilanlar/skiller/): silinmez, değiştirilmez (v0.12.2)


@dataclass(frozen=True)
class HataliSkill:
    dosya: str
    neden: str


@dataclass(frozen=True)
class Degisiklik:
    id: int
    zaman: str
    ad: str
    kaynak: str
    islem: str
    eski: str | None
    yeni: str | None
    yedek: str | None


# ------------------------------------------------------------------ yollar
def klasor(kasa: "Kasa") -> Path:
    return kasa.asistan_alani / KLASOR_ADI


def yerlesik_klasor() -> Path:
    """Uygulamayla gelen skill'ler (v0.12.2): sistem promptunu kısaltmak için ayrıntı buraya taşınır."""
    return Path(__file__).resolve().parent.parent / "varsayilanlar" / "skiller"


def yerlesik_mi(ad: str) -> bool:
    """Uygulamayla gelen (değiştirilemez) skill adı mı: varsayilanlar/skiller/ ya da bir yerleşik modun skill'i (v0.17)."""
    if not AD_KALIBI.match(str(ad or "")):
        return False
    return (yerlesik_klasor() / f"{ad}.md").is_file() or ad in _mod_skilleri()


def _mod_skilleri(kasa: "Kasa | None" = None) -> dict:
    """Modların skill'leri (v0.17, v0.22): kasa verilirse yalnızca o kasada kullanılabilir modlarınki."""
    from tavren import modlar
    try:
        if kasa is None:
            return modlar.skill_dosyalari()
        from tavren.cekirdek.ayarlar import Ayarlar
        return modlar.skill_dosyalari(Ayarlar(kasa))
    except Exception:  # mod sistemi bozuksa skill'ler yine çalışsın
        return {}


def _yerlesik_engeli(ad: str) -> None:
    if yerlesik_mi(ad):
        raise SkillHatasi(f"'{ad}' uygulamayla gelen yerleşik bir skill; silinemez, değiştirilemez. "
                          "Ek bilgi için başka adla kendi skill'ini yaz.")


def yedek_klasoru(kasa: "Kasa") -> Path:
    return kasa.yedekler / "skiller"


def _yol(kasa: "Kasa", ad: str) -> Path:
    return klasor(kasa) / f"{ad_dogrula(ad)}.md"


# ------------------------------------------------------------------ biçim
def ad_dogrula(ad: str) -> str:
    ad = str(ad or "").strip()
    if not AD_KALIBI.match(ad):
        raise SkillHatasi("Skill adı küçük harf, rakam, '-' ve '_' olmalı (Türkçe harf ve boşluk yok, "
                          f"en fazla 60 karakter), ör. 'gunluk-yazma'. Verilen: {ad!r}")
    return ad


def _tek_satir(metin: str) -> str:
    return " ".join(str(metin or "").split())


def ayristir(metin: str) -> tuple[dict[str, str], str]:
    """Başlık (anahtar: değer satırları) + gövde. Başlık yoksa SkillHatasi."""
    m = _BASLIK.match(metin.lstrip("﻿"))
    if not m:
        raise SkillHatasi("Dosya '---' ile başlayan bir başlıkla başlamıyor (ad ve aciklama satırları).")
    alanlar: dict[str, str] = {}
    for satir in m["ust"].splitlines():
        if ":" in satir and not satir.lstrip().startswith("#"):
            anahtar, _, deger = satir.partition(":")
            deger = deger.strip()
            if len(deger) >= 2 and deger[0] == deger[-1] and deger[0] in "\"'":
                deger = deger[1:-1]
            alanlar[anahtar.strip().lower()] = deger
    return alanlar, m["govde"].lstrip("\r\n")


def _aciklama(alanlar: dict[str, str]) -> str:
    return _tek_satir(next((alanlar[a] for a in _ACIKLAMA_ANAHTARLARI if alanlar.get(a)), ""))


def birlestir(ad: str, aciklama: str, icerik: str) -> str:
    """Dosya metni. Açıklama tek satır; tırnak gerektirmeyen basit biçim."""
    return f"---\nad: {ad}\naciklama: {_tek_satir(aciklama)}\n---\n\n{icerik.strip()}\n"


def _skill(yol: Path, yerlesik: bool = False) -> Skill:
    metin = yol.read_text(encoding="utf-8", errors="replace")
    alanlar, govde = ayristir(metin)
    aciklama = _aciklama(alanlar)
    if not aciklama:
        raise SkillHatasi("Başlıkta 'aciklama' yok ya da boş.")
    st = yol.stat()
    return Skill(yol.stem, aciklama, govde, st.st_size, f"{datetime.fromtimestamp(st.st_mtime):%Y-%m-%d %H:%M}",
                 yerlesik)


# ------------------------------------------------------------------ okuma
def tara(kasa: "Kasa") -> tuple[list[Skill], list[HataliSkill]]:
    """Yerleşik skill'ler + klasördeki skill'ler (ada göre) + okunamayanlar. Her çağrıda diskten."""
    from tavren import modlar
    with modlar.goruntu():  # kasadaki her skill adı için mod klasörleri yeniden taranmasın
        return _tara(kasa)


def _tara(kasa: "Kasa") -> tuple[list[Skill], list[HataliSkill]]:
    iyiler, hatalilar = [], []
    yk = yerlesik_klasor()
    for yol in sorted(yk.glob("*.md") if yk.is_dir() else [], key=lambda p: p.name.lower()):
        try:
            iyiler.append(_skill(yol, yerlesik=True))
        except (SkillHatasi, OSError) as e:  # pragma: no cover - paket bozuksa
            hatalilar.append(HataliSkill(f"(yerleşik) {yol.name}", str(e)))
    adlar = {s.ad for s in iyiler}
    for ad, (yol, _) in sorted(_mod_skilleri(kasa).items()):
        if ad in adlar:
            continue
        try:
            iyiler.append(_skill(yol, yerlesik=True))
        except (SkillHatasi, OSError) as e:  # pragma: no cover - paket bozuksa
            hatalilar.append(HataliSkill(f"(mod) {yol.name}", str(e)))
    k = klasor(kasa)
    if not k.is_dir():
        return iyiler, hatalilar
    for yol in sorted(k.glob("*.md"), key=lambda p: p.name.lower()):
        if not yol.is_file() or yol.name.startswith("."):
            continue
        if yerlesik_mi(yol.stem):
            hatalilar.append(HataliSkill(yol.name, "yerleşik bir skill'in adı; bu dosya yok sayılıyor (yeniden adlandır)"))
            continue
        if not AD_KALIBI.match(yol.stem):
            hatalilar.append(HataliSkill(yol.name, "dosya adı geçerli bir skill adı değil (küçük harf, rakam, - _)"))
            continue
        try:
            iyiler.append(_skill(yol))
        except (SkillHatasi, OSError) as e:
            hatalilar.append(HataliSkill(yol.name, str(e)))
    return iyiler, hatalilar


def listele(kasa: "Kasa") -> list[Skill]:
    return tara(kasa)[0]


def oku(kasa: "Kasa", ad: str) -> Skill:
    if AD_KALIBI.match(str(ad or "")) and (yerlesik_klasor() / f"{ad}.md").is_file():
        return _skill(yerlesik_klasor() / f"{ad}.md", yerlesik=True)
    if ad in (ms := _mod_skilleri()):
        if ad not in _mod_skilleri(kasa):
            raise SkillHatasi(f"'{ad}' skill'i {ms[ad][1].baslik} modunun; mod kapalı ya da onaysız "
                              "(Ayarlar → Modlar).")
        return _skill(ms[ad][0], yerlesik=True)
    yol = _yol(kasa, ad)
    if not yol.is_file():
        var = ", ".join(s.ad for s in listele(kasa)) or "hiç skill yok"
        raise SkillHatasi(f"'{ad}' adında skill yok. Var olanlar: {var}")
    return _skill(yol)


def dizin(kasa: "Kasa") -> dict[str, str]:
    """ad -> açıklama (modele giden kısım). Yerleşikler 🔒 ile işaretli."""
    return {s.ad: ("🔒 " if s.yerlesik else "") + s.aciklama for s in listele(kasa)}


def dizin_tokeni(d: dict[str, str]) -> int:
    return sum(tahmini_token(f"- {ad}: {ac}\n") for ad, ac in d.items())


def boyut_uyarisi(d: dict[str, str], sinir: int) -> str | None:
    t = dizin_tokeni(d)
    if t <= sinir:
        return None
    return (f"Skill açıklamalarının toplamı ~{t} token, uyarı sınırı {sinir}. Açıklamalar her mesajda modele "
            "gidiyor: kısalt ya da benzer skill'leri birleştir.")


# ------------------------------------------------------------------ yazma
def _yedekle(kasa: "Kasa", yol: Path, saat: datetime) -> str:
    hedef_klasor = yedek_klasoru(kasa)
    hedef_klasor.mkdir(parents=True, exist_ok=True)
    damga = saat.astimezone().strftime("%Y%m%d_%H%M%S")
    hedef = hedef_klasor / f"{yol.stem}_{damga}.md"
    sira = 1
    while hedef.exists():
        sira += 1
        hedef = hedef_klasor / f"{yol.stem}_{damga}_{sira}.md"
    hedef.write_bytes(yol.read_bytes())
    return hedef.relative_to(kasa.kok).as_posix()


def _kaydet(db: sqlite3.Connection, saat: datetime, ad: str, kaynak: str, islem: str,
            eski: str | None, yeni: str | None, yedek: str | None) -> int:
    imlec = db.execute(
        "INSERT INTO skill_degisiklikleri (zaman, ad, kaynak, islem, eski, yeni, yedek) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (zaman_metni(saat), ad, kaynak, islem, eski, yeni, yedek))
    db.commit()
    return imlec.lastrowid


def yaz(kasa: "Kasa", db: sqlite3.Connection, ad: str, aciklama: str, icerik: str, kaynak: str,
        saat: datetime, azami_aciklama: int = 300) -> tuple[Skill, str]:
    """Oluşturur ya da tamamen değiştirir. (skill, islem) döndürür; islem: olustur / degistir / ayni."""
    _yerlesik_engeli(ad)
    yol = _yol(kasa, ad)
    aciklama = _tek_satir(aciklama)
    icerik = str(icerik or "")
    if not aciklama:
        raise SkillHatasi("Açıklama boş olamaz. Biçim: \"Şu durumda oku: ...\" (1-2 cümle).")
    if len(aciklama) > azami_aciklama:
        raise SkillHatasi(f"Açıklama çok uzun ({len(aciklama)} karakter, en fazla {azami_aciklama}). "
                          "Ayrıntıyı içeriğe koy; açıklama yalnızca ne zaman okunacağını söylesin.")
    if not icerik.strip():
        raise SkillHatasi("İçerik boş olamaz.")
    if len(icerik) > AZAMI_ICERIK_KARAKTER:
        raise SkillHatasi("İçerik çok büyük.")
    yeni = birlestir(yol.stem, aciklama, icerik)
    eski = yol.read_text(encoding="utf-8", errors="replace") if yol.is_file() else None
    if eski == yeni:
        return _skill(yol), "ayni"
    yedek = _yedekle(kasa, yol, saat) if eski is not None else None
    yol.parent.mkdir(parents=True, exist_ok=True)
    yol.write_text(yeni, encoding="utf-8", newline="\n")
    islem = "degistir" if eski is not None else "olustur"
    _kaydet(db, saat, yol.stem, kaynak, islem, eski, yeni, yedek)
    return _skill(yol), islem


def sil(kasa: "Kasa", db: sqlite3.Connection, ad: str, kaynak: str, saat: datetime) -> str:
    """Yalnızca kullanıcı için (panel/CLI): eski hâl yedeğe gider, kayda geçer. Yedek yolunu döndürür."""
    _yerlesik_engeli(ad)
    yol = _yol(kasa, ad)
    if not yol.is_file():
        raise SkillHatasi(f"'{ad}' adında skill yok.")
    eski = yol.read_text(encoding="utf-8", errors="replace")
    yedek = _yedekle(kasa, yol, saat)
    yol.unlink()
    _kaydet(db, saat, yol.stem, kaynak, "sil", eski, None, yedek)
    return yedek


def gecmis(db: sqlite3.Connection, adet: int = 100, sonra: int = 0) -> list[Degisiklik]:
    return [Degisiklik(*s) for s in db.execute(
        "SELECT id, zaman, ad, kaynak, islem, eski, yeni, yedek FROM skill_degisiklikleri WHERE id > ? "
        "ORDER BY id DESC LIMIT ?", (sonra, adet))]


def son_degisiklik_id(db: sqlite3.Connection) -> int:
    return db.execute("SELECT COALESCE(MAX(id), 0) FROM skill_degisiklikleri").fetchone()[0]


# ------------------------------------------------------------------ modele giden metinler
def sistem_bolumu(d: dict[str, str]) -> str:
    """Sistem promptundaki bölüm. Liste o anki anlık görüntüdür; sonraki değişiklikler mesajlara not olarak
    eklenir (orkestratör), böylece skill değişince sistem promptu değişip süreç yeniden başlamaz."""
    satirlar = [
        "## Skill'lerin",
        "Skill, belli bir durumda nasıl davranacağını anlatan kendi talimat dosyandır. Aşağıda yalnızca adları "
        "ve ne zaman okunacakları var. Bir mesaj ya da yapacağın iş bir skill'in açıklamasına uyuyorsa, "
        "cevaplamadan ya da işe başlamadan önce `skill_oku` ile o skill'i aç ve ona göre davran. Açıklamayı "
        "tahminle doldurma; içeriği okumadan skill'deki kurala göre davrandığını varsayma.",
        "Yeni bir kalıcı kural, tercih ya da yöntem öğrenirsen (ör. bir işin nasıl yapılacağı) `skill_yaz` ile "
        "skill yap ya da var olanı güncelle; değiştirmeden önce mevcut içeriği oku ki bir şey kaybolmasın. "
        "Her değişiklik eski hâliyle kullanıcıya görünür. Skill silemezsin. 🔒 işaretliler uygulamayla gelen "
        "yerleşik skill'lerdir: okursun ama değiştiremezsin.",
        "Liste sonradan değişirse kullanıcı mesajının sonunda \"[Skill listesi değişti: ...]\" notu gelir; o not "
        "bu listeyi günceller (kullanıcı yazmadı, sistem ekledi).",
    ]
    if d:
        satirlar.append("")
        satirlar += [f"- `{ad}`: {ac}" for ad, ac in d.items()]
    else:
        satirlar.append("\nŞu an hiç skill yok.")
    return "\n".join(satirlar)


def fark(bilinen: dict[str, str], guncel: dict[str, str]) -> dict | None:
    """Modelin bildiği listeden bu yana ne değişti: {"degisen": {ad: aciklama}, "kaldirilan": [ad]}."""
    degisen = {ad: ac for ad, ac in guncel.items() if bilinen.get(ad) != ac}
    kaldirilan = [ad for ad in bilinen if ad not in guncel]
    return {"degisen": degisen, "kaldirilan": kaldirilan} if degisen or kaldirilan else None


def uygula(bilinen: dict[str, str], f: dict) -> dict[str, str]:
    yeni = {ad: ac for ad, ac in bilinen.items() if ad not in f.get("kaldirilan", [])}
    yeni.update(f.get("degisen", {}))
    return yeni


def not_metni(f: dict) -> str:
    """Kullanıcı mesajına eklenen not (arşivdeki `ek.skiller`den her seferinde aynı biçimde üretilir)."""
    parcalar = [f"yeni/güncel `{ad}`: {ac}" for ad, ac in f.get("degisen", {}).items()]
    parcalar += [f"kaldırıldı `{ad}`" for ad in f.get("kaldirilan", [])]
    return "[Skill listesi değişti: " + "; ".join(parcalar) + "]"
