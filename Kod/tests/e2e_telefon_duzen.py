"""Uçtan uca deneme (elle çalıştırılır, pytest toplamaz): telefonda alt sekme çubuğunun altında bir şey kalıyor mu.

    .venv\\Scripts\\python tests\\e2e_telefon_duzen.py [ekran_goruntusu_klasoru]

Geçici yapılandırma ve kasa, sahte model, başsız Edge/Chrome, 384x750 (bildirilen Android telefonun görünen alanı).
Başsız tarayıcı gerçek telefonun adres çubuğunu ve klavyesini taklit etmez. İki durum elle canlandırılır:
  - "uzun dvh": 100dvh görünen alandan 58 px büyük (telefon görüntüsünde ölçülen kayma);
  - "klavye": interactive-widget=resizes-content'in yaptığı gibi sayfa kısalır ve bir yazı alanı odaktadır.
Masaüstü ve telefon ölçüleri <klasor>/olculer.json'a yazılır (değişiklik öncesi/sonrası karşılaştırmak için).
"""

from __future__ import annotations

import asyncio
import base64
import json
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
EN, BOY, KLAVYELI_BOY = 384, 750, 450

# #icerik'in her şeyi kendi içinde kırpar/kaydırır: alt kenarı çubuğun üstünde bitiyorsa hiçbir sekme gömülmez
OLC = """(() => {
  const kutu = (s) => { const e = document.querySelector(s); if (!e || !e.getClientRects().length) return null;
    const r = e.getBoundingClientRect(); return [Math.round(r.top), Math.round(r.bottom)]; };
  return { boy: innerHeight, icerik: kutu('#icerik'), yazma: kutu('.yazma'), yazmaKutusu: kutu('.yazma-kutu'),
    cubuk: kutu('.yan'), ust: kutu('.ust') }; })()"""

UZUN_DVH = """(() => { let n = 0; for (const s of document.styleSheets) { const gez = (kurallar) => { for (const k of kurallar) {
  if (k.cssRules) gez(k.cssRules); if (k.style?.height === '100dvh') { k.style.height = 'calc(100dvh + 58px)'; n++; } } };
  gez(s.cssRules); } return n; })()"""


