"""Uçtan uca deneme (elle çalıştırılır, pytest toplamaz): İngilizce sekmesinin düzeni ve kaydırması.

    .venv\\Scripts\\python tests\\e2e_ingilizce.py [ekran_goruntusu_klasoru]

Geçici yapılandırma ve kasa, gerçek panel (rastgele port), claude yerine sahte süreç (abonelik harcanmaz). Başsız
Edge/Chrome. Gerçek telefonu (klavye, iOS/Android) taklit etmez.
"""

from __future__ import annotations

import asyncio
import base64
import json
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

KOD = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOD))
sys.path.insert(0, str(KOD / "tests"))

import e2e_ortak as ortak  # noqa: E402  (geçici yapılandırma + DevTools istemcisi)

from tavren import modlar  # noqa: E402
from tavren.cekirdek.ayarlar import Ayarlar  # noqa: E402
from tavren.cekirdek.kasa import Kasa  # noqa: E402
from test_ingilizce import SAHTE  # noqa: E402
from test_panel import Panel  # noqa: E402

adim = ortak.adim

# sekmenin ölçüsü: sayfa uzadı mı, mesaj alanı altta mı, kutu ve düğmeler görünür mü, geçiş denetimi tam genişlik mi
OLC = """(() => {
  const q = (s) => document.querySelector(s), r = (e) => e.getBoundingClientRect();
  const k = q('#icerik'), a = q('.ing-akis'), g = q('.ing-gecis'), t = q('.ing-govde textarea'), s = q('.ing-govde .satir');
  const cubuk = q('.yan'), alt = innerWidth <= 760 ? r(cubuk).top : innerHeight;
  const ks = getComputedStyle(k), ic = k.clientWidth - parseFloat(ks.paddingLeft) - parseFloat(ks.paddingRight);
  const d = g ? [...g.children].map((x) => r(x).width) : [];
  return {
    sayfa: k.scrollHeight - k.clientHeight, yatay: document.documentElement.scrollWidth - innerWidth,
    tasanBalon: a ? a.scrollWidth - a.clientWidth : 0,
    alan: a ? a.clientHeight : 0, kayan: a ? a.scrollHeight - a.clientHeight : 0,
    dipten: a ? Math.round(a.scrollHeight - a.scrollTop - a.clientHeight) : null,
    kutuGorunur: !t || (r(t).top >= 0 && r(s).bottom <= alt + 0.5),
    gecis: g ? Math.round(ic - r(g).width) : null, yariFark: d.length ? Math.abs(d[0] - d[1]) : null,
    secili: g ? [...g.querySelectorAll('[aria-pressed=true]')].map((x) => x.innerText).join() : '',
  }; })()"""


