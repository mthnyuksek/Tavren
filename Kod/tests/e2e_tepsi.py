"""Derlenmiş `Tavren Paneli.exe` uçtan uca (pytest toplamaz). Önce: python Kod/paketleme/exe_derle.py

    Kod/.venv/Scripts/python Kod/tests/e2e_tepsi.py [ekran görüntüsü klasörü]

Geçici yapılandırma, iki geçici kasa, sahte claude ve boş portlar kullanır; bilgisayarda çalışan gerçek kasalara
dokunmadığını da denetler. Ekran görüntüsü yalnızca bu betiğin açtığı pencerelerden alınır (PrintWindow), ekran alınmaz.
Kısa süreliğine gerçek pencereler (Edge uygulama penceresi, tepsi menüsü, hata kutusu) açılır ve kapatılır.
"""

import ctypes
import os
import socket
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes as t
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
KOK = Path(tempfile.mkdtemp(prefix="asistan_tepsi_e2e_")).resolve()
os.environ.update({"ASISTAN_YAPILANDIRMA": str(KOK / "yap"), "ASISTAN_ORTAK": str(KOK / "ortak"),
                   "ASISTAN_BASLANGIC_KLASORU": str(KOK / "baslangic"), "ASISTAN_KASA_ARAMA": ""})
os.environ.pop("ASISTAN_UYARI_YOK", None)
sys.path.insert(0, str(Path(__file__).parent))

import test_yonetim as ty  # noqa: E402  (conftest yüklenmez: yalnızca yardımcılar)
from tavren.kapi import surecler  # noqa: E402
from tavren.kapi.ayarlar import KapiAyarlari  # noqa: E402
from tavren.kapi.kasa_yonetimi import KasaYonetimi  # noqa: E402

EXE = Path(__file__).resolve().parents[2] / "Builds" / "Tavren Paneli" / "Tavren Paneli.exe"
GORUNTU = Path(sys.argv[1]) if len(sys.argv) > 1 else KOK
u = ctypes.WinDLL("user32")
u.SendMessageW.restype = ctypes.c_ssize_t
u.SendMessageW.argtypes = u.PostMessageW.argtypes = [t.HWND, t.UINT, t.WPARAM, t.LPARAM]
u.GetMenuStringW.argtypes = [t.HMENU, t.UINT, t.LPWSTR, ctypes.c_int, t.UINT]
u.GetDlgItem.restype, u.GetDlgItem.argtypes = t.HWND, [t.HWND, ctypes.c_int]
ISLEV = ctypes.WINFUNCTYPE(t.BOOL, t.HWND, t.LPARAM)
sonuclar = []


def denetle(ad, kosul, ek=""):
    sonuclar.append(bool(kosul))
    print(("GEÇTİ " if kosul else "KALDI ") + ad, ek, flush=True)


def pencereler(gorunur=True):
    """{hwnd: (pid, sınıf, başlık)}"""
    sonuc = {}

    def her(h, _):
        if gorunur and not u.IsWindowVisible(h):
            return True
        pid, sinif, baslik = t.DWORD(), ctypes.create_unicode_buffer(256), ctypes.create_unicode_buffer(512)
        u.GetWindowThreadProcessId(h, ctypes.byref(pid))
        u.GetClassNameW(h, sinif, 256)
        u.GetWindowTextW(h, baslik, 512)
        sonuc[h] = (pid.value, sinif.value, baslik.value)
        return True
    u.EnumWindows(ISLEV(her), 0)
    return sonuc


def panel_pencereleri():
    return {h for h, (_, s, b) in pencereler().items() if s.startswith("Chrome_WidgetWin") and b.startswith("Tavren · Yönetim")
            and h not in ONCEKI}


