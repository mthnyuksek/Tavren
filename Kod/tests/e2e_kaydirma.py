"""Uçtan uca deneme (elle çalıştırılır, pytest toplamaz): bilgisayarda tekerlek yalnızca farenin altındaki bölümü kaydırır.

    .venv\\Scripts\\python tests\\e2e_kaydirma.py [ekran_goruntusu_klasoru]

Geçici yapılandırma ve kasa, sahte model, başsız Edge/Chrome, gerçek tekerlek olayı (DevTools Input). Bölümler: sol
kenar çubuğu, sekme içeriği; Ayarlar'da ayrıca kategori menüsü ve kategori sayfası. Her bölümün üstünde aşağı (sona
dayandıktan sonra da) ve yukarı çevrilir; öbür bölümlerin ekrandaki yeri değişmemelidir.
"""

from __future__ import annotations

import asyncio
import base64
import sys
from pathlib import Path

KOD = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOD))
sys.path.insert(0, str(KOD / "tests"))

import e2e_ortak as ortak  # noqa: E402  (geçici yapılandırma + DevTools istemcisi)

from tavren import modlar  # noqa: E402
from tavren.cekirdek.ayarlar import Ayarlar  # noqa: E402
from tavren.cekirdek.kasa import Kasa  # noqa: E402
from test_panel import Panel  # noqa: E402

adim = ortak.adim
CEKIRDEK = ["sohbet", "gorevler", "dosyalar", "kisilik", "hafiza", "islemler", "ayarlar"]

# Bölümlerin ekrandaki yeri: her birinin ilk çocuğunun üst kenarı (kaydırılırsa değişir).
YERLER = """(() => {
  const ust = (e) => e && e.getClientRects().length ? Math.round(e.getBoundingClientRect().top) : null;
  const o = { kenar: ust(document.querySelector('.yan .marka')), sekmeler: ust(document.querySelector('#sekmeler a')) };
  if (document.querySelector('.ayar-duzen')) {
    o.menu = ust(document.querySelector('.ayar-menu > *'));
    o.sayfa = ust(document.querySelector('.ayar-sayfa > *'));
    o.baslik = ust(document.querySelector('.ayar-ust'));
  } else o.icerik = ust(document.querySelector('#icerik > *:not(style)'));
  return o; })()"""