async def main(goruntuler: Path) -> int:
    goruntuler.mkdir(parents=True, exist_ok=True)
    kok = Path(tempfile.mkdtemp(prefix="asistan_e2e_ing_"))
    kasa = Kasa.olustur(kok / "Kasa")
    modlar.kasa_ayarla(kasa.kok)
    m = modlar.bul("ingilizce")
    modlar.onayla(m, modlar.kod(m)["ozet"], "z")
    modlar.ayarla(Ayarlar(kasa), "ingilizce", True)

    simdi = datetime.now(timezone.utc).isoformat(timespec="seconds")
    mesaj = {"zaman": simdi, "metin": "Yesterday I go to the market and I buyed some apples for my family.",
             "cevap": "That sounds nice! **What else** did you buy there? Did you cook something with the apples?",
             "puan": 72, "hatalar": [{"tur": "tense", "yanlis": "I go", "dogru": "I went", "aciklama": "Geçmiş zaman.",
                                      "goster": True}]}
    oturum = {"id": "a", "basladi": simdi, "son": simdi, "bitti": None, "ozet": "", "mesajlar": [mesaj] * 12}
    veri = kasa.sistem / "Mod_Verisi" / "ingilizce"
    veri.mkdir(parents=True)
    (veri / "veri.json").write_text(json.dumps({"oturumlar": [oturum]}), encoding="utf-8")
    sahte = kok / "sahte.py"
    sahte.write_text(SAHTE, encoding="utf-8")

    surec, s = await ortak.tarayici_ac()

    async def boyut(en, boy):
        telefon = en <= 760
        await s.cagir("Emulation.setDeviceMetricsOverride", width=en, height=boy,
                      deviceScaleFactor=2 if telefon else 1, mobile=telefon)
        await asyncio.sleep(0.6)

    async def foto(ad):
        r = await s.cagir("Page.captureScreenshot")
        (goruntuler / f"{ad}.png").write_bytes(base64.b64decode(r["data"]))

    async def olc():
        await asyncio.sleep(0.4)
        return await s.js(OLC)

    def duzgun(ad, o):
        adim(ad, o["sayfa"] <= 0 and o["yatay"] <= 0 and o["tasanBalon"] <= 0 and o["kayan"] > 0 and o["dipten"] <= 1
             and o["kutuGorunur"] and o["gecis"] == 0 and o["yariFark"] < 1 and o["secili"] == "Sohbet", o)

    async def sohbet_hazir():
        return await s.bekle("!!document.querySelector('.ing-akis .ing-balon')")

    try:
        async with Panel(kasa) as p:
            modul = sys.modules.get("tavren.modlar.ingilizce.araclar") or __import__(
                "tavren.modlar.ingilizce.araclar", fromlist=["x"])
            modul._komut = lambda b: [sys.executable, "-X", "utf8", str(sahte), str(kok / "arguman.json")]
            adres = f"http://127.0.0.1:{p.port}/"
            for en, boy in ((320, 568), (360, 740), (390, 844), (1280, 800)):
                await boyut(en, boy)
                await s.git("about:blank")
                await s.git(adres + "#mod_ingilizce")
                await sohbet_hazir()
                duzgun(f"{en}x{boy}: açılışta altta, sayfa uzamıyor, kutu görünür", await olc())
                await foto(f"{en}_1_sohbet")

                await s.tikla("İstatistik")
                await s.bekle("!!document.querySelector('.ing-tablo')")
                o = await olc()
                adim(f"{en}px: istatistik seçili, yatay taşma yok", o["secili"] == "İstatistik" and o["yatay"] <= 0
                     and o["gecis"] == 0, o)
                await foto(f"{en}_2_istatistik")
                await s.tikla("Sohbet", ".ing-gecis button")
                await sohbet_hazir()
                duzgun(f"{en}px: istatistikten dönünce altta", await olc())

                await s.js("location.hash = '#gorevler'")
                await asyncio.sleep(0.6)
                adim(f"{en}px: başka sekmede `tam` sınıfı kalmıyor",
                     await s.js("!document.querySelector('#icerik').classList.contains('tam')"))
                await s.js("location.hash = '#mod_ingilizce'")
                await sohbet_hazir()
                duzgun(f"{en}px: sekmeye dönünce altta", await olc())

            await boyut(390, 844)
            await s.js("document.querySelector('.ing-akis').scrollTop = 0")
            await s.js("""(() => { const t = document.querySelector('.ing-govde textarea');
                t.value = 'I has two cat. They is very funny and they likes to sleep on my bed all day long.';
                t.dispatchEvent(new Event('input')); })()""")
            await s.tikla("Gönder")
            await s.bekle("document.querySelectorAll('.ing-ben').length === 13")
            duzgun("yeni mesaj (yukarıdayken gönderildi): en alta indi", await olc())
            await foto("390_3_yeni_mesaj")

            await boyut(390, 500)  # klavye açılmış gibi kısalan ekran
            duzgun("ekran kısalınca altta kalıyor", await olc())
            await foto("390_4_kisa")
            await s.js("document.querySelector('.ing-akis').scrollTop = 0")
            await asyncio.sleep(0.3)
            await boyut(390, 844)
            o = await olc()
            adim("yukarıda okurken boy değişimi aşağı atmıyor", o["dipten"] > 100, o)
            await s.js("""(() => { const t = document.querySelector('.ing-govde textarea');
                t.value = 'bir\\niki\\nüç\\ndört\\nbeş\\naltı\\nyedi\\nsekiz\\ndokuz'; t.dispatchEvent(new Event('input')); })()""")
            o = await olc()
            adim("uzun taslakta kutu sınırlı, mesaj alanı duruyor", o["alan"] >= 96 and o["sayfa"] <= 0 and o["kutuGorunur"], o)

            await s.js("document.documentElement.dataset.tema = 'acik'")
            await asyncio.sleep(0.6)  # renk geçişi bitsin
            await foto("390_5_acik_tema")

            await s.tikla("Bitir")
            adim("Bitir: özet kartı", await s.bekle("document.body.innerText.includes('Oturum bitti')"))
            await s.tikla("Yeni oturum")
            await s.bekle("document.body.innerText.includes('bir şeyler yaz')")
            o = await olc()
            adim("boş oturum: sayfa uzamıyor, kutu görünür", o["sayfa"] <= 0 and o["kutuGorunur"], o)
            await foto("390_6_bos")
            adim("JavaScript hatası yok", not s.hatalar, s.hatalar)
    finally:
        surec.kill()

    kalan = [ad for ad, ok in ortak.sonuclar if not ok]
    print(f"\n{len(ortak.sonuclar) - len(kalan)}/{len(ortak.sonuclar)} adım geçti. Görüntüler: {goruntuler}")
    return 1 if kalan else 0


if __name__ == "__main__":
    hedef = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix="asistan_ing_foto_"))
    sys.exit(asyncio.run(main(hedef)))
