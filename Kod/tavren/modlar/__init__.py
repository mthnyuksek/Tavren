"""Modlar (v0.12): bağımlılık getiren yetenekler çekirdeğe değil moda konur.

Bir mod bir klasördür:

    <mod klasörü>/
        mod.toml      ad, başlık, açıklama, sürüm, bağımlılıklar ([[bagimlilik]] paket + modul), ayarlar ([[ayar]])
        araclar.py    ARACLAR = (AracTanimi(...), ...)  — bağımlılıkları fonksiyon içinde içe aktarır
        sekme.js      (isteğe bağlı, v0.16) panelde kendi sekmesi: ES modülü, `export default { ac(kok, v) }`;
                      mod.toml `[sekme] baslik, ikon`. Sekme yalnızca kendi modunun araçlarını çağırabilir.

- Mod araçlarının `AracTanimi.mod` alanı mod adını taşır. Araç modele yalnızca mod açıksa (`modlar.acik`)
  ve bağımlılıkları kuruluysa verilir (cekirdek/orkestrator.py). Kapalı ya da kurulmamış modlar sistem
  promptunda "Modlar" listesinde görünür; asistan kullanıcıya ne yapacağını söyleyebilir.
- Bağımlılıklar çalışan Python ortamına pip ile kurulur (`asistan mod kur <ad>` ya da panel → Ayarlar → Modlar).
- Mod ayarları şemaya `mod_<ad>.<ayar>` adıyla, "Modlar" sekmesine eklenir (cekirdek/ayarlar.py).
- Yerleşik modlar bu paketin alt klasörleridir. Mod kaynakları `kaynaklar()` ile toplanır.
- **Asistanın yazdığı modlar (v0.12.1):** kasanın `Sistem/Modlar/<ad>/` klasöründe (dosya araçları oraya erişemez;
  yalnızca `mod_yaz`). Kullanıcı panelde kodu görüp onaylayana kadar kod **hiç çalıştırılmaz**. Onay `onay.json`'da
  mod.toml + araclar.py'nin SHA-256 özetiyle durur; dosya değişirse onay geçersizdir. Süreç başına tek kasa:
  `kasa_ayarla()` (orkestratör ve MCP sunucusu çağırır).
- **Onay isteyen yerleşik mod (v0.17):** mod.toml'da `onay_gerekli = true` olan yerleşik mod da her kasada ayrı ayrı
  onaylanana kadar çalışmaz (ilk mod: takvim). Onay o kasanın `Sistem/Modlar/_onaylar/<ad>.json` dosyasında, aynı
  SHA-256 özetiyle; kod güncellenince onay düşer.
- **Mod skill'i (v0.17, v0.22):** modun `skiller/<ad>.md` dosyaları mod kullanılabilirken 🔒 skill olarak listelenir
  (cekirdek/skiller.py). Onay özetine dahildir. Mod kapatılınca ya da kaldırılınca skill de gider (dosya modun
  klasöründe). Asistanın modunda yalnızca modla aynı adlı skill sayılır (başka skill'in yerine geçemesin).
- **Zamanlayıcı kancası (v0.17):** modun araclar.py'si `ZAMANLAYICI(kasa, db, simdi)` tanımlarsa, mod kullanılabilirken
  panel zamanlayıcısı her turda çağırır (ayrı zamanlayıcı yok; ör. takvim hatırlatmalarını `gorevler` tablosunda eşitler).
- **Arka plan işlevi + uyandırma (v0.19):** araclar.py `ARKA_PLAN(b: AracBaglami)` (ve isteğe bağlı
  `ARKA_PLAN_SANIYE = 300`) tanımlarsa, mod kullanılabilirken panel bunu periyodik olarak ayrı iş parçacığında çağırır.
  Model çağrılmaz; işlev `b.uyandir(metin, telegram=True)` derse asistan talimatı zamanlanmış görev gibi yapar
  (cekirdek/uyandirma.py: sınır + işlem günlüğü). Kalıcı durum için `b.veri_klasoru()`. Onaysız mod çalışmaz.
- **Anlık görüntü:** bir mesajın hazırlığı ya da bir arka plan turu `goruntu()` bloğunda yapılır; blok
  boyunca klasör taraması, onay denetimi, bağımlılık denetimi ve araç sözlüğü bir kez hesaplanır. Blok dışında her
  soru diske bakar. Blok yalnızca eşzamanlı kod içindir (içinde `await` yok), bu yüzden değişiklikler bir sonraki
  mesajda görünür. **Kod yükleme görüntüye güvenmez:** her yüklemede onay özeti diskten yeniden doğrulanır;
  asistanın modunda özeti doğrulanan baytların kendisi derlenir (dosya ya da `__pycache__` ikinci kez okunmaz).
"""

from __future__ import annotations

import contextlib
import functools
import hashlib
import importlib
import json
import os
import shutil
import importlib.util
import logging
import re
import stat
import subprocess
import sys
import tomllib
from collections.abc import Callable, Iterator
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from tavren.cekirdek import platform

if TYPE_CHECKING:
    from tavren.araclar.kayit import AracTanimi
    from tavren.cekirdek.ayarlar import Ayarlar

log = logging.getLogger(__name__)

