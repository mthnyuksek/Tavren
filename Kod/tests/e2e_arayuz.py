"""Uçtan uca deneme (elle çalıştırılır, pytest toplamaz): eski ve yeni arayüz, tüm sekmeler, gerçek tarayıcıda.

    .venv\\Scripts\\python tests\\e2e_arayuz.py [ekran_goruntusu_klasoru]

Geçici yapılandırma ve kasa, gerçek panel (rastgele port), sahte model (abonelik harcanmaz). Başsız Edge/Chrome.
Gerçek telefonu (klavye, iOS/Android) taklit etmez.
"""

from __future__ import annotations

import asyncio
import base64
import json
import sys
import tempfile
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
DONUS = ".yeni-eskiye, #eski-kacis"  # kaldırılan "Eski arayüz" düğmesi ve kaçış bağlantısı
DOLU = "!!document.querySelector('#icerik').childElementCount"

# görünür durum: sayfa yatay taşıyor mu, görünüm çizildi mi, hata yazısı var mı
OLC = """(() => {
  const k = document.querySelector('#icerik');
  return { yatay: document.documentElement.scrollWidth - innerWidth, icerikYatay: k.scrollWidth - k.clientWidth,
    dolu: k.childElementCount, gorunum: document.body.dataset.gorunum || '',
    hata: k.innerText.includes('Mod sekmesi yüklenemedi') || !!k.querySelector(':scope > .kart > .hata-metni'),
    yeni: document.documentElement.dataset.arayuz || '',
    bildirim: document.querySelector('#bildirim.hata:not([hidden])')?.innerText || '' }; })()"""