def goruntu_al(hwnd, ad):
    from PIL import Image
    g = ctypes.WinDLL("gdi32")
    for f in (u.GetWindowDC, g.CreateCompatibleDC, g.CreateCompatibleBitmap, g.SelectObject):
        f.restype = t.HANDLE
    g.CreateCompatibleDC.argtypes = [t.HANDLE]
    g.CreateCompatibleBitmap.argtypes = [t.HANDLE, ctypes.c_int, ctypes.c_int]
    g.SelectObject.argtypes = [t.HANDLE, t.HANDLE]
    g.GetBitmapBits.argtypes = [t.HANDLE, t.LONG, t.LPVOID]
    u.PrintWindow.argtypes = [t.HWND, t.HANDLE, t.UINT]
    r = t.RECT()
    u.GetWindowRect(t.HWND(hwnd), ctypes.byref(r))
    en, boy = r.right - r.left, r.bottom - r.top
    dc = u.GetWindowDC(t.HWND(hwnd))
    bellek = g.CreateCompatibleDC(dc)
    bmp = g.CreateCompatibleBitmap(dc, en, boy)
    g.SelectObject(bellek, bmp)
    u.PrintWindow(hwnd, bellek, 2)
    ham = ctypes.create_string_buffer(en * boy * 4)
    g.GetBitmapBits(bmp, len(ham), ham)
    Image.frombuffer("RGB", (en, boy), ham, "raw", "BGRX", 0, 1).save(GORUNTU / ad)


def agac(pid):
    return surecler.agac(pid, surecler.tablo())


def gercek_surecler():
    return {(s.pid, s.olusturma) for s in surecler.tablo().values()
            if " -m tavren " in s.komut and str(KOK).lower() not in s.komut.lower()
            and (" panel " in s.komut or " kapi " in s.komut or " yonetim " in s.komut)}


ONCEKI = set(pencereler())
gercek = gercek_surecler()
klasor = KOK / "yap" / "kapi"
ka = KapiAyarlari(klasor)
ka.ayarla("kapi.port", ty.bos_port())
ka.ayarla("kapi.yonetim_port", ty.bos_port())
y = KasaYonetimi(klasor, ka)
kokler = [str(ty.kasa_kur(KOK, ad, ty.bos_port()).kok) for ad in ("Deneme1", "Deneme2")]
for k in kokler:
    y.kasa_ekle(k, None, True)
y.kapi_acilista(True)


def hedefler():
    return [y.kapi_hedefi(), *[y.kasa_hedefi(k) for k in kokler]]


def hepsi(durum):
    return all(y.durum(h)["durum"] == durum for h in hedefler())


def kasa_surecleri():
    return [s for s in surecler.tablo().values() if str(KOK).lower() in s.komut.lower() and s.pid != os.getpid()
            and "msedge" not in s.ad.lower() and "chrome" not in s.ad.lower()]


