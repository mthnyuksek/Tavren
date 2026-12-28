"""Telefon bağlantısı sihirbazı (Ayarlar → Erişim): Tailscale kur → giriş → `tailscale serve` → adres + QR.

**Yalnızca tailnet içi**: burada hiçbir komut `funnel` çalıştırmaz; adresi ancak aynı Tailscale hesabındaki cihazlar açar.

- Kurulum yalnızca kullanıcı düğmeye basınca ve yalnızca resmî kaynaktan: winget (`Tailscale.Tailscale`) ya da
  pkgs.tailscale.com yükleyicisi; indirilen dosyanın Authenticode imzası "Tailscale Inc." değilse çalıştırılmaz.
  Yönetici onayı (UAC) ve hesaba giriş kullanıcıda kalır.
- Var olan serve/funnel kurallarının üstüne yazılmaz: portu dolu bulursa boş bir port seçilir.
- Panel açılırken (hesap + panel şifresi varsa ve Tailscale bağlıysa) bağlantı kendiliğinden kurulur;
  "Bağlantıyı kaldır" bunu kapatır (ayar `panel.telefon_otomatik`).
- Komut çalıştırma, indirme ve program açma dışarıdan verilebilir (testler gerçek Tailscale'e dokunmaz).
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.request
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from tavren.cekirdek import platform
from tavren.istemciler.panel import qr
from tavren.istemciler.panel.tunel import _calistir

WINGET_KIMLIK = "Tailscale.Tailscale"
INDIRME_ADRESI = "https://pkgs.tailscale.com/stable/tailscale-setup-latest.exe"
INDIRME_ALANI = "pkgs.tailscale.com"
INDIRME_SAYFASI = "https://tailscale.com/download"
IMZACI = re.compile(r'(^|, )O="?Tailscale Inc\.?"?(,|$)')
HTTPS_ADAYLARI = (443, 8443, 10000, *range(8444, 8460))
AZAMI_INDIRME = 300 * 1024 * 1024
_BAGLANTI = re.compile(r"https://login\.tailscale\.com/[^\s\"'<>]+")
KILIT_BEKLEME = 60.0
# Testler ve tanıtım betikleri gerçek Tailscale'e kendiliğinden dokunmasın diye.
OTOMATIK_KAPALI = "ASISTAN_TELEFON_OTOMATIK_YOK"


class TelefonHatasi(Exception):
    pass


def otomatik_izinli() -> bool:
    return not os.environ.get(OTOMATIK_KAPALI)


@contextlib.contextmanager
def _serve_kilidi() -> Iterator[None]:
    """Süreçler arası kilit: aynı anda açılan iki kasa aynı boş portu seçip birbirinin kuralını ezmesin.
    İşletim sistemi kilidi olduğu için çöken süreçten geriye kilit kalmaz."""
    klasor = platform.ortak_klasor()
    klasor.mkdir(parents=True, exist_ok=True)
    with (klasor / "tailscale-serve.kilit").open("a+b") as f:
        son = time.monotonic() + KILIT_BEKLEME
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as e:
                if time.monotonic() >= son:
                    raise TelefonHatasi("Tailscale ayarını şu an başka bir Tavren paneli değiştiriyor; "
                                        "birazdan tekrar dene.") from e
                time.sleep(0.2)
        try:
            yield
        finally:
            if os.name == "nt":
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def _indir(adres: str, hedef: Path) -> None:
    with urllib.request.urlopen(adres, timeout=60) as c:  # noqa: S310 - sabit https adresi
        son = urlsplit(c.geturl())
        if son.scheme != "https" or son.hostname != INDIRME_ALANI:
            raise TelefonHatasi("İndirme resmî adres dışına yönlendirildi; durduruldu.")
        toplam = 0
        with hedef.open("wb") as f:
            while parca := c.read(1024 * 1024):
                toplam += len(parca)
                if toplam > AZAMI_INDIRME:
                    raise TelefonHatasi("İndirilen dosya beklenenden büyük; durduruldu.")
                f.write(parca)


def _imzaci(dosya: Path) -> tuple[str, str]:
    """(durum, imzalayan) — Windows'un kendi Authenticode denetimi."""
    betik = ("$s = Get-AuthenticodeSignature -LiteralPath $env:ASISTAN_IMZA_DOSYASI; "
             "\"$($s.Status)\"; \"$($s.SignerCertificate.Subject)\"")
    ortam = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}  # pwsh 7'den miras yol bozmasın
    p = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", betik],
                       capture_output=True, text=True, errors="replace", timeout=120, stdin=subprocess.DEVNULL,
                       env={**ortam, "ASISTAN_IMZA_DOSYASI": str(dosya)}, **platform.pencere_yok())
    satirlar = [s.strip() for s in p.stdout.splitlines() if s.strip()]
    return (satirlar[0] if satirlar else "", satirlar[1] if len(satirlar) > 1 else "")


