"""Panelden mod ekleme (Ayarlar → Modlar: sürükle bırak ya da bilgisayardan seç; klasör ya da zip).

Eklenen mod `<kasa>/Sistem/Modlar/<ad>/` altına **onaysız** yazılır: kullanıcı kodu inceleyip onaylayana kadar
hiçbir satırı çalışmaz (burada da çalıştırılmaz, yalnızca okunur ve sözdizimi denetlenir).

- Yalnızca onay ekranında görünen ve onay özetine giren dosyalar yazılır: mod.toml, araclar.py, sekme.js,
  skiller/*.md. Kalanlar (onay.json dahil) alınmaz, kullanıcıya listelenir.
- Pakette klasör dışına çıkan tek bir yol bile varsa (`..`, mutlak yol, sürücü harfi) paketin tamamı reddedilir.
- Aynı adlı mod varsa `degistir` istenmeden dokunulmaz; değiştirmede eskisi yedeğe taşınır, onayı gider.
- Yerleşik bir modun adı kullanılamaz.
"""

from __future__ import annotations

import base64
import binascii
import io
import re
import shutil
import stat
import tempfile
import tomllib
import zipfile
import zlib
from pathlib import Path, PurePosixPath

from tavren import modlar

AZAMI_UYE = 500                      # zip kaydı / klasördeki dosya
AZAMI_PAKET = 6 * 1024 * 1024        # zip'in kendisi ya da klasörün toplamı
AZAMI_DOSYA = 512 * 1024             # yazılacak tek dosya
AZAMI_DERINLIK = 2                   # mod.toml en fazla bu kadar klasör içte (indirilen zip'lerde "depo-main/mod/")
_SKILL_ADI = re.compile(r"^[A-Za-z0-9_\-]{1,64}\.md$")
_AYRILMIS = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
_GURULTU = {"__macosx", "__pycache__", ".git", ".ds_store", "thumbs.db", "desktop.ini"}


class EklemeHatasi(modlar.ModHatasi):
    def __init__(self, mesaj: str, kod: str = "mod_ekle", durum: int = 400):
        super().__init__(mesaj)
        self.kod = kod
        self.durum = durum


def _yol(ham: object) -> str:
    """Paket içi göreli yol ("a/b/c"). Klasör dışına çıkabilecek her biçim paketin tamamını düşürür."""
    y = str(ham).replace("\\", "/")
    parcalar = [p for p in y.split("/") if p not in ("", ".")]
    if (y.startswith("/") or not parcalar or len(y) > 400 or any(ord(c) < 32 for c in y)
            or any(p == ".." or ":" in p for p in parcalar)):
        raise EklemeHatasi(f"Pakette güvensiz dosya yolu var, hiçbir şey eklenmedi: {y[:120]!r}", "guvensiz_yol")
    return "/".join(parcalar)


def _gurultu_mu(yol: str) -> bool:
    return any(p.lower() in _GURULTU for p in yol.split("/")) or yol.endswith((".pyc", ".pyo"))


def zip_oku(veri: bytes) -> dict[str, bytes | None]:
    """{yol: içerik}. İçerik yalnızca mod dosyası olabilecekler için okunur (diğerleri None)."""
    if len(veri) > AZAMI_PAKET:
        raise EklemeHatasi("Zip çok büyük (en fazla 6 MB).", durum=413)
    try:
        with zipfile.ZipFile(io.BytesIO(veri)) as z:
            uyeler = [u for u in z.infolist() if not u.is_dir()]
            if len(uyeler) > AZAMI_UYE:
                raise EklemeHatasi(f"Zip içinde çok fazla dosya var (en fazla {AZAMI_UYE}).")
            sonuc: dict[str, bytes | None] = {}
            for u in uyeler:
                yol = _yol(u.orig_filename)
                if _gurultu_mu(yol):
                    continue
                if stat.S_ISLNK(u.external_attr >> 16):
                    raise EklemeHatasi(f"Zip içinde kısayol (symlink) var, eklenmedi: {yol}", "guvensiz_yol")
                if u.flag_bits & 0x1:
                    raise EklemeHatasi("Parolalı zip eklenemez.")
                if yol in sonuc:
                    raise EklemeHatasi(f"Zip içinde aynı dosya iki kez var: {yol}")
                if not _aday(yol):
                    sonuc[yol] = None
                    continue
                with z.open(u) as f:
                    icerik = f.read(AZAMI_DOSYA + 1)  # başlıktaki boyuta güvenilmez
                if len(icerik) > AZAMI_DOSYA:
                    raise EklemeHatasi(f"Dosya çok büyük (en fazla {AZAMI_DOSYA // 1024} KB): {yol}", durum=413)
                sonuc[yol] = icerik
            return sonuc
    except (zipfile.BadZipFile, zlib.error, NotImplementedError, RuntimeError, OSError) as e:
        raise EklemeHatasi("Zip dosyası açılamadı (bozuk ya da desteklenmeyen sıkıştırma).") from e


