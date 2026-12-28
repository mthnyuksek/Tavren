"""Kapıya gelen istek nereden geliyor: "yerel" (bu bilgisayar), "tailnet" (Tailscale ağı) ya da "internet".

Sahip hesabı (kısıtsız kasa) internetten (Tailscale Funnel) giremez; bu ayrım ona dayanır. Kural, şüphede
"internet" demektir (güvenli taraf):

- Bağlantı loopback'ten ve hiçbir vekil/Tailscale başlığı yoksa → yerel (bu bilgisayarda doğrudan açılmış).
- Bağlantı loopback'ten ve vekil başlığı varsa, istek Tailscale Serve/Funnel'dan geçmiştir:
  - `Tailscale-Funnel-Request` varsa → internet. Tailscale (ipn/ipnlocal/serve.go, addTailscaleIdentityHeaders)
    Funnel isteğine bu başlığı koyar ve kimlik başlığı eklemeden döner.
  - `Tailscale-User-Login` varsa ve X-Forwarded-For bir Tailscale adresiyse → tailnet. Tailscale gelen isteklerdeki
    `Tailscale-User-*` ve `Tailscale-Funnel-Request` başlıklarını HER istekte önce siler ("squatting" koruması);
    yani internetten gelen biri bu başlığı uyduramaz. Kimlik başlığı yalnızca WhoIs'i bilinen tailnet
    kullanıcısına eklenir (etiketli cihazlarda eklenmez → internet sayılır, giriş reddedilir).
  - Diğer her şey (Cloudflare, başka vekil, eksik başlık) → internet.
- Bağlantı doğrudan bir Tailscale adresinden (100.64.0.0/10, fd7a:115c:a1e0::/48) ve vekil başlığı yoksa → tailnet
  (kapı 0.0.0.0'da dinliyorsa tailnet cihazı doğrudan bağlanabilir).
- Diğer her adres (ev ağı dahil) → internet.
"""

from __future__ import annotations

import ipaddress

TAILSCALE_AGLARI = (ipaddress.ip_network("100.64.0.0/10"), ipaddress.ip_network("fd7a:115c:a1e0::/48"))
VEKIL_BASLIKLARI = ("x-forwarded-for", "forwarded", "x-real-ip", "cf-connecting-ip", "x-forwarded-host",
                    "x-forwarded-proto", "true-client-ip")

YEREL, TAILNET, INTERNET = "yerel", "tailnet", "internet"


def _adres(metin: str):
    try:
        a = ipaddress.ip_address(metin.strip().strip("[]").split("%")[0])
    except ValueError:
        return None
    if getattr(a, "ipv4_mapped", None):
        a = a.ipv4_mapped
    return a


def tailscale_adresi(metin: str) -> bool:
    a = _adres(metin)
    return a is not None and any(a in ag for ag in TAILSCALE_AGLARI)


def vekil_var(basliklar: dict[str, str]) -> bool:
    return any(b in basliklar for b in VEKIL_BASLIKLARI) or any(b.startswith("tailscale-") for b in basliklar)


def kaynak_turu(ip: str, basliklar: dict[str, str]) -> str:
    """`basliklar` adları küçük harf. Sonuç: YEREL / TAILNET / INTERNET."""
    a = _adres(ip)
    if a is None:
        return INTERNET
    if a.is_loopback:
        if not vekil_var(basliklar):
            return YEREL
        if "tailscale-funnel-request" in basliklar:
            return INTERNET
        if any(b in basliklar for b in ("forwarded", "x-real-ip", "cf-connecting-ip", "true-client-ip")):
            return INTERNET  # Tailscale bunları eklemez: araya başka bir vekil girmiş
        xff = basliklar.get("x-forwarded-for", "")
        if basliklar.get("tailscale-user-login") and "," not in xff and tailscale_adresi(xff):
            return TAILNET
        return INTERNET
    if any(a in ag for ag in TAILSCALE_AGLARI) and not vekil_var(basliklar):
        return TAILNET
    return INTERNET


def istemci_adresi(ip: str, basliklar: dict[str, str]) -> str:
    """Deneme sınırı için istemcinin adresi: loopback'teki vekilden (Tailscale) geldiyse X-Forwarded-For'un son
    öğesi (Tailscale tek değer yazar), değilse bağlantının adresi."""
    a = _adres(ip)
    if a is not None and a.is_loopback and (xff := basliklar.get("x-forwarded-for")):
        son = xff.split(",")[-1].strip()
        if _adres(son) is not None:
            return son
    return ip