p = subprocess.Popen([str(EXE)], cwd=str(Path.home()))
try:
    denetle("kasalar ve kapı başladı", ty.bekle(lambda: hepsi("calisiyor"), 60))
    denetle("açılışta panel penceresi", ty.bekle(lambda: len(panel_pencereleri()) == 1, 20))
    pidler = {s.pid for s in agac(p.pid) if s.ad.lower() not in ("msedge.exe", "chrome.exe")}
    konsol = [v for h, v in pencereler().items() if h not in ONCEKI
              and (v[0] in pidler or v[1] in ("ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS"))]
    denetle("görünür konsol penceresi yok", not konsol, konsol or "")
    h_panel = next(iter(panel_pencereleri()), None)
    if h_panel:
        baslik = pencereler()[h_panel][2]
        denetle("adres çubuğu yok (uygulama penceresi)", "Edge" not in baslik and "Chrome" not in baslik, baslik)
        time.sleep(3)
        goruntu_al(h_panel, "panel.png")
    tepsi = next((h for h, v in pencereler(False).items() if v[0] == p.pid and v[1] == "AsistanTepsi"), None)
    denetle("tepsi penceresi var", tepsi)

    u.PostMessageW(tepsi, 0x8001, 1, 0x0205)  # sağ tık
    menu = lambda: next((h for h, v in pencereler().items() if v[0] == p.pid and v[1] == "#32768"), None)  # noqa: E731
    denetle("sağ tık menüsü açıldı", ty.bekle(menu, 5, 0.05))
    if (hm := menu()):
        hmenu, metin, ogeler = u.SendMessageW(hm, 0x01E1, 0, 0), ctypes.create_unicode_buffer(200), []  # MN_GETHMENU
        for i in range(3):
            u.GetMenuStringW(hmenu, i, metin, 200, 0x400)
            ogeler.append(metin.value)
        denetle("menü öğeleri", ogeler == ["Paneli uygulama olarak aç", "Durdur", "Çıkış"], ogeler)
        goruntu_al(hm, "menu.png")
        u.PostMessageW(tepsi, 0x001F, 0, 0)  # WM_CANCELMODE
        denetle("menü kapandı", ty.bekle(lambda: not menu(), 5, 0.05))

    u.PostMessageW(tepsi, 0x8001, 1, 0x0203)  # çift tık
    denetle("çift tık panel açar", ty.bekle(lambda: len(panel_pencereleri()) == 2, 20))

    ikinci = subprocess.run([str(EXE)], timeout=40)
    denetle("ikinci açılış hemen kapanır", ikinci.returncode == 0)
    denetle("ikinci açılış çalışanın panelini açar", ty.bekle(lambda: len(panel_pencereleri()) == 3, 20))
    exeler = [s for s in surecler.tablo().values() if s.ad == EXE.name]
    denetle("tek sunucu süreci", [s.pid for s in exeler] == [p.pid], exeler)

    u.PostMessageW(tepsi, 0x0111, 101, 0)  # Durdur
    denetle("Durdur: kasalar ve kapı durdu", ty.bekle(lambda: hepsi("kapali") and not kasa_surecleri(), 40))
    denetle("Durdur: panel ve simge sürüyor", p.poll() is None and u.IsWindow(t.HWND(tepsi))
            and surecler.dinleyen_pid(ka.al("kapi.yonetim_port")) == p.pid)

    for h in hedefler():
        y.baslat(h)
    denetle("kasalar yeniden başladı", ty.bekle(lambda: hepsi("calisiyor"), 60))
    u.PostMessageW(tepsi, 0x0111, 102, 0)  # Çıkış
    denetle("Çıkış: exe kapandı", ty.bekle(lambda: p.poll() is not None, 60), f"kod {p.poll()}")
    denetle("Çıkış: arkada kasa süreci yok", not kasa_surecleri(), kasa_surecleri() or "")

    # Port dolu: günlüğün yerini söyleyen hata kutusu
    with socket.socket() as s:
        s.bind(("127.0.0.1", ka.al("kapi.yonetim_port")))
        s.listen()
        p = subprocess.Popen([str(EXE)])
        kutu = lambda: next((h for h, v in pencereler().items() if v[0] == p.pid and v[1] == "#32770"), None)  # noqa: E731
        denetle("port dolu: hata kutusu", ty.bekle(kutu, 30))
        if kutu():
            metin = ctypes.create_unicode_buffer(1000)
            u.SendMessageW(u.GetDlgItem(kutu(), 0xFFFF), 0x000D, 1000, ctypes.addressof(metin))  # WM_GETTEXT
            denetle("kutu günlüğün yerini söylüyor", "yonetim_paneli.log" in metin.value and "Port" in metin.value)
            goruntu_al(kutu(), "hata.png")
            u.PostMessageW(kutu(), 0x0010, 0, 0)
        denetle("port dolu: exe kapandı", ty.bekle(lambda: p.poll() is not None, 20), f"kod {p.poll()}")
    gunluk = KOK / "ortak" / "Loglar" / "yonetim_paneli.log"
    icerik = gunluk.read_text(encoding="utf-8") if gunluk.is_file() else ""
    denetle("günlük yazıldı", "Yönetim paneli açıldı" in icerik and "Yönetim paneli sunucusu açılamadı" in icerik)
    denetle("günlükte giriş anahtarı/bilet yok", "bilet=" not in icerik and "anahtar=" not in icerik)
finally:
    for h in panel_pencereleri():
        u.PostMessageW(h, 0x0010, 0, 0)
    if p.poll() is None:
        p.kill()
    y.hepsini_durdur()
denetle("gerçek kasalara dokunulmadı", gercek <= gercek_surecler(), f"{len(gercek)} süreç")
print(f"{sum(sonuclar)}/{len(sonuclar)}  günlük ve geçici dosyalar: {KOK}")
sys.exit(0 if all(sonuclar) else 1)
