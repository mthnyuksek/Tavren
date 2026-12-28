"""Yönetim panelinin sistem tepsisinde çalışan hâli (Windows; `Tavren Paneli.exe`).

Panelin kendisi `yonetim.calistir`, tek kopya kilidi `baslatici.TekKopya`, kasalar `KasaYonetimi`: burada yalnızca tepsi
simgesi, panelin uygulama penceresinde (Edge/Chrome `--app`) açılması ve penceresiz günlük var. Ek paket yok (ctypes).

- `--sohbet` (dağıtım paketi): pencerede yönetim paneli yerine etkin kasanın sohbeti açılır. Pencere kapanınca
  sunucu ve simge kalır; ikinci açılış yeni kopya başlatmaz, çalışana pencereyi açtırır.
- Durdur: kapı + listedeki kasalar durur, panel ve simge kalır.
- Çıkış: aynı durdurma, ardından panel kapanır. Durdurulamayan kasa varsa söylenir ve çıkılmaz (arkada süreç kalmasın).
- Çıktı ve hatalar: `%LOCALAPPDATA%/Tavren/Loglar/yonetim_paneli.log`.
"""

from __future__ import annotations

import argparse
import asyncio
import ctypes
import errno
import logging
import os
import subprocess
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path
from typing import Any, Callable

from tavren.cekirdek import platform
from tavren.kapi import baslatici, gunluk
from tavren.kapi.ayarlar import varsayilan_klasor

log = logging.getLogger(__name__)
BASLIK = "Tavren yönetim paneli"
HATA_SIMGESI = 0x10


def gunluk_dosyasi() -> Path:
    return platform.ortak_klasor() / "Loglar" / "yonetim_paneli.log"


def _hata_kutusu(mesaj: str) -> None:
    log.error(mesaj)
    baslatici.uyari(f"{mesaj}\n\nGünlük: {gunluk_dosyasi()}", BASLIK, HATA_SIMGESI)


# ------------------------------------------------------------------ uygulama penceresi
def _program_yolu(exe: str) -> str | None:
    """Kayıt defterindeki App Paths kaydından programın yolu (kullanıcı, sonra makine)."""
    import winreg
    for kok in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            yol = winreg.QueryValue(kok, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}").strip('"')
        except OSError:
            continue
        if os.path.isfile(yol):
            return yol
    return None


def pencere_ac(url: str) -> None:
    """Adres çubuğu olmayan kendi penceresinde: Edge, yoksa Chrome; ikisi de yoksa varsayılan tarayıcı."""
    for exe in ("msedge.exe", "chrome.exe"):
        if (yol := _program_yolu(exe)):
            try:
                subprocess.Popen([yol, f"--app={url}"], close_fds=True)
                return
            except OSError as e:
                log.warning("%s açılamadı: %s", exe, e)
    import webbrowser
    webbrowser.open(url)


