"""Uçtan uca deneme (elle çalıştırılır, pytest toplamaz): Ayarlar → Modeller'deki seçici gerçek tarayıcıda.

    .venv\\Scripts\\python tests\\e2e_modeller.py [ekran_goruntusu_klasoru] [yeni|eski]

Cevap vermeyen bir yerel model sunucusu kurar (bağlantıyı kabul eder, susar): liste yine de hemen gelmeli.
Geçici yapılandırma ve kasa, sahte model, başsız Edge/Chrome (1280 ve 390 px). Canlı kasalara ve portlara dokunmaz.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

KOD = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOD))
sys.path.insert(0, str(KOD / "tests"))

import e2e_ortak as ortak  # noqa: E402  (geçici yapılandırma + DevTools istemcisi)

from tavren.cekirdek.ayarlar import Ayarlar  # noqa: E402
from tavren.cekirdek.kasa import Kasa  # noqa: E402
from test_panel import Panel  # noqa: E402

adim = ortak.adim
HIZLI = 1.5  # sn: dokunuşla liste arasında kabul edilen en uzun süre


def secim(anahtar: str, hangi: str) -> str:
    """hangi: model | baglanti"""
    return f"""document.querySelector('select[data-secim="{hangi}"][aria-label^="{anahtar} "]')"""


def adet(anahtar: str, hangi: str = "model") -> str:
    return f"({secim(anahtar, hangi)}?.options.length || 0)"


async def main(goruntuler: Path, tasarimlar: tuple[str, ...]) -> int:
    goruntuler.mkdir(parents=True, exist_ok=True)

    async def sus(r, w):  # bağlantı açılır, cevap hiç gelmez
        await asyncio.sleep(30)

    sunucu = await asyncio.start_server(sus, "127.0.0.1", 0)
    kasa = Kasa.olustur(ortak.KOK / "Kasa")
    Ayarlar(kasa).ayarla("openai_uyumlu.adres", f"http://127.0.0.1:{sunucu.sockets[0].getsockname()[1]}/v1")
    surec, s = await ortak.tarayici_ac()

    async def sure(ifade: str, sinir: float = 12) -> float:
        bas = time.monotonic()
        return round(time.monotonic() - bas, 1) if await s.bekle(ifade, sinir) else 99.0

    try:
        async with Panel(kasa) as p:
            for tasarim in tasarimlar:
                Ayarlar(kasa).ayarla("arayuz.tasarim", tasarim)
                await p.api._ayarlari_yenile()
                for en, boy, telefon in ((1280, 800, False), (390, 844, True)):
                    ad = f"{tasarim} {en}"
                    Ayarlar(kasa).ayarla("modeller.sohbet", "claude_cli:sonnet")
                    await s.cagir("Emulation.setDeviceMetricsOverride", width=en, height=boy, deviceScaleFactor=1,
                                  mobile=telefon)
                    await s.git("about:blank")
                    await s.git(f"http://127.0.0.1:{p.port}/#ayarlar/Modeller")
                    await s.bekle("!!" + secim("modeller.sohbet", "model"))
                    t = await sure(adet("modeller.sohbet") + " >= 4")
                    adim(f"{ad}: modeller hemen listede", t <= HIZLI, f"{t} sn")
                    adim(f"{ad}: bütün bağlantılar listede", await s.js(adet("modeller.sohbet", "baglanti")) >= 6)
                    adim(f"{ad}: yazı kutusu yok", await s.js(
                        "!document.querySelector('input[aria-label^=\"modeller.\"]')"))

                    # Açık liste, arka planda gelen cevapla yeniden çizilmemeli.
                    await s.js(f"""(() => {{ const m = {secim('modeller.sohbet', 'model')};
                        m.focus(); m.options[1].dataset.iz = "1"; }})()""")
                    await asyncio.sleep(5)
                    adim(f"{ad}: açık liste kendiliğinden değişmiyor", await s.js(
                        f"{secim('modeller.sohbet', 'model')}.options[1].dataset.iz === '1'"))

                    # Seç → kaydedilir, sayfa yenilenir, bütün listeler yine hemen dolu.
                    await s.js(f"""(() => {{ const m = {secim('modeller.sohbet', 'model')}; m.dataset.eski = "1";
                        m.value = "opus"; m.dispatchEvent(new Event("change")); }})()""")
                    t = await sure(f"!{secim('modeller.sohbet', 'model')}.dataset.eski && "
                                   f"{adet('modeller.sohbet')} >= 4 && {adet('modeller.hafiza')} >= 4")
                    adim(f"{ad}: kayıttan sonra listeler hemen dolu", t <= HIZLI, f"{t} sn")
                    adim(f"{ad}: seçim kaydoldu", Ayarlar(kasa).al("modeller.sohbet") == "claude_cli:opus" and await s.js(
                        f"{secim('modeller.sohbet', 'model')}.value") == "opus")

                    # Başka bağlantı: modelleri o anda gelir.
                    await s.js(f"""(() => {{ const b = {secim('modeller.sohbet', 'baglanti')};
                        b.value = "codex_cli"; b.dispatchEvent(new Event("change")); }})()""")
                    adim(f"{ad}: bağlantı değişince modelleri hemen geliyor",
                         await s.js(adet("modeller.sohbet") + " > 1"))
                    await s.goruntu(goruntuler / f"modeller_{tasarim}_{en}.png")
        adim("sayfada JavaScript hatası yok", not s.hatalar, s.hatalar[:2] or "")
    finally:
        surec.terminate()
        sunucu.close()
    kotu = [a for a, ok in ortak.sonuclar if not ok]
    print(json.dumps({"toplam": len(ortak.sonuclar), "hatali": kotu}, ensure_ascii=False))
    return 1 if kotu else 0


if __name__ == "__main__":
    arg = sys.argv[1:]
    tasarimlar = tuple(a for a in arg if a in ("yeni", "eski")) or ("yeni", "eski")
    klasor = next((Path(a) for a in arg if a not in ("yeni", "eski")), ortak.KOK / "goruntu")
    kod = asyncio.run(main(klasor, tasarimlar))
    sys.stdout.flush()
    import shutil
    shutil.rmtree(ortak.KOK, ignore_errors=True)
    raise SystemExit(kod)