TANIM_DOSYASI = "mod.toml"
KOD_DOSYASI = "araclar.py"
SEKME_DOSYASI = "sekme.js"                        # v0.16: modun panel sekmesi (onay özetine dahil)
ONAY_DOSYASI = "onay.json"
SKILL_KLASORU = "skiller"                         # v0.17: yerleşik modun skill'leri (onay özetine dahil)
YERLESIK_ONAY_KLASORU = "_onaylar"                # v0.17: onay isteyen yerleşik modların kasadaki onayları
AZAMI_KOD = 64 * 1024
AD_KALIBI = re.compile(r"^[a-z][a-z0-9_]{1,31}$")
IKON_KALIBI = re.compile(r"^[a-z][a-z_]{1,23}$")
_PAKET_KALIBI = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\-]*(\[[A-Za-z0-9_,\-]+\])?([<>=!~]=?[A-Za-z0-9.*+\-]+(,[<>=!~]=?[A-Za-z0-9.*+\-]+)*)?$")


class ModHatasi(Exception):
    pass


# --- anlık görüntü -------------------------------------------------------------------------------------
class Goruntu:
    """Bir hazırlık boyunca mod bilgisinin bir kez hesaplanan hâli. Yalnızca `goruntu()` bloğu açıkken kullanılır."""

    def __init__(self) -> None:
        self.acik = False
        self.bosalt()

    def bosalt(self) -> None:
        self.modlar: list[Mod] | None = None
        self.araclar: tuple[AracTanimi, ...] | None = None
        self.onayli: dict[Path, bool] = {}
        self.kurulu: dict[Path, bool] = {}
        self.moduller: dict[Path, Any] = {}
        self.arac_sozlugu: dict[str, AracTanimi] | None = None   # araclar/kayit.bul doldurur


_etkin: ContextVar[Goruntu | None] = ContextVar("mod_goruntusu", default=None)


def etkin_goruntu() -> Goruntu | None:
    g = _etkin.get()
    return g if g is not None and g.acik else None  # blok bitince içinde açılmış görevler de eskisini kullanamaz


@contextlib.contextmanager
def goruntu(devam: Goruntu | None = None) -> Iterator[Goruntu]:
    """Bu blokta mod bilgisi bir kez hesaplanır (`@goruntu()` ile işlev süslemesi de olur). İç içe bloklar dıştakini
    kullanır. `devam`: aynı mesajın önceki bloğunda doldurulan görüntü. İçinde `await` / `yield` kullanma."""
    if (g := etkin_goruntu()) is not None:
        yield g
        return
    g = devam if devam is not None else Goruntu()
    g.acik = True
    jeton = _etkin.set(g)
    try:
        yield g
    finally:
        g.acik = False
        _etkin.reset(jeton)


def _degisti() -> None:
    """Bu süreç modları değiştirdi: açık bir görüntü varsa eski bilgiyi bıraksın."""
    if (g := etkin_goruntu()) is not None:
        g.bosalt()


@dataclass(frozen=True)
class Bagimlilik:
    paket: str   # pip'e verilen: "pypdf>=5.0"
    modul: str   # kurulu mu denetimi: "pypdf"


@dataclass(frozen=True)
class ModAyari:
    ad: str
    varsayilan: Any
    aciklama: str
    min: float | None = None
    max: float | None = None
    secenekler: tuple[str, ...] | None = None     # v0.17: yalnızca bu değerlerden biri


