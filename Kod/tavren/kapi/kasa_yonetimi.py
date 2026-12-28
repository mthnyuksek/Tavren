"""Kasaları ve kapıyı penceresiz başlatma/durdurma (v0.22, yönetim panelinin "Kasalar" bölümü).

Kayıtlar kapı klasöründe:
- `kasalar.json`  kasa listesi (kök, port, açılışta çalıştır) + kapının "açılışta çalıştır" seçimi.
- `surecler.json` bu düzenin başlattığı süreçler (pid + oluşturma zamanı). Yalnızca ipucu: asıl tanıma her seferinde
  süreç tablosundan yapılır (portu dinleyen süreç + komut satırı imzası), bu yüzden panel kapanıp açılsa da, kasa eski
  usul bir cmd penceresinde açılmış olsa da tanınır ve durdurulabilir/yeniden başlatılabilir (devralma).
- `gunlukler/`     her kasanın ve kapının çıktısı (sınırlı, dönen dosyalar).

Durdurma kuralı: yalnızca imzası doğrulanan süreç ağacı durdurulur. Kasa imzası: komut satırında `asistan`/`veyra`,
`panel` alt komutu ve `--kasa <bu kasanın kökü>`. Kapı imzası: `kapi` alt komutu ve (varsa) `--klasor <bu klasör>`.
Portu başka bir program tutuyorsa durum "hata" olur ve o programa dokunulmaz. Kök, dinleyen süreçten yukarı doğru
imzası tutan en üst atadır (cmd penceresi → asistan.exe → python.exe zinciri bütün olarak kapanır).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from tavren.cekirdek import platform, yapilandirma
from tavren.kapi import gunluk, surecler
from tavren.kapi.ayarlar import KapiAyarlari, varsayilan_klasor
from tavren.kapi.hesaplar import HesapHatasi, kasa_anahtari, kasa_bilgisi

log = logging.getLogger(__name__)

KAPI_ANAHTARI = "kapi"


class YonetimHatasi(Exception):
    pass


# ------------------------------------------------------------------ komut satırı imzaları
def _norm(metin: str) -> str:
    m = metin.replace('"', "").replace("'", "")
    if platform.WINDOWS:
        m = m.replace("/", "\\").lower()
    return m


def _yol_norm(yol: str | Path) -> str:
    return _norm(os.path.normcase(str(Path(yol).expanduser().resolve()))).rstrip("\\/")


_PROGRAM = re.compile(r"tavren|asistan|veyra")
# Alt komut programın hemen ardından gelmeli: "asistan.exe panel", "python -m tavren panel", "...\asistan.exe kapi".
# (Yalnızca kelime aramak yetmez: "asistan yonetim baslat-kasa ... kapi" gibi komutlar kapı sanılır.)
_ALT = r"(?:tavren|asistan|veyra)(?:\.exe|-script\.pyw?|\.pyw?)?\s+"


def kasa_imzasi(komut: str, kok: str | Path) -> bool:
    """Bu komut satırı `kok` kasasının paneli mi (python, asistan.exe ya da onu açan cmd penceresi)?"""
    k = _norm(komut)
    if not re.search(_ALT + r"panel(?:\s+(?!sifre\b|oturumlar\b)|$)", k):
        return False
    return re.search(r"--kasa(?:\s+|=)" + re.escape(_yol_norm(kok)) + r"[\\/]?(?:\s|$)", k) is not None


def kapi_imzasi(komut: str, klasor: str | Path) -> bool:
    k = _norm(komut)
    if not re.search(_ALT + r"kapi(?:\s|$)", k) or re.search(_ALT + r"kapi\s+(?:yonetim|hesap)\b", k):
        return False
    m = re.search(r"--klasor(?:\s+|=)(.+?)(?:\s+--|\s*$)", k)
    if m:
        return m.group(1).strip().rstrip("\\/") == _yol_norm(klasor)
    return _yol_norm(klasor) == _yol_norm(varsayilan_klasor())


def kasa_kokleri_bul(t: dict[int, surecler.Surec]) -> dict[str, str]:
    """Süreç tablosunda çalışan kasa panelleri: {kasa anahtarı: komut satırındaki kök}."""
    sonuc: dict[str, str] = {}
    for s in t.values():
        k = s.komut
        if not k or not _PROGRAM.search(_norm(k)):
            continue
        m = re.search(r'(?:^|\s)panel\s.*?--kasa(?:\s+|=)("([^"]+)"|(\S+))', k, re.IGNORECASE)
        if not m:
            continue
        yol = (m.group(2) or m.group(3) or "").strip()
        if yol and Path(yol).is_absolute() and kasa_imzasi(k, yol):
            sonuc.setdefault(kasa_anahtari(yol), str(Path(yol).resolve()))
    return sonuc


# ------------------------------------------------------------------ hedef (kasa ya da kapı)
@dataclass
class Hedef:
    anahtar: str               # "kapi" ya da kasa anahtarı
    tur: str                   # "kasa" | "kapi"
    ad: str
    port: int
    arguman: list[str]
    imza: Callable[[str], bool]
    gunluk_adi: str
    kok: str = ""
    acilista: bool = False
    ek: dict[str, Any] = field(default_factory=dict)


_TR = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")


def _dosya_adi(metin: str) -> str:
    sade = re.sub(r"[^A-Za-z0-9_-]+", "_", metin.translate(_TR).encode("ascii", "ignore").decode()).strip("_") or "kasa"
    return sade[:40]


class KasaYonetimi:
    LISTE = "kasalar.json"
    SURECLER = "surecler.json"

    def __init__(self, klasor: Path, ayarlar: KapiAyarlari | None = None, python: str | None = None):
        self.klasor = Path(klasor)
        self.ayarlar = ayarlar or KapiAyarlari(self.klasor)
        self.python = platform.konsol_python(python)
        self.gunlukler = self.klasor / "gunlukler"
        self._kilit = threading.RLock()
        self._popen: dict[str, Any] = {}

    # -------------------------------------------------------------- kayıt dosyaları
    def _oku(self, ad: str, bos: dict) -> dict:
        try:
            v = json.loads((self.klasor / ad).read_text(encoding="utf-8"))
            return v if isinstance(v, dict) else bos
        except (OSError, ValueError):
            return bos

    def _yaz(self, ad: str, veri: dict) -> None:
        self.klasor.mkdir(parents=True, exist_ok=True)
        dosya = self.klasor / ad
        gecici = dosya.with_name(f"{dosya.name}.{os.getpid()}.tmp")
        gecici.write_text(json.dumps(veri, ensure_ascii=False, indent=1), encoding="utf-8")
        if not platform.WINDOWS:
            os.chmod(gecici, 0o600)
        for _ in range(20):
            try:
                gecici.replace(dosya)
                return
            except PermissionError:  # Windows: başka süreç o an okuyor
                time.sleep(0.05)
        gecici.replace(dosya)

    def liste(self) -> dict:
        v = self._oku(self.LISTE, {})
        kasalar = [k for k in v.get("kasalar", []) if isinstance(k, dict) and k.get("kok")]
        kapi = v.get("kapi") or {}
        return {"kapi": {"acilista": bool(kapi.get("acilista", False)), "onceki_port": kapi.get("onceki_port")},
                "kasalar": kasalar}

    def _liste_yaz(self, v: dict) -> None:
        self._yaz(self.LISTE, v)

    def _kayitlar(self) -> dict:
        return self._oku(self.SURECLER, {})

    def _kayit_yaz(self, anahtar: str, deger: dict | None) -> None:
        with self._kilit:
            v = self._kayitlar()
            if deger is None:
                v.pop(anahtar, None)
            else:
                v[anahtar] = deger
            self._yaz(self.SURECLER, v)

    # -------------------------------------------------------------- liste düzenleme
    def _dolu_portlar(self, haric: str | None = None) -> dict[int, str]:
        portlar = {int(self.ayarlar.al("kapi.port")): "kapı", int(self.ayarlar.al("kapi.yonetim_port")): "yönetim paneli"}
        for k in self.liste()["kasalar"]:
            if haric and kasa_anahtari(k["kok"]) == haric:
                continue
            try:
                portlar.setdefault(self._kasa_portu(k), Path(k["kok"]).name)
            except (HesapHatasi, OSError):
                pass
        return portlar

    @staticmethod
    def _kasa_portu(k: dict) -> int:
        return int(k["port"]) if k.get("port") else int(kasa_bilgisi(k["kok"])["port"])

    def bos_port(self) -> int:
        """Yeni kasaya önerilecek ilk boş port."""
        dolu, dinleyen = self._dolu_portlar(), surecler.dinleyenler()
        return next(p for p in range(8765, 65536) if p not in dolu and p not in dinleyen)

    def port_uygun(self, port: Any) -> int:
        """Yeni kasanın portu: doğrulanmış ve listede kullanılmayan (boşsa ilk boş port)."""
        p = self._port_dogrula(port)
        if p is None:
            return self.bos_port()
        if (sahip := self._dolu_portlar().get(p)):
            raise YonetimHatasi(f"Port {p} zaten kullanılıyor: {sahip}. Farklı bir port yaz.")
        return p

    def kasa_olustur(self, kok: str, ad: str, port: Any = None, acilista: bool = False) -> dict:
        """Yeni kasa klasörü oluşturup listeye ekler. Kasayı uygulamanın kendi ortamı oluşturur (`asistan kasa
        olustur`): exe'de çalışan panelde kasanın gerektirdiği dosyalar yoktur."""
        ad = " ".join(ad.split())
        if not ad:
            raise YonetimHatasi("Kasaya bir ad ver.")
        if not kok.strip() or not Path(kok.strip()).expanduser().is_absolute():
            raise YonetimHatasi("Klasörün tam yolunu yaz.")
        yol = Path(kok.strip()).expanduser().resolve()
        for ust in (yol, *yol.parents):
            if (ust / "kasa.toml").is_file():
                raise YonetimHatasi(f"Burada zaten bir kasa var: {ust}")
        if yol.is_file() or yol.is_dir() and any(yol.iterdir()):
            raise YonetimHatasi(f"Klasör boş değil: {yol}")
        with self._kilit:
            p = self.port_uygun(port)
            self.klasor.mkdir(parents=True, exist_ok=True)
            s = subprocess.run([self.python, "-m", "tavren", "kasa", "olustur", str(yol), f"--ad={ad}", "--port", str(p)],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
                               stdin=subprocess.DEVNULL, cwd=self.klasor,
                               env={**os.environ, "PYTHONIOENCODING": "utf-8"}, **platform.pencere_yok())
            if s.returncode != 0:
                log.error("Kasa oluşturulamadı: %s\n%s", yol, s.stderr)
                raise YonetimHatasi(f"Kasa oluşturulamadı: {(s.stderr.strip().splitlines() or ['?'])[-1]}")
            return self.kasa_ekle(str(yol), None, acilista)

    def kasa_ekle(self, kok: str, port: int | None = None, acilista: bool = False) -> dict:
        with self._kilit:
            kb = kasa_bilgisi(str(kok).strip())  # kasa yoksa HesapHatasi
            anahtar = kasa_anahtari(kb["kok"])
            v = self.liste()
            if any(kasa_anahtari(k["kok"]) == anahtar for k in v["kasalar"]):
                raise YonetimHatasi(f"Bu kasa zaten listede: {kb['kok']}")
            port = self._port_dogrula(port)
            gercek = port or kb["port"]
            if (sahip := self._dolu_portlar().get(gercek)):
                raise YonetimHatasi(f"Port {gercek} zaten kullanılıyor: {sahip}. Farklı bir port yaz.")
            kayit = {"kok": kb["kok"], "port": port, "acilista": bool(acilista)}
            v["kasalar"].append(kayit)
            self._liste_yaz(v)
            yapilandirma.kasa_hatirla(kb["kok"])
            return kayit

    @staticmethod
    def _port_dogrula(port: Any) -> int | None:
        if port in (None, "", 0):
            return None
        try:
            p = int(port)
        except (TypeError, ValueError):
            raise YonetimHatasi("Port bir sayı olmalı.") from None
        if not 1024 <= p <= 65535:
            raise YonetimHatasi("Port 1024–65535 arasında olmalı.")
        return p

    def kasa_guncelle(self, kok: str, **degisiklik: Any) -> dict:
        with self._kilit:
            anahtar = kasa_anahtari(kok)
            v = self.liste()
            for k in v["kasalar"]:
                if kasa_anahtari(k["kok"]) == anahtar:
                    if "port" in degisiklik:
                        port = self._port_dogrula(degisiklik["port"])
                        gercek = port or int(kasa_bilgisi(k["kok"])["port"])
                        if (sahip := self._dolu_portlar(haric=anahtar).get(gercek)):
                            raise YonetimHatasi(f"Port {gercek} zaten kullanılıyor: {sahip}.")
                        t, d = surecler.tablo(), surecler.dinleyenler()
                        h = self.kasa_hedefi(k["kok"], k)
                        if gercek != h.port and gercek in d and not (d[gercek] in t and h.imza(t[d[gercek]].komut)):
                            raise YonetimHatasi(f"Port {gercek} başka bir programda. Farklı bir port yaz.")
                        k["onceki_port"] = self._calisan_port(h, t, d)
                        k["port"] = port
                    if "acilista" in degisiklik:
                        k["acilista"] = bool(degisiklik["acilista"])
                    self._liste_yaz(v)
                    return k
            raise YonetimHatasi("Kasa listede yok.")

    def kasa_cikar(self, kok: str) -> None:
        """Listeden çıkarır; çalışan kasayı durdurmaz (kasa klasörüne dokunulmaz)."""
        with self._kilit:
            anahtar = kasa_anahtari(kok)
            v = self.liste()
            kalan = [k for k in v["kasalar"] if kasa_anahtari(k["kok"]) != anahtar]
            if len(kalan) == len(v["kasalar"]):
                raise YonetimHatasi("Kasa listede yok.")
            for silinen in v["kasalar"]:
                if silinen not in kalan:
                    yapilandirma.kasa_hatirla(silinen["kok"])
            v["kasalar"] = kalan
            self._liste_yaz(v)
            self._kayit_yaz(anahtar, None)

    def kapi_acilista(self, acik: bool) -> None:
        with self._kilit:
            v = self.liste()
            v["kapi"]["acilista"] = bool(acik)
            self._liste_yaz(v)

    def kapi_portu_degisecek(self) -> None:
        """Kapının port ayarı yazılmadan önce çağrılır: kapı çalışıyorsa eski portunda tanınmaya devam etsin."""
        with self._kilit:
            v = self.liste()
            v["kapi"]["onceki_port"] = self._calisan_port(self.kapi_hedefi())
            self._liste_yaz(v)

    def _calisan_port(self, h: Hedef, t: dict | None = None, d: dict | None = None) -> int | None:
        dr = self.durum(h, t, d)
        return dr["calisan_port"] if dr["durum"] == "calisiyor" else None

    # -------------------------------------------------------------- hedefler
    def _cikti_ortami(self, dosya: Path) -> dict[str, str]:
        ortam = dict(os.environ)
        ortam.update({
            gunluk.ORTAM_DOSYA: str(dosya),
            gunluk.ORTAM_AZAMI: str(int(self.ayarlar.al("yonetim.gunluk_azami_kb")) * 1024),
            gunluk.ORTAM_YEDEK: str(int(self.ayarlar.al("yonetim.gunluk_yedek"))),
            "ASISTAN_KAPI_KLASORU": str(self.klasor),  # panelden kasa değiştirme aynı listeyi görsün (gecis.py)
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUNBUFFERED": "1",
        })
        return ortam

    def kasa_hedefi(self, kok: str, kayit: dict | None = None) -> Hedef:
        kb = kasa_bilgisi(kok)
        kok_s = kb["kok"]
        anahtar = kasa_anahtari(kok_s)
        if kayit is None:
            kayit = next((k for k in self.liste()["kasalar"] if kasa_anahtari(k["kok"]) == anahtar), {})
        port = int(kayit.get("port") or kb["port"])
        arguman = [self.python, "-m", "tavren", "panel", "--kasa", kok_s]
        if kayit.get("port"):
            arguman += ["--port", str(port)]
        ozet = hashlib.sha256(anahtar.encode("utf-8")).hexdigest()[:6]
        return Hedef(anahtar, "kasa", kb["ad"], port, arguman, lambda komut: kasa_imzasi(komut, kok_s),
                     f"{_dosya_adi(Path(kok_s).name)}_{ozet}", kok=kok_s, acilista=bool(kayit.get("acilista")),
                     ek={"kisitli": kb["kisitli"], "liste_portu": kayit.get("port"), "kasa_portu": kb["port"],
                         "kisitlama": kb["kisitlama"], "onceki_port": kayit.get("onceki_port")})

    def kapi_hedefi(self) -> Hedef:
        klasor, kapi = str(self.klasor), self.liste()["kapi"]
        return Hedef(KAPI_ANAHTARI, "kapi", "Kapı", int(self.ayarlar.al("kapi.port")),
                     [self.python, "-m", "tavren", "kapi", "--klasor", klasor],
                     lambda komut: kapi_imzasi(komut, klasor), "kapi", kok=klasor,
                     acilista=kapi["acilista"], ek={"onceki_port": kapi["onceki_port"]})

    def hedef(self, anahtar_ya_da_kok: str) -> Hedef:
        if anahtar_ya_da_kok == KAPI_ANAHTARI:
            return self.kapi_hedefi()
        return self.kasa_hedefi(anahtar_ya_da_kok)

    # -------------------------------------------------------------- durum
    def _kokler(self, h: Hedef, t: dict[int, surecler.Surec], d: dict[int, int]) -> tuple[list[surecler.Surec], str]:
        """Hedefin doğrulanmış kök süreçleri + port notu ("" | "baska:<açıklama>")."""
        kokler: dict[int, surecler.Surec] = {}
        not_ = ""

        def en_ust(pid: int) -> surecler.Surec | None:
            zincir = surecler.ata_zinciri(pid, t)
            uyan = None
            for s in zincir:
                if h.imza(s.komut):
                    uyan = s
                else:
                    break
            return uyan

        pid = d.get(h.port)
        if pid is not None:
            s = t.get(pid)
            if s is not None and h.imza(s.komut):
                if (k := en_ust(pid)):
                    kokler[k.pid] = k
            else:
                ad = s.ad if s else "?"
                not_ = f"baska:{ad} (pid {pid})"
        for s in t.values():  # dinlemeyen ama imzası tutan (başlıyor ya da takılmış)
            if s.pid not in kokler and h.imza(s.komut) and (k := en_ust(s.pid)) and k.pid not in kokler:
                kokler[k.pid] = k
        # bir kök başka bir kökün torunuysa yalnızca üsttekini tut
        torunlar = {x.pid for k in kokler.values() for x in surecler.agac(k.pid, t)[1:]}
        return [k for p, k in kokler.items() if p not in torunlar], not_

    def durum(self, h: Hedef, t: dict | None = None, d: dict | None = None) -> dict[str, Any]:
        t = t if t is not None else surecler.tablo()
        d = d if d is not None else surecler.dinleyenler()
        kokler, not_ = self._kokler(h, t, d)
        dinleyen = d.get(h.port)
        calisan_port = h.port
        onceki = h.ek.get("onceki_port")
        if dinleyen is None and onceki and any(d.get(onceki) == s.pid for k in kokler for s in surecler.agac(k.pid, t)):
            dinleyen, calisan_port = d[onceki], onceki  # port değişti, süreç henüz yeniden başlatılmadı
        kayit = self._kayitlar().get(h.anahtar)
        bizim = bool(kayit and any(k.pid == kayit.get("pid") and k.olusturma == kayit.get("olusturma") for k in kokler))
        sonuc: dict[str, Any] = {"anahtar": h.anahtar, "tur": h.tur, "ad": h.ad, "kok": h.kok, "port": h.port,
                                 "calisan_port": calisan_port, "acilista": h.acilista, "pidler": [k.pid for k in kokler], "bizim": bizim,
                                 "pencereli": any(k.ad.lower() in ("cmd.exe", "conhost.exe", "windowsterminal.exe",
                                                                   "powershell.exe", "pwsh.exe") for k in kokler),
                                 "mesaj": "", **h.ek}
        if not_.startswith("baska:"):
            sonuc.update(durum="hata", mesaj=f"Port {h.port} başka bir programda: {not_[6:]}. Ona dokunulmaz; "
                                             "portu değiştir ya da o programı kapat.")
        elif kokler and dinleyen is not None:
            sonuc["durum"] = "calisiyor"
            if not bizim:
                sonuc["mesaj"] = ("Bu panelin dışında açılmış (ör. cmd penceresi). Durdurulabilir; yeniden başlatınca "
                                  "penceresiz açılır." if sonuc["pencereli"] else "Bu panelin dışında açılmış.")
        elif kokler:
            sonuc.update(durum="basliyor", mesaj="Süreç çalışıyor, port henüz dinlenmiyor.")
        elif kayit and not kayit.get("durduruldu") and float(kayit.get("zaman") or 0) > surecler.acilis_zamani():
            # (bilgisayar yeniden başladıysa eski kayıt "beklenmedik kapanma" sayılmaz)
            kod = None
            if (p := self._popen.get(h.anahtar)) is not None:
                kod = surecler.bekle_ve_topla(p)
            sonuc.update(durum="hata", mesaj="Beklenmedik biçimde kapandı" + (f" (çıkış kodu {kod})" if kod else "")
                         + ". Son günlük satırlarına bak.")
        else:
            sonuc["durum"] = "kapali"
        return sonuc

    def tum_durum(self) -> dict[str, Any]:
        t, d = surecler.tablo(), surecler.dinleyenler()
        kasalar = []
        for k in self.liste()["kasalar"]:
            try:
                h = self.kasa_hedefi(k["kok"], k)
            except (HesapHatasi, OSError) as e:
                kasalar.append({"anahtar": kasa_anahtari(k["kok"]), "tur": "kasa", "ad": Path(k["kok"]).name,
                                "kok": k["kok"], "port": k.get("port"), "acilista": bool(k.get("acilista")),
                                "durum": "hata", "mesaj": str(e), "pidler": [], "bizim": False, "pencereli": False, "yok": True})
                continue
            kasalar.append(self.durum(h, t, d))
        listedekiler = {k["anahtar"] for k in kasalar}
        bulunan = [{"kok": kok, "ad": Path(kok).name} for a, kok in kasa_kokleri_bul(t).items() if a not in listedekiler]
        return {"kapi": self.durum(self.kapi_hedefi(), t, d), "kasalar": kasalar, "listede_olmayan_calisanlar": bulunan}

    # -------------------------------------------------------------- başlat / durdur
    def baslat(self, h: Hedef) -> dict[str, Any]:
        with self._kilit:
            dr = self.durum(h)
            if dr["durum"] in ("calisiyor", "basliyor"):
                return {**dr, "not": "Zaten çalışıyor; ikinci kopya açılmadı."}
            if dr["durum"] == "hata" and dr["mesaj"].startswith("Port"):
                raise YonetimHatasi(dr["mesaj"])
            self.gunlukler.mkdir(parents=True, exist_ok=True)
            cikti = self.gunlukler / f"{h.gunluk_adi}.log"
            azami = int(self.ayarlar.al("yonetim.gunluk_azami_kb")) * 1024
            ham = gunluk.ham_gunluk_ac(self.gunlukler / f"{h.gunluk_adi}.ham.log", azami)
            try:
                with open(cikti, "a", encoding="utf-8") as f:
                    f.write(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} başlatılıyor: {h.ad} (port {h.port}) ===\n")
                p = surecler.ayrik_baslat(h.arguman, ham, self._cikti_ortami(cikti), cwd=self.klasor)
            finally:
                ham.close()
            self._popen[h.anahtar] = p
            self._kayit_yaz(h.anahtar, {"pid": p.pid, "olusturma": surecler.olusturma(p.pid), "zaman": time.time(),
                                        "port": h.port, "tur": h.tur})
            log.info("Başlatıldı: %s (pid %s, port %s)", h.ad, p.pid, h.port)
            return {**self.durum(h), "not": "Başlatıldı."}

    def durdur(self, h: Hedef, haric: set[int] | None = None) -> dict[str, Any]:
        with self._kilit:
            t, d = surecler.tablo(), surecler.dinleyenler()
            kokler, not_ = self._kokler(h, t, d)
            calisan_port = self.durum(h, t, d)["calisan_port"]
            haric = set(haric or ()) | {s.pid for s in surecler.ata_zinciri(os.getpid(), t)}
            if any(k.pid in haric for k in kokler):
                raise YonetimHatasi("Bu süreç durdurma isteğini gönderenin atası (kasa kendi kendini durduruyor). "
                                    "Bunun için: asistan kasa yeniden-baslat")
            durdurulan: list[int] = []
            for k in kokler:
                durdurulan += surecler.agaci_durdur(k, t, haric)
            kayit = self._kayitlar().get(h.anahtar)
            if kayit is not None:
                self._kayit_yaz(h.anahtar, {**kayit, "durduruldu": True})
            if (p := self._popen.pop(h.anahtar, None)) is not None:
                surecler.bekle_ve_topla(p)
            bos = True
            if kokler:
                bos = surecler.port_bosalsin(calisan_port, float(self.ayarlar.al("yonetim.durdurma_bekleme_saniye")))
            log.info("Durduruldu: %s (%d süreç)", h.ad, len(durdurulan))
            sonuc = self.durum(h)
            sonuc["not"] = (f"Durduruldu ({len(durdurulan)} süreç)." if kokler else "Zaten kapalıydı.")
            if not_.startswith("baska:"):
                sonuc["not"] += f" Port {h.port} başka bir programda, ona dokunulmadı."
            elif not bos:
                sonuc["not"] += " Port hâlâ meşgul."
            return sonuc

    def yeniden_baslat(self, h: Hedef, haric: set[int] | None = None) -> dict[str, Any]:
        with self._kilit:
            self.durdur(h, haric)
            return self.baslat(h)

    def dinlemeyi_bekle(self, h: Hedef, sure: float | None = None) -> bool:
        son = time.monotonic() + (sure if sure is not None else float(self.ayarlar.al("yonetim.baslatma_bekleme_saniye")))
        kapali = 0
        while time.monotonic() < son and kapali < 6:  # süreç kapandıysa sonuna kadar beklenmez
            durum = self.durum(h)["durum"]
            if durum == "calisiyor":
                return True
            kapali = 0 if durum == "basliyor" else kapali + 1
            time.sleep(0.3)
        return self.durum(h)["durum"] == "calisiyor"

    def acik_olsun(self, h: Hedef) -> int:
        """Kapalıysa başlatır, dinlemesini bekler; kasanın şu an dinlediği portu döndürür."""
        dr = self.durum(h)
        if dr["durum"] != "calisiyor":
            if dr["durum"] != "basliyor":
                self.baslat(h)
            if not self.dinlemeyi_bekle(h):
                raise YonetimHatasi("Kasa açılamadı. Günlüğüne bak.")
            dr = self.durum(h)
        return int(dr["calisan_port"])

    def acilistakileri_baslat(self) -> list[dict[str, Any]]:
        sonuc = []
        for k in self.liste()["kasalar"]:
            if not k.get("acilista"):
                continue
            try:
                sonuc.append(self.baslat(self.kasa_hedefi(k["kok"], k)))
            except (YonetimHatasi, HesapHatasi, OSError) as e:
                log.warning("Açılışta başlatılamadı: %s (%s)", k["kok"], e)
                sonuc.append({"kok": k["kok"], "durum": "hata", "mesaj": str(e)})
        if self.liste()["kapi"]["acilista"]:
            try:
                sonuc.append(self.baslat(self.kapi_hedefi()))
            except (YonetimHatasi, OSError) as e:
                log.warning("Kapı açılışta başlatılamadı: %s", e)
                sonuc.append({"anahtar": KAPI_ANAHTARI, "durum": "hata", "mesaj": str(e)})
        return sonuc

    def hepsini_durdur(self) -> list[dict[str, Any]]:
        sonuc = []
        hedefler: list[Hedef] = [self.kapi_hedefi()]
        for k in self.liste()["kasalar"]:
            try:
                hedefler.append(self.kasa_hedefi(k["kok"], k))
            except (HesapHatasi, OSError):
                continue
        for h in hedefler:
            try:
                sonuc.append(self.durdur(h))
            except YonetimHatasi as e:
                sonuc.append({"anahtar": h.anahtar, "durum": "hata", "mesaj": str(e)})
        return sonuc

    # -------------------------------------------------------------- günlük
    def son_satirlar(self, h: Hedef, adet: int | None = None) -> dict[str, list[str]]:
        adet = adet or int(self.ayarlar.al("yonetim.son_satir"))
        sonuc = {"cikti": gunluk.son_satirlar(self.gunlukler / f"{h.gunluk_adi}.log", adet),
                 "ham": gunluk.son_satirlar(self.gunlukler / f"{h.gunluk_adi}.ham.log", adet)}
        if h.tur == "kasa":
            sonuc["asistan_log"] = gunluk.son_satirlar(Path(h.kok) / "Sistem" / "Loglar" / "asistan.log", adet)
        else:
            sonuc["kapi_log"] = gunluk.son_satirlar(self.klasor / "kapi.log", adet)
        return sonuc


