"""Tek kapı sunucusu: `asistan kapi`.

Tek portta kullanıcı adı + parola ister, oturumu açar ve her isteği o kullanıcının kasa paneline
(127.0.0.1:<port>) aynen aktarır (ters vekil). Kasalar ayrı süreçlerde, yalnızca 127.0.0.1'de çalışmayı sürdürür.

Güvenlik kuralları:
- Hedef panel YALNIZCA oturumdaki hesaptan seçilir; yol, başlık ya da çerez hedefi değiştiremez.
- İstemcinin `Cookie`, `Authorization`, `X-Asistan-*`, vekil ve `Tailscale-*` başlıkları panele gitmez. Kapı kendi
  `X-Forwarded-For` (asla yerel sayılmasın), `X-Forwarded-Proto/Host` ve kasa sırrını ekler.
- Panelin `Set-Cookie`/`Clear-Site-Data` başlıkları tarayıcıya gitmez (aynı adreste kasalar birbirinin çerezini görmesin);
  API ve sayfa cevapları `Cache-Control: no-store`, hepsi `Vary: Cookie`.
- Kullanıcı değişince ve çıkışta `Clear-Site-Data: "storage"` ("cache" Chrome'da girişi dakikalarca bekletebildiği için çıkarıldı, 26.11.2026): önceki kullanıcının service worker'ı, push
  aboneliği, localStorage taslakları silinir.
- Sahip hesabı (ya da kısıtsız kasaya bağlı hesap) internetten (Funnel) giremez ve oturumu internetten kullanılamaz.
- Yerel uçlar (`/api/uyandir`) ve panel şifresi/oturum uçları kapıdan geçmez.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import html
import json
import logging
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlsplit

from tavren.kapi import diller
from tavren.kapi import kaynak as kaynak_mod
from tavren.kapi.arka_uc import KAPI_BASLIGI, KULLANICI_BASLIGI
from tavren.kapi.ayarlar import KapiAyarlari
from tavren.kapi.diller import cev
from tavren.kapi.hesaplar import Hesaplar

log = logging.getLogger(__name__)

AZAMI_BASLIK = 32 * 1024
PARCA = 64 * 1024
CEREZ = "kapi_oturum"
KIM_CEREZI = "kapi_kim"          # son giren kullanıcının (sır ile) özeti: kullanıcı değişince site verisi silinir
TEMIZLE = '"storage"'
# Panele gitmeyecek istemci başlıkları (adlar küçük harf). x-asistan-* ve tailscale-* önekle ayrıca atılır.
ATILAN_ISTEK = {"cookie", "authorization", "connection", "keep-alive", "proxy-connection", "proxy-authorization",
                "te", "trailer", "upgrade", "transfer-encoding", "forwarded", "x-forwarded-for", "x-forwarded-host",
                "x-forwarded-proto", "x-real-ip", "cf-connecting-ip", "true-client-ip", "content-length",
                "x-forwarded-port", "x-forwarded-server"}
ATILAN_CEVAP = {"set-cookie", "clear-site-data", "connection", "keep-alive", "transfer-encoding", "cache-control",
                "vary"}
# Kapıdan geçmeyen panel uçları (panel de ayrıca reddeder; çift kilit).
YASAK = {("POST", "/api/giris"), ("POST", "/api/sifre"), ("POST", "/api/uyandir")}


class KapiHatasi(Exception):
    def __init__(self, durum: int, mesaj: str):
        super().__init__(mesaj)
        self.durum = durum


@dataclass
class Bas:
    yontem: str
    hedef: str              # istek satırındaki hedef (yol + sorgu), olduğu gibi panele gider
    yol: str                # çözülmüş yol (panelle aynı yöntemle: utf-8 + yüzde çözme)
    surum: str
    basliklar: list[tuple[str, str]] = field(default_factory=list)  # (küçük ad, değer), sırayla
    sozluk: dict[str, str] = field(default_factory=dict)

    def al(self, ad: str, varsayilan: str = "") -> str:
        return self.sozluk.get(ad, varsayilan)


def _bas_oku(ham: bytes) -> Bas:
    satirlar = ham.decode("latin-1").split("\r\n")
    try:
        yontem, hedef, surum = satirlar[0].split(" ", 2)
    except ValueError as e:
        raise KapiHatasi(400, "Bozuk istek satırı.") from e
    if not hedef.startswith("/") or any(c in hedef for c in "\r\n \t") or not surum.startswith("HTTP/1."):
        raise KapiHatasi(400, "Bozuk istek hedefi.")
    bas = Bas(yontem.upper(), hedef, "", surum)
    for satir in satirlar[1:]:
        if not satir:
            continue
        if ":" not in satir or satir[0] in " \t":
            raise KapiHatasi(400, "Bozuk başlık.")
        ad, _, deger = satir.partition(":")
        ad = ad.strip().lower()
        if not ad or any(c in ad for c in " \t"):
            raise KapiHatasi(400, "Bozuk başlık.")
        deger = deger.strip()
        if ad in bas.sozluk and ad in ("content-length", "host", "transfer-encoding"):
            raise KapiHatasi(400, f"Yinelenen {ad} başlığı.")
        bas.basliklar.append((ad, deger))
        bas.sozluk[ad] = deger
    cozulmus = hedef.encode("latin-1").decode("utf-8", "replace")  # panelin http._istek_oku ile aynı
    bas.yol = unquote(urlsplit(cozulmus).path)
    return bas


def _cevap(durum: int, govde: bytes, tur: str, basliklar: list[tuple[str, str]] | None = None) -> bytes:
    from http import HTTPStatus
    satirlar = [f"HTTP/1.1 {durum} {HTTPStatus(durum).phrase}", f"Content-Type: {tur}",
                f"Content-Length: {len(govde)}", "Connection: close", "Cache-Control: no-store",
                "X-Content-Type-Options: nosniff", "Referrer-Policy: no-referrer", "Vary: Cookie"]
    satirlar += [f"{a}: {d}" for a, d in basliklar or []]
    return ("\r\n".join(satirlar) + "\r\n\r\n").encode("latin-1") + govde


def _json(durum: int, veri: dict, basliklar: list[tuple[str, str]] | None = None) -> bytes:
    return _cevap(durum, json.dumps(veri, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8",
                  basliklar)


SAYFA_CSP = ("default-src 'none'; style-src 'unsafe-inline'; img-src 'self'; form-action 'self'; "
             "frame-ancestors 'none'; base-uri 'none'")


def _sayfa(baslik: str, icerik: str, durum: int = 200, basliklar: list[tuple[str, str]] | None = None,
           ek_bas: str = "", dil: str = "tr") -> bytes:
    metin = f"""<!doctype html><html lang="{diller.ETIKET[dil]}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">
