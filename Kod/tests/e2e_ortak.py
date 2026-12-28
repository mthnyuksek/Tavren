"""Uçtan uca denemelerin ortak düzeneği (pytest toplamaz): geçici yapılandırma + başsız tarayıcı + DevTools istemcisi.

Geçici yapılandırma kullanır, canlı kasalara ve portlara dokunmaz. Başsız Edge/Chrome, geçici profil, DevTools
protokolü (`websockets` paketi).
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

KOD = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOD))
sys.path.insert(0, str(KOD / "tests"))
KOK = Path(tempfile.mkdtemp(prefix="asistan_e2e_"))
os.environ["ASISTAN_YAPILANDIRMA"] = str(KOK / "yap")
os.environ["ASISTAN_KASA_ARAMA"] = ""  # gerçek klasörler taranmasın
os.environ["ASISTAN_ORTAK"] = str(KOK / "ortak")
os.environ["ASISTAN_TELEFON_OTOMATIK_YOK"] = "1"  # gerçek tailscale serve ayarı değişmesin
for ad in ("ASISTAN_KASA", "ASISTAN_ONAY_ADRES", "ASISTAN_ONAY_ANAHTAR"):
    os.environ.pop(ad, None)

import websockets  # noqa: E402

TARAYICILAR = (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
               r"C:\Program Files\Google\Chrome\Application\chrome.exe", "chromium", "google-chrome")
sonuclar: list[tuple[str, bool]] = []


def adim(ad: str, ok: bool, ayrinti: object = "") -> None:
    sonuclar.append((ad, bool(ok)))
    print(("TAMAM " if ok else "HATA  ") + ad + (f"  [{ayrinti}]" if ayrinti != "" else ""), flush=True)


class Sayfa:
    """Tek sekme için küçük DevTools istemcisi."""

    def __init__(self, ws):
        self.ws, self.no, self.bekleyen, self.hatalar = ws, 0, {}, []
        self.okuyucu = asyncio.create_task(self._oku())

    async def _oku(self):
        async for ham in self.ws:
            m = json.loads(ham)
            if "id" in m:
                self.bekleyen.pop(m["id"]).set_result(m)
            elif m.get("method") == "Runtime.exceptionThrown":
                d = m["params"]["exceptionDetails"]
                self.hatalar.append(d.get("exception", {}).get("description") or d.get("text"))
            elif m.get("method") == "Page.javascriptDialogOpening":
                asyncio.create_task(self.cagir("Page.handleJavaScriptDialog", accept=True))

    async def cagir(self, yontem, **p):
        self.no += 1
        gelecek = self.bekleyen[self.no] = asyncio.get_running_loop().create_future()
        await self.ws.send(json.dumps({"id": self.no, "method": yontem, "params": p}))
        m = await asyncio.wait_for(gelecek, 30)
        if "error" in m:
            raise RuntimeError(f"{yontem}: {m['error']}")
        return m["result"]

    async def js(self, ifade: str):
        r = await self.cagir("Runtime.evaluate", expression=ifade, awaitPromise=True, returnByValue=True,
                             userGesture=True)
        if "exceptionDetails" in r:
            raise RuntimeError(r["exceptionDetails"].get("exception", {}).get("description", ifade))
        return r["result"].get("value")

    async def bekle(self, ifade: str, sure: float = 20.0) -> bool:
        son = time.monotonic() + sure
        while time.monotonic() < son:
            try:
                if await self.js(ifade):
                    return True
            except RuntimeError:
                pass  # sayfa değişiyor
            await asyncio.sleep(0.25)
        return False

    async def git(self, adres: str):
        await self.cagir("Page.navigate", url=adres)
        await asyncio.sleep(0.5)
        await self.bekle("document.readyState === 'complete'")

    async def metin(self) -> str:
        return await self.js("document.body.innerText")

    async def tikla(self, metin: str, secici: str = "button") -> bool:
        return await self.js(f"""(() => {{ const d = [...document.querySelectorAll({json.dumps(secici)})]
            .find((e) => e.innerText.includes({json.dumps(metin)}) && !e.disabled && e.offsetParent);
            d?.click(); return !!d; }})()""")

    async def goruntu(self, yol: Path):
        r = await self.cagir("Page.captureScreenshot", captureBeyondViewport=True)
        yol.write_bytes(base64.b64decode(r["data"]))


async def tarayici_ac(dil: str = "tr-TR"):
    """dil: tarayıcının dili; panel ona göre açılır (denemeler Türkçe metin arar)."""
    program = next((p for p in TARAYICILAR if Path(p).is_file() or shutil.which(p)), None)
    if program is None:
        raise SystemExit("Edge/Chrome bulunamadı.")
    profil = KOK / "profil"
    surec = subprocess.Popen([program, "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={profil}",
                              "--no-first-run", "--no-default-browser-check", "--disable-sync", f"--accept-lang={dil}",
                              # yoksa eski sayfaların canlı akış bağlantıları açık kalır (tarayıcı sınırı: 6), gezinme kilitlenir
                              "--disable-features=BackForwardCache",
                              "--autoplay-policy=no-user-gesture-required", "--mute-audio", "about:blank"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    port_dosyasi = profil / "DevToolsActivePort"
    for _ in range(100):
        if port_dosyasi.exists() and port_dosyasi.read_text().strip():
            break
        await asyncio.sleep(0.2)
    port = int(port_dosyasi.read_text().splitlines()[0])
    acici = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    hedefler = await asyncio.to_thread(lambda: json.load(acici.open(f"http://127.0.0.1:{port}/json/list", timeout=10)))
    adres = next(h["webSocketDebuggerUrl"] for h in hedefler if h["type"] == "page")
    ws = await websockets.connect(adres, max_size=50 * 1024 * 1024, proxy=None)
    s = Sayfa(ws)
    for y in ("Page.enable", "Runtime.enable"):
        await s.cagir(y)
    await s.cagir("Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=1, mobile=True)
    return surec, s