def _aday(yol: str) -> bool:
    p = PurePosixPath(yol)
    return p.name in (modlar.TANIM_DOSYASI, modlar.KOD_DOSYASI, modlar.SEKME_DOSYASI) or p.suffix == ".md"


def _b64(ham: object) -> bytes:
    try:
        return base64.b64decode(str(ham), validate=True)
    except (binascii.Error, ValueError) as e:
        raise EklemeHatasi("Dosya verisi okunamadı.") from e


def paket_oku(govde: dict) -> dict[str, bytes | None]:
    """İstek gövdesi: {"zip": base64} ya da {"dosyalar": [{"yol": "klasor/mod.toml", "veri": base64}]}."""
    if govde.get("zip"):
        return zip_oku(_b64(govde["zip"]))
    liste = govde.get("dosyalar")
    if not isinstance(liste, list) or not liste:
        raise EklemeHatasi("Eklenecek dosya yok: bir mod klasörü ya da zip seç.")
    if len(liste) > AZAMI_UYE:
        raise EklemeHatasi(f"Klasörde çok fazla dosya var (en fazla {AZAMI_UYE}).")
    sonuc: dict[str, bytes | None] = {}
    toplam = 0
    for d in liste:
        if not isinstance(d, dict):
            raise EklemeHatasi("Dosya listesi bozuk.")
        yol = _yol(d.get("yol", ""))
        if _gurultu_mu(yol):
            continue
        icerik = _b64(d["veri"]) if d.get("veri") is not None else None
        toplam += len(icerik or b"")
        if toplam > AZAMI_PAKET:
            raise EklemeHatasi("Klasör çok büyük (en fazla 6 MB).", durum=413)
        if icerik is not None and _aday(yol) and len(icerik) > AZAMI_DOSYA:
            raise EklemeHatasi(f"Dosya çok büyük (en fazla {AZAMI_DOSYA // 1024} KB): {yol}", durum=413)
        sonuc[yol] = icerik
    return sonuc


def _ayikla(paket: dict[str, bytes | None]) -> tuple[dict[str, bytes], list[str]]:
    """Mod klasörünü (mod.toml'un durduğu yer) bulur: (yazılacaklar {göreli ad: içerik}, alınmayanlar)."""
    tanimlar = [y for y in paket if PurePosixPath(y).name == modlar.TANIM_DOSYASI
                and len(PurePosixPath(y).parts) <= AZAMI_DERINLIK + 1]
    if not tanimlar:
        raise EklemeHatasi("Bu bir mod değil: içinde mod.toml yok.")
    if len(tanimlar) > 1:
        raise EklemeHatasi("Pakette birden fazla mod var; tek seferde bir mod ekle.")
    on = tanimlar[0][: -len(modlar.TANIM_DOSYASI)]
    alinan: dict[str, bytes] = {}
    atlanan: list[str] = []
    for yol, icerik in paket.items():
        goreli = yol[len(on):] if yol.startswith(on) else None
        parcalar = goreli.split("/") if goreli else []
        gecerli = (goreli in (modlar.TANIM_DOSYASI, modlar.KOD_DOSYASI, modlar.SEKME_DOSYASI)
                   or (len(parcalar) == 2 and parcalar[0] == modlar.SKILL_KLASORU
                       and _SKILL_ADI.match(parcalar[1]) is not None
                       and parcalar[1].split(".", 1)[0].lower() not in _AYRILMIS))
        if gecerli and icerik is not None:
            alinan[goreli] = icerik.removeprefix(b"\xef\xbb\xbf")
        else:
            atlanan.append(yol)
    return alinan, sorted(atlanan)