# ------------------------------------------------------------------ tepsi simgesi
class Tepsi:
    """Bildirim alanı simgesi; pencere döngüsü kendi iş parçacığında. `ogeler`: (metin, işlev); ilki çift tıklamadır.
    İşlevler tepsi iş parçacığında çağrılır, hemen dönmelidir."""

    GERI = 0x8001  # WM_APP + 1: simgenin fare olayları
    ILK = 100      # menü komut kimlikleri

    def __init__(self, ipucu: str, ogeler: list[tuple[str, Callable[[], Any]]]):
        self.ipucu, self.ogeler, self.hwnd = ipucu, ogeler, None
        self._hazir = threading.Event()
        self._is = threading.Thread(target=self._dongu, name="tepsi", daemon=True)
        self._is.start()
        self._hazir.wait(10)

    def kapat(self) -> None:
        if self.hwnd:
            self._u.PostMessageW(self.hwnd, 0x0010, 0, 0)  # WM_CLOSE
            self._is.join(5)

    def bildir(self, metin: str) -> None:
        if self.hwnd:
            self._simge(1, metin)  # NIM_MODIFY

    def _simge(self, islem: int, balon: str = "") -> bool:
        v = self._veri
        v.uFlags = 0x01 | 0x02 | 0x04 | (0x10 if balon else 0)  # MESSAGE | ICON | TIP | INFO
        v.szInfo, v.szInfoTitle = balon[:255], BASLIK if balon else ""
        return bool(self._s.Shell_NotifyIconW(islem, ctypes.byref(v)))

    def _menu(self) -> None:
        u, n = self._u, wintypes.POINT()
        m = u.CreatePopupMenu()
        for i, (metin, _) in enumerate(self.ogeler):
            u.AppendMenuW(m, 0, self.ILK + i, metin)
        u.SetMenuDefaultItem(m, 0, 1)
        u.GetCursorPos(ctypes.byref(n))
        u.SetForegroundWindow(self.hwnd)  # yoksa menü dışarı tıklanınca kapanmaz
        u.TrackPopupMenu(m, 0x0002, n.x, n.y, 0, self.hwnd, None)  # sağ düğme; seçim WM_COMMAND ile gelir
        u.PostMessageW(self.hwnd, 0, 0, 0)
        u.DestroyMenu(m)

    def _sec(self, sira: int) -> None:
        if 0 <= sira < len(self.ogeler):
            try:
                self.ogeler[sira][1]()
            except Exception:  # noqa: BLE001 (pencere işlevinden hata sızmasın)
                log.exception("Tepsi komutu başarısız: %s", self.ogeler[sira][0])

    def _olay(self, hwnd, mesaj, w, l) -> int:
        if mesaj == self.GERI:
            if l == 0x0203:      # WM_LBUTTONDBLCLK
                self._sec(0)
            elif l == 0x0205:    # WM_RBUTTONUP
                self._menu()
        elif mesaj == 0x0111:    # WM_COMMAND
            self._sec((w & 0xFFFF) - self.ILK)
        elif mesaj == 0x0002:    # WM_DESTROY
            self._simge(2)       # NIM_DELETE
            self._u.PostQuitMessage(0)
        elif mesaj == self._gorev_cubugu:  # Gezgin yeniden başladı: simgeyi yeniden koy
            self._simge(0)
        else:
            return self._u.DefWindowProcW(hwnd, mesaj, w, l)
        return 0

    def _dongu(self) -> None:
        t = wintypes
        islev = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, t.HWND, t.UINT, t.WPARAM, t.LPARAM)

        class Sinif(ctypes.Structure):  # WNDCLASSW
            _fields_ = [("style", t.UINT), ("lpfnWndProc", islev), ("cbClsExtra", ctypes.c_int),
                        ("cbWndExtra", ctypes.c_int), ("hInstance", t.HINSTANCE), ("hIcon", t.HICON),
                        ("hCursor", t.HANDLE), ("hbrBackground", t.HBRUSH), ("lpszMenuName", t.LPCWSTR),
                        ("lpszClassName", t.LPCWSTR)]

        class Veri(ctypes.Structure):  # NOTIFYICONDATAW
            _fields_ = [("cbSize", t.DWORD), ("hWnd", t.HWND), ("uID", t.UINT), ("uFlags", t.UINT),
                        ("uCallbackMessage", t.UINT), ("hIcon", t.HICON), ("szTip", t.WCHAR * 128),
                        ("dwState", t.DWORD), ("dwStateMask", t.DWORD), ("szInfo", t.WCHAR * 256),
                        ("uVersion", t.UINT), ("szInfoTitle", t.WCHAR * 64), ("dwInfoFlags", t.DWORD),
                        ("guidItem", ctypes.c_byte * 16), ("hBalloonIcon", t.HICON)]

        u = self._u = ctypes.WinDLL("user32", use_last_error=True)
        s = self._s = ctypes.WinDLL("shell32")
        k = ctypes.WinDLL("kernel32")
        for ad, donen, *arg in (
                ("DefWindowProcW", ctypes.c_ssize_t, t.HWND, t.UINT, t.WPARAM, t.LPARAM),
                ("CreateWindowExW", t.HWND, t.DWORD, t.LPCWSTR, t.LPCWSTR, t.DWORD, *[ctypes.c_int] * 4, t.HWND,
                 t.HMENU, t.HINSTANCE, t.LPVOID),
                ("PostMessageW", t.BOOL, t.HWND, t.UINT, t.WPARAM, t.LPARAM),
                ("LoadIconW", t.HICON, t.HINSTANCE, t.LPVOID), ("CreatePopupMenu", t.HMENU),
                ("AppendMenuW", t.BOOL, t.HMENU, t.UINT, ctypes.c_size_t, t.LPCWSTR),
                ("SetMenuDefaultItem", t.BOOL, t.HMENU, t.UINT, t.UINT), ("DestroyMenu", t.BOOL, t.HMENU),
                ("SetForegroundWindow", t.BOOL, t.HWND),
                ("TrackPopupMenu", t.BOOL, t.HMENU, t.UINT, *[ctypes.c_int] * 3, t.HWND, t.LPVOID)):
            getattr(u, ad).restype, getattr(u, ad).argtypes = donen, arg
        s.ExtractIconW.restype, s.ExtractIconW.argtypes = t.HICON, [t.HINSTANCE, t.LPCWSTR, t.UINT]
        s.Shell_NotifyIconW.argtypes = [t.DWORD, t.LPVOID]
        k.GetModuleHandleW.restype, k.GetModuleHandleW.argtypes = t.HMODULE, [t.LPCWSTR]

        ornek = k.GetModuleHandleW(None)
        self._gorev_cubugu = u.RegisterWindowMessageW("TaskbarCreated")
        self._sinif = Sinif(lpfnWndProc=islev(self._olay), hInstance=ornek, lpszClassName="AsistanTepsi")
        u.RegisterClassW(ctypes.byref(self._sinif))
        # Görünmez ama üst düzey pencere: yalnızca-ileti penceresi TaskbarCreated yayınını almaz.
        self.hwnd = u.CreateWindowExW(0, "AsistanTepsi", BASLIK, 0, 0, 0, 0, 0, None, None, ornek, None)
        if self.hwnd:
            simge = s.ExtractIconW(ornek, os.environ.get("TAVREN_IKON") or sys.executable, 0) or u.LoadIconW(None, 32512)  # IDI_APPLICATION
            self._veri = Veri(cbSize=ctypes.sizeof(Veri), hWnd=self.hwnd, uID=1, uCallbackMessage=self.GERI,
                              hIcon=simge, szTip=self.ipucu[:127])
            if not self._simge(0):  # NIM_ADD (oturum açılışında Gezgin hazır değilse TaskbarCreated'da eklenir)
                log.warning("Tepsi simgesi şimdilik eklenemedi.")
        else:
            log.error("Tepsi penceresi açılamadı (hata %s).", ctypes.get_last_error())
        self._hazir.set()
        ileti = t.MSG()
        while self.hwnd and u.GetMessageW(ctypes.byref(ileti), None, 0, 0) > 0:
            u.TranslateMessage(ctypes.byref(ileti))
            u.DispatchMessageW(ctypes.byref(ileti))
        u.UnregisterClassW("AsistanTepsi", t.HINSTANCE(ornek))


