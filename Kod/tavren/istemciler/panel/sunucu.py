"""`asistan panel`: web panelini başlatır (orkestratör + API + statik arayüz tek süreçte).

Uzaktan erişim (başka ağdan telefon/bilgisayar) için panel adresini internete açmak yerine bir
tünel önerilir (Tailscale ya da Cloudflare Tunnel): tünel yerel porta bağlanır, panel ise
vekil başlıklarını görüp şifre ister.
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import logging

from tavren.cekirdek.kasa import Kasa
from tavren.cekirdek.orkestrator import Orkestrator
from tavren.istemciler.panel import http
from tavren.istemciler.panel.api import PanelApi
from tavren.istemciler.panel.erisim import Erisim
from tavren.istemciler.panel.telefon import otomatik_izinli
from tavren.istemciler.telegram.bot import bot_kur
from tavren.kapi import arka_uc
from tavren.saglayicilar.temel import SaglayiciHatasi

log = logging.getLogger(__name__)

TELEFON_DENEME = 12       # Tailscale hazır olana kadar (oturum açılışı)
TELEFON_ARALIK = 10.0


class PanelHatasi(Exception):
    pass


def erisim_ac(kasa: Kasa, oturum_gun: int = 30) -> Erisim:
    return Erisim(kasa.sistem / "erisim.json", oturum_gun)


def _yerel_adres(adres: str) -> bool:
    if adres in ("localhost", ""):
        return True
    try:
        return ipaddress.ip_address(adres).is_loopback
    except ValueError:
        return False


async def telefona_ac(api: PanelApi, adres: str, bilgi=print) -> None:
    """Sahibin öbür cihazları için `tailscale serve` (yalnızca tailnet). Hesap ve panel şifresi yoksa açılmaz."""
    # serve 127.0.0.1'e yönlendirir: panel başka bir ağ adresine bağlıysa oraya ulaşamaz.
    if not (_yerel_adres(adres) or adres == "0.0.0.0"):
        return
    for _ in range(TELEFON_DENEME):
        if not (otomatik_izinli() and api.ork.ayarlar.al("panel.telefon_otomatik") and api.erisim.sifre_var
                and arka_uc.bagli_mi(api.kasa.sistem)):
            return
        sonuc = await asyncio.to_thread(api.telefon.otomatik_bagla, api.port)
        if sonuc is not None:
            if sonuc:
                bilgi(sonuc)
            return
        await asyncio.sleep(TELEFON_ARALIK)
    bilgi("Telefondan erişim açılmadı: Tailscale yanıt vermiyor; Tailscale'i açıp paneli yeniden başlat.")


async def calistir(kasa: Kasa, adres: str | None = None, port: int | None = None,
                   hazir: asyncio.Event | None = None, bilgi=print) -> None:
    ork = Orkestrator(kasa)
    adres = adres or ork.ayarlar.al("panel.adres")
    port = port or ork.ayarlar.al("panel.port")
    erisim = erisim_ac(kasa, ork.ayarlar.al("panel.oturum_gun"))
    hesapli = arka_uc.bagli_mi(kasa.sistem)
    if not _yerel_adres(adres) and not erisim.sifre_var:
        await ork.kapat()
        raise PanelHatasi(f"Panel {adres} adresinde (ağa açık) çalışacak ama şifre yok. Önce: "
                          + ("" if hesapli else "asistan kapi hesap ekle, sonra ") + "asistan panel sifre")
    api = PanelApi(ork, erisim)
    try:
        sunucu = await http.baslat(adres, port, api.isle, api.govde_siniri)
    except OSError as e:
        await ork.kapat()
        raise PanelHatasi(f"{adres}:{port} açılamadı ({e}). Port kullanımda olabilir: ayar panel.port") from e
    api.port = sunucu.sockets[0].getsockname()[1]
    api.baslat()
    gorunen = "localhost" if _yerel_adres(adres) else adres
    bilgi(f"Tavren paneli: http://{gorunen}:{port}   (kapatmak için Ctrl+C)")
    if not hesapli:
        bilgi("Bu kasanın hesabı yok: panel yalnızca bu bilgisayardan açılır"
              + ("" if _yerel_adres(adres) else f" ({adres} adresine ağdan gelen istekler reddedilir)")
              + ". Uzaktan erişim için: asistan kapi hesap ekle")
    elif not erisim.sifre_var:
        bilgi("Şifre yok: panel yalnızca bu bilgisayardan açılır. Uzaktan erişim için: asistan panel sifre")
    if not erisim.sifre_var and ork.ayarlar.al("panel.yalniz_bilet"):
        bilgi("Panel yalnızca biletle açılır: asistan panel ac")
    tg = bot_kur(kasa, api)
    if tg is not None:
        api.telegram = tg
        tg.baslat()
        bilgi(f"Telegram: @{tg.bot_adi} dinleniyor ({len(tg.kayit.izinliler)} izinli kişi)")
    try:
        with contextlib.suppress(SaglayiciHatasi):
            await ork.baslat()
    except Exception:
        log.exception("Ön ısıtma başarısız")
    telefon = asyncio.create_task(telefona_ac(api, adres, bilgi))
    if hazir is not None:
        hazir.set()
    try:
        async with sunucu:
            await sunucu.serve_forever()
    finally:
        telefon.cancel()
        if tg is not None:
            await tg.kapat()
        await api.kapat()
        await ork.kapat()