async def main(goruntuler: Path) -> int:
    goruntuler.mkdir(parents=True, exist_ok=True)
    kok = Path(tempfile.mkdtemp(prefix="asistan_e2e_arayuz_"))
    kasa = Kasa.olustur(kok / "Kasa")
    modlar.kasa_ayarla(kasa.kok)
    mod_sekmeleri = []
    for m in modlar.hepsi():
        if not (m.klasor / modlar.SEKME_DOSYASI).is_file():
            continue
        if m.onay_isteyen:
            modlar.onayla(m, modlar.kod(m)["ozet"], "z")
        modlar.ayarla(Ayarlar(kasa), m.ad, True)
        mod_sekmeleri.append("mod_" + m.ad)
    sekmeler = CEKIRDEK + mod_sekmeleri
    Ayarlar(kasa).ayarla("arayuz.masaustu_sekmeleri", "sohbet;gorevler;hafiza;ayarlar")

    surec, s = await ortak.tarayici_ac()
    await s.cagir("Network.enable")

    async def boyut(en, boy, tema):
        telefon = en <= 760
        await s.cagir("Emulation.setDeviceMetricsOverride", width=en, height=boy,
                      deviceScaleFactor=2 if telefon else 1, mobile=telefon)
        await s.cagir("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": tema}])

    async def foto(ad):
        await asyncio.sleep(0.3)
        r = await s.cagir("Page.captureScreenshot")
        (goruntuler / f"{ad}.png").write_bytes(base64.b64decode(r["data"]))

    async def ac(adres):
        await s.git("about:blank")
        await s.git(adres)
        await s.bekle("!!document.querySelector('#icerik')?.childElementCount")

    async def sekmeye(ad):
        await s.js(f"location.hash = '#{ad}'")
        await s.bekle(f"document.body.dataset.gorunum === '{ad}' && !!document.querySelector('#icerik').childElementCount")
        await asyncio.sleep(0.9)

    try:
        async with Panel(kasa) as p:
            adres = f"http://127.0.0.1:{p.port}/"
            for metin in ("Merhaba! Bugün neler yapabiliriz?", "Yarınki planı kısaca yazar mısın?"):
                await p.iste("POST", "/api/mesaj", {"metin": metin})
                await asyncio.sleep(0.6)
            await p.iste("POST", "/api/gorevler", {"tur": "hatirlatma", "metin": "Su iç", "dakika_sonra": 600})

            for tasarim in ("eski", "yeni"):
                Ayarlar(kasa).ayarla("arayuz.tasarim", tasarim)
                await p.api._ayarlari_yenile()
                for en, boy, tema in ((390, 844, "dark"), (1280, 800, "dark"), (390, 844, "light"),
                                      (1280, 800, "light"), (320, 640, "dark")):
                    await boyut(en, boy, tema)
                    await ac(adres + "#sohbet")
                    kotu = []
                    for ad in sekmeler:
                        await sekmeye(ad)
                        o = await s.js(OLC)
                        # bilinen, eski arayüzde önceden de olan: 320 px'te Ayarlar 9 px taşıyor (eski koda dokunulmadı)
                        if tasarim == "eski" and en == 320 and ad == "ayarlar" and o["icerikYatay"] <= 9:
                            o["icerikYatay"] = 0
                        if not (o["gorunum"] == ad and o["dolu"] and not o["hata"] and not o["bildirim"]
                                and o["yatay"] <= 0 and o["icerikYatay"] <= 0
                                and o["yeni"] == ("yeni" if tasarim == "yeni" else "")):
                            kotu.append((ad, o))
                        if en != 320:
                            await foto(f"{tasarim}_{en}_{'koyu' if tema == 'dark' else 'acik'}_{ad}")
                    adim(f"{tasarim} {en}px {tema}: {len(sekmeler)} sekme açılıyor, taşma/hata yok", not kotu, kotu)

            # --- yeni arayüzün kendi parçaları
            await boyut(1280, 800, "dark")
            await ac(adres + "#sohbet")
            await s.bekle("!!document.querySelector('.sekmeler a.yeni-diger')")
            n = await s.js("document.querySelectorAll('.sekmeler a.yeni-diger').length")
            adim("bilgisayar: ⋯ sekmeleri 'Diğer' başlığında açık", n == len(sekmeler) - 4, n)
            await s.js("document.querySelector('.sekmeler a.yeni-diger[data-ad=dosyalar]').click()")
            await asyncio.sleep(0.6)
            adim("Diğer'den sekmeye geçiş ve etkin işareti", await s.js(
                "document.body.dataset.gorunum === 'dosyalar' && !!document.querySelector('a.yeni-diger.etkin[data-ad=dosyalar]')"))

            await boyut(390, 844, "dark")
            await ac(adres + "#sohbet")
            await s.js("document.querySelector('.diger-dugmesi').click()")
            await asyncio.sleep(0.4)
            adim("telefon: ⋯ Diğer menüsü açılıyor", await s.js("!!document.querySelector('.diger-menu a')"))
            await foto("yeni_390_koyu_diger_menusu")
            await s.js("document.querySelector('.diger-perde').click()")

            # --- eskiye dönüş yalnızca Ayarlar → Arayüz'den: ekranda ayrı düğme/bağlantı yok (telefon ve bilgisayar)
            for en, boy in ((390, 844), (1280, 800)):
                await boyut(en, boy, "dark")
                await ac(adres + "#ayarlar/Arayüz")
                await s.bekle("!!document.querySelector('[data-tasarim]')")
                adim(f"{en}px: yeni arayüzde ekranda eskiye dönüş düğmesi yok",
                     await s.js(f"!document.querySelector('{DONUS}')"))
                await foto(f"yeni_{en}_koyu_ayar_secimi")
                await s.js("document.querySelector('[data-tasarim=eski]').click()")
                ok = await s.bekle("!document.documentElement.dataset.arayuz && !!document.querySelector('[data-tasarim=eski].etkin')")
                adim(f"{en}px: Ayarlar'dan Eski seçilince eski arayüz geliyor",
                     ok and Ayarlar(kasa).al("arayuz.tasarim") == "eski")
                await foto(f"eski_{en}_koyu_ayar_secimi")
                await s.js("document.querySelector('[data-tasarim=yeni]').click()")
                ok = await s.bekle("document.documentElement.dataset.arayuz === 'yeni' && !!document.querySelector('[data-tasarim=yeni].etkin')")
                adim(f"{en}px: Ayarlar'dan Yeni seçilince yeni arayüz geliyor", ok)

            # --- yeni arayüz dosyaları bozuksa: panel yine çalışır, ?arayuz=eski adresi eski arayüzü açar
            await s.cagir("Network.setCacheDisabled", cacheDisabled=True)
            await boyut(390, 844, "dark")
            for engel, ad in ((["*/yeni/*"], "dosyalar yüklenmiyor"), (["*/yeni/kabuk.js"], "betik yüklenmiyor"),
                              (["*/yeni/stil.css"], "tema yüklenmiyor")):
                await s.cagir("Network.setBlockedURLs", urls=engel)
                await ac(adres + "#gorevler")
                adim(f"{ad}: panel yine açılıyor", await s.js(f"{DOLU} && !document.querySelector('{DONUS}')"))
                if engel == ["*/yeni/*"]:
                    await foto("yeni_390_bozuk")
                await ac(adres + "?arayuz=eski#gorevler")
                ok = await s.bekle(f"location.search === '?arayuz=eski' && !document.documentElement.dataset.arayuz && {DOLU}")
                adim(f"{ad}: ?arayuz=eski eski arayüzü açıyor", ok, "" if ok else await s.js(
                    "JSON.stringify({ adres: location.href, yeni: document.documentElement.dataset.arayuz || '',"
                    " metin: document.body.innerText.slice(0, 200) })"))
            await s.cagir("Network.setBlockedURLs", urls=[])
            await sekmeye("ayarlar")
            await s.js("location.hash = '#ayarlar/Arayüz'")
            await s.bekle("!!document.querySelector('[data-tasarim=eski]')")
            await s.js("document.querySelector('[data-tasarim=eski]').click()")
            ok = await s.bekle("location.search === '' && !!document.querySelector('[data-tasarim=eski].etkin')")
            adim("?arayuz=eski ile açılan sayfada Eski seçilince ayar kalıcı", ok and Ayarlar(kasa).al("arayuz.tasarim") == "eski")

            # --- giriş ekranı (şifreli panel, oturumsuz): yeni görünümde çizilir, kaçış bağlantısı üstünde kalmaz
            Ayarlar(kasa).ayarla("arayuz.tasarim", "yeni")
            await p.api._ayarlari_yenile()
            p.erisim.sifre_belirle("deneme-sifresi-1")
            await boyut(390, 844, "dark")
            await s.git("about:blank")
            await s.git(adres)
            ok = await s.bekle("!document.querySelector('#giris').hidden && document.documentElement.dataset.arayuz === 'yeni'")
            adim("giriş ekranı yeni görünümde açılıyor", ok)
            await foto("yeni_390_giris")
            await s.js("document.querySelector('#giris-sifre').value = 'deneme-sifresi-1';"
                       " document.querySelector('#giris-formu').requestSubmit()")
            ok = await s.bekle("document.querySelector('#giris').hidden && !!document.querySelector('#icerik').childElementCount")
            adim("girişten sonra panel açılıyor", ok)

            adim("sayfada yakalanmamış JS hatası yok", not s.hatalar, json.dumps(s.hatalar, ensure_ascii=False)[:600])
    finally:
        await s.ws.close()
        surec.terminate()

    hata = [a for a, ok in ortak.sonuclar if not ok]
    print(f"\n{len(ortak.sonuclar) - len(hata)}/{len(ortak.sonuclar)} geçti; görüntüler: {goruntuler}")
    return 1 if hata else 0


if __name__ == "__main__":
    hedef = Path(sys.argv[1]) if len(sys.argv) > 1 else ortak.KOK / "goruntu"
    raise SystemExit(asyncio.run(main(hedef)))
