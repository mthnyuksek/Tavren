"""Kapı hesapları, oturumları, deneme sınırı ve kasaya bağlama.

Dosyalar (kapı klasöründe, ör. %APPDATA%\\Tavren\\kapi\\):
- `hesaplar.json`: hesaplar (parolanın yalnızca scrypt özeti) + kasa başına kapı sırrı.
  Sır düz metindir: kapı her istekte kasa paneline gösterir. Kasa paneli yalnızca SHA-256 özetini bilir
  (`<kasa>/Sistem/kapi.json`). Bu dosya sızarsa kapıyı atlayıp yerel panellere kapı gibi bağlanmak mümkündür
  (yine de yalnızca loopback'ten); bu yüzden kapı klasörü kullanıcı profilinde, Linux'ta 600 izinle yazılır.
- `oturumlar.json`: oturum anahtarlarının yalnızca SHA-256 özeti → {kullanici, olusturma, son, cihaz}.

İki süreç (kapı + yönetim paneli) aynı dosyaları kullanır: her okumada değişiklik zamanına bakılır,
yazmalar atomiktir (geçici dosya + replace).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import sys
import time
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Any

from tavren.cekirdek import kisitlama

log = logging.getLogger(__name__)

# scrypt (bellek-zor): n=2^15, r=8, p=1 → ~32 MB, ~0,1 sn. Raspberry Pi'de de kabul edilebilir.
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2 ** 15, 8, 1
SCRYPT_BELLEK = 64 * 1024 * 1024
KULLANICI_DESENI = re.compile(r"^[a-z0-9][a-z0-9_.-]{1,31}$")
SON_GORULME_ARALIK = 300
KAPI_DOSYASI = "kapi.json"  # kasa tarafı: <kasa>/Sistem/kapi.json {"ozet": sha256(sır)}


class HesapHatasi(ValueError):
    pass


def _ozet(metin: str) -> str:
    return hashlib.sha256(metin.encode("utf-8")).hexdigest()


def parola_ozeti(parola: str) -> dict[str, Any]:
    tuz = secrets.token_bytes(16)
    ozet = hashlib.scrypt(parola.encode("utf-8"), salt=tuz, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P,
                          maxmem=SCRYPT_BELLEK, dklen=32)
    return {"yontem": "scrypt", "n": SCRYPT_N, "r": SCRYPT_R, "p": SCRYPT_P, "tuz": tuz.hex(), "ozet": ozet.hex()}


def parola_dogru(parola: str, kayit: dict[str, Any] | None) -> bool:
    if not kayit or kayit.get("yontem") != "scrypt":
        # Zamanlama farkı olmasın diye yine de bir özet hesaplanır.
        hashlib.scrypt(parola.encode("utf-8"), salt=b"0" * 16, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P,
                       maxmem=SCRYPT_BELLEK, dklen=32)
        return False
    ozet = hashlib.scrypt(parola.encode("utf-8"), salt=bytes.fromhex(kayit["tuz"]), n=int(kayit["n"]),
                          r=int(kayit["r"]), p=int(kayit["p"]), maxmem=SCRYPT_BELLEK, dklen=32)
    return hmac.compare_digest(ozet.hex(), kayit["ozet"])


def kasa_anahtari(yol: str | Path) -> str:
    return os.path.normcase(str(Path(yol).expanduser().resolve()))


def kasa_bilgisi(yol: str | Path) -> dict[str, Any]:
    """Kasayı AÇMADAN (göç/yazma olmasın) okur: ad, kimlik, panel portu, kısıtlama."""
    kok = Path(yol).expanduser().resolve()
    dosya = kok / "kasa.toml"
    if not dosya.is_file():
        raise HesapHatasi(f"Burada kasa yok (kasa.toml bulunamadı): {kok}")
    try:
        veri = tomllib.loads(dosya.read_text(encoding="utf-8"))["kasa"]
    except (tomllib.TOMLDecodeError, KeyError) as e:
        raise HesapHatasi(f"{dosya} okunamadı: {e}") from e
    port = 8765
    ayar = kok / "Ayarlar" / "ayarlar.toml"
    if ayar.is_file():
        try:
            port = int(tomllib.loads(ayar.read_text(encoding="utf-8")).get("panel", {}).get("port", 8765))
        except (tomllib.TOMLDecodeError, ValueError, TypeError):
            pass
    k = kisitlama.yukle(kok)
    return {"kok": str(kok), "ad": veri.get("ad", kok.name), "kimlik": veri.get("kimlik", ""), "port": port,
            "kisitli": k.etkin, "kisitlama": k.sozluk()}


def _atomik_yaz(dosya: Path, veri: Any) -> None:
    dosya.parent.mkdir(parents=True, exist_ok=True)
    gecici = dosya.with_name(dosya.name + ".tmp")
    gecici.write_text(json.dumps(veri, ensure_ascii=False, indent=1), encoding="utf-8")
    if sys.platform != "win32":
        os.chmod(gecici, 0o600)
    gecici.replace(dosya)


class _JsonDosya:
    """Değişiklik zamanına göre yeniden okunan JSON dosyası."""

    def __init__(self, dosya: Path, bos: Callable[[], dict]):
        self.dosya, self._bos = dosya, bos
        self._mtime: int | None = None
        self.veri: dict = bos()
        self.tazele()

    def tazele(self) -> None:
        try:
            m = self.dosya.stat().st_mtime_ns
        except OSError:
            self._mtime, self.veri = None, self._bos()
            return
        if m == self._mtime:
            return
        try:
            self.veri = json.loads(self.dosya.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            raise HesapHatasi(f"{self.dosya} okunamadı: {e}") from e
        self._mtime = m

    def yaz(self) -> None:
        _atomik_yaz(self.dosya, self.veri)
        try:
            self._mtime = self.dosya.stat().st_mtime_ns
        except OSError:
            self._mtime = None


class Hesaplar:
    def __init__(self, klasor: Path, ayarlar, saat: Callable[[], float] = time.time):
        self.klasor = Path(klasor)
        self.ayarlar = ayarlar
        self.saat = saat
        self._h = _JsonDosya(self.klasor / "hesaplar.json", lambda: {"surum": 1, "hesaplar": {}, "kasalar": {}})
        self._o = _JsonDosya(self.klasor / "oturumlar.json", lambda: {"oturumlar": {}})
        self._denemeler: dict[str, list[float]] = {}

    # ------------------------------------------------------------------ hesaplar
    def _hesaplar(self) -> dict[str, dict]:
        self._h.tazele()
        return self._h.veri.setdefault("hesaplar", {})

    def liste(self) -> list[dict[str, Any]]:
        sonuc = []
        for ad, h in sorted(self._hesaplar().items()):
            bilgi: dict[str, Any] = {"ad": ad, "kasa": h.get("kasa"), "port": h.get("port"), "sahip": bool(h.get("sahip")),
                                     "etkin": bool(h.get("etkin", True)), "olusturma": h.get("olusturma"),
                                     "parola_var": bool(h.get("parola"))}
            try:
                kb = kasa_bilgisi(h["kasa"])
                bilgi.update(kasa_adi=kb["ad"], kisitli=kb["kisitli"], kasa_hatasi=None)
            except (HesapHatasi, KeyError, OSError) as e:
                bilgi.update(kasa_adi=None, kisitli=None, kasa_hatasi=str(e))
            bilgi["bagli"] = self._bag_saglam(h.get("kasa"))
            bilgi["yalniz_ozel_ag"] = self.yalniz_ozel_ag(ad)
            bilgi["oturum_sayisi"] = sum(1 for o in self._oturumlar().values() if o.get("kullanici") == ad)
            sonuc.append(bilgi)
        return sonuc

    def hesap(self, ad: str) -> dict | None:
        return self._hesaplar().get(ad)

    def _parola_denetle(self, parola: str) -> None:
        en_kisa = int(self.ayarlar.al("kapi.en_kisa_parola"))
        if len(parola) < en_kisa:
            raise HesapHatasi(f"Parola en az {en_kisa} karakter olmalı.")
        if len(parola) > 256:
            raise HesapHatasi("Parola çok uzun.")

    @staticmethod
    def _ad_denetle(ad: str) -> str:
        ad = (ad or "").strip().lower()
        if not KULLANICI_DESENI.match(ad):
            raise HesapHatasi("Kullanıcı adı 2-32 karakter: küçük harf, rakam, . _ - (harf/rakamla başlar).")
        return ad

    def denetle(self, ad: str, parola: str) -> None:
        """Bu ad ve parolayla hesap açılabilir mi (açılamazsa HesapHatasi)."""
        if self._ad_denetle(ad) in self._hesaplar():
            raise HesapHatasi(f"{ad} adlı hesap zaten var.")
        self._parola_denetle(parola)

    def _hesapsiz_olmali(self, kok: str) -> None:
        """Bir kasanın en fazla bir hesabı olur. Eskiden kalan fazlası çalışmayı sürdürür."""
        if (var := self.kasa_kullanicilari(kok)):
            raise HesapHatasi(f"Bu kasanın zaten bir hesabı var: {var[0]}")

    def ekle(self, ad: str, parola: str, kasa: str | Path, sahip: bool = False, port: int | None = None) -> dict:
        ad = self._ad_denetle(ad)
        if ad in self._hesaplar():
            raise HesapHatasi(f"{ad} adlı hesap zaten var.")
        self._parola_denetle(parola)
        kb = kasa_bilgisi(kasa)
        self._hesapsiz_olmali(kb["kok"])
        kayit = {"parola": parola_ozeti(parola), "kasa": kb["kok"], "port": int(port or kb["port"]),
                 "sahip": bool(sahip), "etkin": True, "olusturma": self.saat(),
                 "kimlik": secrets.token_hex(8)}  # aynı ad yeniden kullanılırsa farklı hesap sayılsın
        self._port_denetle(kayit["port"])
        self._hesaplar()[ad] = kayit
        self._kasa_sirri(kb["kok"])  # önce kasaya sır yaz; başarısızsa hesap kaydedilmez
        self.oturumlari_kapat(ad)  # bu adı daha önce taşıyan hesaptan kalmış oturum geçerli olmasın
        self._h.yaz()
        return kayit

    def _port_denetle(self, port: int) -> None:
        if not 1024 <= int(port) <= 65535:
            raise HesapHatasi("Port 1024-65535 arasında olmalı.")
        if int(port) in (int(self.ayarlar.al("kapi.port")), int(self.ayarlar.al("kapi.yonetim_port"))):
            raise HesapHatasi("Kasa portu kapının ya da yönetim panelinin portuyla aynı olamaz.")

    def parola_belirle(self, ad: str, parola: str) -> None:
        h = self._zorunlu(ad)
        self._parola_denetle(parola)
        h["parola"] = parola_ozeti(parola)
        self._h.yaz()
        self.oturumlari_kapat(ad)

    def guncelle(self, ad: str, *, etkin: bool | None = None, sahip: bool | None = None,
                 kasa: str | Path | None = None, port: int | None = None) -> None:
        h = self._zorunlu(ad)
        oturum_kapat, eski_kasa = False, h.get("kasa")
        if kasa is not None:
            kb = kasa_bilgisi(kasa)
            if kasa_anahtari(kb["kok"]) != kasa_anahtari(h["kasa"]):
                self._hesapsiz_olmali(kb["kok"])
                oturum_kapat = True
            port = port if port is not None else kb["port"]
            self._port_denetle(int(port))
            h["kasa"] = kb["kok"]
            self._kasa_sirri(kb["kok"])
        if port is not None:
            self._port_denetle(int(port))
            oturum_kapat = oturum_kapat or int(port) != int(h.get("port", 0))
            h["port"] = int(port)
        if etkin is not None:
            h["etkin"] = bool(etkin)
            oturum_kapat = oturum_kapat or not etkin
        if sahip is not None:
            h["sahip"] = bool(sahip)
        self._h.yaz()
        if oturum_kapat:
            self.oturumlari_kapat(ad)
        if kasa is not None and eski_kasa:
            self._kasa_bagini_kaldir(eski_kasa)

    def port_esitle(self, kok: str | Path, port: int) -> None:
        """Kasanın hesabı bu porttan gitsin. Kasa aynı kaldığı için oturumlar kapanmaz."""
        adlar = [ad for ad in self.kasa_kullanicilari(kok) if self._hesaplar()[ad].get("port") != int(port)]
        if adlar:
            self._port_denetle(port)
            for ad in adlar:
                self._hesaplar()[ad]["port"] = int(port)
            self._h.yaz()

    def yeniden_adlandir(self, ad: str, yeni: str) -> str:
        """Giriş adını değiştirir; parola, kasa, port ve diğer alanlar aynen kalır. Oturumlar ada bağlı olduğundan
        eski adın (ve yeni addan kalmış olabilecek) tüm oturumları kapatılır: yeni adla yeniden giriş gerekir."""
        self._zorunlu(ad)
        if not (yeni or "").strip():
            raise HesapHatasi("Yeni ad boş olamaz.")
        yeni = self._ad_denetle(yeni)
        if yeni == ad:
            raise HesapHatasi("Yeni ad eskisiyle aynı.")
        hesaplar = self._hesaplar()
        if yeni in hesaplar:
            raise HesapHatasi(f"{yeni} adlı hesap zaten var.")
        # Önce oturumlar: yazma yarıda kalırsa sonuç yalnızca "yeniden giriş" olur.
        self.oturumlari_kapat(ad)
        self.oturumlari_kapat(yeni)
        hesaplar[yeni] = hesaplar.pop(ad)
        try:
            self._h.yaz()
        except OSError:
            hesaplar[ad] = hesaplar.pop(yeni)
            raise
        self.oturumlari_kapat(ad)  # kapı bu arada eski oturuma "son görülme" yazmış olabilir
        return yeni

    def sil(self, ad: str) -> None:
        kok = self._zorunlu(ad)["kasa"]
        del self._hesaplar()[ad]
        self._h.yaz()
        self.oturumlari_kapat(ad)
        self._kasa_bagini_kaldir(kok)

    def _zorunlu(self, ad: str) -> dict:
        h = self._hesaplar().get(ad)
        if h is None:
            raise HesapHatasi(f"{ad} adlı hesap yok.")
        return h

    def yalniz_ozel_ag(self, ad: str) -> bool:
        """Bu hesap yalnızca bu bilgisayardan ve Tailscale ağından mı girebilir? Sahip işaretliyse ya da bağlı kasa
        kısıtlı değilse (kısıtsız kasa = sahip düzeyi yetki) EVET. Kasa okunamazsa da EVET (güvenli taraf)."""
        h = self.hesap(ad)
        if h is None or h.get("sahip"):
            return True
        try:
            return not kisitlama.yukle(Path(h["kasa"])).etkin
        except Exception:
            return True

    # ------------------------------------------------------------------ kasa sırrı
    def _bag_saglam(self, kok: str | None) -> bool:
        """Kasadaki kapi.json kapının elindeki sırla uyuşuyor mu (uyuşmazsa hesapla girilemez, onarılmalı)?"""
        try:
            kayit = self._h.veri["kasalar"][kasa_anahtari(kok)]
            ozet = json.loads((Path(kok) / "Sistem" / KAPI_DOSYASI).read_text(encoding="utf-8")).get("ozet")
            return ozet == _ozet(kayit["sir"])
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return False

    def _kasa_sirri(self, kok: str) -> str:
        kasalar = self._h.veri.setdefault("kasalar", {})
        anahtar = kasa_anahtari(kok)
        k = kasalar.get(anahtar)
        sistem = Path(kok) / "Sistem"
        kasa_dosyasi = sistem / KAPI_DOSYASI
        if k and k.get("sir"):
            beklenen = _ozet(k["sir"])
            try:
                mevcut = json.loads(kasa_dosyasi.read_text(encoding="utf-8")).get("ozet")
            except (OSError, json.JSONDecodeError):
                mevcut = None
            if mevcut == beklenen:
                return k["sir"]
        sir = secrets.token_urlsafe(32)
        _atomik_yaz(kasa_dosyasi, {"ozet": _ozet(sir), "olusturma": self.saat(),
                                   "not": "Tek kapı (asistan kapi). Silinirse kapı bu kasaya aktaramaz."})
        kasalar[anahtar] = {"sir": sir, "kok": kok}
        return sir

    def _kasa_bagini_kaldir(self, kok: str) -> None:
        """Hesabı kalmayan kasadan kapi.json'u siler: kasa hesapsız kaldığını bundan anlar. Dosyayı başka bir
        kapı klasörü yazmışsa (sır bizim değil) dokunulmaz; kasa klasörüne ulaşılamıyorsa kayıt kalır, sonra denenir."""
        kasalar = self._h.veri.get("kasalar", {})
        anahtar = kasa_anahtari(kok)
        kayit = kasalar.get(anahtar)
        sistem = Path(kok) / "Sistem"
        if not kayit or self.kasa_kullanicilari(kok) or not sistem.is_dir():
            return
        dosya = sistem / KAPI_DOSYASI
        try:
            bizim = json.loads(dosya.read_text(encoding="utf-8")).get("ozet") == _ozet(kayit["sir"])
        except (OSError, ValueError, AttributeError):
            bizim = False  # yok ya da okunamıyor: kasa da onu bağlantı saymaz
        try:
            if bizim:
                dosya.unlink()
        except OSError as e:
            raise HesapHatasi(f"Kasanın kapı bağlantısı silinemedi: {dosya} ({e}). Dosyayı elle sil.") from e
        del kasalar[anahtar]
        self._h.yaz()

    def artik_baglari_kaldir(self) -> None:
        """Hesabı daha önce silinmiş kasalarda kalan kapi.json'lar (kapı ve yönetim paneli açılırken)."""
        self._h.tazele()
        for k in list(self._h.veri.get("kasalar", {}).values()):
            try:
                self._kasa_bagini_kaldir(k["kok"])
            except (HesapHatasi, OSError, KeyError) as e:
                log.warning("Artık kapı bağlantısı kaldırılamadı: %s", e)

    def kasa_sirri(self, ad: str) -> str | None:
        h = self.hesap(ad)
        if not h:
            return None
        k = self._h.veri.get("kasalar", {}).get(kasa_anahtari(h["kasa"]))
        return k.get("sir") if k else None

    def kasa_baglantisini_onar(self, ad: str) -> None:
        """Kasadaki kapi.json silinmiş/değişmişse yeni sır üretir."""
        h = self._zorunlu(ad)
        self._kasa_sirri(h["kasa"])
        self._h.yaz()

    # ------------------------------------------------------------------ deneme sınırı
    def kilit_suresi(self, *anahtarlar: str) -> int:
        """Anahtarlardan (hesap adı, istemci adresi) herhangi biri kilitliyse kalan saniye."""
        simdi = self.saat()
        pencere = float(self.ayarlar.al("kapi.deneme_penceresi_saniye"))
        sinir = int(self.ayarlar.al("kapi.deneme_siniri"))
        ilk = float(self.ayarlar.al("kapi.kilit_saniye"))
        azami = float(self.ayarlar.al("kapi.kilit_azami_saniye"))
        kalan = 0
        for a in anahtarlar:
            d = [z for z in self._denemeler.get(a, []) if simdi - z < pencere]
            self._denemeler[a] = d
            if len(d) >= sinir:
                bekle = min(azami, ilk * 2 ** (len(d) - sinir))
                kalan = max(kalan, int(bekle - (simdi - d[-1])) + 1 if simdi - d[-1] < bekle else 0)
        return kalan

    def basarisiz(self, *anahtarlar: str) -> None:
        for a in anahtarlar:
            self._denemeler.setdefault(a, []).append(self.saat())
        if len(self._denemeler) > 10_000:  # bellek sınırı: en eskileri at
            for a in list(self._denemeler)[:5000]:
                del self._denemeler[a]

    def basarili(self, *anahtarlar: str) -> None:
        for a in anahtarlar:
            self._denemeler.pop(a, None)

    def dogrula(self, ad: str, parola: str) -> bool:
        """Parola doğru mu (hesap yoksa/kapalıysa da aynı sürede False)."""
        h = self.hesap((ad or "").strip().lower())
        dogru = parola_dogru(parola, (h or {}).get("parola"))
        return bool(h and dogru and h.get("etkin", True))

    # ------------------------------------------------------------------ oturumlar
    def _oturumlar(self) -> dict[str, dict]:
        self._o.tazele()
        return self._o.veri.setdefault("oturumlar", {})

    def oturum_ac(self, ad: str, cihaz: str = "") -> str:
        anahtar = secrets.token_urlsafe(32)
        simdi = self.saat()
        self._oturumlar()[_ozet(anahtar)] = {"kullanici": ad, "olusturma": simdi, "son": simdi, "cihaz": cihaz[:200]}
        self._o.yaz()
        return anahtar

    def oturum(self, anahtar: str | None) -> str | None:
        """Geçerli oturumun kullanıcı adı (hesap silinmiş/kapanmışsa ya da süresi dolmuşsa None)."""
        if not anahtar or len(anahtar) > 200:
            return None
        oturumlar = self._oturumlar()
        kayit = oturumlar.get(_ozet(anahtar))
        if kayit is None:
            return None
        simdi = self.saat()
        h = self.hesap(kayit.get("kullanici", ""))
        if h is None or not h.get("etkin", True) or simdi - kayit["son"] > int(self.ayarlar.al("kapi.oturum_gun")) * 86400:
            self.oturum_kapat(anahtar)
            return None
        if simdi - kayit["son"] > SON_GORULME_ARALIK:
            kayit["son"] = simdi
            self._o.yaz()
        return kayit["kullanici"]

    def oturum_kapat(self, anahtar: str) -> None:
        if self._oturumlar().pop(_ozet(anahtar), None) is not None:
            self._o.yaz()

    def oturumlari_kapat(self, ad: str) -> int:
        oturumlar = self._oturumlar()
        sil = [k for k, v in oturumlar.items() if v.get("kullanici") == ad]
        for k in sil:
            del oturumlar[k]
        if sil:
            self._o.yaz()
        return len(sil)

    def kasa_kullanicilari(self, kok: str | Path) -> tuple[str, ...]:
        """Bu kasaya bağlı hesapların adları (kapalı olanlar dahil)."""
        anahtar = kasa_anahtari(kok)
        return tuple(sorted(ad for ad, h in self._hesaplar().items()
                            if h.get("kasa") and kasa_anahtari(h["kasa"]) == anahtar))

    def oturum_sayisi(self, adlar: tuple[str, ...]) -> int:
        return sum(1 for o in self._oturumlar().values() if o.get("kullanici") in adlar)

    def oturumlari_kapat_once(self, adlar: tuple[str, ...], once: float) -> int:
        """Verilen kullanıcıların `once` anına kadar açılmış oturumlarını siler (sonrakiler kalır)."""
        oturumlar = self._oturumlar()
        sil = [k for k, v in oturumlar.items()
               if v.get("kullanici") in adlar and float(v.get("olusturma", 0)) <= once]
        for k in sil:
            del oturumlar[k]
        if sil:
            self._o.yaz()
        return len(sil)
