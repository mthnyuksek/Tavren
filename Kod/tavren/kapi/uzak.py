"""Yönetim paneline uzaktan erişim: yalnızca `tailscale serve` üzerinden, yalnızca bu bilgisayarın sahibi.

Panel 127.0.0.1'de kalır; `tailscale serve --https=<yonetim.uzak_port>` ona vekillik eder. Bir uzak istek ancak
aşağıdakilerin HEPSİ doğruysa kabul edilir (biri okunamazsa reddedilir):

1. Bağlantı loopback'ten ve karşı ucu tailscaled süreci. Kimlik başlıklarını bu bilgisayardaki herhangi bir süreç
   127.0.0.1'e elle yazabilir; başlığa ancak gönderen tailscaled ise güvenilir.
2. Funnel (internet) işareti ya da Tailscale'in eklemediği bir vekil başlığı yok.
3. Host tam olarak `<bu makinenin tailnet adı>:<uzak port>`, X-Forwarded-Proto https.
4. `Tailscale-User-Login`, `tailscale status --json`daki bu makine sahibinin girişiyle aynı (makine etiketliyse sahip
   yoktur).
5. X-Forwarded-For tek bir Tailscale adresi ve o adres sahibin etiketsiz, paylaşılmamış BAŞKA bir cihazı. Bu
   bilgisayarın kendi adresi reddedilir: yoksa buradaki herhangi bir süreç uzak adresi çağırıp giriş anahtarı
   olmadan panele girerdi (burada yerel panel kullanılır).
"""

from __future__ import annotations

import json
import subprocess
import threading
import time
from collections.abc import Callable
from typing import Any

from tavren.cekirdek import platform
from tavren.kapi import kaynak, surecler
from tavren.kapi.kaynak import _adres

FUNNEL_PORTLARI = (443, 8443, 10000)  # Tailscale Funnel yalnızca bunları internete açabilir
YASAK_BASLIKLAR = ("tailscale-funnel-request", "forwarded", "x-real-ip", "cf-connecting-ip", "true-client-ip")
DURUM_OMRU = 30.0     # `tailscale status` sonucu bu kadar saniye saklanır
TAZELEME_ARASI = 2.0  # bilinmeyen cihazda erken yeniden okuma en sık bu aralıkla


class UzakRed(Exception):
    """Uzak istek reddedildi; mesaj kullanıcıya gösterilir."""


def tailscale_durumu() -> dict[str, Any]:
    yol = platform.tailscale_yolu()
    if not yol:
        raise UzakRed("Tailscale bulunamadı.")
    try:
        s = subprocess.run([yol, "status", "--json"], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=10, stdin=subprocess.DEVNULL, **platform.pencere_yok())
        veri = json.loads(s.stdout) if s.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        raise UzakRed("Tailscale durumu okunamadı.") from e
    if not isinstance(veri, dict):
        raise UzakRed("Tailscale durumu okunamadı.")
    return veri


class UzakErisim:
    def __init__(self, port: int, durum_oku: Callable[[], dict[str, Any]] = tailscale_durumu,
                 vekil_dogrula: Callable[[int, int], bool] = surecler.tailscaled_baglantisi,
                 saat: Callable[[], float] = time.monotonic):
        if port in FUNNEL_PORTLARI:
            raise ValueError(f"yonetim.uzak_port {port} olamaz: Funnel bu portu internete açabilir.")
        self.port = port
        self._durum_oku, self._vekil_dogrula, self._saat = durum_oku, vekil_dogrula, saat
        self._durum: dict[str, Any] | None = None
        self._zaman = 0.0
        self._kilit = threading.Lock()

    def _al(self, azami_yas: float = DURUM_OMRU) -> dict[str, Any]:
        with self._kilit:
            if self._durum is None or self._saat() - self._zaman >= azami_yas:
                self._durum = None  # okuma başarısızsa eskisiyle devam edilmez
                self._durum = self._durum_oku()
                self._zaman = self._saat()
            return self._durum

    def denetle(self, ip: str, istemci_port: int, panel_port: int, basliklar: dict[str, str]) -> str:
        """Kabul edilirse uzak Host'u döndürür, değilse `UzakRed`. Eşzamanlı değil (iş parçacığında çağrılır)."""
        a = _adres(ip)
        if a is None or not a.is_loopback:
            raise UzakRed("Yalnızca Tailscale Serve üzerinden.")
        if any(b in basliklar for b in YASAK_BASLIKLAR):
            raise UzakRed("İnternetten (Funnel) ya da başka bir vekilden erişilemez.")
        if not self._vekil_dogrula(istemci_port, panel_port):
            raise UzakRed("İstek Tailscale'den gelmiyor.")
        d = self._al()
        ben, sahip = d.get("Self") or {}, None
        if d.get("BackendState") == "Running" and not ben.get("Tags") and ben.get("UserID"):
            sahip = ((d.get("User") or {}).get(str(ben["UserID"])) or {}).get("LoginName")
        ad = str(ben.get("DNSName") or "").rstrip(".").lower()
        if not sahip or not ad:
            raise UzakRed("Bu bilgisayarın Tailscale sahibi belirlenemedi.")
        host = f"{ad}:{self.port}"
        if basliklar.get("host", "").lower() != host or basliklar.get("x-forwarded-proto") != "https":
            raise UzakRed("Geçersiz adres.")
        giris = basliklar.get("tailscale-user-login", "")
        if not giris or giris.casefold() != str(sahip).casefold():
            raise UzakRed("Yalnızca bu bilgisayarın sahibinin Tailscale hesabı girebilir.")
        xff = basliklar.get("x-forwarded-for", "")
        if "," in xff or not kaynak.tailscale_adresi(xff):
            raise UzakRed("Cihaz adresi Tailscale adresi değil.")
        adres = _adres(xff)

        def bu_adres(dugum: dict[str, Any]) -> bool:
            return any(_adres(str(x)) == adres for x in dugum.get("TailscaleIPs") or [])

        if bu_adres(ben):
            raise UzakRed("Bu bilgisayardan uzak adres kullanılmaz; yönetim panelini başlatıcıyla aç.")
        cihaz = next((p for p in (d.get("Peer") or {}).values() if bu_adres(p)), None)
        if cihaz is None:  # yeni eklenmiş cihaz olabilir
            cihaz = next((p for p in (self._al(TAZELEME_ARASI).get("Peer") or {}).values() if bu_adres(p)), None)
        if (cihaz is None or cihaz.get("UserID") != ben["UserID"] or cihaz.get("Tags") or cihaz.get("ShareeNode")):
            raise UzakRed("Bu cihaz sahibin kendi cihazı değil (paylaşılan ya da etiketli cihazlar giremez).")
        return host