def _arka_planda_baslat(argumanlar: list[str]) -> Any:
    return subprocess.Popen(argumanlar, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, **platform.pencere_yok())


class TelefonKurulumu:
    """Panel süreci başına bir tane: süren kurulumun ve giriş komutunun durumunu tutar."""

    def __init__(self, calistir: Callable[[list[str], int], tuple[int, str]] = _calistir,
                 yol_bul: Callable[[], str | None] = platform.tailscale_yolu,
                 winget_bul: Callable[[], str | None] = lambda: shutil.which("winget"),
                 baslat: Callable[[list[str]], Any] = _arka_planda_baslat,
                 indir: Callable[[str, Path], None] = _indir,
                 imzaci: Callable[[Path], tuple[str, str]] = _imzaci,
                 ac: Callable[[str], None] | None = None, windows: bool | None = None):
        self._calistir = calistir
        self._yol_bul = yol_bul
        self._winget_bul = winget_bul
        self._baslat = baslat
        self._indir = indir
        self._imzaci = imzaci
        self._ac = ac or getattr(os, "startfile", None)
        self.windows = platform.WINDOWS if windows is None else windows
        self.kurulum: dict[str, Any] = {"suruyor": False, "asama": "", "hata": "", "yontem": ""}
        self._is: threading.Thread | None = None
        self._giris: Any = None
        self._kilit = threading.Lock()

    def _ts(self, *a: str, zaman_asimi: int = 20) -> tuple[int, str]:
        if not (yol := self._yol_bul()):
            raise TelefonHatasi("Tailscale kurulu değil.")
        try:
            return self._calistir([yol, *a], zaman_asimi)
        except OSError as e:
            raise TelefonHatasi(f"Tailscale çalıştırılamadı: {e}") from e

    def _json(self, *a: str) -> dict:
        kod, cikti = self._ts(*a)
        bas = cikti.find("{")  # sürüm uyarısı gibi satırlar JSON'dan önce gelebilir
        if bas >= 0:
            try:
                return json.JSONDecoder().raw_decode(cikti[bas:])[0]
            except ValueError:
                pass
        if kod == 0 and not cikti.strip():
            return {}
        raise TelefonHatasi("Tailscale hizmetine ulaşılamadı. Bilgisayarı yeniden başlatıp tekrar dene. "
                            f"(Ayrıntı: {cikti.strip()[:200] or kod})")

    # ------------------------------------------------------------------ 1) kurulum
    def kur(self, yontem: str = "") -> None:
        """Kurulumu arka planda başlatır. yontem: "winget" | "indir" | "" (winget varsa o)."""
        with self._kilit:
            if self._is is not None and self._is.is_alive():
                return
            if self._yol_bul():
                return
            if not self.windows:
                raise TelefonHatasi("Bu sistemde otomatik kurulum yok. Kurulum adımları: " + INDIRME_SAYFASI)
            winget = self._winget_bul()
            yontem = yontem if yontem in ("winget", "indir") else ("winget" if winget else "indir")
            if yontem == "winget" and not winget:
                yontem = "indir"
            self.kurulum = {"suruyor": True, "asama": "Başlıyor…", "hata": "", "yontem": yontem}
            self._is = threading.Thread(target=self._kur, args=(yontem, winget), daemon=True, name="tailscale-kur")
            self._is.start()

    def bekle(self, sure: float = 10) -> None:
        if self._is is not None:
            self._is.join(sure)

    def _kur(self, yontem: str, winget: str | None) -> None:
        try:
            if yontem == "winget":
                self.kurulum["asama"] = ("Windows paket yöneticisi (winget) kuruyor… Yönetici onayı penceresi "
                                         "çıkarsa \"Evet\" de (görev çubuğunda yanıp sönebilir).")
                kod, cikti = self._calistir([winget, "install", "--id", WINGET_KIMLIK, "-e", "--source", "winget",
                                             "--accept-source-agreements", "--accept-package-agreements",
                                             "--disable-interactivity"], 900)
                if kod != 0 and not self._yol_bul():
                    son = " ".join(cikti.split())[-250:]
                    raise TelefonHatasi("winget kuramadı (yönetici onayı reddedilmiş olabilir). "
                                        f"\"Resmî yükleyiciyle dene\"ye basabilirsin. Ayrıntı: {son or kod}")
            else:
                self.kurulum["asama"] = f"{INDIRME_ALANI} adresinden indiriliyor…"
                hedef = Path(tempfile.mkdtemp(prefix="asistan-tailscale-")) / "tailscale-setup.exe"
                self._indir(INDIRME_ADRESI, hedef)
                self.kurulum["asama"] = "İmza doğrulanıyor…"
                durum, imzalayan = self._imzaci(hedef)
                if durum != "Valid" or not IMZACI.search(imzalayan):
                    hedef.unlink(missing_ok=True)
                    raise TelefonHatasi("İndirilen dosyanın imzası Tailscale'e ait değil; çalıştırılmadı "
                                        f"(durum: {durum or 'bilinmiyor'}).")
                if self._ac is None:
                    raise TelefonHatasi("Yükleyici açılamadı.")
                self._ac(str(hedef))  # kendi penceresi açılır; yönetici onayı ve adımlar kullanıcıda
                self.kurulum["asama"] = ("Yükleyici açıldı: açılan pencerede \"Install\"a bas, yönetici onayına "
                                         "\"Evet\" de. Kurulum bitince bu sayfa kendiliğinden ilerler.")
                return
            self.kurulum["asama"] = ""
        except Exception as e:  # noqa: BLE001 - arka plan işi: her hata kullanıcıya gösterilir
            self.kurulum.update(asama="", hata=str(e) if isinstance(e, TelefonHatasi) else f"Kurulum başarısız: {e}")
        finally:
            self.kurulum["suruyor"] = False

    # ------------------------------------------------------------------ 2) giriş
    def giris(self) -> None:
        """Giriş (ya da yeniden bağlanma) komutunu başlatır; giriş bağlantısı durum()'da görünür."""
        durum = str(self._json("status", "--json").get("BackendState") or "")
        if durum == "Running":
            return
        if durum == "Stopped":
            kod, cikti = self._ts("up", "--timeout=20s", zaman_asimi=30)
            if kod != 0:
                raise TelefonHatasi("Tailscale bağlanamadı. Saatin yanındaki Tailscale simgesine tıklayıp "
                                    f"\"Connect\"e bas. (Ayrıntı: {' '.join(cikti.split())[:200]})")
            return
        with self._kilit:
            if self._giris is not None and self._giris.poll() is None:
                return
            if not (yol := self._yol_bul()):
                raise TelefonHatasi("Tailscale kurulu değil.")
            try:
                self._giris = self._baslat([yol, "login", "--timeout=10m"])
            except OSError as e:
                raise TelefonHatasi(f"Giriş başlatılamadı: {e}") from e

    # ------------------------------------------------------------------ 3) serve
    def _kurallar(self) -> tuple[dict[int, set[str]], set[int], set[int]]:
        """serve ayarı: ({https portu: yönlendirdiği hedefler}, dolu portlar, internete açık (funnel) portlar)."""
        s = self._json("serve", "status", "--json")
        hedefler: dict[int, set[str]] = {}
        dolu: set[int] = set()
        acik: set[int] = set()
        for ayar in (s, *(s.get("Foreground") or {}).values()):
            dolu.update(int(p) for p in (ayar.get("TCP") or {}))
            acik.update(int(a.rsplit(":", 1)[1]) for a, v in (ayar.get("AllowFunnel") or {}).items() if v)
            for adres, web in (ayar.get("Web") or {}).items():
                port = int(adres.rsplit(":", 1)[1])
                dolu.add(port)
                kok = ((web or {}).get("Handlers") or {}).get("/") or {}
                if kok.get("Proxy"):
                    hedefler.setdefault(port, set()).add(str(kok["Proxy"]).rstrip("/"))
        return hedefler, dolu, acik

    @staticmethod
    def _hedefler(port: int) -> set[str]:
        return {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}

    def _bizim_port(self, port: int) -> tuple[int | None, bool]:
        """(panele yönlendiren https portu, o port internete açık mı). Yalnızca tailnet'e açık olan tercih edilir."""
        hedefler, _, acik = self._kurallar()
        bizim = sorted(p for p, h in hedefler.items() if h & self._hedefler(port))
        for p in bizim:
            if p not in acik:
                return p, False
        return (bizim[0], True) if bizim else (None, False)

    def disaridan_adres(self, port: int) -> str:
        """Bu porta yönlendiren https adresi (tailnet ya da funnel); yoksa boş."""
        try:
            https, _ = self._bizim_port(port)
            makine = str((self._json("status", "--json").get("Self") or {}).get("DNSName") or "").rstrip(".")
        except (TelefonHatasi, ValueError):
            return ""
        return f"https://{makine}" + ("" if https == 443 else f":{https}") if https and makine else ""

    def bagla(self, port: int) -> None:
        with _serve_kilidi():
            self._bagla(port)

    def _bagla(self, port: int) -> None:
        s = self._json("status", "--json")
        if s.get("BackendState") != "Running":
            raise TelefonHatasi("Önce Tailscale'e giriş yap.")
        mevcut, internete = self._bizim_port(port)
        if mevcut is not None and not internete:
            return
        _, dolu, acik = self._kurallar()
        https = next((p for p in HTTPS_ADAYLARI if p not in dolu and p not in acik), None)
        if https is None:
            raise TelefonHatasi("Tailscale'de boş https portu kalmadı.")
        kod, cikti = self._ts("serve", "--bg", f"--https={https}", f"http://127.0.0.1:{port}", zaman_asimi=25)
        if kod != 0:
            if m := _BAGLANTI.search(cikti):
                raise TelefonHatasi("Tailscale hesabında bu özellik (Serve / HTTPS) henüz açık değil. Şu bağlantıyı "
                                    f"açıp onayla, sonra \"Bağlantıyı kur\"a tekrar bas: {m.group(0)}")
            if "denied" in cikti.lower() and not self.windows:
                raise TelefonHatasi("Tailscale izin vermedi. Bu bilgisayarda bir kez \"sudo tailscale set "
                                    "--operator=$USER\" komutunu çalıştır, sonra tekrar dene.")
            if "denied" in cikti.lower():
                raise TelefonHatasi("Tailscale izin vermedi. Bilgisayarda başka bir Windows kullanıcısı Tailscale'e "
                                    "girmiş olabilir; kendi hesabınla giriş yap.")
            raise TelefonHatasi(f"Bağlantı kurulamadı: {' '.join(cikti.split())[:300] or kod}")

    def kaldir(self, port: int) -> None:
        """Yalnızca bu panele yönlendiren ve internete açık olmayan serve kurallarını kapatır. Aynı porttaki
        başka yollar (kullanıcının eklediği) kalır: yalnızca kök yol kapatılır."""
        with _serve_kilidi():
            hedefler, _, acik = self._kurallar()
            for p, h in hedefler.items():
                if h & self._hedefler(port) and p not in acik:
                    kod, cikti = self._ts("serve", f"--https={p}", "--set-path=/", "off")
                    if kod != 0:
                        raise TelefonHatasi(f"Bağlantı kaldırılamadı: {' '.join(cikti.split())[:200]}")

    def otomatik_bagla(self, port: int) -> str | None:
        """Panel açılışında bağlantıyı kendiliğinden kurar; hata fırlatmaz. Dönen cümle kullanıcıya yazılır
        ("" = söylenecek bir şey yok); None = Tailscale henüz hazır değil, biraz sonra yeniden denenmeli."""
        onek = "Telefondan erişim açılmadı: "
        try:
            if not self._yol_bul():
                return onek + "Tailscale kurulu değil; Ayarlar → Erişim → \"Telefondan bağlan\" adımlarıyla kurabilirsin."
            try:
                durum = str(self._json("status", "--json").get("BackendState") or "")
            except TelefonHatasi:
                return None  # oturum açılışında Tailscale hizmeti panelden sonra hazır olabilir
            if durum in ("", "NoState", "Starting"):
                return None
            if durum != "Running":
                return onek + "Tailscale bağlı değil; Ayarlar → Erişim → \"Telefondan bağlan\"dan giriş yap."
            if self._bizim_port(port)[0] is not None:
                return ""  # bu panele giden bir kural zaten var (kullanıcınınki de olabilir): dokunulmaz
            self.bagla(port)
            adres = self.disaridan_adres(port)
            return f"Telefondan erişim açık (yalnızca kendi Tailscale cihazların): {adres}" if adres else ""
        except Exception as e:  # noqa: BLE001 - panel bu yüzden durmamalı
            return onek + str(e)

    # ------------------------------------------------------------------ durum
    def durum(self, port: int) -> dict[str, Any]:
        """Sihirbazın hangi adımda olduğu. adim: kur | giris | bagla | hazir."""
        d: dict[str, Any] = {"adim": "kur", "kurulu": bool(self._yol_bul()), "kurulum": dict(self.kurulum),
                             "windows": self.windows, "indirme_sayfasi": INDIRME_SAYFASI, "port": port, "hata": "",
                             "giris_adresi": "", "adres": "", "qr": "", "internete_acik": False, "https_kapali": False,
                             "hesap": "", "makine": "", "baglanti": ""}
        if not d["kurulu"]:
            return d
        d["adim"] = "giris"
        try:
            s = self._json("status", "--json")
            d["baglanti"] = str(s.get("BackendState") or "")
            if d["baglanti"] != "Running":
                if (u := str(s.get("AuthURL") or "")).startswith("https://"):
                    d["giris_adresi"] = u
                if d["baglanti"] == "NeedsMachineAuth":
                    d["hata"] = ("Tailscale hesabının yöneticisi bu bilgisayarı onaylamalı: "
                                 "https://login.tailscale.com/admin/machines")
                return d
            ben = s.get("Self") or {}
            d["makine"] = str(ben.get("DNSName") or "").rstrip(".")
            d["hesap"] = str(((s.get("User") or {}).get(str(ben.get("UserID"))) or {}).get("LoginName") or "")
            d["https_kapali"] = not s.get("CertDomains")
            d["adim"] = "bagla"
            if not d["makine"]:
                d["hata"] = ("Bu bilgisayarın Tailscale adı yok. https://login.tailscale.com/admin/dns adresinden "
                             "MagicDNS'i aç.")
                return d
            https, d["internete_acik"] = self._bizim_port(port)
            if https is not None and not d["internete_acik"]:
                d["adres"] = f"https://{d['makine']}" + ("" if https == 443 else f":{https}")
                d["qr"] = qr.svg(d["adres"])
                d["adim"] = "hazir"
        except (TelefonHatasi, qr.QrHatasi, ValueError) as e:
            d["hata"] = str(e)
        return d