# ------------------------------------------------------------------ panel + tepsi
async def kasalari_durdur(kasalar, deneme: int = 3) -> list[str]:
    """Kapıyı ve listedeki kasaları durdurur; hâlâ çalışanların adlarını döndürür (boş = hepsi durdu)."""
    kalan: list[str] = []
    for i in range(deneme):
        sonuc = await asyncio.to_thread(kasalar.hepsini_durdur)
        kalan = [str(s.get("ad") or s.get("anahtar")) for s in sonuc if s.get("pidler") or "not" not in s]
        if not kalan:
            break
        if i + 1 < deneme:
            await asyncio.sleep(1)  # sonlanan süreç tabloda bir an daha görünebilir
    return kalan


async def calistir(klasor: Path, port: int | None, kilit: baslatici.TekKopya, pencere: bool = True,
                   sohbet: bool = False) -> None:
    from tavren.kapi import yonetim
    dongu, hazir, kutu, sira = asyncio.get_running_loop(), asyncio.Event(), [], asyncio.Lock()

    async def ac() -> None:
        await hazir.wait()
        await asyncio.to_thread(kutu[0].tarayici_ac)

    async def sohbet_ac() -> None:
        await hazir.wait()
        if not await kutu[0].sohbet_ac():
            await ac()  # açılacak kasa yok ya da açılamadı: durum yönetim panelinde görünür

    async def durdur(cik: bool) -> None:
        await hazir.wait()  # açılışta başlatılan kasalar da sayılsın
        async with sira:
            kalan = await kasalari_durdur(kutu[0].kasalar)
            log.info("%s: %s", "Çıkış" if cik else "Durdur",
                     "kalan: " + ", ".join(kalan) if kalan else "tüm kasalar durdu")
            if kalan:
                await asyncio.to_thread(_hata_kutusu, "Durdurulamadı: " + ", ".join(kalan)
                                        + (". Arkada kasa kalmasın diye çıkılmadı." if cik else ""))
            elif cik:
                kutu[0].kapanis.set()
            else:
                tepsi.bildir("Tüm kasalar durduruldu.")

    def gonder(is_: Callable[..., Any], *arg: Any) -> Callable[[], Any]:
        def calis() -> None:
            g = asyncio.run_coroutine_threadsafe(is_(*arg), dongu)
            g.add_done_callback(lambda g: not g.cancelled() and g.exception()
                                and log.error("Tepsi komutu başarısız", exc_info=g.exception()))
        return calis

    ogeler = [("Paneli uygulama olarak aç", gonder(ac)), ("Durdur", gonder(durdur, False)),
              ("Çıkış", gonder(durdur, True))]
    if sohbet:  # ilk öğe çift tıklamadır
        ogeler.insert(0, ("Sohbeti aç", gonder(sohbet_ac)))
    tepsi = await asyncio.to_thread(Tepsi, BASLIK, ogeler)

    async def ilk_pencere() -> None:
        await sohbet_ac()
        tepsi.bildir("Pencereyi kapatsan da Tavren çalışır. Kapatmak için bu simgeye sağ tık → Çıkış.")

    ilk = asyncio.create_task(ilk_pencere()) if sohbet and pencere else None
    try:
        await yonetim.calistir(klasor, port, hazir=hazir, tarayici=pencere and not sohbet, kilit=kilit,
                               acilistakiler=True, yonetim_kutusu=kutu, konsol=False, pencere_ac=pencere_ac)
    finally:
        if ilk is not None:
            ilk.cancel()
        await asyncio.to_thread(tepsi.kapat)