async def main(goruntuler: Path) -> int:
    goruntuler.mkdir(parents=True, exist_ok=True)
    kasa = Kasa.olustur(ortak.KOK / "Kasa")
    modlar.kasa_ayarla(kasa.kok)
    sekmeler = list(CEKIRDEK)
    for m in modlar.hepsi():
        if not (m.klasor / modlar.SEKME_DOSYASI).is_file():
            continue
        if m.onay_isteyen:
            modlar.onayla(m, modlar.kod(m)["ozet"], "z")
        modlar.ayarla(Ayarlar(kasa), m.ad, True)
        sekmeler.append("mod_" + m.ad)
    surec, s = await ortak.tarayici_ac()

    async def boyut(en, boy):
        await s.cagir("Emulation.setDeviceMetricsOverride", width=en, height=boy, deviceScaleFactor=1, mobile=False)

    async def foto(ad):
        await asyncio.sleep(0.3)
        r = await s.cagir("Page.captureScreenshot")
        (goruntuler / f"{ad}.png").write_bytes(base64.b64decode(r["data"]))

    async def ac(adres):
        await s.git("about:blank")
        await s.git(adres)
        await s.bekle("!!document.querySelector('#icerik')?.childElementCount")
        await asyncio.sleep(1.0)

    async def sekmeye(ad):
        await s.js(f"location.hash = '#{ad}'")
        await s.bekle(f"document.body.dataset.gorunum === '{ad}' && !!document.querySelector('#icerik').childElementCount")
        await asyncio.sleep(0.9)

    async def cevir(x, y, dy, kez):
        await s.cagir("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
        for _ in range(kez):
            await s.cagir("Input.dispatchMouseEvent", type="mouseWheel", x=x, y=y, deltaX=0, deltaY=dy)
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.25)

    async def nokta(secici, yatay=0.5):
        return await s.js(f"""(() => {{ const e = document.querySelector('{secici}');
            if (!e || !e.getClientRects().length) return null; const r = e.getBoundingClientRect();
            return [Math.round(r.left + r.width * {yatay}),
                    Math.round((Math.max(r.top, 0) + Math.min(r.bottom, innerHeight)) / 2)]; }})()""")

    async def dene(secici, kendi, yatay=0.5):
        """`secici` üstünde tekerlek çevrilir; `kendi` dışındaki bölümler oynarsa döner. İkinci değer: kendi oynadı mı."""
        p = await nokta(secici, yatay)
        if not p:
            return None, False
        bozulan, oynadi = [], False
        # sona dayan, sonda bir daha çevir, sonra başa dön, başta bir daha çevir
        for dy, kez in ((1500, 5), (1500, 2), (-1500, 5), (-1500, 2)):
            once = await s.js(YERLER)
            await cevir(*p, dy, kez)
            sonra = await s.js(YERLER)
            for ad, y in once.items():
                if y != sonra.get(ad):
                    if ad in kendi:
                        oynadi = True
                    else:
                        bozulan.append((ad, y, sonra.get(ad), dy))
        return bozulan, oynadi

    try:
        async with Panel(kasa) as p:
            adres = f"http://127.0.0.1:{p.port}/"
            for i in range(10):
                await p.iste("POST", "/api/mesaj", {"metin": f"Deneme mesajı {i}: " + "uzunca bir satır " * 12})
                await asyncio.sleep(0.3)

            for tasarim in ("yeni", "eski"):
                Ayarlar(kasa).ayarla("arayuz.tasarim", tasarim)
                await p.api._ayarlari_yenile()
                for en, boy in ((1280, 800), (1920, 1200), (1000, 480)):
                    ad_on = f"{tasarim} {en}x{boy}"
                    await boyut(en, boy)
                    await ac(adres + "#sohbet")

                    kotu = []
                    for ad in sekmeler:
                        await sekmeye(ad)
                        b, _ = await dene(".yan", {"sekmeler"})
                        if b:
                            kotu.append((ad, "kenar çubuğu", b[:2]))
                        if ad != "ayarlar":
                            b, _ = await dene("#icerik", {"icerik"})
                            if b:
                                kotu.append((ad, "içerik", b[:2]))
                    adim(f"{ad_on}: kenar çubuğu ve içerik birbirini kaydırmıyor ({len(sekmeler)} sekme)",
                         not kotu, kotu[:3])

                    await sekmeye("ayarlar")
                    kategoriler = await s.js("[...document.querySelectorAll('.ayar-menu-oge')].map((e, i) => i)")
                    kotu, kaymayan, menu_kaydi = [], [], False
                    for i in kategoriler:
                        await s.js(f"document.querySelectorAll('.ayar-menu-oge')[{i}].click()")
                        await asyncio.sleep(0.5)
                        baslik = await s.js(f"document.querySelectorAll('.ayar-menu-oge')[{i}].innerText.split('\\n')[0]")
                        b, oynadi = await dene(".ayar-menu", {"menu"})
                        menu_kaydi = menu_kaydi or oynadi
                        if b:
                            kotu.append((baslik, "menü", b[:2]))
                        tasan = await s.js("""(() => { const e = document.querySelector('.ayar-sayfa');
                            const k = e.scrollHeight > e.clientHeight + 1 && getComputedStyle(e).overflowY === 'auto' ? e
                              : document.querySelector('#icerik');
                            return k.scrollHeight - k.clientHeight; })()""")
                        for yer, yatay in ((".ayar-sayfa", 0.5), ("#icerik", 0.97)):  # sayfa ve sağ boşluk
                            b, oynadi = await dene(yer, {"sayfa"}, yatay)
                            if b:
                                kotu.append((baslik, yer, b[:2]))
                            if tasan > 20 and not oynadi:
                                kaymayan.append((baslik, yer, tasan))
                        if i == 0:
                            await foto(f"{tasarim}_{en}x{boy}_ayarlar")
                    adim(f"{ad_on}: Ayarlar menüsü ve sayfası birbirini kaydırmıyor ({len(kategoriler)} kategori)",
                         not kotu, kotu[:3])
                    adim(f"{ad_on}: uzun kategori sayfaları (sağ boşluktan da) kayıyor", not kaymayan, kaymayan[:3])
                    tasiyor = await s.js("""(() => { const m = document.querySelector('.ayar-menu');
                        return m.scrollHeight > m.clientHeight + 1 && getComputedStyle(m).overflowY === 'auto'; })()""")
                    if boy <= 800:
                        adim(f"{ad_on}: uzun kategori menüsü kendi içinde kayıyor", tasiyor and menu_kaydi,
                             (tasiyor, menu_kaydi))

            # sayfa artık kendi içinde kayıyor: ayar kaydedilince yerinde kalmalı, kategori değişince başa dönmeli
            await boyut(1280, 800)
            await ac(adres + "#ayarlar/Modeller")
            yer = "Math.round(document.querySelector('.ayar-sayfa').scrollTop)"
            await s.js("document.querySelector('.ayar-sayfa').scrollTop = 300")
            await s.js("""(() => { const g = document.querySelector('.ayar-sayfa input[type=number]');
                g.value = Number(g.value) + 1; g.dispatchEvent(new Event('change')); })()""")
            await s.bekle("!!document.querySelector('.ayar-sayfa .ayar-satiri.degisik')")
            await asyncio.sleep(0.5)
            y = await s.js(yer)
            adim("ayar kaydedilince sayfa yerinde kalıyor", y == 300, y)
            await s.js("document.querySelector('.ayar-menu-oge[data-ad=\"Hafıza\"]').click()")
            await s.bekle("document.querySelector('.ayar-sayfa h2').textContent === 'Hafıza'")
            y = await s.js(yer)
            adim("başka kategoriye geçince sayfa başından açılıyor", y == 0, y)

            adim("sayfada yakalanmamış JS hatası yok", not s.hatalar, str(s.hatalar)[:600])
    finally:
        await s.ws.close()
        surec.terminate()

    hata = [a for a, ok in ortak.sonuclar if not ok]
    print(f"\n{len(ortak.sonuclar) - len(hata)}/{len(ortak.sonuclar)} geçti; görüntüler: {goruntuler}")
    return 1 if hata else 0


if __name__ == "__main__":
    hedef = Path(sys.argv[1]) if len(sys.argv) > 1 else ortak.KOK / "goruntu"
    raise SystemExit(asyncio.run(main(hedef)))