@dataclass(frozen=True)
class Mod:
    ad: str
    baslik: str
    aciklama: str
    surum: str
    klasor: Path
    kaynak: str                                   # yerlesik / asistan
    bagimliliklar: tuple[Bagimlilik, ...] = ()
    ayarlar: tuple[ModAyari, ...] = field(default=())
    sekme_baslik: str | None = None               # v0.16: [sekme] baslik (yoksa modun başlığı)
    sekme_ikon: str | None = None                 # v0.16: [sekme] ikon (panelin hazır ikon adlarından biri)
    onay_gerekli: bool = False                    # v0.17: yerleşik mod da kasada onaylanmadan çalışmaz
    asistan_yazdi: bool = False                   # v0.19.3: mod.toml'da yazan = "asistan" (mod_yaz); yoksa elle eklenmiş
    yukleme_uzantilari: tuple[str, ...] | None = None  # v0.20: [yukleme] uzantilar (yoksa yukleme.VARSAYILAN_UZANTILAR)
    yukleme_mb: int | None = None                 # v0.20: [yukleme] azami_mb (modlar.yukleme_mb'den büyük olamaz)

    @property
    def onay_isteyen(self) -> bool:
        """Kodu kullanıcı onayı olmadan çalışmayan mod (asistanın modu ya da onay isteyen yerleşik mod)."""
        return self.kaynak == "asistan" or self.onay_gerekli

    @property
    def onay_yolu(self) -> Path | None:
        if self.kaynak == "asistan":
            return self.klasor / ONAY_DOSYASI
        if self.onay_gerekli and (k := asistan_klasoru()) is not None:
            return k / YERLESIK_ONAY_KLASORU / f"{self.ad}.json"
        return None

    @property
    def sekmesi_var(self) -> bool:
        return (self.klasor / SEKME_DOSYASI).is_file()

    @property
    def sekme_kimligi(self) -> str:
        return f"mod_{self.ad}"

    @property
    def onayli(self) -> bool:
        """Asistanın modu ve onay isteyen yerleşik mod yalnızca bugünkü kodu onaylandıysa; diğer yerleşikler her zaman."""
        if (g := etkin_goruntu()) is None:
            return self.onay_dogrula()
        if (v := g.onayli.get(self.klasor)) is None:
            v = g.onayli[self.klasor] = self.onay_dogrula()
        return v

    def onay_dogrula(self, guncel_ozet: str | None = None) -> bool:
        """Onayı görüntüye bakmadan diskten denetler. `guncel_ozet`: çağıranın okuduğu dosyaların özeti (yoksa
        dosyalar burada okunur)."""
        if not self.onay_isteyen:
            return True
        if (yol := self.onay_yolu) is None:
            return False
        try:
            kayit = json.loads(yol.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        return kayit.get("ozet") == (guncel_ozet or ozet(self.klasor))

    def eksik_bagimliliklar(self) -> list[Bagimlilik]:
        return [b for b in self.bagimliliklar if importlib.util.find_spec(b.modul) is None]

    @property
    def kurulu(self) -> bool:
        if (g := etkin_goruntu()) is None:
            return not self.eksik_bagimliliklar()
        if (v := g.kurulu.get(self.klasor)) is None:
            v = g.kurulu[self.klasor] = not self.eksik_bagimliliklar()
        return v

    def ayar_anahtari(self, ad: str) -> str:
        return f"mod_{self.ad}.{ad}"


def ayar_sorunu(a: ModAyari) -> str | None:
    """Ayar tanımı şemada sorun çıkaracaksa nedeni (ekleme bunu reddeder, şema bu ayarı atlar)."""
    if not isinstance(a.varsayilan, (str, int, float, bool)):
        return "varsayilan metin, sayı ya da true/false olmalı"
    sinirlar = [s for s in (a.min, a.max) if s is not None]
    if sinirlar and (isinstance(a.varsayilan, (str, bool))
                     or any(isinstance(s, bool) or not isinstance(s, (int, float)) for s in sinirlar)):
        return "min/max yalnızca sayı ayarında ve sayı olarak yazılır"
    if a.secenekler is not None and not isinstance(a.varsayilan, str):
        return "secenekler yalnızca metin ayarında kullanılır"
    return None


def tanim_oku(klasor: Path, kaynak: str) -> Mod:
    dosya = klasor / TANIM_DOSYASI
    try:
        v = tomllib.loads(dosya.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise ModHatasi(f"{dosya}: okunamadı ({e})") from e
    ad = str(v.get("ad", ""))
    if not AD_KALIBI.match(ad) or ad != klasor.name:
        raise ModHatasi(f"{dosya}: 'ad' klasör adıyla aynı, küçük harf/rakam/alt çizgi olmalı (2-32 karakter)")
    bag = []
    for b in v.get("bagimlilik", []):
        paket, modul = str(b.get("paket", "")), str(b.get("modul", ""))
        if not _PAKET_KALIBI.match(paket) or not re.match(r"^[A-Za-z_][A-Za-z0-9_.]*$", modul):
            raise ModHatasi(f"{dosya}: geçersiz bağımlılık {b!r}")
        bag.append(Bagimlilik(paket, modul))
    ayarlar = []
    for a in v.get("ayar", []):
        if not re.match(r"^[a-z][a-z0-9_]*$", str(a.get("ad", ""))) or "varsayilan" not in a:
            raise ModHatasi(f"{dosya}: geçersiz ayar {a!r}")
        sec = a.get("secenekler")
        if sec is not None and (not isinstance(sec, list) or a["varsayilan"] not in sec):
            raise ModHatasi(f"{dosya}: ayar seçenekleri liste olmalı ve varsayılanı içermeli {a!r}")
        ayarlar.append(ModAyari(a["ad"], a["varsayilan"], str(a.get("aciklama", "")), a.get("min"), a.get("max"),
                                tuple(str(x) for x in sec) if sec is not None else None))
    sekme = v.get("sekme") or {}
    if not isinstance(sekme, dict):
        raise ModHatasi(f"{dosya}: [sekme] bir tablo olmalı")
    ikon = sekme.get("ikon")
    if ikon is not None and not IKON_KALIBI.match(str(ikon)):
        raise ModHatasi(f"{dosya}: [sekme] ikon küçük harf/alt çizgi bir ad olmalı")
    sekme_baslik = str(sekme.get("baslik") or "").strip()[:24] or None
    onay_gerekli = v.get("onay_gerekli") is True
    if onay_gerekli and kaynak != "yerlesik":
        raise ModHatasi(f"{dosya}: onay_gerekli yalnızca yerleşik modlarda (asistanın modları zaten onay ister)")
    yuk = v.get("yukleme") or {}
    if not isinstance(yuk, dict):
        raise ModHatasi(f"{dosya}: [yukleme] bir tablo olmalı")
    from tavren.modlar import yukleme
    try:
        yuk_uzanti = yukleme.uzanti_listesi(yuk["uzantilar"]) if "uzantilar" in yuk else None
    except yukleme.YuklemeHatasi as e:
        raise ModHatasi(f"{dosya}: [yukleme] {e}") from e
    yuk_mb = yuk.get("azami_mb")
    if yuk_mb is not None and (not isinstance(yuk_mb, int) or isinstance(yuk_mb, bool) or yuk_mb < 1):
        raise ModHatasi(f"{dosya}: [yukleme] azami_mb pozitif tam sayı olmalı")
    return Mod(ad, str(v.get("baslik") or ad), str(v.get("aciklama", "")), str(v.get("surum", "1.0")),
               klasor, kaynak, tuple(bag), tuple(ayarlar), sekme_baslik, str(ikon) if ikon else None,
               onay_gerekli, kaynak == "asistan" and v.get("yazan") == "asistan", yuk_uzanti, yuk_mb)


# Yalnızca <kasa>/Sistem/ozel_modlar.txt içinde adı yazan kasada görünen yerleşik modlar (satır başına bir ad).
OZEL_MODLAR = frozenset({"ajanlar", "oturum_guvenligi", "yapilacaklar"})
OZEL_MOD_DOSYASI = "ozel_modlar.txt"

_kasa_koku: Path | None = None


def kasa_ayarla(kok: Path | None) -> None:
    """Bu süreçteki kasa: asistanın modları onun `Sistem/Modlar/` klasöründen okunur."""
    global _kasa_koku
    _kasa_koku = Path(kok) if kok else None
    _degisti()


def asistan_klasoru(kok: Path | None = None) -> Path | None:
    kok = kok or _kasa_koku
    return kok / "Sistem" / "Modlar" if kok else None


def _ozel_izinliler() -> frozenset[str]:
    if _kasa_koku is None:
        return frozenset()
    try:
        metin = (_kasa_koku / "Sistem" / OZEL_MOD_DOSYASI).read_text(encoding="utf-8-sig")
    except (OSError, ValueError):
        return frozenset()
    return frozenset(s.strip() for s in metin.splitlines() if s.strip())


def kaynaklar() -> list[tuple[Path, str]]:
    """Modların arandığı klasörler: (klasör, kaynak adı). Aynı ad iki yerde varsa ilki (yerleşik) geçerli."""
    liste = [(Path(__file__).parent, "yerlesik")]
    if (k := asistan_klasoru()) is not None:
        liste.append((k, "asistan"))
    return liste


def ozet(klasor: Path) -> str:
    """mod.toml + araclar.py (+ varsa sekme.js, skiller/*.md) SHA-256 özeti (onay bu özete bağlıdır). sekme.js ve
    skiller yoksa özete hiç girmez: eski onaylar geçerli kalır."""
    return _ozetle(_ozet_icerigi(klasor))


def _ozet_icerigi(klasor: Path) -> list[tuple[str, bytes]]:
    """Onaya giren dosyalar, özetlenme sırasıyla: (ad, içerik)."""
    sonuc = []
    for ad in (TANIM_DOSYASI, KOD_DOSYASI, SEKME_DOSYASI):
        yol = klasor / ad
        if ad == SEKME_DOSYASI and not yol.is_file():
            continue
        sonuc.append((ad, yol.read_bytes() if yol.is_file() else b""))
    return sonuc + [(f"{SKILL_KLASORU}/{y.name}", y.read_bytes()) for y in _skill_dosyalari(klasor)]


def _ozetle(icerik: list[tuple[str, bytes]]) -> str:
    h = hashlib.sha256()
    for ad, veri in icerik:
        h.update(ad.encode() + b"\0" + veri + b"\0")
    return h.hexdigest()


def _skill_dosyalari(klasor: Path) -> list[Path]:
    k = klasor / SKILL_KLASORU
    return sorted(k.glob("*.md"), key=lambda p: p.name) if k.is_dir() else []


_onbellek: dict[str, Any] = {"imza": None, "modlar": [], "araclar": None}


def _imza() -> tuple:
    """Mod klasörlerinin parmak izi: yeni/değişen mod olunca önbellek tazelenir (araç kaydı sık çağrılır)."""
    parcalar = []
    for kok, _ in kaynaklar():
        if not kok.is_dir():
            continue
        for ad in os.listdir(kok):
            klasor = os.path.join(kok, ad)
            if (tanim := _degisme_zamani(os.path.join(klasor, TANIM_DOSYASI))) is not None:
                parcalar.append((klasor, tanim, *(
                    _degisme_zamani(os.path.join(klasor, d)) or 0
                    for d in (KOD_DOSYASI, ONAY_DOSYASI, SEKME_DOSYASI))))
    if (k := asistan_klasoru()) is not None and (onaylar := k / YERLESIK_ONAY_KLASORU).is_dir():
        parcalar += [(str(y), y.stat().st_mtime_ns) for y in onaylar.glob("*.json")]
    parcalar += [("ozel", ad) for ad in _ozel_izinliler()]
    return tuple(sorted(parcalar))


def _degisme_zamani(yol: str) -> int | None:
    """Dosyanın değişme zamanı (tek `stat`); dosya yoksa None."""
    try:
        s = os.stat(yol)
    except OSError:
        return None
    return s.st_mtime_ns if stat.S_ISREG(s.st_mode) else None


def _tazele() -> None:
    imza = _imza()
    if imza != _onbellek["imza"]:
        _onbellek.update(imza=imza, modlar=_tara(), araclar=None)


def _liste() -> list[Mod]:
    """Güncel mod listesi (paylaşılan nesne; değiştirme). Görüntü açıkken klasörler bir kez taranır."""
    g = etkin_goruntu()
    if g is not None and g.modlar is not None:
        return g.modlar
    _tazele()
    liste = _onbellek["modlar"]
    if g is not None:
        g.modlar = liste
    return liste


def hepsi() -> list[Mod]:
    return list(_liste())


def _tara() -> list[Mod]:
    modlar: dict[str, Mod] = {}
    izinli = _ozel_izinliler()
    for kok, kaynak in kaynaklar():
        if not kok.is_dir():
            continue
        for klasor in sorted(kok.iterdir()):
            if not (klasor / TANIM_DOSYASI).is_file() or klasor.name in modlar:
                continue
            if kaynak == "yerlesik" and klasor.name in OZEL_MODLAR and klasor.name not in izinli:
                continue
            try:
                modlar[klasor.name] = tanim_oku(klasor, kaynak)
            except Exception as e:  # noqa: BLE001 - bozuk tek bir mod diğerlerini götürmesin
                log.warning("Mod atlandı: %s", e)
    return list(modlar.values())


def bul(ad: str) -> Mod | None:
    return next((m for m in _liste() if m.ad == ad), None)


def araclari(mod: Mod) -> tuple["AracTanimi", ...]:
    """Modun araçları; her birinin `mod` alanı mod adıyla doldurulur."""
    from dataclasses import replace
    modul = _kod_modulu(mod)
    return tuple(replace(t, mod=mod.ad) for t in getattr(modul, "ARACLAR", ())) if modul else ()


def _kod_modulu(mod: Mod):
    """Modun araclar.py modülü; onaysızsa None (onaylanmamış kod çalıştırılmaz, içe aktarılmaz bile)."""
    if (g := etkin_goruntu()) is None:
        return _kod_yukle(mod)
    if mod.klasor not in g.moduller:
        g.moduller[mod.klasor] = _kod_yukle(mod)
    return g.moduller[mod.klasor]


def _kod_yukle(mod: Mod):
    """Onayı **diskten yeniden** doğrulayıp kodu yükler; görüntüdeki `onayli` sonucuna güvenmez."""
    dosya = mod.klasor / KOD_DOSYASI
    if not dosya.is_file():
        return None
    if mod.kaynak == "yerlesik":
        if not mod.onay_dogrula():
            return None
        return importlib.import_module(f"tavren.modlar.{mod.ad}.araclar")
    # Dosyalar bir kez okunur: onayı denetlenen baytlar ile çalıştırılan baytlar aynıdır. İçe aktarma düzeneği
    # dosyayı yeniden okur ve `__pycache__`e güvenir; bu yüzden kullanılmaz.
    icerik = _ozet_icerigi(mod.klasor)
    guncel = _ozetle(icerik)
    if not mod.onay_dogrula(guncel):
        return None
    spec = importlib.util.spec_from_file_location(f"asistan_mod_{mod.ad}_{guncel[:8]}", dosya)
    modul = importlib.util.module_from_spec(spec)
    exec(_derle(dict(icerik)[KOD_DOSYASI], str(dosya)), modul.__dict__)  # noqa: S102 - onaylı mod kodu
    return modul


@functools.lru_cache(maxsize=64)
def _derle(kaynak: bytes, dosya: str):
    """Anahtar içeriğin kendisi: değişen dosya yeniden derlenir. Modül her yüklemede yine baştan çalışır."""
    return compile(kaynak, dosya, "exec", dont_inherit=True)


@goruntu()
def zamanlayici_kancalari(ayarlar: "Ayarlar") -> list:
    """Kullanılabilir modların `ZAMANLAYICI(kasa, db, simdi)` fonksiyonları (panel zamanlayıcısı her turda çağırır)."""
    sonuc = []
    for m in hepsi():
        if not kullanilabilir_mi(ayarlar, m.ad):
            continue
        try:
            if callable(f := getattr(_kod_modulu(m), "ZAMANLAYICI", None)):
                sonuc.append(f)
        except Exception as e:  # bozuk mod zamanlayıcıyı düşürmesin
            log.warning("Mod zamanlayıcı kancası yüklenemedi (%s): %s", m.ad, e)
    return sonuc


ARKA_PLAN_VARSAYILAN_SANIYE = 300


@goruntu()
def arka_plan_islevleri(ayarlar: "Ayarlar") -> list[tuple[str, Any, float]]:
    """Kullanılabilir modların arka plan işlevleri: (mod adı, ARKA_PLAN(b), aralık sn). Aralık modun
    `ARKA_PLAN_SANIYE` değeri (yoksa 300), `uyandirma.arka_plan_en_kisa_saniye`den kısa olamaz."""
    en_kisa = float(ayarlar.al("uyandirma.arka_plan_en_kisa_saniye"))
    sonuc = []
    for m in hepsi():
        if not kullanilabilir_mi(ayarlar, m.ad):
            continue
        try:
            modul = _kod_modulu(m)
            if not callable(f := getattr(modul, "ARKA_PLAN", None)):
                continue
            aralik = float(getattr(modul, "ARKA_PLAN_SANIYE", ARKA_PLAN_VARSAYILAN_SANIYE))
        except Exception as e:  # bozuk mod diğerlerini durdurmasın
            log.warning("Mod arka plan işlevi yüklenemedi (%s): %s", m.ad, e)
            continue
        sonuc.append((m.ad, f, max(en_kisa, aralik)))
    return sonuc


@goruntu()
def skill_dosyalari(ayarlar: "Ayarlar | None" = None) -> dict[str, tuple[Path, "Mod"]]:
    """Modların skill'leri: ad -> (yol, mod). `ayarlar` verilirse yalnızca kullanılabilir modlarınki.
    Yerleşikler önceliklidir; asistanın modunda yalnızca `skiller/<mod adı>.md` sayılır."""
    sonuc: dict[str, tuple[Path, Mod]] = {}
    for m in sorted(hepsi(), key=lambda m: m.kaynak != "yerlesik"):
        if ayarlar is not None and not kullanilabilir_mi(ayarlar, m.ad):
            continue
        for yol in _skill_dosyalari(m.klasor):
            if m.kaynak != "yerlesik" and yol.stem != m.ad:
                continue
            sonuc.setdefault(yol.stem, (yol, m))
    return sonuc


def tum_araclar() -> tuple["AracTanimi", ...]:
    g = etkin_goruntu()
    if g is not None and g.araclar is not None:
        return g.araclar
    liste = _liste()
    kayit = _onbellek["araclar"]  # (ait olduğu mod listesi, araçlar): tek atama, iş parçacıkları karıştıramaz
    if kayit is not None and kayit[0] is liste:
        araclar = kayit[1]
    else:
        araclar = _araclari_topla(liste)
        _onbellek["araclar"] = (liste, araclar)
    if g is not None:
        g.araclar = araclar
    return araclar


def _araclari_topla(liste: list[Mod]) -> tuple["AracTanimi", ...]:
    sonuc: list = []
    for m in liste:
        try:
            sonuc.extend(araclari(m))
        except Exception as e:  # bozuk bir mod çekirdeği düşürmesin
            log.warning("Mod araçları yüklenemedi (%s): %s", m.ad, e)
    return tuple(sonuc)


# --- açık / kapalı (ayar: modlar.acik, noktalı virgülle ayrılmış adlar) ---
def acik_adlar(ayarlar: "Ayarlar") -> list[str]:
    return [a.strip() for a in str(ayarlar.al("modlar.acik")).split(";") if a.strip()]


def acik_mi(ayarlar: "Ayarlar", ad: str) -> bool:
    return ad in acik_adlar(ayarlar)


def ayarla(ayarlar: "Ayarlar", ad: str, acik: bool) -> None:
    if bul(ad) is None:
        raise ModHatasi(f"Böyle bir mod yok: {ad}")
    adlar = [a for a in acik_adlar(ayarlar) if a != ad] + ([ad] if acik else [])
    ayarlar.ayarla("modlar.acik", ";".join(adlar))


def kullanilabilir_mi(ayarlar: "Ayarlar", ad: str) -> bool:
    """Mod açık ve bağımlılıkları kurulu mu (araçları modele verilir mi)."""
    m = bul(ad)
    return m is not None and acik_mi(ayarlar, ad) and m.onayli and m.kurulu


@goruntu()
def durum(ayarlar: "Ayarlar") -> list[dict[str, Any]]:
    sonuc = []
    for m in hepsi():
        sonuc.append({
            "ad": m.ad, "baslik": m.baslik, "aciklama": m.aciklama, "surum": m.surum, "kaynak": m.kaynak,
            "asistan_yazdi": m.asistan_yazdi,
            "acik": acik_mi(ayarlar, m.ad), "kurulu": m.kurulu, "onayli": m.onayli, "onay_gerekli": m.onay_gerekli,
            "eksik": [b.paket for b in m.eksik_bagimliliklar()],
            # "ic" araçlar yalnızca modun sekmesinindir, modele verilmez: Modlar listesinde de sayılmaz (v0.29)
            "araclar": [t.ad for t in _guvenli_araclar(m) if t.grup != "ic"],
            "sekme": {"kimlik": m.sekme_kimligi, "baslik": m.sekme_baslik or m.baslik, "ikon": m.sekme_ikon}
            if m.sekmesi_var else None,
        })
    return sonuc


def sekme_kullanilabilir_mi(ayarlar: "Ayarlar", m: Mod) -> bool:
    """Modun sekmesi panelde gösterilir mi: sekme.js var, mod açık ve bugünkü kodu onaylı (bağımlılık gerekmez)."""
    return m.sekmesi_var and m.onayli and acik_mi(ayarlar, m.ad)


@goruntu()
def sekmeler(ayarlar: "Ayarlar") -> list[dict[str, Any]]:
    """Panelde gösterilecek mod sekmeleri (v0.16)."""
    return [{"kimlik": m.sekme_kimligi, "mod": m.ad, "baslik": m.sekme_baslik or m.baslik, "ikon": m.sekme_ikon,
             "surum": ozet(m.klasor)[:12]}
            for m in hepsi() if sekme_kullanilabilir_mi(ayarlar, m)]


def _guvenli_araclar(m: Mod) -> tuple:
    try:
        return araclari(m)
    except Exception:
        return ()


def kur(mod: Mod, zaman_asimi: int = 1800) -> str:
    """Eksik bağımlılıkları çalışan Python ortamına pip ile kurar. Bloklayıcı. pip çıktısının sonunu döndürür."""
    eksik = mod.eksik_bagimliliklar()
    if not eksik:
        return "Bağımlılıklar zaten kurulu."
    komut = [sys.executable, "-m", "pip", "install", "--disable-pip-version-check", *[b.paket for b in eksik]]
    log.info("Mod bağımlılığı kuruluyor (%s): %s", mod.ad, " ".join(b.paket for b in eksik))
    try:
        sonuc = subprocess.run(komut, capture_output=True, text=True, timeout=zaman_asimi,
                               encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, **platform.pencere_yok())
    except subprocess.TimeoutExpired as e:
        raise ModHatasi(f"Kurulum {zaman_asimi} sn'de bitmedi.") from e
    cikti = (sonuc.stdout + sonuc.stderr).strip()
    importlib.invalidate_caches()
    _degisti()
    if sonuc.returncode != 0:
        raise ModHatasi("pip kurulumu başarısız:\n" + cikti[-1500:])
    if (kalan := mod.eksik_bagimliliklar()):
        raise ModHatasi("Kurulum bitti ama şu modüller hâlâ bulunamıyor: " + ", ".join(b.modul for b in kalan))
    return cikti[-800:]


@goruntu()
def ayar_tanimlari() -> list[tuple[str, Any, str, dict[str, Any]]]:
    """Şemaya eklenecek mod ayarları: (anahtar, varsayılan, açıklama, kw)."""
    sonuc = []
    for m in hepsi():
        for a in m.ayarlar:
            if sorun := ayar_sorunu(a):  # elle kopyalanmış modda bozuk tanım: yalnızca o ayar atlanır
                log.warning("Mod ayarı atlandı (%s): %s", m.ayar_anahtari(a.ad), sorun)
                continue
            kw = {k: v for k, v in (("min", a.min), ("max", a.max), ("secenekler", a.secenekler)) if v is not None}
            sonuc.append((m.ayar_anahtari(a.ad), a.varsayilan, f"[{m.baslik}] {a.aciklama}", kw))
    return sonuc


# --- asistanın yazdığı modlar (v0.12.1) ---
def yaz(kok: Path, ad: str, baslik: str, aciklama: str, bagimliliklar: list[dict], kod: str,
        yedek_klasoru: Path, zaman: str, sekme_js: str = "", sekme_baslik: str = "",
        sekme_ikon: str = "", skill: str = "", skill_aciklama: str = "") -> tuple[Mod, str]:
    """Asistanın modunu `Sistem/Modlar/<ad>/` altına taslak olarak yazar (onaysız; kod çalıştırılmaz, yalnızca
    sözdizimi denetlenir). Var olan mod eski hâliyle yedeklenir ve onayı düşer. (mod, "olustur"|"degistir")."""
    if not AD_KALIBI.match(ad or ""):
        raise ModHatasi("Mod adı küçük harf/rakam/alt çizgi olmalı, harfle başlamalı (2-32 karakter).")
    if any(m.ad == ad and m.kaynak == "yerlesik" for m in hepsi()):
        raise ModHatasi(f"'{ad}' yerleşik bir modun adı; başka ad seç.")
    if not kod.strip() and not sekme_js.strip():
        raise ModHatasi("Kod (araclar.py) ya da sekme (sekme.js) gerekli.")
    if len(kod.encode("utf-8")) > AZAMI_KOD or len(sekme_js.encode("utf-8")) > AZAMI_KOD:
        raise ModHatasi(f"araclar.py ve sekme.js en fazla {AZAMI_KOD // 1024} KB olabilir.")
    if kod.strip():
        if "ARACLAR" not in kod and "ARKA_PLAN" not in kod:
            raise ModHatasi("Kod ARACLAR = (AracTanimi(...), ...) ya da ARKA_PLAN(b) tanımlamalı.")
        try:
            compile(kod, f"{ad}/araclar.py", "exec")
        except SyntaxError as e:
            raise ModHatasi(f"Kodda sözdizimi hatası: satır {e.lineno}: {e.msg}") from e
    if sekme_js.strip() and "export default" not in sekme_js:
        raise ModHatasi("sekme.js bir ES modülü olmalı: export default { ac(kok, v) { ... } }")
    if sekme_ikon and not IKON_KALIBI.match(sekme_ikon):
        raise ModHatasi("Sekme ikonu küçük harf/alt çizgi bir ad olmalı (ör. 'grafik').")
    skill_metni = ""
    if skill.strip():
        from tavren.cekirdek import skiller
        if not skill_aciklama.strip():
            raise ModHatasi("Mod skill'i için skill_aciklama gerekli (ne zaman okunacağı).")
        if (kok / "Asistan_Alani" / "Skiller" / f"{ad}.md").is_file() or (skiller.yerlesik_klasor() / f"{ad}.md").is_file():
            raise ModHatasi(f"'{ad}' adında bir skill zaten var; kullanıcı panelden silmeli ya da moda başka ad ver.")
        if len(skill.encode("utf-8")) > AZAMI_KOD:
            raise ModHatasi(f"Skill en fazla {AZAMI_KOD // 1024} KB olabilir.")
        skill_metni = skiller.birlestir(ad, " ".join(skill_aciklama.split())[:400], skill)
    satirlar = [f"ad = {json.dumps(ad)}", f"baslik = {json.dumps(baslik.strip()[:80] or ad, ensure_ascii=False)}",
                f"aciklama = {json.dumps(aciklama.strip()[:400], ensure_ascii=False)}", 'surum = "1.0"',
                'yazan = "asistan"']
    for b in bagimliliklar or []:
        paket, modul = str(b.get("paket", "")).strip(), str(b.get("modul", "")).strip()
        if not _PAKET_KALIBI.match(paket) or not re.match(r"^[A-Za-z_][A-Za-z0-9_.]*$", modul):
            raise ModHatasi(f"Geçersiz bağımlılık: {b!r} (paket ör. 'requests>=2', modul ör. 'requests')")
        satirlar += ["", "[[bagimlilik]]", f"paket = {json.dumps(paket)}", f"modul = {json.dumps(modul)}"]
    if sekme_js.strip():
        sb = sekme_baslik.strip()[:24] or baslik.strip()[:24] or ad
        satirlar += ["", "[sekme]", f"baslik = {json.dumps(sb, ensure_ascii=False)}"]
        if sekme_ikon:
            satirlar.append(f"ikon = {json.dumps(sekme_ikon)}")
    hedef = asistan_klasoru(kok) / ad
    islem = "degistir" if hedef.exists() else "olustur"
    if hedef.exists():
        damga = "".join(c for c in zaman if c.isdigit())[:14]
        shutil.copytree(hedef, yedek_klasoru / f"{ad}_{damga}", dirs_exist_ok=True)
    hedef.mkdir(parents=True, exist_ok=True)
    (hedef / ONAY_DOSYASI).unlink(missing_ok=True)
    (hedef / TANIM_DOSYASI).write_text("\n".join(satirlar) + "\n", encoding="utf-8")
    for dosya_adi, metin in ((KOD_DOSYASI, kod), (SEKME_DOSYASI, sekme_js)):
        if metin.strip():
            (hedef / dosya_adi).write_text(metin, encoding="utf-8", newline="" if dosya_adi == SEKME_DOSYASI else None)
        else:
            (hedef / dosya_adi).unlink(missing_ok=True)
    if skill_metni:  # verilmezse var olan skill korunur
        (hedef / SKILL_KLASORU).mkdir(exist_ok=True)
        (hedef / SKILL_KLASORU / f"{ad}.md").write_text(skill_metni, encoding="utf-8")
    _degisti()
    return tanim_oku(hedef, "asistan"), islem


def kod(mod: Mod) -> dict[str, str]:
    """İnceleme için modun dosyaları (çalıştırmadan) ve özeti."""
    def oku(ad: str) -> str:
        yol = mod.klasor / ad
        return yol.read_text(encoding="utf-8", errors="replace") if yol.is_file() else ""
    return {"mod_toml": oku(TANIM_DOSYASI), "araclar_py": oku(KOD_DOSYASI), "sekme_js": oku(SEKME_DOSYASI),
            "skiller": {y.name: y.read_text(encoding="utf-8", errors="replace") for y in _skill_dosyalari(mod.klasor)},
            "ozet": ozet(mod.klasor)}


def onayla(mod: Mod, beklenen_ozet: str, zaman: str) -> None:
    """Kullanıcı incelediği kodu onaylar. Özet incelenenle aynı değilse (bu arada değiştiyse) reddedilir."""
    if not mod.onay_isteyen or (yol := mod.onay_yolu) is None:
        raise ModHatasi("Yalnızca asistanın yazdığı ya da onay isteyen modlar onaylanır.")
    if beklenen_ozet != ozet(mod.klasor):
        raise ModHatasi("Mod siz incelerken değişmiş; kodu yeniden açıp tekrar bakın.")
    yol.parent.mkdir(parents=True, exist_ok=True)
    yol.write_text(json.dumps({"ozet": beklenen_ozet, "zaman": zaman}), encoding="utf-8")
    _degisti()


def sil(mod: Mod, yedek_klasoru: Path, zaman: str) -> Path:
    """Asistanın modunu kaldırır (yedeğe taşır)."""
    if mod.kaynak != "asistan":
        raise ModHatasi("Yerleşik modlar silinmez; kapatılabilir.")
    yedek_klasoru.mkdir(parents=True, exist_ok=True)
    damga = "".join(c for c in zaman if c.isdigit())[:14]
    hedef = yedek_klasoru / f"{mod.ad}_silindi_{damga}"
    shutil.move(str(mod.klasor), str(hedef))
    _degisti()
    return hedef
