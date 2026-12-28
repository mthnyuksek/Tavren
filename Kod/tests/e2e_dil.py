"""Uçtan uca deneme (elle çalıştırılır, pytest toplamaz): panel, yönetim paneli ve giriş sayfası beş dilde.

    .venv\\Scripts\\python tests\\e2e_dil.py de|en|pt|zh|tr [yeni|eski] [ekran_goruntusu_klasoru]

Geçici yapılandırma ve kasa, sahte model, başsız Edge/Chrome (yeni ve eski görünüm, 1280 ve 390 px). Her sayfada Türkçe
kalan metin (gizli olanlar dahil), taşma ve betik hatası aranır. Canlı kasalara ve portlara dokunmaz.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import sys
from pathlib import Path

KOD = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOD))
sys.path.insert(0, str(KOD / "tests"))

import e2e_ortak as ortak  # noqa: E402  (geçici yapılandırma + DevTools istemcisi)

from tavren import modlar  # noqa: E402
from tavren.cekirdek import kisitlama, skiller  # noqa: E402
from tavren.cekirdek.ayarlar import Ayarlar  # noqa: E402
from tavren.cekirdek.kasa import Kasa  # noqa: E402
from tavren.istemciler.panel import http  # noqa: E402
from tavren.kapi import kasa_yonetimi, sunucu as kapi_sunucu  # noqa: E402
from tavren.kapi.yonetim import Yonetim  # noqa: E402
from js_metinleri import katalog  # noqa: E402
from test_panel import Panel  # noqa: E402

adim = ortak.adim
CIHAZ = {"tr": "tr-TR", "en": "en-US", "de": "de-DE", "pt": "pt-BR", "zh": "zh-CN"}
AYARLAR = ["Modeller", "Hafıza", "Skiller", "Araçlar", "İzinler", "Görevler", "Uyandırma", "Ses", "Bildirimler", "Telegram",
           "Arayüz", "Modlar", "Panel", "Erişim", "Kasa", "Durum"]
# Kişinin verisi, kod adı ya da bilerek Türkçe: dil adı, araç/dosya adları, ayar anahtarları
SERBEST = re.compile(r"^(Türkçe|[a-z0-9_.*/\\-]+|.*\.(md|toml|json|py|log).*)$")

# bütün yazılar (kapalı bölümler dahil) ve ekrana çıkan öznitelikler; taşma; kesilen düğme yazısı
OLC = """(() => {
  const y = new Set(), gez = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (gez.nextNode()) {
    const e = gez.currentNode.parentElement, m = gez.currentNode.data.trim();
    if (m && !e.closest('script,style,code,pre,textarea')) y.add(m);
  }
  for (const e of document.querySelectorAll('[title],[placeholder],[aria-label]'))
    for (const a of ['title', 'placeholder', 'aria-label']) { const m = e.getAttribute(a)?.trim(); if (m) y.add(m); }
  const kesik = [...document.querySelectorAll('button,.dugme,h1,h2,h3,label')].filter((e) => e.offsetParent && e.clientWidth
    && e.scrollWidth > e.clientWidth + 2 && getComputedStyle(e).overflowX !== 'visible').map((e) => e.innerText.slice(0, 40));
  return { yazilar: [...y], tasma: document.documentElement.scrollWidth - innerWidth, kesik, dil: document.documentElement.lang };
})()"""


async def main(dil: str, tasarimlar: tuple[str, ...], goruntuler: Path) -> int:
    goruntuler.mkdir(parents=True, exist_ok=True)
    kasa = Kasa.olustur(ortak.KOK / "Vault1")
    modlar.kasa_ayarla(kasa.kok)
    sekmeler = ["sohbet", "gorevler", "dosyalar", "kisilik", "hafiza", "hafiza/etiketler", "hafiza/skiller", "islemler"]
    for m in modlar.hepsi():
        if (m.klasor / modlar.SEKME_DOSYASI).is_file():
            if m.onay_isteyen:
                modlar.onayla(m, modlar.kod(m)["ozet"], "z")
            modlar.ayarla(Ayarlar(kasa), m.ad, True)
            sekmeler.append("mod_" + m.ad)
    sekmeler += ["ayarlar"] + [f"ayarlar/{a}" for a in AYARLAR]
    klasorler = (ortak.KOD / "tavren/istemciler/panel/statik/js/diller", ortak.KOD / "tavren/kapi/diller")
    anahtarlar: set[str] = set()  # çevirisi kendisinden farklı olan Türkçe metinler
    # Skill açıklaması modele giden yönergedir, asistanın adı da kişinin verisi: çevrilmezler.
    ceviriler = {s.aciklama.strip() for s in skiller.listele(kasa)} | {"Asistan"}
    for k in klasorler if dil != "tr" else ():
        for d in (k / f"{dil}.js", k / f"sunucu_{dil}.js"):
            anahtarlar |= {a.strip() for a, c in katalog(d.read_text(encoding="utf-8")).items() if a not in c}
            ceviriler |= {c.strip() for cs in katalog(d.read_text(encoding="utf-8")).values() for c in cs}
    kalan: dict[str, str] = {}
    tasan: list[str] = []
    surec, s = await ortak.tarayici_ac(CIHAZ[dil])

    async def olc(yer: str) -> None:
        o = await s.js(OLC)
        if o["dil"].split("-")[0] != dil:
            kalan.setdefault(f"<html lang={o['dil']}>", yer)
        for m in o["yazilar"] if dil != "tr" else ():
            if (m in anahtarlar or re.search("[ğışİ]", m)) and m not in ceviriler and not SERBEST.match(m):
                kalan.setdefault(m, yer)
        if o["tasma"] > 1 or o["kesik"]:
            tasan.append(f"{yer}: {o['tasma']} px {o['kesik'][:3]}")

    async def boyut(en: int) -> None:
        await s.cagir("Emulation.setDeviceMetricsOverride", width=en, height=844, deviceScaleFactor=1, mobile=en < 700)

    try:
        async with Panel(kasa) as p:
            await p.iste("POST", "/api/gorevler", {"metin": "Test", "tur": "hatirlatma", "zaman": "2030-01-02T10:00",
                                                   "tekrar": "gunluk"})
            for tasarim in tasarimlar:
                Ayarlar(kasa).ayarla("arayuz.tasarim", tasarim)
                await p.api._ayarlari_yenile()
                for en in (1280, 390):
                    await boyut(en)
                    await s.git("about:blank")
                    await s.git(f"http://127.0.0.1:{p.port}/")
                    await s.bekle("!!document.querySelector('#icerik')?.childElementCount")
                    for yol in sekmeler:
                        await s.js(f"location.hash = {json.dumps('#' + yol)}")
                        await asyncio.sleep(0.35)
                        await olc(f"{tasarim} {en} #{yol}")
                        if yol in ("sohbet", "gorevler", "ayarlar/Arayüz", "mod_yapilacaklar"):
                            await s.goruntu(goruntuler / f"{dil}_{tasarim}_{en}_{yol.split('/')[-1]}.png")
        adim(f"{dil}: panelde Türkçe metin yok", not kalan, kalan or "")
        adim(f"{dil}: panelde taşma yok", not tasan, tasan or "")

        kalan.clear(), tasan.clear()
        os.environ["ASISTAN_BASLANGIC_KLASORU"] = str(ortak.KOK / "Baslangic")
        kasa_yonetimi.kasa_kokleri_bul = lambda t: {"x": str(ortak.KOK / "Dis")}  # canlı kasalar görünmesin
        y = Yonetim(ortak.KOK / "kapi", 0)
        await asyncio.to_thread(y.hesaplar.ekle, "test", "uzun-bir-parola-1", str(kasa.kok), False, 18999)
        await asyncio.to_thread(y.kasalar.kasa_ekle, str(kasa.kok), None, False)
        komsu = Kasa.olustur(ortak.KOK / "Vault2")
        await asyncio.to_thread(kisitlama.yaz, komsu.kok, {})
        sun = await http.baslat("127.0.0.1", 0, y.isle)
        y.port = sun.sockets[0].getsockname()[1]
        for en in (1280, 390):
            await boyut(en)
            await s.git(f"http://127.0.0.1:{y.port}/?anahtar={y.giris_anahtari}")
            await s.bekle("!!document.querySelector('.liste li')")
            anahtar = await s.js("document.querySelector('.liste a.ad').hash")
            for ekran in ("#kasalar", anahtar, "#yeni", "#ekle", "#ayarlar"):
                await s.js(f"location.hash = {json.dumps(ekran)}")
                await asyncio.sleep(0.6)
                await s.js("document.querySelectorAll('details').forEach((d) => { d.open = true; })")
                ad = "kasa" if ekran == anahtar else ekran[1:]
                await olc(f"yönetim {en} {ad}")
                await s.goruntu(goruntuler / f"{dil}_yonetim_{en}_{ad}.png")
                if ekran == "#ekle":
                    await s.js("document.querySelector('.oneri').click()")
                    adim(f"{dil}: {en} inceleme açıldı", await s.bekle("!!document.querySelector('form[data-ekle]')", 5))
                    await olc(f"yönetim {en} inceleme")
                if ekran == anahtar:  # satır formları ve onay kutuları
                    for d in ("ed:ad:test", "ed:parola:test", "ed:port", "ed:yetki"):
                        await s.js(f"document.querySelector('[data-odak=\"{d}\"]').click()")
                        await olc(f"yönetim {en} {d}")
                    await s.js("[...document.querySelectorAll('button.kotu')].pop().click()")
                    await olc(f"yönetim {en} onay")
                    await s.js("document.querySelector('#dlg').close()")
        adim(f"{dil}: yönetim panelinde Türkçe metin yok", not kalan, kalan or "")
        adim(f"{dil}: yönetim panelinde taşma yok", not tasan, tasan or "")
        sun.close()

        kapi = kapi_sunucu.Kapi(ortak.KOK / "kapi")
        g = await asyncio.start_server(kapi.baglanti, "127.0.0.1", 0)
        await s.git(f"http://127.0.0.1:{g.sockets[0].getsockname()[1]}/kapi/giris")
        yazi = await s.metin()
        adim(f"{dil}: giriş sayfası", kapi_sunucu.cev(dil, "Kullanıcı adı") in yazi, yazi.replace("\n", " · "))
        g.close()
        adim("sayfada JavaScript hatası yok", not s.hatalar, s.hatalar[:2] or "")
    finally:
        surec.terminate()
    kotu = [a for a, ok in ortak.sonuclar if not ok]
    print(json.dumps({"toplam": len(ortak.sonuclar), "hatali": kotu}, ensure_ascii=False))
    return 1 if kotu else 0


if __name__ == "__main__":
    secilen = next((a for a in sys.argv[1:] if a in CIHAZ), "de")
    gorunum = tuple(a for a in sys.argv[1:] if a in ("yeni", "eski")) or ("yeni", "eski")
    klasor = next((Path(a) for a in sys.argv[1:] if a not in CIHAZ and a not in gorunum), ortak.KOK / "goruntu")
    kod = asyncio.run(main(secilen, gorunum, klasor))
    sys.stdout.flush()
    shutil.rmtree(ortak.KOK, ignore_errors=True)
    raise SystemExit(kod)