def yeniden_baslat_yardimcisi(klasor: Path, kok: str, bekle: float, ust_pid: int | None) -> int:
    """`asistan kasa yeniden-baslat`ın ayrık yardımcısı: çağıran komut bitsin (asistan cevabını alsın), sonra kasayı
    durdurup penceresiz yeniden başlat. Yardımcı kasanın ağacında değildir (ebeveyni çoktan kapanmış komuttur)."""
    if ust_pid:
        son = time.monotonic() + 30
        while time.monotonic() < son and surecler.canli_mi(ust_pid):
            time.sleep(0.2)
    time.sleep(max(0.0, bekle))
    y = KasaYonetimi(klasor)
    try:
        h = y.kasa_hedefi(kok)
        log.info("Kendi kendini yeniden başlatma: %s", h.ad)
        y.yeniden_baslat(h)
        ok = y.dinlemeyi_bekle(h)
        print(f"{time.strftime('%H:%M:%S')} {h.ad}: {'yeniden başladı' if ok else 'başlatıldı ama port dinlenmiyor'}",
              flush=True)
        return 0 if ok else 1
    except (YonetimHatasi, HesapHatasi, OSError) as e:
        print(f"{time.strftime('%H:%M:%S')} yeniden başlatılamadı: {e}", file=sys.stderr, flush=True)
        return 1