def cubugun_ustunde(o: dict) -> bool:
    """Çubuk ekranın en altında ve tam görünür; içerik (ve sohbette yazma alanı) onun üstünde biter."""
    c = o["cubuk"]
    return bool(c and abs(c[1] - o["boy"]) <= 1 and o["icerik"][1] <= c[0] + 1
                and (not o["yazma"] or o["yazma"][1] <= c[0] + 1))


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
    olculer: dict[str, dict] = {}
    surec, s = await ortak.tarayici_ac()

    async def boyut(en, boy):
        telefon = en <= 760
        await s.cagir("Emulation.setDeviceMetricsOverride", width=en, height=boy,
                      deviceScaleFactor=2.8125 if telefon else 1, mobile=telefon)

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

    try:
        async with Panel(kasa) as p:
            adres = f"http://127.0.0.1:{p.port}/"
            for i in range(6):
                await p.iste("POST", "/api/mesaj", {"metin": f"Deneme mesajı {i}: " + "uzunca bir satır " * 8})
                await asyncio.sleep(0.4)

            for tasarim in ("yeni", "eski"):
                Ayarlar(kasa).ayarla("arayuz.tasarim", tasarim)
                await p.api._ayarlari_yenile()

                for durum in ("duz", "uzun_dvh"):
                    await boyut(EN, BOY)
                    await ac(adres + "#sohbet")
                    if durum == "uzun_dvh":
                        adim(f"{tasarim}: uzun dvh canlandırıldı", await s.js(UZUN_DVH) > 0)
                    kotu = []
                    for ad in sekmeler:
                        await sekmeye(ad)
                        o = await s.js(OLC)
                        olculer[f"{tasarim}/{durum}/{ad}"] = o
                        if not cubugun_ustunde(o):
                            kotu.append((ad, o))
                        if ad == "sohbet":
                            await foto(f"{tasarim}_{durum}_sohbet")
                    adim(f"{tasarim} {durum}: {len(sekmeler)} sekmede hiçbir şey çubuğun altında değil", not kotu, kotu[:2])

                # --- ⋯ menüsü açıkken çubuk perdenin üstünde kalır (dokunulabilir)
                await boyut(EN, BOY)
                await ac(adres + "#sohbet")
                await s.js("document.querySelector('.diger-dugmesi').click()")
                await asyncio.sleep(0.4)
                adim(f"{tasarim}: Diğer menüsü açıkken çubuk üstte", await s.js(
                    "(() => { const r = document.querySelector('.yan a').getBoundingClientRect();"
                    " return !!document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)?.closest('.yan'); })()"))
                await s.js("document.querySelector('.diger-perde').click()")

                # --- çentikli telefon (safe-area)
                await s.cagir("Emulation.setSafeAreaInsetsOverride", insets={"top": 40, "bottom": 34})
                await ac(adres + "#sohbet")
                o = await s.js(OLC)
                dolgu = await s.js("parseFloat(getComputedStyle(document.querySelector('.yan')).paddingBottom)")
                olculer[f"{tasarim}/safe_area/sohbet"] = o
                adim(f"{tasarim}: safe-area ile çubuk iç boşluk bırakıyor, yazma kutusu üstünde",
                     cubugun_ustunde(o) and dolgu >= 34, (o, dolgu))
                await s.cagir("Emulation.setSafeAreaInsetsOverride", insets={})

                # --- klavye
                await boyut(EN, BOY)
                await ac(adres + "#sohbet")
                await s.js("document.querySelector('.yazma textarea').focus()")
                await boyut(EN, KLAVYELI_BOY)
                await asyncio.sleep(0.6)
                o = await s.js(OLC)
                k = await s.js("(() => { const m = document.querySelector('.mesajlar');"
                               " return Math.round(m.scrollHeight - m.scrollTop - m.clientHeight); })()")
                adim(f"{tasarim} klavye açık: çubuk gizli, yazma kutusu görünür",
                     not o["cubuk"] and o["yazma"][1] <= KLAVYELI_BOY + 1, o)
                adim(f"{tasarim} klavye açık: son mesaj görünür (liste dipte)", k <= 2, k)
                await foto(f"{tasarim}_klavye_acik")
                await boyut(EN, BOY)  # geri tuşuyla klavye kapanır, odak yazı kutusunda kalır
                await asyncio.sleep(0.6)
                o = await s.js(OLC)
                adim(f"{tasarim} klavye kapandı: çubuk geri geldi", cubugun_ustunde(o), o)
                await s.js("document.activeElement.blur()")
                await boyut(EN, KLAVYELI_BOY)  # yazı alanı odakta değilken kısalma klavye sayılmaz
                await asyncio.sleep(0.6)
                o = await s.js(OLC)
                adim(f"{tasarim} odak yokken kısa ekran: çubuk durur", cubugun_ustunde(o), o)

                # --- masaüstü
                await boyut(1280, 800)
                await ac(adres + "#sohbet")
                for ad in sekmeler:
                    await sekmeye(ad)
                    olculer[f"{tasarim}/masaustu/{ad}"] = await s.js(OLC)
                    if ad == "sohbet":
                        await foto(f"{tasarim}_masaustu_sohbet")

            # --- giriş ekranı (şifreli panel): kart klavye açıkken de görünür, girişten sonra panel düzgün yerleşir
            p.erisim.sifre_belirle("deneme-sifresi-1")
            await boyut(EN, BOY)
            await s.git("about:blank")
            await s.git(adres)
            await s.bekle("!document.querySelector('#giris').hidden")
            await boyut(EN, KLAVYELI_BOY)
            await asyncio.sleep(0.5)
            r = await s.js("(() => { const r = document.querySelector('#giris-formu').getBoundingClientRect();"
                           " return [Math.round(r.top), Math.round(r.bottom)]; })()")
            adim("giriş ekranı klavyeli boyda görünür", r[0] >= 0 and r[1] <= KLAVYELI_BOY, r)
            await boyut(EN, BOY)
            await s.js("document.querySelector('#giris-sifre').value = 'deneme-sifresi-1';"
                       " document.querySelector('#giris-formu').requestSubmit()")
            await s.bekle("document.querySelector('#giris').hidden && !!document.querySelector('.yazma-kutu')")
            await asyncio.sleep(1.0)
            o = await s.js(OLC)
            adim("girişten sonra yazma kutusu çubuğun üstünde", cubugun_ustunde(o), o)

            # bilinen, yerleşimle ilgisiz: Görevler yüklenmeden sekme değiştirilirse gorevler.js konsola hata düşürür
            hatalar = [h for h in s.hatalar if "gorevler.js" not in h]
            if len(hatalar) != len(s.hatalar):
                print("bilinen hata görüldü (gorevler.js, hızlı sekme değişimi):", len(s.hatalar) - len(hatalar))
            adim("sayfada başka yakalanmamış JS hatası yok", not hatalar, json.dumps(hatalar, ensure_ascii=False)[:600])
    finally:
        (goruntuler / "olculer.json").write_text(json.dumps(olculer, ensure_ascii=False, indent=1), encoding="utf-8")
        await s.ws.close()
        surec.terminate()

    hata = [a for a, ok in ortak.sonuclar if not ok]
    print(f"\n{len(ortak.sonuclar) - len(hata)}/{len(ortak.sonuclar)} geçti; görüntüler: {goruntuler}")
    return 1 if hata else 0


if __name__ == "__main__":
    hedef = Path(sys.argv[1]) if len(sys.argv) > 1 else ortak.KOK / "goruntu"
    raise SystemExit(asyncio.run(main(hedef)))
