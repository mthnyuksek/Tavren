"""Mod sekmesinden dosya yükleme (v0.20) ve modun araçlarının yüklenen dosyaları okuması.

Dosyalar yalnızca modun kendi klasörüne gider: `<kasa>/Sistem/Mod_Verisi/<mod>/yuklemeler/[alt/klasor/]`.
Mod başka bir yere (başka modun verisi, Alan/, Asistan_Alani/) yazamaz:
- Dosya adında klasör ayırıcı, `..`, denetim karakteri ya da baştaki nokta varsa **reddedilir** (temizlenmez).
- Alt klasör yalnızca `[A-Za-z0-9_-]` parçalarından (en fazla 3 düzey).
- Boyut sınırı `modlar.yukleme_mb` (mod.toml `[yukleme] azami_mb` daha küçükse o).
- Uzantı: mod.toml `[yukleme] uzantilar` (yoksa VARSAYILAN_UZANTILAR); sekme isteğinde daha da daraltılabilir.
  Çalıştırılabilir uzantılar (YASAK_UZANTILAR) her durumda reddedilir.
- Aynı ad varsa üzerine yazılmaz: ada zaman damgası eklenir.
Yüklenen dosyalar HTTP'den geri sunulmaz (yalnızca modun araçları okur).
"""

from __future__ import annotations

import io
import re
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

KLASOR_ADI = "yuklemeler"
VARSAYILAN_UZANTILAR = (
    ".txt", ".md", ".csv", ".json", ".xml", ".yaml", ".yml", ".toml", ".log",
    ".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".py", ".java", ".js", ".ts", ".cs", ".go", ".rs",
    ".kt", ".swift", ".php", ".rb", ".sql", ".html", ".css", ".ipynb",
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".pdf", ".zip",
)
YASAK_UZANTILAR = frozenset({".exe", ".dll", ".bat", ".cmd", ".com", ".ps1", ".psm1", ".vbs", ".vbe", ".jse", ".wsf",
                             ".msi", ".msp", ".scr", ".lnk", ".reg", ".hta", ".cpl", ".jar", ".sys", ".so", ".dylib"})
METIN_UZANTILARI = frozenset(u for u in VARSAYILAN_UZANTILAR
                             if u not in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".pdf", ".zip"))
_KONTROL = re.compile(r"[\x00-\x1f\x7f]")
_YASAK_KARAKTER = re.compile(r'[<>:"|?*]')
_PARCA = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
_UZANTI = re.compile(r"^\.[a-z0-9]{1,10}$")
_WINDOWS_AYRILMIS = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
AZAMI_ZIP_UYESI = 200


class YuklemeHatasi(ValueError):
    def __init__(self, mesaj: str, durum: int = 400):
        super().__init__(mesaj)
        self.durum = durum


def uzanti_listesi(deger: Any) -> tuple[str, ...]:
    """mod.toml / sekme isteğindeki uzantıları denetler: '.cpp' biçimi, küçük harf. Bozuksa YuklemeHatasi."""
    if isinstance(deger, str):
        deger = [x for x in re.split(r"[,;\s]+", deger) if x]
    if not isinstance(deger, (list, tuple)):
        raise YuklemeHatasi("uzantilar bir liste olmalı (ör. [\".cpp\", \".h\"]).")
    sonuc = []
    for u in deger:
        u = str(u).strip().lower()
        u = u if u.startswith(".") else "." + u
        if not _UZANTI.match(u):
            raise YuklemeHatasi(f"Geçersiz uzantı: {u!r}")
        sonuc.append(u)
    return tuple(dict.fromkeys(sonuc))


