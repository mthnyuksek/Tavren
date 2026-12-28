"""Uçtan uca deneme (elle çalıştırılır, pytest toplamaz): Masa Oyunları sekmesi gerçek tarayıcıda.

    .venv\\Scripts\\python tests\\e2e_masa_oyunlari.py [ekran_goruntusu_klasoru]

Geçici yapılandırma ve geçici kasa, gerçek panel (rastgele port), sahte model (abonelik harcanmaz). Başsız
Edge/Chrome, geçici profil, DevTools. Telefon genişliklerinde (320/360/390) dokunma olaylarıyla, masaüstünde
(1280) fareyle. Gerçek telefonu taklit etmez: iOS/Android davranışı ayrıca gerçek cihazda denenmeli.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import sys
import tempfile
from pathlib import Path

KOD = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOD))
sys.path.insert(0, str(KOD / "tests"))

import e2e_ortak as ortak  # noqa: E402  (geçici yapılandırma + DevTools istemcisi)

for _ad in ("ASISTAN_ONAY_PORT", "ASISTAN_ONAY_ANAHTAR", "ASISTAN_ONAY_ZAMAN_ASIMI", "ASISTAN_KASA"):
    os.environ.pop(_ad, None)

from tavren import modlar  # noqa: E402
from tavren.araclar.mcp_sunucu import baglam_kur  # noqa: E402
from tavren.cekirdek.kasa import Kasa  # noqa: E402
from tavren.modlar.masa_oyunlari import araclar as mo  # noqa: E402
from tavren.saglayicilar.temel import Bitti, LimitHatasi, MetinParcasi, Saglayici, Yetenekler  # noqa: E402
from test_panel import Panel  # noqa: E402

adim, sonuclar = ortak.adim, ortak.sonuclar
MOD = "masa_oyunlari"


class Model(Saglayici):
    """Sahte rakip: yasal listeden ilk hamleyi seçer (Marseille'de ikinciyi geri bildirimden öğrenir)."""

    def __init__(self):
        self.yetenekler = Yetenekler(arac=False)
        self.gecikme = 0.9
        self.limit = 0
        self.teklif = False

    @classmethod
    def ayarlardan(cls, model, ayarlar, kasa):
        raise NotImplementedError

    async def sohbet(self, istek):
        metin = istek.mesajlar[-1].icerik
        cevap = "merhaba"
        if "oyun]" in metin[:80]:
            await asyncio.sleep(self.gecikme)
            if self.limit:
                self.limit -= 1
                raise LimitHatasi("Claude limiti: deneme limiti doldu")
            cevap = json.dumps(self._oyna(metin), ensure_ascii=False)
        yield MetinParcasi(cevap)
        yield Bitti(cevap, "sahte")

    def _oyna(self, metin):
        v = {"hamleler": [], "mesaj": "", "beraberlik": None}
        if "beraberlik teklif etti" in metin:
            v["beraberlik"] = "ret"
            v["mesaj"] = "Daha oynayalım."
        if "Sıra sende." in metin:
            ilk = re.findall(r"(?:Yasal hamleler|İlk hamle için yasal hamleler): (.+)", metin)[0].split(", ")
            secim = [ilk[0]]
            if "ÖNCEKİ CEVABIN" in metin:
                ikinci = re.findall(r"yasal ikinci hamleler: (.+)", metin, re.I)
                if ikinci:
                    onceki = re.findall(r"'([^']+)' geçerli", metin)[0]
                    secim = [onceki, ikinci[0].split(", ")[0]]
            v["hamleler"] = secim
            if "1S:" not in metin:  # ilk hamlesinde selam
                v["mesaj"] = "İyi oyunlar! **Başlayalım.**"
            elif self.teklif:
                v["beraberlik"], self.teklif = "teklif", False
        if "yazdı, \"mesaj\" alanında" in metin:
            v["mesaj"] = "Duydum: buradayım ve düşünüyorum. Bu oldukça uzun bir cevap satırı, dar ekranda sarmalı."
        return v


class Sayfa:
    def __init__(self, s):
        self.s = s

    async def boyut(self, en, boy, telefon=True):
        await self.s.cagir("Emulation.setDeviceMetricsOverride", width=en, height=boy,
                           deviceScaleFactor=2 if telefon else 1, mobile=telefon)
        await self.s.cagir("Emulation.setTouchEmulationEnabled", enabled=telefon, **({"maxTouchPoints": 1} if telefon else {}))
        await asyncio.sleep(0.4)

    async def merkez(self, secici):
        return await self.s.js(f"""(() => {{ const e = document.querySelector({json.dumps(secici)});
            if (!e) return null; e.scrollIntoView({{block: 'nearest'}});
            const r = e.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }})()""")

    async def dokun(self, x, y, x2=None, y2=None):
        """Dokunma; x2 verilirse parmak sürükler."""
        await self.s.cagir("Input.dispatchTouchEvent", type="touchStart", touchPoints=[{"x": x, "y": y}])
        if x2 is not None:
            for i in range(1, 9):
                await self.s.cagir("Input.dispatchTouchEvent", type="touchMove",
                                   touchPoints=[{"x": x + (x2 - x) * i / 8, "y": y + (y2 - y) * i / 8}])
                await asyncio.sleep(0.02)
        await self.s.cagir("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
        await asyncio.sleep(0.35)

    async def kare(self, ad):
        await self.dokun(*await self.merkez(f'[data-kare="{ad}"]'))

    async def surukle(self, kaynak, hedef):
        a = await self.merkez(f'[data-kare="{kaynak}"]')
        b = await self.merkez(f'[data-kare="{hedef}"]')
        await self.dokun(*a, *b)

    async def fare(self, ad):
        x, y = await self.merkez(f'[data-kare="{ad}"]')
        for tur in ("mousePressed", "mouseReleased"):
            await self.s.cagir("Input.dispatchMouseEvent", type=tur, x=x, y=y, button="left", clickCount=1)
        await asyncio.sleep(0.2)

    async def tas(self, ad):
        return await self.s.js(f"""document.querySelector('[data-kare="{ad}"]')?.getAttribute('data-tas') || ''""")

    async def durum(self):
        return await self.s.js("document.querySelector('.mo-durum')?.innerText || ''")

    async def sira_bende(self, sure=15):
        return await self.s.bekle("/Sıra sende/.test(document.querySelector('.mo-durum')?.innerText || '')", sure)

    async def acik(self):
        return await self.s.js("!!document.querySelector('.mo-oyun.mo-acik')")

    async def tasma(self):
        """Yatay taşma: sayfa, sekme alanı ve oyun sütunu ekrandan geniş mi; tahta ekrana sığıyor mu."""
        return await self.s.js("""(() => { const w = innerWidth, kotu = [];
            if (document.documentElement.scrollWidth > w) kotu.push('sayfa ' + document.documentElement.scrollWidth);
            for (const s of ['#icerik', '.mo-alan']) { const e = document.querySelector(s);
              if (e && e.scrollWidth > e.clientWidth + 1) kotu.push(s + ' ' + e.scrollWidth + '>' + e.clientWidth); }
            for (const s of ['.mo-tahta', '.mo-eylemler', '.mo-ust', '.mo-renkler', '.mo-liste']) {
              const e = document.querySelector(s); if (!e || !e.offsetParent) continue; const r = e.getBoundingClientRect();
              if (r.left < -0.5 || r.right > w + 0.5) kotu.push(s + ' ' + r.left + '..' + r.right); }
            return kotu; })()""")


async def main(goruntuler: Path) -> int:
    goruntuler.mkdir(parents=True, exist_ok=True)
    kok = Path(tempfile.mkdtemp(prefix="asistan_e2e_oyun_"))
    kasa = Kasa.olustur(kok / "Kasa")
    model = Model()
    surec, s = await ortak.tarayici_ac()
    sayfa = Sayfa(s)

    async def foto(ad):
        r = await s.cagir("Page.captureScreenshot")
        (goruntuler / f"{ad}.png").write_bytes(base64.b64decode(r["data"]))

    try:
        async with Panel(kasa, model) as p:
            adres = f"http://127.0.0.1:{p.port}/"
            await sayfa.boyut(390, 844)
            # --- varsayılan kapalı; Ayarlar → Modlar'dan onayla ve aç
            await s.git(adres + "#ayarlar/Modlar")
            adim("Modlar listesinde Masa Oyunları", await s.bekle("document.body.innerText.includes('Masa Oyunları')"))
            d, v = await p.iste("GET", "/api/arayuz")
            adim("varsayılan kapalı: sekme yok", not [m for m in v["mod_sekmeleri"] if m["mod"] == MOD])
            tikla = """((metin) => { const kart = [...document.querySelectorAll('#icerik *')].filter((e) =>
                e.innerText?.includes('Masa Oyunları') && [...e.querySelectorAll('button')].some((b) => b.innerText.includes(metin)));
                const d = [...(kart.at(-1)?.querySelectorAll('button') || [])].find((b) => b.innerText.includes(metin));
                d?.click(); return !!d; })"""
            adim("Kodu incele düğmesi", await s.js(f"{tikla}('Kodu')"))
            await s.bekle("[...document.querySelectorAll('button')].some((b) => /Onayla/.test(b.innerText))")
            adim("Onayla ve aç", await s.tikla("Onayla"))
            await asyncio.sleep(1)
            d, v = await p.iste("GET", "/api/arayuz")
            adim("onaydan sonra Oyunlar sekmesi", [m["baslik"] for m in v["mod_sekmeleri"] if m["mod"] == MOD] == ["Oyunlar"])
            modlar.kasa_ayarla(kasa.kok)

            # --- liste → tür sayfası → yeni oyun (üç telefon genişliği)
            for en, boy in ((320, 568), (360, 740), (390, 844)):
                await sayfa.boyut(en, boy)
                await s.git(adres + "#mod_masa_oyunlari")
                await s.bekle("document.querySelectorAll('.mo-kart').length === 2")
                adim(f"{en}px: oyun listesi (2 oyun), taşma yok", not await sayfa.tasma(), await sayfa.tasma())
                await foto(f"{en}_1_liste")
                await s.js("document.querySelector('[data-tur=satranc]').click()")
                await s.bekle("!!document.querySelector('.mo-yeni-dugme')")
                await s.tikla("Yeni oyun")
                adim(f"{en}px: renk seçimi (beyaz/siyah/rastgele), taşma yok",
                     await s.js("[...document.querySelectorAll('.mo-renkler button')].filter((b) => b.offsetParent).length") == 3
                     and not await sayfa.tasma(), await sayfa.tasma())
                await foto(f"{en}_2_tur")
                await s.js("document.querySelector('[data-renk=beyaz]').click()")
                adim(f"{en}px: oyun ekranı açıldı", await s.bekle("document.querySelectorAll('.mo-kare').length === 64"))
                await asyncio.sleep(0.4)
                tahta = await s.js("(() => { const r = document.querySelector('.mo-tahta').getBoundingClientRect(); return [r.width, r.height]; })()")
                adim(f"{en}px: tahta kare ve ekrana sığıyor", abs(tahta[0] - tahta[1]) < 1.5 and en - 40 <= tahta[0] <= en - 16
                     and not await sayfa.tasma(), (tahta, await sayfa.tasma()))
                await foto(f"{en}_3_oyun")

            # --- 390: oynama
            await sayfa.kare("e2")
            adim("taş seçince hedefler", await s.js("[...document.querySelectorAll('.mo-kare.hedef')].map((e) => e.dataset.kare).sort().join()") == "e3,e4")
            await sayfa.kare("e5")
            adim("yasal olmayan kareye dokununca hamle yok", await sayfa.tas("e2") == "P")
            await sayfa.kare("e2")
            await sayfa.kare("e4")
            adim("dokun-dokun hamle", await s.bekle("document.querySelector('[data-kare=e4]').dataset.tas === 'P'", 5))
            adim("düşünüyor göstergesi", await s.bekle("/düşünüyor/.test(document.querySelector('.mo-durum').innerText)", 3))
            adim("asistan oynadı", await sayfa.sira_bende())
            adim("sohbet kapalıyken yeni mesaj noktası (düğme + kenar)", await s.bekle(
                "!document.querySelector('.mo-kenar').hidden && !document.querySelector('.mo-sohbet-dugme .mo-nokta').hidden", 5))
            await s.js("document.querySelector('.mo-alan').scrollTop = 0")
            await foto("390_4_nokta")
            await sayfa.surukle("d2", "d4")
            adim("sürükleyerek hamle", await s.bekle("document.querySelector('[data-kare=d4]').dataset.tas === 'P'", 5))
            adim("tahtada sağa sürükleme sohbeti açmaz", not await sayfa.acik())
            await sayfa.sira_bende()
            await sayfa.surukle("a2", "h2")
            adim("tahtada geçersiz yatay sürükleme: sohbet kapalı, hamle yok", not await sayfa.acik() and await sayfa.tas("a2") == "P")

            # --- kaydırma
            await s.js("document.querySelector('.mo-alan').scrollTop = 0")
            x, y = await sayfa.merkez(".mo-durum")
            await sayfa.dokun(80, y, 300, y + 8)
            adim("sağa kaydırınca sohbet açılır", await sayfa.acik())
            await asyncio.sleep(0.4)
            await foto("390_5_sohbet")
            adim("açılınca nokta kaybolur", await s.js("document.querySelector('.mo-kenar').hidden && document.querySelector('.mo-sohbet-dugme .mo-nokta').hidden"))
            adim("mesaj güvenli Markdown ile", await s.js("!!document.querySelector('.mo-m.asistan strong')"))
            await sayfa.dokun(260, 420, 60, 425)
            adim("sola kaydırınca kapanır", not await sayfa.acik())
            await sayfa.dokun(100, y, 106, y + 220)
            adim("dikey kaydırma açmaz", not await sayfa.acik())
            await s.js("document.querySelector('.mo-alan').scrollTop = 0")
            await s.js("document.querySelector('.mo-sohbet-dugme').click()")
            await asyncio.sleep(0.4)
            adim("düğmeyle açılır", await sayfa.acik())
            await sayfa.dokun(375, 400)
            adim("dışarı dokununca kapanır", not await sayfa.acik())
            await s.js("document.querySelector('.mo-sohbet-dugme').click()")
            await s.js("""(() => { const t = document.querySelector('.mo-form textarea'); t.value = 'Merhaba, nasılsın? <b>x</b>';
                document.querySelector('.mo-form').requestSubmit(); })()""")
            adim("sohbet mesajına cevap", await s.bekle("document.querySelector('.mo-mesajlar').innerText.includes('Duydum')", 10))
            adim("kullanıcı metni HTML olarak yorumlanmaz", await s.js("!document.querySelector('.mo-m.kullanici b')"))
            await foto("390_6_cevap")
            tasan = await s.js("(() => { const m = document.querySelector('.mo-mesajlar'); return m.scrollWidth > m.clientWidth + 1; })()")
            adim("sohbette yatay taşma yok", not tasan)
            await s.js("document.querySelector('.mo-sohbet-kapat').click()")
            await asyncio.sleep(0.5)  # çekmece kapanma geçişi
            adim("ana sohbet boş", p.ork.arsiv.sayi() == 0)

            # --- limit hatası + tekrar dene
            model.limit = 1
            await sayfa.kare("g1")
            await sayfa.kare("f3")
            adim("limit: hata çubuğu", await s.bekle("!document.querySelector('.mo-sorun').hidden && /limiti/.test(document.querySelector('.mo-sorun').innerText)", 10))
            await s.js("document.querySelector('.mo-alan').scrollTop = 0")
            await foto("390_7_hata")
            await s.js("document.querySelector('[data-eylem=tekrar]').click()")
            adim("tekrar dene sonrası asistan oynar", await sayfa.sira_bende())

            # --- beraberlik: asistan teklif eder → reddet; kullanıcı teklif eder → asistan reddeder
            model.teklif = True
            await sayfa.kare("b1")
            await sayfa.kare("c3")
            adim("asistanın teklifi görünür", await s.bekle("!!document.querySelector('[data-eylem=kabul]')", 10))
            await foto("390_8_teklif")
            await s.js("document.querySelector('[data-eylem=ret]').click()")
            adim("teklif reddedildi", await s.bekle("!document.querySelector('[data-eylem=kabul]')", 5))
            await s.js("document.querySelector('[data-eylem=teklif]').click()")
            adim("kendi teklifim bekliyor", await s.bekle("/cevap bekleniyor/.test(document.body.innerText)", 3))
            adim("asistan reddetti", await s.bekle("document.querySelector('.mo-mesajlar').textContent.includes('reddetti')", 10))

            # --- devam eden oyun geçmişten sürer
            oyun_adresi = await s.js("location.hash")
            await s.js("document.querySelector('.mo-ust .mo-geri').click()")
            await s.bekle("document.querySelectorAll('.mo-kart').length >= 3")
            metin = await s.js("document.querySelector('.mo-kart').innerText")
            adim("geçmişte devam ediyor", "devam ediyor" in metin, metin)
            await s.js("document.querySelector('.mo-kart').click()")
            await s.bekle("document.querySelectorAll('.mo-kare').length === 64")
            adim("kaldığı yerden sürer", await s.js("location.hash") == oyun_adresi and await sayfa.tas("c3") == "N")

            # --- pes + hamle gezintisi
            await s.js("document.querySelector('[data-eylem=pes]').click()")
            adim("pes: oyun bitti", await s.bekle("/Kaybettin · pes/.test(document.querySelector('.mo-durum').innerText)", 8))
            adim("bitince yazı alanı yok, sohbet okunur", await s.js(
                "document.querySelector('.mo-form').hidden && document.querySelectorAll('.mo-m').length > 2"))
            await s.js("document.querySelector('[aria-label=\"Başa\"]').click()")
            adim("başa gidince başlangıç konumu", await sayfa.tas("e2") == "P" and await sayfa.tas("c3") == "")
            await s.js("document.querySelector('[aria-label=\"Sonraki hamle\"]').click()")
            adim("ileri: 1. hamle", await sayfa.tas("e4") == "P" and "Hamle 1/" in await sayfa.durum())
            await s.js("document.querySelector('[aria-label=\"Güncel konum\"]').click()")
            adim("sona dönüş", await sayfa.tas("c3") == "N")
            await s.js("document.querySelector('[aria-label=\"Önceki hamle\"]').click()")
            adim("geri", "Hamle" in await sayfa.durum())
            await s.js("document.querySelector('.mo-alan').scrollTop = 9999")
            await foto("390_9_bitmis")
            await sayfa.kare("d4")
            adim("bitmiş oyunda hamle yapılamaz", await s.js("!document.querySelector('.mo-kare.hedef')"))

            # --- Marseille, siyah: asistan tek hamle, kullanıcı iki hamle (320px)
            await sayfa.boyut(320, 568)
            await s.git(adres + "#mod_masa_oyunlari/tur/marseille")
            await s.bekle("!!document.querySelector('.mo-yeni-dugme')")
            await s.tikla("Yeni oyun")
            await s.js("document.querySelector('[data-renk=siyah]').click()")
            await s.bekle("document.querySelectorAll('.mo-kare').length === 64")
            adim("siyahta tahta ters", await s.js("document.querySelector('.mo-kare').dataset.kare") == "h1")
            adim("Marseille: asistan açılış hamlesi, 2 hamle bende", await sayfa.sira_bende() and "bu turda 2 hamle" in await sayfa.durum(), await sayfa.durum())
            await sayfa.kare("g8")
            await sayfa.kare("f6")
            adim("ilk hamleden sonra sıra hâlâ bende", await s.bekle("/ikinci hamleni yap/.test(document.querySelector('.mo-durum').innerText)", 5), await sayfa.durum())
            await sayfa.surukle("b8", "c6")
            adim("ikinci hamleden sonra asistan iki hamle yapar", await sayfa.sira_bende(20))
            sayilar = await s.js("[...document.querySelectorAll('.mo-tur')].map((t) => t.querySelectorAll('button').length)")
            adim("hamle şeridinde turlar 1,2,2", sayilar == [1, 2, 2], sayilar)
            adim("320px: taşma yok", not await sayfa.tasma(), await sayfa.tasma())
            await s.js("document.querySelector('.mo-kurallar').open = true")
            adim("kurallar yazısı", "geçerken alınabilir" in await s.js("document.querySelector('.mo-kurallar').innerText"))
            await s.js("document.querySelector('.mo-alan').scrollTop = 0")
            await foto("320_4_marseille")
            await s.js("document.querySelector('.mo-sohbet-dugme').click()")
            await asyncio.sleep(0.4)
            await foto("320_5_sohbet")

            # --- terfi (hazır konum: 1.h4 g5 2.hxg5 h6 3.gxh6 Nf6 4.h7 Ng8)
            modlar.kasa_ayarla(kasa.kok)
            b = baglam_kur(kasa)
            b.mod = MOD
            k = mo.SatrancKonumu(cift=False)
            kayitlar = [{**k.oyna(k.coz(h)), "zaman": mo._simdi(b)} for h in "h4 g5 hxg5 h6 gxh6 Nf6 h7 Ng8".split()]
            kimlik = "20260101000000-abcdef"
            mo._yaz(b, {"surum": 1, "kimlik": kimlik, "tur": "satranc", "olusturma": mo._simdi(b), "kullanici_rengi": "beyaz",
                        "sira": "beyaz", "hamleler": kayitlar, "sohbet": [], "cevaplanan": 0, "okunan": 0, "teklif": None,
                        "ret_adedi": None, "asistan_turu": 4, "serbest_mesaj_turu": None, "sonuc": None, "hata": None,
                        "hafiza": {"sonuc": False, "iz": False, "tamam": False, "deneme": 0}})
            b.arama.db.close()
            await s.git(adres + f"#mod_masa_oyunlari/oyun/{kimlik}")
            await s.bekle("document.querySelector('[data-kare=h7]')?.dataset.tas === 'P'")
            await sayfa.kare("h7")
            await sayfa.kare("g8")
            adim("terfi seçimi açılır", await s.bekle("!document.querySelector('.mo-terfi').hidden", 3))
            await foto("320_6_terfi")
            await s.js("document.querySelector('[data-terfi=n]').click()")
            adim("seçilen taşa terfi (at)", await s.bekle("document.querySelector('[data-kare=g8]').dataset.tas === 'N'", 5))
            await sayfa.sira_bende()

            # --- masaüstü
            await sayfa.boyut(1280, 800, telefon=False)
            await s.git(adres + "#mod_masa_oyunlari")
            await s.bekle("document.querySelectorAll('.mo-kart').length === 2")
            await foto("masaustu_1_liste")
            await s.js("location.hash = '#mod_masa_oyunlari/tur/satranc'")
            await s.bekle("!!document.querySelector('.mo-yeni-dugme')")
            await s.tikla("Yeni oyun")
            await s.js("document.querySelector('[data-renk=beyaz]').click()")
            await s.bekle("document.querySelectorAll('.mo-kare').length === 64")
            await asyncio.sleep(0.4)
            olcu = await s.js("""(() => { const q = (x) => document.querySelector(x).getBoundingClientRect(), s = q('.mo-sohbet'), t = q('.mo-tahta');
                return { sw: s.width, sr: s.right, tl: t.left, tw: t.width, tb: t.bottom, h: innerHeight,
                  dugme: getComputedStyle(document.querySelector('.mo-sohbet-dugme')).display,
                  gorunur: getComputedStyle(document.querySelector('.mo-sohbet')).visibility }; })()""")
            adim("masaüstü: sohbet yan panelde, tahta sığıyor", olcu["gorunur"] == "visible" and olcu["sw"] == 320
                 and olcu["sr"] <= olcu["tl"] and olcu["tb"] <= olcu["h"] and olcu["tw"] >= 400 and olcu["dugme"] == "none", olcu)
            await sayfa.fare("e2")
            await sayfa.fare("e4")
            adim("masaüstü: fareyle hamle ve cevap", await sayfa.sira_bende() and await sayfa.tas("e4") == "P")
            a = await sayfa.merkez('[data-kare="d2"]')
            c = await sayfa.merkez('[data-kare="d4"]')
            await s.cagir("Input.dispatchMouseEvent", type="mousePressed", x=a[0], y=a[1], button="left", clickCount=1)
            for i in range(1, 6):
                await s.cagir("Input.dispatchMouseEvent", type="mouseMoved", x=a[0] + (c[0] - a[0]) * i / 5,
                              y=a[1] + (c[1] - a[1]) * i / 5, button="left", buttons=1)
            await s.cagir("Input.dispatchMouseEvent", type="mouseReleased", x=c[0], y=c[1], button="left", clickCount=1)
            adim("masaüstü: fareyle sürükleme", await s.bekle("document.querySelector('[data-kare=d4]').dataset.tas === 'P'", 5))
            await sayfa.sira_bende()
            adim("masaüstü: nokta yok (sohbet görünür)", await s.js("document.querySelector('.mo-kenar').hidden"))
            await foto("masaustu_2_oyun")
            adim("masaüstü: taşma yok", not await sayfa.tasma(), await sayfa.tasma())

            # --- başka sekmeye geçince düzen geri gelir
            await s.js("location.hash = '#sohbet'")
            await asyncio.sleep(0.8)
            adim("sekmeden çıkınca düzen temiz", await s.js("!document.getElementById('icerik').classList.contains('mo-tam') && !document.querySelector('.mo-hayalet')"))
            adim("JavaScript hatası yok", not s.hatalar, s.hatalar[:3])
    finally:
        with ortak.contextlib.suppress(Exception):
            await s.cagir("Browser.close")
        surec.terminate()

    kalan = [a for a, ok in sonuclar if not ok]
    print(f"\n{len(sonuclar) - len(kalan)}/{len(sonuclar)} adım tamam. Görüntüler: {goruntuler}")
    for a in kalan:
        print("  HATA:", a)
    return 1 if kalan else 0


if __name__ == "__main__":
    hedef = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix="asistan_oyun_goruntu_"))
    raise SystemExit(asyncio.run(main(hedef)))
