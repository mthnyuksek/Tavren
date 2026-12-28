"""Uçtan uca deneme (elle çalıştırılır, pytest toplamaz): yönetim panelinin arayüzü gerçek tarayıcıda.

    .venv\\Scripts\\python tests\\e2e_yonetim_arayuz.py [ekran_goruntusu_klasoru]

Kişi gibi tıklar: yeni kasa, aç, hesap, port, yetkiler, var olanı ekleme, listeden kaldırma, ayarlar, telefon görünümü.
Geçici yapılandırma/kasalar, 127.0.0.1, 8790 üstü boş portlar, sahte claude, başsız Edge/Chrome. Canlı kasalara dokunmaz.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
from pathlib import Path

KOD = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOD))
sys.path.insert(0, str(KOD / "tests"))

import e2e_ortak as ortak  # noqa: E402  (geçici yapılandırma + DevTools istemcisi)

from tavren.istemciler.panel import http  # noqa: E402
from tavren.kapi import kasa_yonetimi, surecler  # noqa: E402
from tavren.kapi.ayarlar import KapiAyarlari  # noqa: E402
from tavren.kapi.yonetim import Yonetim  # noqa: E402
from test_yonetim import bos_port, kasa_kur  # noqa: E402

adim, KOK, PAROLA = ortak.adim, ortak.KOK, "uzun-parola-123"
os.environ["ASISTAN_BASLANGIC_KLASORU"] = str(KOK / "Baslangic")
os.environ["PYTHONPATH"] = str(KOD)  # kasa süreçleri de bu kodu çalıştırsın
os.environ["ASISTAN_KASA_ARAMA"] = str(KOK / "Kasalar")  # yalnızca geçici kasalar taransın
os.environ["ASISTAN_TELEFON_OTOMATIK_YOK"] = "1"  # gerçek Tailscale ayarına dokunulmasın


async def main(klasor: Path) -> int:  # noqa: C901
    klasor.mkdir(parents=True, exist_ok=True)
    asil = kasa_yonetimi.kasa_kokleri_bul  # listede olmayan canlı kasalar ekrana gelmesin
    kasa_yonetimi.kasa_kokleri_bul = lambda t: {a: k for a, k in asil(t).items() if str(KOK).lower() in k.lower()}
    ka = KapiAyarlari(KOK / "kapi")
    ka.ayarla("kapi.port", bos_port())
    ka.ayarla("kapi.yonetim_port", bos_port())
    (KOK / "Kasalar").mkdir()
    ana = kasa_kur(KOK / "Kasalar", "Ana Kasa", bos_port())
    komsu = kasa_kur(KOK / "Kasalar", "Komşu", bos_port())
    y = Yonetim(KOK / "kapi", 0, ka)
    acilan: list[str] = []
    y.adres_ac = acilan.append
    sun = await http.baslat("127.0.0.1", 0, y.isle)
    y.port = sun.sockets[0].getsockname()[1]
    surec, s = await ortak.tarayici_ac("tr-TR")

    async def yaz(ad: str, deger: str, yer: str = "form") -> None:
        await s.js(f"""(() => {{ const g = document.querySelector({json.dumps(f'{yer} [name="{ad}"]')});
            g.value = {json.dumps(deger)}; g.dispatchEvent(new Event("input", {{ bubbles: true }})); }})()""")

    async def tik(metin: str, secici: str = "#kok button, #kok a") -> None:
        if not await s.tikla(metin, secici):
            raise RuntimeError(f"düğme yok: {metin}\n{await s.metin()}")
        await asyncio.sleep(0.15)

    async def var(metin: str, sure: float = 8) -> bool:
        return await s.bekle(f"document.body.innerText.includes({json.dumps(metin)})", sure)

    async def anahtar(etiket: str) -> None:
        await s.js(f"document.querySelector('[role=switch][aria-label=\"{etiket}\"]').click()")

    async def cek(ad: str) -> None:
        for en in (1280, 390):
            await s.cagir("Emulation.setDeviceMetricsOverride", width=en, height=844, deviceScaleFactor=1, mobile=en < 700)
            for tema in ("light", "dark"):
                await s.cagir("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": tema}])
                await asyncio.sleep(0.15)
                await s.goruntu(klasor / f"{ad}_{en}_{tema}.png")
            tasma = await s.js("document.documentElement.scrollWidth - innerWidth")
            if tasma > 1:
                adim(f"{ad} {en}: taşma yok", False, tasma)
        await s.cagir("Emulation.setDeviceMetricsOverride", width=1280, height=844, deviceScaleFactor=1, mobile=False)

    try:
        await s.cagir("Emulation.setDeviceMetricsOverride", width=1280, height=844, deviceScaleFactor=1, mobile=False)
        await s.git(f"http://127.0.0.1:{y.port}/?anahtar={y.giris_anahtari}")
        adim("boş ekran", await var("Henüz kasa yok"))
        await cek("bos")
        # var olan kasa: inceleme → ekle
        await tik("Var olan kasayı ekle")
        await yaz("kok", str(komsu.kok))
        await tik("Klasöre bak")
        adim("elle yazılan klasörün incelemesi", await var("Hesabı yok, yalnızca bu bilgisayarda açılır."))
        adim("kasalar kendiliğinden bulunur", await s.bekle("document.querySelectorAll('.oneri').length === 1"))
        await s.js("document.querySelector('.oneri').click()")  # incelenen listeden düşer, öteki kalır
        adim("listeden seçilen incelenir", await s.bekle(f"document.querySelector('form[data-ekle]')?.closest('section').innerText.includes('Ana Kasa')"))
        await cek("ekle")
        await tik("Listeye ekle", "form[data-ekle] button")
        adim("eklenince kasanın sayfası", await var("Kasa kapalı") and await var("Ana Kasa"))
        # yeni kasa: hata alanı, klasör adla dolar, hesapla birlikte
        await tik("← Kasalar")
        await tik("Yeni kasa")
        await s.bekle("!!document.querySelector('[name=kok]')")
        await tik("Kasayı oluştur")
        adim("adsız kasa olmaz", await var("Kasaya bir ad ver.") and await s.js("document.activeElement.name") == "ad")
        await yaz("ad", "Deneme Kasa")
        adim("klasör addan dolar", (await s.js("document.querySelector('[name=kok]').value")) == str(KOK / "Kasalar" / "Deneme Kasa"))
        await yaz("port", str(bos_port()))
        await s.js("document.querySelector('[name=hesapli]').click()")
        for ad, d in (("h_ad", "misafir"), ("p1", PAROLA), ("p2", "baska-parola-1")):
            await yaz(ad, d)
        await tik("Kasayı oluştur")
        adim("farklı parola yakalanır", await var("Parolalar aynı değil.") and not (KOK / "Kasalar" / "Deneme Kasa").exists())
        await cek("yeni")
        await yaz("p2", PAROLA)
        await tik("Kasayı oluştur")
        adim("yeni kasanın sayfası", await var("Kasa oluşturuldu.", 30) and await var("misafir"))
        yeni = KOK / "Kasalar" / "Deneme Kasa"
        from tavren.cekirdek.ayarlar import Ayarlar
        from tavren.cekirdek.kasa import Kasa
        from test_yonetim import sahte_claude_komutu
        Ayarlar(Kasa.ac(yeni)).ayarla("claude_cli.komut", sahte_claude_komutu(KOK))
        # aç: kapalı kasa başlar
        await tik("Aç", "#kok button.ana")
        adim("açılırken durum görünür", await var("Açılıyor…", 3))
        adim("kapalı kasa başladı ve açıldı", await var("Kasa açık", 30) and await s.bekle("!document.querySelector('#kok button.ana').disabled") and len(acilan) == 1 and "/?bilet=" in acilan[0])
        await cek("kasa")
        # kullanıcı adı, port, yetki
        await s.js("document.querySelector('[data-odak=\"ed:ad:misafir\"]').click()")
        await yaz("ad", "konuk")
        await asyncio.sleep(4.5)  # canlı yenileme açık formu ve yazılanı bozmamalı
        adim("yenileme formu bozmaz", await s.js("document.querySelector('form [name=ad]')?.value") == "konuk")
        await tik("Adı değiştir")
        adim("ad değişti", await var("Ad değişti.") and y.hesaplar.liste()[0]["ad"] == "konuk")
        p2 = bos_port()
        await s.js("document.querySelector('[data-odak=\"ed:port\"]').click()")
        await yaz("port", str(p2))
        await tik("Portu kaydet")
        adim("port: eski porttaki kasa tanınır", await var("yeniden başlatınca geçerli olur") and y.hesaplar.liste()[0]["port"] == p2)
        await tik("Yeniden başlat")
        adim("yeni portta açıldı", await var("Deneme Kasa yeniden başlatıldı.", 30) and await var("Kasa açık", 30)
             and not await s.js("document.body.innerText.includes('yeniden başlatınca geçerli olur')") and surecler.dinleyen_pid(p2) is not None)
        adim("Yetkiler açık", await var("Kısıtlama yok"))
        await tik("Yetkileri düzenle")
        await s.js("document.querySelector('[name=_kisitli]').click()")
        await tik("Yetkileri kaydet")
        adim("kısıtlandı, internetten girilebilir", await var("Kısıtlı kasa:"))
        await anahtar("Bu benim hesabım (sahip)")
        await asyncio.sleep(1)
        await anahtar("Hesapla giriş")
        adim("hesap kapandı", await var("Kapalı. Bu hesapla kimse giremez.") and not y.hesaplar.liste()[0]["etkin"])
        # port uyuşmazlığı (eski sürümden)
        y.hesaplar.guncelle("konuk", port=9399)
        adim("uyuşmazlık görünür", await var("9399 portunda arıyor"))
        await tik("Portu eşitle")
        adim("eşitlendi", await var("Hesap artık doğru porta gidiyor.") and y.hesaplar.liste()[0]["port"] == p2)
        # günlük
        await s.js("document.querySelector('[data-odak=gunluk]').click()")
        adim("günlük kutusu", await s.bekle("document.querySelector('#dlg').open && document.querySelectorAll('#dlg pre').length > 1"))
        await s.js("document.querySelector('#dlg').close()")
        # taşı: tek hesapsız kasa seçenek
        await s.js("document.querySelectorAll('#kok details').forEach((d) => { d.open = true; })")
        await tik("Taşı…")
        await tik("Hesabı taşı")
        adim("hesap taşındı", await var("kasasına taşındı") and y.hesaplar.liste()[0]["kasa"] == str(ana.kok))
        # listeden kaldır: önce vazgeç
        await tik("Listeden kaldır…")
        await asyncio.sleep(0.2)
        await s.goruntu(klasor / "onay.png")
        await tik("Vazgeç", "#dlg button")
        await tik("Listeden kaldır…")
        await tik("Listeden kaldır", "#dlg button.kotu, #dlg button")
        adim("kaldırıldı, durdu, klasör duruyor", await var("listeden kaldırıldı", 20) and surecler.dinleyen_pid(p2) is None
             and (yeni / "kasa.toml").is_file() and len(y.kasalar.liste()["kasalar"]) == 1)
        await cek("kasalar")
        # ayarlar
        await tik("Ayarlar", "nav a")
        await s.bekle("!!document.getElementById('a-kapi.oturum_gun')")
        await s.js("document.querySelectorAll('#kok details').forEach((d) => { d.open = true; })")
        await cek("ayarlar")
        gizli = await s.js("document.querySelector('#kaydet').hidden")

        async def ayar(ad: str, d: str) -> None:
            await s.js(f"(() => {{ const g = document.getElementById('a-{ad}'); g.value = '{d}'; g.dispatchEvent(new Event('input', {{ bubbles: true }})); }})()")
        await ayar("kapi.oturum_gun", "9")
        await ayar("yonetim.son_satir", "0")
        adim("tek Kaydet, değişince görünür", gizli and not await s.js("document.querySelector('#kaydet').hidden")
             and await s.js("[...document.querySelectorAll('#kok button')].filter((b) => b.innerText.startsWith('Ayarları kaydet')).length") == 1)
        await tik("Ayarları kaydet")
        adim("geçersiz değer yazılmaz", await var("arasında bir sayı yaz") and KapiAyarlari(KOK / "kapi").al("kapi.oturum_gun") != 9)
        await ayar("yonetim.son_satir", "50")
        await tik("Ayarları kaydet")
        adim("ayarlar kaydedildi", await var("Kaydedildi.") and KapiAyarlari(KOK / "kapi").al("kapi.oturum_gun") == 9)
        await tik("Başlat", "[data-odak=kapi]")
        adim("kapı başladı", await s.bekle("document.querySelector('[data-odak=kapi]')?.innerText === 'Kapat'", 30))
        await anahtar("Windows ile başlat")
        adim("Windows ile başlat (geçici klasör)", await var("Oturum açılınca başlayacak.") and any((KOK / "Baslangic").iterdir()))
        # telefon görünümü: kapatma yok, hesapsız kasa açılmaz
        await s.js("document.body.classList.add('uzak')")
        sayfa_uzak = 'class="uzak"' in (await y._yonlendir(http.Istek("GET", "/", {}, {}, b"", "127.0.0.1", oturum="uzak"))).govde.decode()
        adim("uzak sayfa işaretli", sayfa_uzak)
        # her şeyi kapat
        await tik("Her şeyi kapat…")
        await tik("Her şeyi kapat", "#dlg button")
        adim("panel kapandı ekranı", await var("Panel kapandı", 30) and await var("Giriş kapısı:")
             and await asyncio.wait_for(y.kapanis.wait(), 5))
        await cek("bitti")
        adim("sayfada JavaScript hatası yok", not s.hatalar, s.hatalar[:2] or "")
    finally:
        surec.terminate()
        sun.close()
        await asyncio.to_thread(y.kasalar.hepsini_durdur)
        for x in list(surecler.tablo().values()):  # yalnızca bu denemenin geçici kökünü taşıyan süreçler
            if str(KOK).lower() in x.komut.lower() and x.pid != os.getpid():
                surecler.agaci_durdur(x)
    kotu = [a for a, ok in ortak.sonuclar if not ok]
    print(json.dumps({"toplam": len(ortak.sonuclar), "hatali": kotu}, ensure_ascii=False))
    return 1 if kotu else 0


if __name__ == "__main__":
    kod = asyncio.run(main(Path(sys.argv[1]) if len(sys.argv) > 1 else KOK / "goruntu"))
    sys.stdout.flush()
    shutil.rmtree(KOK, ignore_errors=True)
    raise SystemExit(kod)