def ad_dogrula(ad: str) -> str:
    """Yüklenen dosyanın adı: klasör/üst klasör içeren ad reddedilir, yasak karakterler '_' olur."""
    ad = (ad or "").strip()
    if not ad:
        raise YuklemeHatasi("Dosya adı boş.")
    if "/" in ad or "\\" in ad or ".." in ad or _KONTROL.search(ad):
        raise YuklemeHatasi("Geçersiz dosya adı: klasör yolu (/, \\, ..) ya da denetim karakteri içeremez.")
    ad = _YASAK_KARAKTER.sub("_", ad).rstrip(". ")
    if not ad or ad.startswith("."):
        raise YuklemeHatasi("Geçersiz dosya adı.")
    if ad.split(".", 1)[0].upper() in _WINDOWS_AYRILMIS:
        ad = "_" + ad
    if len(ad) > 120:
        govde, uzanti = Path(ad).stem, Path(ad).suffix
        ad = govde[: 120 - len(uzanti)] + uzanti
    return ad


def alt_klasor_dogrula(klasor: str | None) -> tuple[str, ...]:
    if not klasor:
        return ()
    parcalar = [p for p in str(klasor).replace("\\", "/").strip("/").split("/") if p]
    if len(parcalar) > 3 or not all(_PARCA.match(p) for p in parcalar):
        raise YuklemeHatasi("Klasör adı yalnızca harf, rakam, _ ve - içerebilir (en fazla 3 düzey, '..' olmaz).")
    return tuple(parcalar)


def izinli_uzantilar(mod_uzantilari: tuple[str, ...] | None, istek: Any = None) -> tuple[str, ...]:
    """Modun izin verdiği (yoksa varsayılan) uzantılar; sekme isteği yalnızca daraltabilir. Yasaklar hep çıkar."""
    taban = mod_uzantilari or VARSAYILAN_UZANTILAR
    if istek:
        istenen = set(uzanti_listesi(istek))
        taban = tuple(u for u in taban if u in istenen)
    return tuple(u for u in taban if u not in YASAK_UZANTILAR)


def kok(veri_klasoru: Path) -> Path:
    return veri_klasoru / KLASOR_ADI


def kaydet(veri_klasoru: Path, ad: str, veri: bytes, azami_bayt: int, uzantilar: tuple[str, ...],
           klasor: str | None = None, simdi: datetime | None = None) -> dict[str, Any]:
    """Dosyayı modun `yuklemeler/` klasörüne yazar. Dönen `yol` modun veri klasörüne göredir
    (ör. 'yuklemeler/odev3/cozum.cpp'); modun aracı `b.yuklenen_oku(yol)` ile okur."""
    if len(veri) > azami_bayt:
        raise YuklemeHatasi(f"Dosya çok büyük ({len(veri) / 1048576:.1f} MB; en fazla "
                            f"{azami_bayt / 1048576:.0f} MB, ayar: modlar.yukleme_mb).", 413)
    temiz = ad_dogrula(ad)
    uzanti = Path(temiz).suffix.lower()
    if uzanti in YASAK_UZANTILAR or uzanti not in uzantilar:
        raise YuklemeHatasi(f"Bu dosya türü yüklenemez ({uzanti or 'uzantısız'}). İzinli: {', '.join(uzantilar)}", 415)
    taban = kok(veri_klasoru)
    hedef_klasor = taban.joinpath(*alt_klasor_dogrula(klasor))
    hedef_klasor.mkdir(parents=True, exist_ok=True)
    if not hedef_klasor.resolve().is_relative_to(taban.resolve()):
        raise YuklemeHatasi("Klasör modun yükleme klasörünün dışında.", 403)
    hedef = hedef_klasor / temiz
    if hedef.exists():
        damga = (simdi or datetime.now()).strftime("%Y%m%d_%H%M%S")
        govde = Path(temiz).stem
        hedef = hedef_klasor / f"{govde}_{damga}{Path(temiz).suffix}"
        sira = 1
        while hedef.exists():
            sira += 1
            hedef = hedef_klasor / f"{govde}_{damga}_{sira}{Path(temiz).suffix}"
    gecici = hedef.with_name(hedef.name + ".yukleniyor")
    gecici.write_bytes(veri)
    gecici.replace(hedef)
    return {"ad": hedef.name, "yol": hedef.relative_to(veri_klasoru).as_posix(), "boyut": len(veri)}