def _denetle(dosyalar: dict[str, bytes], gecici: Path) -> modlar.Mod:
    for ad, icerik in dosyalar.items():
        try:
            icerik.decode("utf-8")
        except UnicodeDecodeError as e:
            raise EklemeHatasi(f"{ad} UTF-8 metin değil.") from e
    try:
        tanim = tomllib.loads(dosyalar[modlar.TANIM_DOSYASI].decode("utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise EklemeHatasi(f"mod.toml okunamadı: {e}") from e
    ad = str(tanim.get("ad", ""))
    if not modlar.AD_KALIBI.match(ad) or ad in _AYRILMIS:
        raise EklemeHatasi("mod.toml'daki 'ad' küçük harf/rakam/alt çizgi olmalı, harfle başlamalı (2-32 karakter).")
    if (Path(modlar.__file__).parent / ad / modlar.TANIM_DOSYASI).is_file():
        raise EklemeHatasi(f"'{ad}' uygulamayla gelen bir modun adı; mod.toml'da başka bir ad kullan.")
    if modlar.KOD_DOSYASI not in dosyalar and modlar.SEKME_DOSYASI not in dosyalar:
        raise EklemeHatasi("Modda ne araclar.py ne de sekme.js var.")
    if kod := dosyalar.get(modlar.KOD_DOSYASI):
        try:
            compile(kod, f"{ad}/araclar.py", "exec", dont_inherit=True)  # yalnızca sözdizimi; çalıştırılmaz
        except (SyntaxError, ValueError, RecursionError, MemoryError) as e:
            raise EklemeHatasi(f"araclar.py'de sözdizimi hatası: {e}") from e
    klasor = gecici / ad
    for goreli, icerik in dosyalar.items():
        hedef = klasor / goreli
        hedef.parent.mkdir(parents=True, exist_ok=True)
        hedef.write_bytes(icerik)
    # Ayar tanımları onaydan önce de şemaya girer: bozuk bir tanım baştan reddedilir.
    try:
        mod = modlar.tanim_oku(klasor, "asistan")
        for a in mod.ayarlar:
            if sorun := modlar.ayar_sorunu(a):
                raise EklemeHatasi(f"mod.toml: geçersiz ayar {a.ad!r}: {sorun}")
        return mod
    except EklemeHatasi:
        raise
    except Exception as e:  # beklenmeyen tipte alanlar (ör. bagimlilik = "x")
        raise EklemeHatasi(f"mod.toml geçersiz: {str(e).replace(str(gecici), '')}") from e


def ekle(kok: Path, paket: dict[str, bytes | None], yedek_klasoru: Path, zaman: str,
         degistir: bool = False) -> tuple[modlar.Mod, str, list[str]]:
    """Paketi kasaya onaysız mod olarak yazar. Dönen: (mod, "olustur" | "degistir", alınmayan dosyalar)."""
    dosyalar, atlanan = _ayikla(paket)
    sistem = kok / "Sistem"
    sistem.mkdir(parents=True, exist_ok=True)
    # Hazırlık klasörü Modlar/'ın dışında: yarım kalan paket hiçbir zaman mod olarak görünmez.
    with tempfile.TemporaryDirectory(dir=sistem, prefix="mod_ekle_", ignore_cleanup_errors=True) as gecici:
        ad = _denetle(dosyalar, Path(gecici)).ad
        hedef = modlar.asistan_klasoru(kok) / ad
        islem = "olustur"
        if hedef.exists():
            if not degistir:
                raise EklemeHatasi(f"'{ad}' adında bir mod zaten var. Değiştirmek için onay ver; eskisi yedeklenir.",
                                   "mod_var", 409)
            islem = "degistir"
            yedek_klasoru.mkdir(parents=True, exist_ok=True)
            damga = "".join(c for c in zaman if c.isdigit())[:14]
            yedek, sayac = yedek_klasoru / f"{ad}_{damga}", 1
            while yedek.exists():
                sayac += 1
                yedek = yedek_klasoru / f"{ad}_{damga}_{sayac}"
            shutil.move(str(hedef), str(yedek))
        hedef.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(Path(gecici) / ad), str(hedef))
    modlar._degisti()
    return modlar.tanim_oku(hedef, "asistan"), islem, atlanan