def kilidi_al_ya_da_ac(klasor: Path, pencere: bool = True, sure: float = 20.0,
                       sohbet: bool = False) -> baslatici.TekKopya | None:
    """Tek kopya: kilit alınırsa onu döndürür; başka kopya çalışıyorsa onun panelini açtırıp None döndürür."""
    kilit, son = baslatici.TekKopya(klasor), time.monotonic() + sure
    while True:
        if kilit.al():
            return kilit
        if not pencere:
            return None
        # Çalışan kopya henüz açılıyor olabilir (kilit alınmış, portu yazılmamış): süre dolana kadar yeniden dene.
        if (bilgi := baslatici.calisan_kopya(klasor)) is not None:
            ctypes.windll.user32.AllowSetForegroundWindow(-1)  # panel penceresi öne gelebilsin
            try:
                # Sohbet kapalı kasayı önce başlatır: cevap daha geç gelebilir.
                baslatici.denetim_istegi(bilgi, "ac", {"sohbet": sohbet}, zaman_asimi=90 if sohbet else 15)
                log.info("Zaten çalışıyor (port %s); paneli açıldı.", bilgi["port"])
                return None
            except (OSError, ValueError) as e:
                log.warning("Çalışan kopya cevap vermedi: %s", e)
        if time.monotonic() > son:
            raise RuntimeError("Yönetim paneli başka bir kopyada açık ama cevap vermiyor.")
        time.sleep(0.5)


def main(argv: list[str] | None = None) -> int:
    os.environ.setdefault("ASISTAN_PENCERESIZ", "1")  # uyarılar ileti kutusuyla
    os.environ[gunluk.ORTAM_DOSYA] = str(gunluk_dosyasi())
    gunluk.cikti_yonlendir()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        stream=sys.stderr)
    kilit = None
    try:
        p = argparse.ArgumentParser()
        p.add_argument("--klasor", type=Path, help="kapı klasörü (varsayılan: yapılandırma klasörü)")
        p.add_argument("--port", type=int)
        p.add_argument("--tarayicisiz", action="store_true", help="panel penceresi açma (oturum açılışı)")
        p.add_argument("--sohbet", action="store_true", help="yönetim paneli yerine etkin kasanın sohbetini aç")
        a = p.parse_args(argv)
        klasor = a.klasor.expanduser().resolve() if a.klasor else varsayilan_klasor()
        platform.konsol_python()  # kasaları başlatacak Python yoksa en başta söyle
        kilit = kilidi_al_ya_da_ac(klasor, not a.tarayicisiz, sohbet=a.sohbet)
        if kilit is not None:
            asyncio.run(calistir(klasor, a.port, kilit, not a.tarayicisiz, a.sohbet))
        return 0
    except Exception as e:  # noqa: BLE001 (konsol yok: her hata günlüğe + ileti kutusuna)
        log.exception("Açılamadı")
        dolu = " Port başka bir programda." if isinstance(e, OSError) and e.errno == errno.EADDRINUSE else ""
        _hata_kutusu(f"Yönetim paneli sunucusu açılamadı.{dolu}\n{e}")
        return 1
    finally:
        if kilit is not None:
            kilit.birak()


if __name__ == "__main__":
    raise SystemExit(main())
