"""Uçtan uca deneme (elle çalıştırılır, pytest toplamaz): Yapılacaklar sekmesi gerçek tarayıcıda, eski ve yeni arayüzde.

    .venv\\Scripts\\python tests\\e2e_yapilacaklar.py [ekran_goruntusu_klasoru] [yeni|eski]

Geçici yapılandırma ve kasa, sahte model, başsız Edge/Chrome (1280 ve 390 px). Canlı kasalara ve portlara dokunmaz.
"""

from __future__ import annotations

import asyncio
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
KART = "[...document.querySelectorAll('.yp-kart')].find((k) => k.textContent.includes({ad}))"


async def main(goruntuler: Path, tasarimlar: tuple[str, ...]) -> int:
    goruntuler.mkdir(parents=True, exist_ok=True)
    kasa = Kasa.olustur(ortak.KOK / "Kasa")
    (kasa.sistem / "ozel_modlar.txt").write_text("yapilacaklar\n", encoding="utf-8")
    modlar.kasa_ayarla(kasa.kok)
    m = modlar.bul("yapilacaklar")
    modlar.onayla(m, modlar.kod(m)["ozet"], "z")
    modlar.ayarla(Ayarlar(kasa), m.ad, True)
    Ayarlar(kasa).ayarla("uyandirma.dakikada_en_fazla", 10)
    Ayarlar(kasa).ayarla("uyandirma.dakikada_toplam", 30)
    surec, s = await ortak.tarayici_ac()

    async def boyut(en, boy, telefon):
        await s.cagir("Emulation.setDeviceMetricsOverride", width=en, height=boy, deviceScaleFactor=1, mobile=telefon)
        await s.cagir("Emulation.setTouchEmulationEnabled", enabled=telefon)

    def kart(ad, devam):
        return KART.format(ad=json.dumps(ad)) + devam

    async def yaz(alan, deger):
        """Açık penceredeki alanı (etiketiyle) doldurur."""
        await s.js(f"""(() => {{ const g = [...document.querySelectorAll('.yp dialog label')]
            .find((l) => l.firstChild.textContent === {json.dumps(alan)}).querySelector('input, textarea, select');
            g.value = {json.dumps(deger)}; g.dispatchEvent(new Event('input')); }})()""")

    async def kaydet():
        await s.tikla("Kaydet", ".yp dialog button")
        return await s.bekle("!document.querySelector('.yp dialog').open", 5)

    async def kart_ekle(ad, aciklama=""):
        await s.tikla("Kart ekle")
        await yaz("İş", ad)
        await yaz("Açıklama", aciklama)
        ok = await kaydet()
        return ok and await s.bekle("!!" + kart(ad, ""), 5)

    async def surukle(telefon, x, y, hedef_x):
        """Tutamaçtan hedefe basılı sürükler; kenarda bekler ki pano kaysın."""
        async def olay(tur, px):
            if telefon:
                await s.cagir("Input.dispatchTouchEvent", type={"bas": "touchStart", "git": "touchMove", "birak": "touchEnd"}[tur],
                              touchPoints=[] if tur == "birak" else [{"x": px, "y": y}])
            else:
                await s.cagir("Input.dispatchMouseEvent", button="left", buttons=1, clickCount=1, x=px, y=y,
                              type={"bas": "mousePressed", "git": "mouseMoved", "birak": "mouseReleased"}[tur])
        await olay("bas", x)
        for i in range(1, 9):
            await olay("git", x + (hedef_x - x) * i / 8)
            await asyncio.sleep(0.03)
        await asyncio.sleep(1)
        await olay("birak", hedef_x)

    try:
        async with Panel(kasa) as p:
            async def arac(ad, **g):
                _, v = await p.iste("POST", f"/api/modlar/yapilacaklar/arac/yapilacaklar_{ad}", {"girdi": g})
                return v["sonuc"]

            async def ac():
                await s.git("about:blank")
                await s.git(f"http://127.0.0.1:{p.port}/#mod_yapilacaklar")
                return await s.bekle("document.querySelectorAll('.yp-sutun').length > 0")

            for tasarim in tasarimlar:
                Ayarlar(kasa).ayarla("arayuz.tasarim", tasarim)
                await p.api._ayarlari_yenile()
                for en, boy, telefon in ((1280, 800, False), (390, 844, True)):
                    t = f"{tasarim} {en}"
                    await boyut(en, boy, telefon)
                    adim(f"{t}: sekme açılıyor", await ac())
                    await s.tikla("Metehan")
                    adim(f"{t}: kullanıcının kartı eklenir", await kart_ekle(f"Süt al {t}"))
                    adim(f"{t}: kullanıcının kartında Başlat yok", not await s.js(kart(f"Süt al {t}", ".innerText.includes('Başlat')")))
                    await s.js(kart(f"Süt al {t}", ".querySelector('.yp-tik').click()"))
                    adim(f"{t}: tik tamamlar", await s.bekle(f"!!{kart(f'Süt al {t}', '')}?.classList.contains('tamam')", 5))

                    await s.tikla("＋ Kategori")
                    await yaz("Ad", f"Okul {t}")
                    adim(f"{t}: kategori eklenir", await kaydet() and await s.bekle(
                        f"document.querySelector('.yp-tahta').innerText.includes('Okul {t}')", 5))

                    await s.tikla("Asistan (" if await s.js("document.body.innerText.includes('Asistan (')") else "(", ".yp [role=tab]:last-child")
                    uzun = "Şu dosyayı oku.\n" + "Uzun açıklama satırı. " * 20
                    for ad in ("Rapor", "Özet", "Plan"):
                        await kart_ekle(f"{ad} {t}", uzun if ad == "Rapor" else "")
                    adim(f"{t}: asistanın kartı 'Bekliyor' ve Başlat'lı",
                         await s.js(kart(f"Rapor {t}", ".innerText.includes('Bekliyor')")) and
                         await s.js(kart(f"Rapor {t}", ".innerText.includes('▶ Başlat')")))
                    adim(f"{t}: uzun metin açılıyor", await s.js(kart(f"Rapor {t}", ".innerText.includes('Devamını göster')")) and
                         await s.js(f"({kart(f'Rapor {t}', '')}.querySelector('.yp-baglanti').click(), "
                                    f"{kart(f'Rapor {t}', '')}.innerText.includes('Kısalt'))"))

                    # çift basış: iki tıklama arka arkaya, tek uyandırma
                    once = len(p.saglayici.istekler)
                    await s.js(f"(() => {{ const d = {kart(f'Rapor {t}', '')}.querySelector('.birincil'); d.click(); d.click(); }})()")
                    ok = await s.bekle(kart(f"Rapor {t}", ".innerText.includes('Başlatıldı')"), 8)
                    await asyncio.sleep(1)
                    adim(f"{t}: Başlat asistanı bir kez uyandırır, kart 'Başlatıldı'", ok and len(p.saglayici.istekler) == once + 1,
                         len(p.saglayici.istekler) - once)

                    # çoklu seçim
                    for ad in ("Özet", "Plan"):
                        await s.js(kart(f"{ad} {t}", ".querySelector('.yp-sec input').click()"))
                    await s.tikla("Seçilenleri başlat (2)")
                    ok = await s.bekle(kart(f"Plan {t}", ".innerText.includes('Başlatıldı')"), 8)
                    await asyncio.sleep(1)
                    son = p.saglayici.istekler[-1].mesajlar[-1].icerik
                    adim(f"{t}: iki iş tek uyandırmayla başlar", ok and len(p.saglayici.istekler) == once + 2
                         and "2 işini" in son and "sırasını" in son)

                    # asistan tamamlayınca pano kendiliğinden güncellenir
                    no = await s.js(kart(f"Özet {t}", ".dataset.no"))
                    await arac("tamamla", id=int(no), **{"not": "Özet hazır"})
                    adim(f"{t}: dışarıdan tamamlanan kart yoklamayla güncellenir",
                         await s.bekle(kart(f"Özet {t}", ".classList.contains('tamam')"), 8))

                    if not telefon:  # sürükleme olayları taklit edilir (gerçek fare değil)
                        hedef = f"[...document.querySelectorAll('.yp-sutun')].find((x) => x.getAttribute('aria-label') === 'Okul {t}')"
                        await s.js(f"""(() => {{ const k = {kart(f'Plan {t}', '')}, h = {hedef}, v = new DataTransfer();
                            k.dispatchEvent(new DragEvent('dragstart', {{dataTransfer: v, bubbles: true}}));
                            h.dispatchEvent(new DragEvent('dragover', {{dataTransfer: v, bubbles: true, cancelable: true}}));
                            h.dispatchEvent(new DragEvent('drop', {{dataTransfer: v, bubbles: true, cancelable: true, clientY: 9999}}));
                            k.dispatchEvent(new DragEvent('dragend', {{dataTransfer: v, bubbles: true}})); }})()""")
                        adim(f"{t}: sürüklenen kart sütun değiştirir",
                             await s.bekle(f"{hedef}.innerText.includes('Plan {t}')", 6))

                    # sütun taşıma: gerçek fare/dokunma girdisi (DevTools), sonra sayfa yeniden açılınca sıra durmalı
                    okul = f"Okul {t}"
                    sira = "[...document.querySelectorAll('.yp-sutun')].map((x) => x.getAttribute('aria-label'))"
                    yer = """(() => { const r = [...document.querySelectorAll('.yp-sutun')].find((x) =>
                        x.getAttribute('aria-label') === %s).querySelector('.yp-tutamac').getBoundingClientRect();
                        return [r.left + r.width / 2, r.top + r.height / 2]; })()""" % json.dumps(okul)
                    await s.js("document.querySelector('.yp-tahta').scrollLeft = 9999")
                    await asyncio.sleep(0.5)
                    x, y = await s.js(yer)
                    await surukle(telefon, x, y, 12)
                    adim(f"{t}: sütun {'dokunmayla' if telefon else 'fareyle'} sürüklenip başa gelir",
                         await s.bekle(f"{sira}[0] === {json.dumps(okul)}", 5), await s.js(sira))
                    await asyncio.sleep(0.5)
                    adim(f"{t}: sıra kaydoldu", json.loads(await arac("panel"))["kategoriler"][0]["ad"] == okul)
                    await ac()
                    adim(f"{t}: yeniden açınca sıra duruyor", await s.js(f"{sira}[0]") == okul)
                    if telefon:
                        await s.js(f"document.querySelector('[aria-label=\"Sağa taşı: {okul}\"]').click()")
                    else:
                        await s.js(f"""document.querySelector('[aria-label="Yerini değiştir: {okul}"]').dispatchEvent(
                            new KeyboardEvent('keydown', {{key: 'ArrowRight', bubbles: true}}))""")
                    adim(f"{t}: {'ok düğmesi' if telefon else 'klavye'} bir sağa taşır",
                         await s.bekle(f"{sira}[1] === {json.dumps(okul)}", 5), await s.js(sira))

                    olcu = await s.js("""(() => { const i = document.querySelector('#icerik');
                        return [i.scrollWidth - i.clientWidth, document.documentElement.scrollWidth - innerWidth]; })()""")
                    adim(f"{t}: sayfa yatay taşmıyor (pano kendi içinde kayar)", max(olcu) <= 0, olcu)
                    await s.goruntu(goruntuler / f"{tasarim}_{en}_pano.png")
                    await s.js(kart(f"Rapor {t}", ".querySelector('.yp-kart-ust .dugme').click()"))
                    await asyncio.sleep(0.3)
                    kutu = await s.js("""(() => { const r = document.querySelector('.yp dialog').getBoundingClientRect();
                        return r.left >= 0 && r.right <= innerWidth && r.top >= 0 && r.bottom <= innerHeight; })()""")
                    adim(f"{t}: düzenleme penceresi ekrana sığıyor", kutu)
                    await s.goruntu(goruntuler / f"{tasarim}_{en}_pencere.png")
                    await s.tikla("Vazgeç")

                    await s.js(f"document.querySelector('[aria-label=\"Kategori: Okul {t}\"]').click()")
                    await s.tikla("Kategoriyi sil")  # confirm kendiliğinden onaylanır
                    adim(f"{t}: kategori silinir, kartları kalır", await s.bekle(
                        f"!document.querySelector('.yp-tahta').innerText.includes('Okul {t}')", 6)
                        and f"Plan {t}" in await arac("panel"))
                    for k in json.loads(await arac("panel"))["kartlar"]:
                        await arac("sil", id=k["id"])
            adim("sayfada yakalanmamış JS hatası yok", not s.hatalar, str(s.hatalar)[:600])
    finally:
        await s.ws.close()
        surec.terminate()

    hata = [a for a, ok in ortak.sonuclar if not ok]
    print(f"\n{len(ortak.sonuclar) - len(hata)}/{len(ortak.sonuclar)} geçti; görüntüler: {goruntuler}")
    return 1 if hata else 0


if __name__ == "__main__":
    hedef = Path(sys.argv[1]) if len(sys.argv) > 1 else ortak.KOK / "goruntu"
    raise SystemExit(asyncio.run(main(hedef, tuple(sys.argv[2:]) or ("yeni", "eski"))))