<title>{html.escape(baslik)}</title>{ek_bas}
<style>
:root{{color-scheme:light dark;--z:#f6f5f2;--k:#fff;--y:#1d1d1f;--s:#6b6b70;--v:#3b5bdb;--h:#c92a2a}}
@media (prefers-color-scheme:dark){{:root{{--z:#141416;--k:#1e1e22;--y:#ececf0;--s:#9a9aa2;--v:#748ffc;--h:#ff8787}}}}
body{{margin:0;min-height:100vh;display:grid;place-items:center;background:var(--z);color:var(--y);
font:16px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}}
main{{box-sizing:border-box;background:var(--k);padding:2rem;border-radius:16px;width:min(22rem,90vw);box-shadow:0 4px 24px #0002}}
h1{{font-size:1.3rem;margin:0 0 1rem}} label{{display:block;margin:.8rem 0 .3rem;color:var(--s);font-size:.9rem}}
input{{width:100%;box-sizing:border-box;padding:.7rem;border-radius:10px;border:1px solid #8884;background:transparent;
color:inherit;font:inherit}} button{{margin-top:1.2rem;width:100%;padding:.75rem;border:0;border-radius:10px;
background:var(--v);color:#fff;font:inherit;font-weight:600;cursor:pointer}} .hata{{color:var(--h)}}
.soluk{{color:var(--s);font-size:.85rem}}
</style></head><body><main>{icerik}</main></body></html>"""
    return _cevap(durum, metin.encode("utf-8"), "text/html; charset=utf-8",
                  [("Content-Security-Policy", SAYFA_CSP), ("X-Frame-Options", "DENY")] + (basliklar or []))


def giris_sayfasi(hata: str = "", kullanici: str = "", durum: int = 200, dil: str = "tr") -> bytes:
    h = f'<p class="hata" role="alert">{html.escape(hata)}</p>' if hata else ""
    return _sayfa(cev(dil, "Giriş"), f"""<h1>Tavren</h1>{h}
<form method="post" action="/kapi/giris">
<label for="k">{cev(dil, "Kullanıcı adı")}</label>
<input id="k" name="kullanici" autocomplete="username" autocapitalize="none" spellcheck="false" required maxlength="32"
 value="{html.escape(kullanici)}" autofocus>
<label for="p">{cev(dil, "Parola")}</label>
<input id="p" name="parola" type="password" autocomplete="current-password" required maxlength="256">
<button type="submit">{cev(dil, "Giriş")}</button></form>""", durum, dil=dil)


class Kapi:
    def __init__(self, klasor: Path, ayarlar: KapiAyarlari | None = None, hesaplar: Hesaplar | None = None):
        self.klasor = Path(klasor)
        self.ayarlar = ayarlar or KapiAyarlari(self.klasor)
        self.hesaplar = hesaplar or Hesaplar(self.klasor, self.ayarlar)
        self._kim_tuzu = self._tuz()

    def _tuz(self) -> bytes:
        """Kim çerezi için kalıcı rastgele tuz (kullanıcı adını çerezde açık yazmamak için)."""
        dosya = self.klasor / "kim_tuzu"
        try:
            v = bytes.fromhex(dosya.read_text(encoding="ascii").strip())
            if len(v) == 32:
                return v
        except (OSError, ValueError):
            pass
        v = secrets.token_bytes(32)
        self.klasor.mkdir(parents=True, exist_ok=True)
        dosya.write_text(v.hex(), encoding="ascii")
        return v

    def _kim(self, ad: str) -> str:
        # `kimlik`: silinen/yeniden adlandırılan bir adı sonradan alan hesap farklı sayılsın (eski hesaplarda boş).
        metin = ad + (self.hesaplar.hesap(ad) or {}).get("kimlik", "")
        return hmac.new(self._kim_tuzu, metin.encode("utf-8"), hashlib.sha256).hexdigest()[:32]

    # ------------------------------------------------------------------ bağlantı
    async def baglanti(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        ip = (writer.get_extra_info("peername") or ("?",))[0]
        try:
            try:
                ham = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 30)
            except (asyncio.IncompleteReadError, asyncio.TimeoutError, ConnectionError):
                return
            except asyncio.LimitOverrunError:
                writer.write(_json(431, {"hata": "Başlıklar çok büyük."}))
                return
            try:
                bas = _bas_oku(ham)
                await self._isle(bas, ip, reader, writer)
            except KapiHatasi as e:
                writer.write(_json(e.durum, {"hata": str(e), "kod": "kapi"}))
            except (ConnectionError, asyncio.IncompleteReadError):
                pass
            except Exception:
                log.exception("Kapı isteği işlenirken hata")
                writer.write(_json(500, {"hata": "Kapı hatası (log'a bak)."}))
            with contextlib.suppress(Exception):
                await writer.drain()
        finally:
            with contextlib.suppress(Exception):
                writer.close()
                await writer.wait_closed()

    def _govde_boyu(self, bas: Bas) -> int:
        if "transfer-encoding" in bas.sozluk:
            raise KapiHatasi(411, "Parçalı gövde desteklenmiyor; Content-Length gerekli.")
        ham = bas.al("content-length", "0") or "0"
        if not ham.isdigit():
            raise KapiHatasi(400, "Geçersiz Content-Length.")
        boy = int(ham)
        if boy > int(self.ayarlar.al("kapi.azami_govde_mb")) * 1024 * 1024:
            raise KapiHatasi(413, "Gövde çok büyük.")
        return boy

    @staticmethod
    def _gorunen_host(bas: Bas, ip: str) -> str:
        """Tarayıcının gördüğü adres: Tailscale (loopback'ten) X-Forwarded-Host koyar, yoksa Host."""
        if kaynak_mod._adres(ip) is not None and kaynak_mod._adres(ip).is_loopback and bas.al("x-forwarded-host"):
            return bas.al("x-forwarded-host")
        return bas.al("host")

    @staticmethod
    def _https(bas: Bas, ip: str) -> bool:
        a = kaynak_mod._adres(ip)
        return a is not None and a.is_loopback and bas.al("x-forwarded-proto") == "https"

    def _kaynak_denetle(self, bas: Bas, ip: str) -> None:
        """Durum değiştiren isteklerde başka siteden gönderim (CSRF) olmasın: Origin varsa adresle aynı olmalı."""
        koken = bas.al("origin")
        if koken and koken != "null":
            if koken.split("://", 1)[-1] != self._gorunen_host(bas, ip):
                raise KapiHatasi(403, "Kaynak uyuşmuyor.")
        site = bas.al("sec-fetch-site")
        if site and site not in ("same-origin", "none"):
            raise KapiHatasi(403, "Başka siteden istek reddedildi.")

    def _cerez(self, bas: Bas, ad: str) -> str | None:
        for parca in bas.al("cookie").split(";"):
            a, _, d = parca.strip().partition("=")
            if a == ad:
                return d
        return None

    def _cerez_basliklari(self, bas: Bas, ip: str, anahtar: str | None, kim: str | None = None) -> list[tuple[str, str]]:
        guvenli = "; Secure" if self._https(bas, ip) else ""
        yas = int(self.ayarlar.al("kapi.oturum_gun")) * 86400
        if anahtar is None:
            c = [("Set-Cookie", f"{CEREZ}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax{guvenli}")]
        else:
            c = [("Set-Cookie", f"{CEREZ}={anahtar}; Path=/; Max-Age={yas}; HttpOnly; SameSite=Lax{guvenli}")]
        if kim is not None:
            c.append(("Set-Cookie", f"{KIM_CEREZI}={kim}; Path=/; Max-Age={400 * 86400}; HttpOnly; SameSite=Lax{guvenli}"))
        return c

    # ------------------------------------------------------------------ yönlendirme
    async def _isle(self, bas: Bas, ip: str, reader, writer) -> None:
        boy = self._govde_boyu(bas)
        kaynak = kaynak_mod.kaynak_turu(ip, bas.sozluk)

        if bas.yol.startswith("/kapi/"):
            govde = await reader.readexactly(boy) if boy and boy <= 16 * 1024 else b""
            if boy > 16 * 1024:
                raise KapiHatasi(413, "Gövde çok büyük.")
            writer.write(await self._kapi_ucu(bas, ip, kaynak, govde))
            return

        anahtar = self._cerez(bas, CEREZ)
        kullanici = self.hesaplar.oturum(anahtar)
        if kullanici is None:
            writer.write(self._giris_gerekli(bas))
            return
        if kaynak == kaynak_mod.INTERNET and self.hesaplar.yalniz_ozel_ag(kullanici):
            writer.write(self._ozel_ag_reddi(bas))
            return
        if bas.yontem == "POST" and bas.yol == "/api/cikis":
            self._kaynak_denetle(bas, ip)
            self.hesaplar.oturum_kapat(anahtar)
            writer.write(_json(200, {"tamam": True}, self._cerez_basliklari(bas, ip, None) + [("Clear-Site-Data", TEMIZLE)]))
            return
        if (bas.yontem, bas.yol) in YASAK or (bas.yontem == "DELETE" and bas.yol.startswith("/api/oturumlar")):
            writer.write(_json(403, {"hata": "Kapıdan girildiğinde bu işlem yapılmaz (çıkış ve parola kapıda).",
                                     "kod": "kapi"}))
            return
        if bas.yontem not in ("GET", "HEAD"):
            self._kaynak_denetle(bas, ip)
        await self._vekil(bas, ip, kullanici, boy, reader, writer)

    def _giris_gerekli(self, bas: Bas) -> bytes:
        if bas.yol.startswith("/api/"):
            return _json(401, {"hata": "Kapı oturumu yok ya da süresi doldu.", "kod": "kapi_giris"})
        if bas.yontem == "GET" and "." not in Path(bas.yol).name:  # sayfa → giriş ekranına
            return _cevap(303, b"", "text/plain; charset=utf-8", [("Location", "/kapi/giris")])
        return _cevap(401, "Giriş gerekli.".encode("utf-8"), "text/plain; charset=utf-8")

    def _ozel_ag_reddi(self, bas: Bas) -> bytes:
        mesaj = ("Bu hesap internetten (Tailscale Funnel) kullanılamaz; yalnızca bu bilgisayardan ya da Tailscale "
                 "uygulaması açık bir cihazdan girilebilir.")
        if bas.yol.startswith("/api/"):
            return _json(403, {"hata": mesaj, "kod": "kapi_ozel_ag"})
        dil = diller.sec(bas.al("accept-language"))
        baslik = cev(dil, "Erişim yok")
        return _sayfa(baslik, f"<h1>{baslik}</h1><p>{html.escape(cev(dil, mesaj))}</p>"
                      f'<form method="post" action="/kapi/cikis"><button>{cev(dil, "Çıkış")}</button></form>', 403, dil=dil)

    async def _kapi_ucu(self, bas: Bas, ip: str, kaynak: str, govde: bytes) -> bytes:
        if bas.yol == "/kapi/giris" and bas.yontem == "GET":
            if self.hesaplar.oturum(self._cerez(bas, CEREZ)):
                return _cevap(303, b"", "text/plain; charset=utf-8", [("Location", "/")])
            return giris_sayfasi(dil=diller.sec(bas.al("accept-language")))
        if bas.yol == "/kapi/giris" and bas.yontem == "POST":
            self._kaynak_denetle(bas, ip)
            return await self._giris(bas, ip, kaynak, govde)
        if bas.yol == "/kapi/cikis" and bas.yontem == "POST":
            self._kaynak_denetle(bas, ip)
            if (a := self._cerez(bas, CEREZ)):
                self.hesaplar.oturum_kapat(a)
            return _cevap(303, b"", "text/plain; charset=utf-8",
                          [("Location", "/kapi/giris"), ("Clear-Site-Data", TEMIZLE)]
                          + self._cerez_basliklari(bas, ip, None))
        if bas.yol == "/kapi/saglik" and bas.yontem == "GET":
            return _json(200, {"tamam": True})
        return _json(404, {"hata": "Bulunamadı."})

    async def _giris(self, bas: Bas, ip: str, kaynak: str, govde: bytes) -> bytes:
        tur = bas.al("content-type")
        if not tur.startswith("application/x-www-form-urlencoded"):
            raise KapiHatasi(415, "Form bekleniyordu.")
        alanlar = dict(parse_qsl(govde.decode("utf-8", "replace"), keep_blank_values=True))
        ad = alanlar.get("kullanici", "").strip().lower()[:32]
        parola = alanlar.get("parola", "")[:256]
        dil = diller.sec(bas.al("accept-language"))
        istemci = "ip:" + kaynak_mod.istemci_adresi(ip, bas.sozluk)
        hesap_anahtari = "hesap:" + ad
        if (kalan := self.hesaplar.kilit_suresi(istemci, hesap_anahtari)):
            return giris_sayfasi(cev(dil, "Çok fazla yanlış deneme. {0} sn sonra tekrar dene.", kalan), ad, 429, dil)
        dogru = await asyncio.to_thread(self.hesaplar.dogrula, ad, parola)
        ozel_ag_reddi = dogru and kaynak == kaynak_mod.INTERNET and self.hesaplar.yalniz_ozel_ag(ad)
        if not dogru or ozel_ag_reddi:
            # İnternetten sahip hesabına doğru parola da aynı cevabı alır (parolanın doğru olduğu sızmasın);
            # hesap sayacı yalnızca gerçekten yanlış parolada artar (internetten sahibi kilitleyemesinler).
            self.hesaplar.basarisiz(istemci, *(() if ozel_ag_reddi else (hesap_anahtari,)))
            log.warning("Kapı: başarısız giriş (%s, %s, %s)", ad or "-", istemci, kaynak)
            return giris_sayfasi(cev(dil, "Kullanıcı adı ya da parola yanlış (ya da bu hesap buradan giremez)."),
                                 ad, 401, dil)
        self.hesaplar.basarili(hesap_anahtari)
        if (eski := self._cerez(bas, CEREZ)):
            self.hesaplar.oturum_kapat(eski)
        anahtar = self.hesaplar.oturum_ac(ad, bas.al("user-agent"))
        kim = self._kim(ad)
        basliklar = self._cerez_basliklari(bas, ip, anahtar, kim)
        if self._cerez(bas, KIM_CEREZI) != kim:  # bu tarayıcıda önceki kullanıcı başkaydı (ya da bilinmiyor)
            basliklar.append(("Clear-Site-Data", TEMIZLE))
        log.info("Kapı: %s giriş yaptı (%s)", ad, kaynak)
        return _sayfa(cev(dil, "Giriş yapıldı"), f'<p>{cev(dil, "Giriş yapıldı, panel açılıyor…")}</p><p class="soluk">'
                      f'<a href="/">{cev(dil, "Açılmazsa buraya dokun")}</a></p>', 200, basliklar,
                      '<meta http-equiv="refresh" content="0;url=/">', dil)

    # ------------------------------------------------------------------ ters vekil
    async def _vekil(self, bas: Bas, ip: str, kullanici: str, boy: int, reader, writer) -> None:
        h = self.hesaplar.hesap(kullanici)
        sir = self.hesaplar.kasa_sirri(kullanici)
        if not h or not sir:
            writer.write(_json(503, {"hata": "Hesap bir kasaya bağlı değil (yönetim panelinden bağla).", "kod": "kapi"}))
            return
        port = int(h["port"])
        try:
            arka_r, arka_w = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port),
                                                     float(self.ayarlar.al("kapi.arka_baglanti_saniye")))
        except (OSError, asyncio.TimeoutError):
            if bas.yol.startswith("/api/"):
                writer.write(_json(502, {"hata": "Kasanın paneli şu an çalışmıyor.", "kod": "kapi_arka"}))
            else:
                dil = diller.sec(bas.al("accept-language"))
                baslik = cev(dil, "Panel kapalı")
                metin = cev(dil, "Bu hesabın kasa paneli şu an çalışmıyor. Biraz sonra yeniden dene.")
                writer.write(_sayfa(baslik, f"<h1>{baslik}</h1><p>{metin}</p>", 502, dil=dil))
            return
        try:
            satirlar = [f"{bas.yontem} {bas.hedef} HTTP/1.1"]
            for ad, deger in bas.basliklar:
                if ad in ATILAN_ISTEK or ad.startswith(("x-asistan-", "tailscale-")):
                    continue
                satirlar.append(f"{ad}: {deger}")
            istemci = kaynak_mod.istemci_adresi(ip, bas.sozluk)
            satirlar += [f"X-Forwarded-For: {istemci}",
                         f"X-Forwarded-Proto: {'https' if self._https(bas, ip) else 'http'}",
                         f"X-Forwarded-Host: {self._gorunen_host(bas, ip)}",
                         f"{KAPI_BASLIGI}: {sir}", f"{KULLANICI_BASLIGI}: {kullanici}",
                         f"Content-Length: {boy}", "Connection: close"]
            arka_w.write(("\r\n".join(satirlar) + "\r\n\r\n").encode("latin-1"))
            kalan = boy
            while kalan > 0:
                parca = await reader.read(min(PARCA, kalan))
                if not parca:
                    raise ConnectionError("istemci gövdeyi tamamlamadan gitti")
                arka_w.write(parca)
                await arka_w.drain()
                kalan -= len(parca)
            await arka_w.drain()

            try:
                cevap_bas = await asyncio.wait_for(arka_r.readuntil(b"\r\n\r\n"), 600)
            except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, asyncio.TimeoutError):
                writer.write(_json(502, {"hata": "Kasa paneli geçersiz cevap verdi.", "kod": "kapi_arka"}))
                return
            writer.write(self._cevap_basligi(cevap_bas, bas))
            await writer.drain()
            while True:
                parca = await arka_r.read(PARCA)
                if not parca:
                    break
                writer.write(parca)
                await writer.drain()
        finally:
            with contextlib.suppress(Exception):
                arka_w.close()
                await arka_w.wait_closed()

    @staticmethod
    def _cevap_basligi(ham: bytes, bas: Bas) -> bytes:
        satirlar = ham.decode("latin-1").split("\r\n")
        durum_satiri = satirlar[0]
        tur = ""
        cikis = [durum_satiri]
        for satir in satirlar[1:]:
            if not satir:
                continue
            ad, _, deger = satir.partition(":")
            kucuk = ad.strip().lower()
            if kucuk == "content-type":
                tur = deger.strip()
            if kucuk in ATILAN_CEVAP:
                continue
            cikis.append(satir)
        kisisel = bas.yol.startswith("/api/") or tur.startswith("text/html") or "." not in Path(bas.yol).name
        cikis.append("Cache-Control: " + ("no-store, private" if kisisel else "no-cache, private"))
        cikis.append("Vary: Cookie, Accept-Encoding")
        cikis.append("Connection: close")
        return ("\r\n".join(cikis) + "\r\n\r\n").encode("latin-1")


async def calistir(klasor: Path, adres: str | None = None, port: int | None = None,
                   hazir: asyncio.Event | None = None, bilgi=None) -> None:
    bilgi = bilgi or (lambda m: print(m, flush=True))
    kapi = Kapi(klasor)
    await asyncio.to_thread(kapi.hesaplar.artik_baglari_kaldir)
    adres = adres or kapi.ayarlar.al("kapi.adres")
    port = port if port is not None else kapi.ayarlar.al("kapi.port")
    sunucu = await asyncio.start_server(kapi.baglanti, adres, port, limit=AZAMI_BASLIK)
    gercek_port = sunucu.sockets[0].getsockname()[1]
    hesap_sayisi = len(kapi.hesaplar.liste())
    bilgi(f"Tavren kapısı: http://{'localhost' if adres in ('127.0.0.1', 'localhost') else adres}:{gercek_port}"
          f"   ({hesap_sayisi} hesap; kapatmak için Ctrl+C)")
    if hesap_sayisi == 0:
        bilgi("Henüz hesap yok: asistan kapi yonetim (ya da asistan kapi hesap ekle ...)")
    if hazir is not None:
        hazir.set()
    async with sunucu:
        await sunucu.serve_forever()