def coz(veri_klasoru: Path, yol: str) -> Path:
    """Modun yükleme klasörü içindeki göreli yol (ör. 'yuklemeler/a.cpp' ya da 'a.cpp'). Dışarı çıkamaz."""
    taban = kok(veri_klasoru).resolve()
    g = str(yol or "").replace("\\", "/").strip().lstrip("/")
    if g.startswith(KLASOR_ADI + "/"):
        g = g[len(KLASOR_ADI) + 1:]
    if not g or ".." in g.split("/"):
        raise YuklemeHatasi("Geçersiz yol.")
    p = (taban / g).resolve()
    if not p.is_relative_to(taban):
        raise YuklemeHatasi("Yol modun yükleme klasörünün dışında.", 403)
    if not p.is_file():
        raise YuklemeHatasi(f"Dosya yok: {yol}", 404)
    return p


def listele(veri_klasoru: Path) -> list[dict[str, Any]]:
    taban = kok(veri_klasoru)
    if not taban.is_dir():
        return []
    return [{"yol": p.relative_to(veri_klasoru).as_posix(), "boyut": p.stat().st_size}
            for p in sorted(taban.rglob("*")) if p.is_file() and not p.name.endswith(".yukleniyor")]


def _metin_coz(veri: bytes) -> str | None:
    """Metin dosyasıysa içeriği (UTF-8, BOM'lu, yoksa cp1254), ikiliyse None."""
    if b"\x00" in veri[:8192]:
        return None
    for kodlama in ("utf-8-sig", "cp1254"):
        try:
            return veri.decode(kodlama)
        except UnicodeDecodeError:
            continue
    return None


def oku(veri_klasoru: Path, yol: str, azami_karakter: int = 20_000) -> str:
    """Yüklenen dosyayı modele dönecek metne çevirir. Metin dosyası → içerik; .zip → içindeki metin dosyaları;
    ikili dosya → 'okunamaz' notu."""
    p = coz(veri_klasoru, yol)
    goreli = p.relative_to(veri_klasoru.resolve()).as_posix()
    if p.suffix.lower() == ".zip":
        return _zip_oku(p, goreli, azami_karakter)
    veri = p.read_bytes()
    metin = _metin_coz(veri) if p.suffix.lower() not in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".pdf") else None
    if metin is None:
        ne = "görsel (modun aracı b.yuklenen_gorsel ile gösterebilir)" if p.suffix.lower() in (
            ".png", ".jpg", ".jpeg", ".gif", ".webp") else "ikili dosya"
        return f"{goreli}: okunamaz — {ne}, {len(veri)} bayt."
    return _kisalt(f"--- {goreli} ---\n{metin}", azami_karakter)


def _kisalt(metin: str, azami: int) -> str:
    return metin if len(metin) <= azami else metin[:azami] + f"\n… (kısaltıldı; toplam {len(metin)} karakter)"


def _zip_oku(p: Path, goreli: str, azami: int) -> str:
    try:
        z = zipfile.ZipFile(io.BytesIO(p.read_bytes()))
    except zipfile.BadZipFile:
        return f"{goreli}: okunamaz — bozuk zip."
    parcalar, kalan = [f"{goreli} (zip) içeriği:"], azami
    with z:
        uyeler = [u for u in z.infolist() if not u.is_dir()][:AZAMI_ZIP_UYESI]
        for u in uyeler:
            uzanti = Path(u.filename).suffix.lower()
            if uzanti not in METIN_UZANTILARI or kalan <= 0:
                parcalar.append(f"- {u.filename} ({u.file_size} bayt{', okunmadı' if uzanti not in METIN_UZANTILARI else ''})")
                continue
            with z.open(u) as f:
                veri = f.read(min(kalan * 4, 2_000_000) + 1)  # zip bombasına karşı sınırlı okuma
            metin = _metin_coz(veri)
            if metin is None:
                parcalar.append(f"- {u.filename} (ikili, okunmadı)")
                continue
            parca = _kisalt(f"--- {u.filename} ---\n{metin}", kalan)
            parcalar.append(parca)
            kalan -= len(parca)
    return "\n".join(parcalar)
