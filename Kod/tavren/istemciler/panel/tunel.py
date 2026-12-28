"""Tailscale Funnel tüneli: panele internetten sabit bir https adresiyle erişim (`asistan tunel`).

Funnel, bu bilgisayarın Tailscale adını (ör. https://asistan-pc.tail1234.ts.net) internete açar ve gelen
istekleri yerel panele (127.0.0.1:<panel.port>) iletir. Panel adresi değişmez, router'da port açılmaz;
https sertifikasını Tailscale verir (telefonda mikrofon da bu yüzden çalışır).

Güvenlik: tünel açılmadan önce kasanın kapı hesabı ve panel şifresi zorunlu. Tünelden gelen istekler vekil başlığı taşır ve Host
yerel değildir; panel bunları asla "bu bilgisayar" saymaz (erisim.yerel_mi).

Tailscale'in kurulumu ve hesaba giriş kullanıcıda (bir kez). Funnel tailnet'te ilk kez açılırken Tailscale
bir onay bağlantısı verir; komut onu gösterir. `--bg` ile ayar Tailscale servisinde kalır, bilgisayar
yeniden başlasa da sürer (panel kapalıysa adres "ulaşılamıyor" der).
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from dataclasses import dataclass

from tavren.cekirdek import platform

HTTPS_PORTLARI = ("443", "8443", "10000")  # Funnel'ın izin verdiği portlar
Calistirici = Callable[[list[str], int], "tuple[int, str]"]  # (argümanlar, zaman aşımı) -> (kod, çıktı)


class TunelHatasi(Exception):
    pass


def _calistir(argumanlar: list[str], zaman_asimi: int) -> tuple[int, str]:
    try:
        p = subprocess.run(argumanlar, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=zaman_asimi, stdin=subprocess.DEVNULL, **platform.pencere_yok())
    except subprocess.TimeoutExpired as e:
        # zaman aşımında çıktı bayt olarak gelebilir; içindeki onay bağlantısı kaybolmasın
        return 124, "".join(x.decode("utf-8", "replace") if isinstance(x, bytes) else x or ""
                            for x in (e.stdout, e.stderr))
    return p.returncode, (p.stdout or "") + (p.stderr or "")


@dataclass
class TunelDurumu:
    kurulu: bool
    giris: bool = False          # Tailscale'e giriş yapılmış ve bağlı mı
    adres: str | None = None     # https://<makine>.<tailnet>.ts.net
    acik: bool = False           # funnel bu adreste açık mı
    hedef: str | None = None     # funnel'ın yönlendirdiği yerel adres
    durum: str = ""


class Tunel:
    def __init__(self, calistir: Calistirici | None = None, yol: str | None = None):
        self._calistir = calistir or _calistir
        self.yol = yol or platform.tailscale_yolu()

    def _ts(self, *argumanlar: str, zaman_asimi: int = 20) -> tuple[int, str]:
        if not self.yol:
            raise TunelHatasi("Tailscale kurulu değil. https://tailscale.com/download adresinden kur, "
                              "giriş yap (tailscale up), sonra tekrar dene.")
        return self._calistir([self.yol, *argumanlar], zaman_asimi)

    def durum(self, https: str = "443") -> TunelDurumu:
        """`https`: bu kasanın tünel portu (443 / 8443 / 10000). Aynı makinede her kasa ayrı portta açılabilir."""
        if not self.yol:
            return TunelDurumu(kurulu=False, durum="Tailscale kurulu değil")
        kod, cikti = self._ts("status", "--json")
        try:
            s = json.loads(cikti)
        except ValueError:
            return TunelDurumu(kurulu=True, durum=(cikti.strip() or f"tailscale status hata verdi ({kod})")[:300])
        d = TunelDurumu(kurulu=True, durum=str(s.get("BackendState") or ""))
        d.giris = d.durum == "Running"
        ad = str((s.get("Self") or {}).get("DNSName") or "").rstrip(".")
        if ad:
            d.adres = f"https://{ad}" + ("" if https == "443" else f":{https}")
        kod, cikti = self._ts("funnel", "status", "--json")
        try:
            f = json.loads(cikti) if kod == 0 and cikti.strip() else {}
        except ValueError:
            f = {}
        anahtar = f"{ad}:{https}"
        if ad and (f.get("AllowFunnel") or {}).get(anahtar):
            d.acik = True
            for isleyici in (((f.get("Web") or {}).get(anahtar) or {}).get("Handlers") or {}).values():
                d.hedef = isleyici.get("Proxy") or d.hedef
        return d

    def ac(self, port: int, https: str = "443") -> TunelDurumu:
        if https not in HTTPS_PORTLARI:
            raise TunelHatasi(f"Tailscale Funnel yalnızca şu portlarda açılır: {', '.join(HTTPS_PORTLARI)}")
        d = self.durum(https)
        if not d.giris:
            raise TunelHatasi(f"Tailscale bağlı değil ({d.durum or 'bilinmiyor'}). Önce giriş yap: tailscale up")
        kod, cikti = self._ts("funnel", "--bg", f"--https={https}", f"http://127.0.0.1:{port}", zaman_asimi=60)
        if kod != 0:
            ipucu = ""
            if "https://login.tailscale.com" in cikti or "admin" in cikti.lower():
                ipucu = "\nTailscale bir onay istiyor: yukarıdaki bağlantıyı açıp Funnel'ı (ve HTTPS'i) etkinleştir, sonra tekrar dene."
            raise TunelHatasi(f"Funnel açılamadı:\n{cikti.strip()}{ipucu}")
        return self.durum(https)

    def kapat(self, https: str = "443") -> None:
        kod, cikti = self._ts("funnel", f"--https={https}", "off")
        if kod != 0 and "not found" not in cikti.lower() and "nothing" not in cikti.lower():
            raise TunelHatasi(f"Funnel kapatılamadı: {cikti.strip()}")
