"""v0.22 yönetim paneli: kasaları/kapıyı penceresiz başlatma, doğrulanmış süreç ağacı durdurma, tek kopya, günlükler.

Gerçek süreç başlatan testler geçici kasalarla, 8790 üstü boş portlarda ve sahte claude ile çalışır; açtıklarını kapatır.
"""

import asyncio
import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from tavren.cekirdek import platform
from tavren.cekirdek.ayarlar import Ayarlar
from tavren.cekirdek.kasa import Kasa
from tavren.istemciler import cli
from tavren.istemciler.panel import http
from tavren.kapi import baslatici, gunluk, surecler
from tavren.kapi.ayarlar import KapiAyarlari
from tavren.kapi.kasa_yonetimi import KasaYonetimi, YonetimHatasi, kapi_imzasi, kasa_imzasi, kasa_kokleri_bul
from tavren.kapi.yonetim import Yonetim
from test_kapi import _cerezler, iste

BURASI = Path(__file__).parent
SAHTE_CLAUDE = BURASI / "sahte_claude.py"
SAHTE_KASA = BURASI / "sahte_kasa.py"
YASAK_PORTLAR = set(range(8765, 8772)) | {8780}


def kos(f):
    return asyncio.run(f())


def bos_port() -> int:
    """8790 üstünde boş bir port (canlı kasaların portlarına asla denk gelmez). Aynı anda birkaç deneme koşulacaksa
    her birine ayrı ASISTAN_TEST_PORT verilir; yoksa aynı portu seçebilirler."""
    baslangic = max(8790, int(os.environ.get("ASISTAN_TEST_PORT", 8790)))
    for p in range(baslangic, baslangic + 600):
        if p in YASAK_PORTLAR or p in _verilen:
            continue
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", p))
            except OSError:
                continue
        _verilen.add(p)
        return p
    raise RuntimeError("boş port yok")


_verilen: set[int] = set()


def bekle(kosul, sure=40.0, aralik=0.2):
    son = time.monotonic() + sure
    while time.monotonic() < son:
        if kosul():
            return True
        time.sleep(aralik)
    return kosul()


def sahte_claude_komutu(klasor: Path) -> str:
    """Kasanın claude_cli.komut ayarı için sahte claude sarmalayıcısı (gerçek abonelik harcanmaz)."""
    if platform.WINDOWS:
        d = klasor / "sahte_claude.cmd"
        d.write_text(f'@"{sys.executable}" "{SAHTE_CLAUDE}" %*\r\n', encoding="utf-8")
    else:
        d = klasor / "sahte_claude.sh"
        d.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{SAHTE_CLAUDE}" "$@"\n', encoding="utf-8")
        d.chmod(0o755)
    return str(d)


def kasa_kur(tmp_path: Path, ad: str, port: int) -> Kasa:
    k = Kasa.olustur(tmp_path / ad)
    a = Ayarlar(k)
    a.ayarla("panel.port", port)
    a.ayarla("claude_cli.komut", sahte_claude_komutu(tmp_path))
    return k


@pytest.fixture
def yonetim_ortami(tmp_path, monkeypatch):
    """Geçici yapılandırma + kapı klasörü; testten sonra bu düzenin başlattığı her şey durdurulur."""
    monkeypatch.setenv("ASISTAN_YAPILANDIRMA", str(tmp_path / "yap"))
    klasor = tmp_path / "yap" / "kapi"
    ka = KapiAyarlari(klasor)
    ka.ayarla("kapi.port", bos_port())
    ka.ayarla("kapi.yonetim_port", bos_port())
    y = KasaYonetimi(klasor, ka)
    yield y
    # yarıda kalan bir testin `kasa yeniden-baslat` yardımcısı hâlâ çalışıyorsa bitmesini bekle (sonradan kasa açmasın)
    bekle(lambda: not [s for s in surecler.tablo().values() if "_yardimci" in s.komut
                       and str(klasor).lower() in s.komut.lower()], 30)
    y.hepsini_durdur()
    # imzası bu testin geçici klasörünü içeren her süreç kapanmış olmalı
    kalan = [s for s in surecler.tablo().values() if str(tmp_path).lower() in s.komut.lower()
             and "pytest" not in s.komut and s.pid != os.getpid()]
    for s in kalan:
        surecler.agaci_durdur(s)


# ====================================================================== imzalar
def test_kasa_imzasi():
    kok = r"C:\Sunucu\Kasa_Asistan\Veyra" if platform.WINDOWS else "/srv/kasa/Veyra"
    if platform.WINDOWS:
        cmd = r'cmd  /k ""C:\Sunucu\Uygulamalar\Asistan\Kod\.venv\Scripts\asistan.exe" panel --kasa "C:\Sunucu\Kasa_Asistan\Veyra""'
        assert kasa_imzasi(cmd, kok)
        assert kasa_imzasi(r'"C:\x\python.exe" "C:\x\Scripts\asistan.exe" panel --kasa "C:\Sunucu\Kasa_Asistan\Veyra"', kok)
        assert kasa_imzasi(r'"C:\x\Scripts\veyra.exe"  panel --kasa C:\Sunucu\Kasa_Asistan\Veyra\ --port 8765', kok)
        assert kasa_imzasi(r"C:\x\python.exe -m tavren panel --kasa c:\sunucu\kasa_asistan\veyra", kok)  # büyük/küçük
        assert not kasa_imzasi(r"C:\x\python.exe -m tavren panel --kasa C:\Sunucu\Kasa_Asistan\Veyra2", kok)
        assert not kasa_imzasi(r"C:\x\python.exe -m tavren panel sifre --kasa C:\Sunucu\Kasa_Asistan\Veyra", kok)
        assert not kasa_imzasi(r"C:\x\python.exe -m tavren kasa yeniden-baslat --kasa C:\Sunucu\Kasa_Asistan\Veyra", kok)
        assert not kasa_imzasi(r"C:\x\python.exe sunucu.py panel --kasa C:\Sunucu\Kasa_Asistan\Veyra", kok)  # program?
        assert not kasa_imzasi(r"notepad.exe C:\Sunucu\Kasa_Asistan\Veyra\asistan panel.txt", kok)
    else:
        assert kasa_imzasi("/v/bin/python -m tavren panel --kasa /srv/kasa/Veyra", kok)
        assert not kasa_imzasi("/v/bin/python -m tavren panel --kasa /srv/kasa/Veyra2", kok)


def test_kapi_imzasi(tmp_path, monkeypatch):
    monkeypatch.setenv("ASISTAN_YAPILANDIRMA", str(tmp_path / "yap"))
    varsayilan = tmp_path / "yap" / "kapi"
    baska = tmp_path / "baska"
    assert kapi_imzasi("python -m tavren kapi", varsayilan)
    assert kapi_imzasi(f'"x\\asistan.exe" kapi --klasor "{baska}"', baska)
    assert not kapi_imzasi(f'"x\\asistan.exe" kapi --klasor "{baska}"', varsayilan)
    assert not kapi_imzasi("python -m tavren kapi", baska)  # klasörsüz = varsayılan klasör
    assert not kapi_imzasi("python -m tavren kapi yonetim", varsayilan)
    assert not kapi_imzasi("python -m tavren kapi hesap liste", varsayilan)
    # komut satırında "kapi" kelimesi geçen başka asistan komutları kapı sanılmaz
    assert not kapi_imzasi(r"python -m tavren yonetim baslat-kasa C:\K kapi", varsayilan)


def test_agac_pid_yeniden_kullanimi():
    S = surecler.Surec
    t = {1: S(1, 0, "kok", "", 100), 2: S(2, 1, "cocuk", "", 110), 3: S(3, 2, "torun", "", 120),
         4: S(4, 9, "yetim", "", 50),  # ebeveyni ölmüş
         5: S(5, 1, "eski", "", 90)}    # pid 1'den ÖNCE oluşmuş: pid 1 yeniden kullanılmış, alakasız
    assert [s.pid for s in surecler.agac(1, t)] == [1, 2, 3]
    assert [s.pid for s in surecler.ata_zinciri(3, t)] == [3, 2, 1]
    assert [s.pid for s in surecler.ata_zinciri(5, t)] == [5]  # "ebeveyn" sonradan oluşmuş → zincir kopar


# ====================================================================== günlükler
def test_doner_yazici_ve_son_satirlar(tmp_path):
    d = tmp_path / "g" / "k.log"
    y = gunluk.DonerYazici(d, azami=4096, yedek=2)
    for i in range(400):
        y.write(f"satır {i:04d} " + "x" * 40 + "\n")
    y.close()
    assert d.stat().st_size < 4096 + 200
    assert (d.with_name("k.log.1")).is_file() and (d.with_name("k.log.2")).is_file()
    assert not d.with_name("k.log.3").exists()
    son = gunluk.son_satirlar(d, 3)
    assert len(son) == 3 and son[-1].startswith("satır 0399")
    assert gunluk.son_satirlar(tmp_path / "yok.log") == []


def test_cikti_yonlendir_ortami_temizler(tmp_path, monkeypatch):
    d = tmp_path / "c.log"
    monkeypatch.setenv(gunluk.ORTAM_DOSYA, str(d))
    monkeypatch.setenv(gunluk.ORTAM_AZAMI, "5000")
    eski_out, eski_err = sys.stdout, sys.stderr
    try:
        y = gunluk.cikti_yonlendir()
        assert y is not None and sys.stdout is y and sys.stderr is y
        print("merhaba günlük")
        # çocuk süreçler devralmasın
        assert gunluk.ORTAM_DOSYA not in os.environ and gunluk.ORTAM_AZAMI not in os.environ
    finally:
        sys.stdout, sys.stderr = eski_out, eski_err
        y.close()
    assert "merhaba günlük" in d.read_text(encoding="utf-8")


def test_ham_gunluk_baslatmada_dondurulur(tmp_path):
    d = tmp_path / "h.log"
    d.write_bytes(b"x" * 5000)
    gunluk.ham_gunluk_ac(d, azami=4096).close()
    assert d.stat().st_size == 0 and d.with_name("h.log.1").stat().st_size == 5000


# ====================================================================== liste
def test_kasa_listesi(tmp_path, yonetim_ortami):
    y = yonetim_ortami
    p1, p2 = bos_port(), bos_port()
    a = kasa_kur(tmp_path, "A", p1)
    b = kasa_kur(tmp_path, "B", p2)
    y.kasa_ekle(str(a.kok), acilista=True)
    with pytest.raises(YonetimHatasi, match="zaten listede"):
        y.kasa_ekle(str(a.kok))
    with pytest.raises(YonetimHatasi, match="zaten kullanılıyor"):
        y.kasa_ekle(str(b.kok), port=p1)  # A'nın portu
    with pytest.raises(YonetimHatasi, match="zaten kullanılıyor"):
        y.kasa_ekle(str(b.kok), port=int(y.ayarlar.al("kapi.port")))
    with pytest.raises(YonetimHatasi, match="1024"):
        y.kasa_ekle(str(b.kok), port=80)
    y.kasa_ekle(str(b.kok))
    y.kasa_guncelle(str(b.kok), port=bos_port(), acilista=True)
    v = y.liste()
    assert [k["acilista"] for k in v["kasalar"]] == [True, True] and v["kasalar"][1]["port"]
    h = y.kasa_hedefi(str(b.kok))
    assert h.arguman[-2] == "--port" and h.port == v["kasalar"][1]["port"]
    y.kasa_guncelle(str(b.kok), port=None)
    assert y.kasa_hedefi(str(b.kok)).port == p2
    y.kapi_acilista(True)
    assert y.liste()["kapi"]["acilista"] is True
    y.kasa_cikar(str(b.kok))
    assert len(y.liste()["kasalar"]) == 1
    with pytest.raises(Exception):
        y.kasa_ekle(str(tmp_path / "kasa_degil"))
    d = y.tum_durum()
    assert d["kasalar"][0]["durum"] == "kapali" and d["kapi"]["durum"] == "kapali"
    # bu açılışta başlatılmış ama kendiliğinden kapanmış süreç → "hata"; bilgisayar açılmadan önceki kayıt → "kapalı"
    h = y.kasa_hedefi(str(a.kok))
    y._kayit_yaz(h.anahtar, {"pid": 999999, "olusturma": 1, "zaman": time.time()})
    assert y.durum(h)["durum"] == "hata" and "Beklenmedik" in y.durum(h)["mesaj"]
    y._kayit_yaz(h.anahtar, {"pid": 999999, "olusturma": 1, "zaman": 1.0})
    assert y.durum(h)["durum"] == "kapali"


# ====================================================================== gerçek süreçler
def _gorunur_pencereler() -> dict[int, tuple[int, str]]:
    """Windows: tüm görünür üst düzey pencereler → (pid, sınıf)."""
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    sonuc = {}

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(h, _):
        if u.IsWindowVisible(h):
            pid = wintypes.DWORD()
            u.GetWindowThreadProcessId(h, ctypes.byref(pid))
            n = ctypes.create_unicode_buffer(256)
            u.GetClassNameW(h, n, 256)
            sonuc[int(h)] = (pid.value, n.value)
        return True
    u.EnumWindows(cb, 0)
    return sonuc


def test_baslat_durdur_penceresiz_ve_gunluk(tmp_path, yonetim_ortami):
    y = yonetim_ortami
    k = kasa_kur(tmp_path, "Gercek", bos_port())
    y.kasa_ekle(str(k.kok))
    h = y.kasa_hedefi(str(k.kok))
    once = _gorunur_pencereler() if platform.WINDOWS else {}
    s = y.baslat(h)
    assert s["durum"] in ("basliyor", "calisiyor")
    assert y.dinlemeyi_bekle(h, 60), y.son_satirlar(h)
    d = y.durum(h)
    assert d["durum"] == "calisiyor" and d["bizim"] and not d["pencereli"]
    # ikinci kopya açılmaz
    assert "Zaten" in y.baslat(h)["not"]
    t = surecler.tablo()
    agac = [x for p in d["pidler"] for x in surecler.agac(p, t)]
    # panel claude sürecini (sahte) ısıtır; onun alt süreçleri de ağaçta olmalı
    bekle(lambda: any("sahte_claude" in x.komut for p in d["pidler"] for x in surecler.agac(p, surecler.tablo())), 20)
    if platform.WINDOWS:
        time.sleep(1.0)
        sonra = _gorunur_pencereler()
        agac_pid = {x.pid for p in d["pidler"] for x in surecler.agac(p, surecler.tablo())}
        yeni = {hw: v for hw, v in sonra.items() if hw not in once}
        assert not [v for v in yeni.values() if v[0] in agac_pid], yeni
        # konsol sınıfında yeni görünür pencere de olmamalı (Windows Terminal'e devredilen konsol dahil)
        assert not [v for v in yeni.values() if v[1] in ("ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS")], yeni
    satirlar = y.son_satirlar(h)
    assert any("paneli" in s for s in satirlar["cikti"]), satirlar
    # durdur: ağacın tamamı kapanır
    s = y.durdur(h)
    assert s["durum"] == "kapali", s
    assert bekle(lambda: not any(surecler.canli_mi(x.pid, x.olusturma) for x in agac), 10)
    assert y.durum(h)["durum"] == "kapali"


def test_alakasiz_port_sahibine_dokunulmaz(tmp_path, yonetim_ortami):
    y = yonetim_ortami
    port = bos_port()
    k = kasa_kur(tmp_path, "Carpisan", port)
    y.kasa_ekle(str(k.kok))
    # portu tutan alakasız program (komut satırında kasa imzası yok)
    yabanci = subprocess.Popen([sys.executable, "-c", f"import socket,time;s=socket.socket();s.bind(('127.0.0.1',{port}));"
                                "s.listen();time.sleep(120)"], **platform.pencere_yok())
    try:
        assert bekle(lambda: surecler.dinleyen_pid(port) is not None, 10)
        h = y.kasa_hedefi(str(k.kok))
        d = y.durum(h)
        assert d["durum"] == "hata" and "başka bir programda" in d["mesaj"]
        s = y.durdur(h)
        assert "dokunulmadı" in s["not"]
        assert yabanci.poll() is None  # hâlâ yaşıyor
        with pytest.raises(YonetimHatasi, match="başka bir programda"):
            y.baslat(h)
    finally:
        yabanci.kill()
        yabanci.wait()


def test_disaridan_acilmis_kasayi_tanir_ve_devralir(tmp_path, yonetim_ortami):
    """Eski düzen: kasa panel dışında (cmd penceresi gibi) açılmış. Tanınır, durdurulur, penceresiz yeniden açılır."""
    y = yonetim_ortami
    port = bos_port()
    k = kasa_kur(tmp_path, "Disari", port)
    dis = subprocess.Popen([sys.executable, "-m", "tavren", "panel", "--kasa", str(k.kok)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                           **platform.pencere_yok())
    try:
        assert bekle(lambda: surecler.dinleyen_pid(port) is not None, 60)
        # listede değilken "bulunanlar"da görünür
        assert any(Path(v) == k.kok.resolve() for v in kasa_kokleri_bul(surecler.tablo()).values())
        y.kasa_ekle(str(k.kok))
        h = y.kasa_hedefi(str(k.kok))
        d = y.durum(h)
        assert d["durum"] == "calisiyor" and not d["bizim"] and dis.pid in d["pidler"]
        s = y.yeniden_baslat(h)
        assert bekle(lambda: dis.poll() is not None, 10)  # eski süreç ağacıyla kapandı
        assert y.dinlemeyi_bekle(h, 60)
        d = y.durum(h)
        assert d["bizim"] and dis.pid not in d["pidler"], (s, d)
    finally:
        if dis.poll() is None:
            dis.kill()


def test_kasa_kendini_yeniden_baslatir(tmp_path, yonetim_ortami):
    """Asistan kendi kasasının içinden `asistan kasa yeniden-baslat` çalıştırır: yardımcı eski ağaçla ölmez, eski
    kasa (sahte) durdurulur, yerine gerçek kasa penceresiz açılır."""
    y = yonetim_ortami
    port = bos_port()
    k = kasa_kur(tmp_path, "Kendi", port)
    y.kasa_ekle(str(k.kok))
    komut_dosyasi = tmp_path / "komut.json"
    komut_dosyasi.write_text(json.dumps([sys.executable, "-m", "tavren", "kasa", "yeniden-baslat", "--kasa",
                                         str(k.kok), "--bekle", "0.5", "--klasor", str(y.klasor)]), encoding="utf-8")
    eski = subprocess.Popen([sys.executable, str(SAHTE_KASA), str(port), str(komut_dosyasi), "asistan", "panel",
                             "--kasa", str(k.kok)], stdin=subprocess.DEVNULL, **platform.pencere_yok())
    try:
        assert bekle(lambda: (komut_dosyasi.with_name("komut.json.cikti")).is_file(), 30)
        cikti = komut_dosyasi.with_name("komut.json.cikti").read_text(encoding="utf-8")
        assert cikti.startswith("0") and "yeniden başlatılacak" in cikti, cikti
        assert bekle(lambda: eski.poll() is not None, 30), "eski kasa durdurulmadı"
        h = y.kasa_hedefi(str(k.kok))
        assert y.dinlemeyi_bekle(h, 60), (y.son_satirlar(h), (y.klasor / "gunlukler" / "yeniden_baslat.log").read_text(
            encoding="utf-8", errors="replace"))
        d = y.durum(h)
        assert d["bizim"] and eski.pid not in d["pidler"]
        log_dosyasi = y.klasor / "gunlukler" / "yeniden_baslat.log"
        # yardımcı satırını kasanın açıldığını kendisi de gördükten sonra yazar
        oku = lambda: log_dosyasi.read_text(encoding="utf-8", errors="replace")  # noqa: E731
        assert bekle(lambda: "yeniden başladı" in oku(), 30), oku()
    finally:
        if eski.poll() is None:
            eski.kill()


def test_kendi_atasini_durdurmaz(tmp_path, yonetim_ortami, monkeypatch):
    y = yonetim_ortami
    k = kasa_kur(tmp_path, "Ata", bos_port())
    h = y.kasa_hedefi(str(k.kok))
    ben = surecler.tablo()[os.getpid()]
    sahte = surecler.Surec(ben.pid, ben.ppid, ben.ad, f"python -m tavren panel --kasa {k.kok}", ben.olusturma)
    monkeypatch.setattr(surecler, "tablo", lambda: {ben.pid: sahte})
    monkeypatch.setattr(surecler, "dinleyenler", lambda: {h.port: ben.pid})
    with pytest.raises(YonetimHatasi, match="atası"):
        y.durdur(h)


# ====================================================================== tek kopya + başlangıç
def test_tek_kopya(tmp_path):
    a, b = baslatici.TekKopya(tmp_path), baslatici.TekKopya(tmp_path)
    assert a.al()
    a.bilgi_yaz({"pid": 1, "port": 1234, "denetim": "x"})
    assert not b.al()
    assert baslatici.calisan_kopya(tmp_path) == {"pid": 1, "port": 1234, "denetim": "x"}
    a.birak()
    assert baslatici.calisan_kopya(tmp_path) is None
    assert b.al()
    b.birak()


def test_baslangic_kisayolu(tmp_path, monkeypatch):
    monkeypatch.setenv("ASISTAN_BASLANGIC_KLASORU", str(tmp_path / "Baslangic"))
    assert baslatici.baslangic_durumu()["acik"] is False
    d = baslatici.baslangic_ac(tmp_path / "kapi klasoru")
    assert d["acik"] and Path(d["dosya"]).parent == tmp_path / "Baslangic"
    program, arguman = baslatici.baslangic_komutu(tmp_path / "kapi klasoru")
    if platform.WINDOWS:
        assert program.lower().endswith("pythonw.exe") and "--tarayicisiz" in arguman
        s = baslatici._powershell("(New-Object -ComObject WScript.Shell).CreateShortcut($env:A_DOSYA).IconLocation",
                                  {"A_DOSYA": d["dosya"]})
        assert s.stdout.strip().endswith("asistan.ico,0"), s.stdout + s.stderr
    assert baslatici.baslangic_kapat()["acik"] is False


def _kisayol(dosya, hedef=None, arguman=""):
    """Geçici klasördeki .lnk: `hedef` verilirse yazar; (hedef, argüman, açıklama) döndürür."""
    betik = "[Console]::OutputEncoding=[Text.Encoding]::UTF8;$k=(New-Object -ComObject WScript.Shell).CreateShortcut($env:A_DOSYA);"
    if hedef:
        betik += "$k.TargetPath=$env:A_HEDEF;$k.Arguments=$env:A_ARG;$k.Description='eski';$k.Save();"
    betik += "$k.TargetPath;$k.Arguments;$k.Description"
    s = baslatici._powershell(betik, {"A_DOSYA": str(dosya), "A_HEDEF": str(hedef or ""), "A_ARG": arguman})
    assert s.returncode == 0, s.stderr
    return tuple(s.stdout.splitlines())


@pytest.mark.skipif(not platform.WINDOWS, reason="kısayol yalnızca Windows'ta")
def test_eski_adli_baslangic_kisayolu_tasinir(tmp_path, monkeypatch):
    klasor = tmp_path / "Baslangic"
    klasor.mkdir()
    monkeypatch.setenv("ASISTAN_BASLANGIC_KLASORU", str(klasor))
    eski, yeni = klasor / "Asistan Yonetim.lnk", klasor / "Tavren Yonetim.lnk"
    eski_exe = tmp_path / "Builds" / "Asistan Paneli" / "Asistan Paneli.exe"
    yeni_exe = tmp_path / "Builds" / "Tavren Paneli" / "Tavren Paneli.exe"
    eski_exe.parent.mkdir(parents=True)
    eski_exe.touch()

    baslatici.baslangic_tasi()                              # kısayol yokken bir şey oluşmaz
    assert list(klasor.iterdir()) == []

    _kisayol(eski, eski_exe, "--tarayicisiz")
    assert baslatici.baslangic_durumu() == {"acik": True, "dosya": str(eski)}
    baslatici.baslangic_tasi()                              # yeni exe derlenmemiş: hedef aynı kalır
    assert not eski.exists() and baslatici.baslangic_durumu() == {"acik": True, "dosya": str(yeni)}
    hedef, arguman, aciklama = _kisayol(yeni)
    assert Path(hedef).resolve() == eski_exe.resolve()
    assert (arguman, aciklama) == ("--tarayicisiz", baslatici.KISAYOL_ACIKLAMASI)

    yeni_exe.parent.mkdir(parents=True)                     # sonradan derlendi, yeni exe açıldı
    yeni_exe.touch()
    monkeypatch.setattr(platform, "DONMUS", True)
    baslatici.baslangic_tasi()
    hedef, arguman, _ = _kisayol(yeni)
    assert Path(hedef).resolve() == yeni_exe.resolve() and arguman == "--tarayicisiz"

    _kisayol(eski, eski_exe)                                # ikisi birden: eskisi silinir, yenisi kalır
    baslatici.baslangic_tasi()
    assert [d.name for d in klasor.iterdir()] == [yeni.name]
    assert Path(_kisayol(yeni)[0]).resolve() == yeni_exe.resolve()


@pytest.mark.skipif(not platform.WINDOWS, reason="kısayol yalnızca Windows'ta")
def test_baslangic_ac_kapat_eski_kisayolu_kaldirir(tmp_path, monkeypatch):
    klasor = tmp_path / "Baslangic"
    klasor.mkdir()
    monkeypatch.setenv("ASISTAN_BASLANGIC_KLASORU", str(klasor))
    eski = klasor / "Asistan Yonetim.lnk"
    eski.touch()
    d = baslatici.baslangic_ac(tmp_path / "kapi")
    assert d["acik"] and [x.name for x in klasor.iterdir()] == ["Tavren Yonetim.lnk"]
    eski.touch()
    assert baslatici.baslangic_kapat()["acik"] is False
    assert list(klasor.iterdir()) == []


# ====================================================================== yönetim paneli HTTP
def test_yonetim_paneli_kasalar_ve_denetim(tmp_path, yonetim_ortami, monkeypatch):
    acilan = []
    import webbrowser
    monkeypatch.setattr(webbrowser, "open", lambda url, *a, **k: acilan.append(url) or True)
    monkeypatch.setenv("ASISTAN_BASLANGIC_KLASORU", str(tmp_path / "Baslangic"))
    y_kasa = yonetim_ortami
    k = kasa_kur(tmp_path, "Panelden", bos_port())

    async def senaryo():
        y = Yonetim(y_kasa.klasor, 0, y_kasa.ayarlar, kasalar=y_kasa)
        y.denetim_anahtari = "denetim-123"
        sunucu = await http.baslat("127.0.0.1", 0, y.isle)
        y.port = port = sunucu.sockets[0].getsockname()[1]
        try:
            # tek kullanımlık bilet
            bilet = y.bilet_uret()
            d, hl, _ = await iste(port, "GET", f"/?bilet={bilet}")
            assert d == 303
            cerez = "kapi_yonetim=" + _cerezler(hl)["kapi_yonetim"]
            d, _, _ = await iste(port, "GET", f"/?bilet={bilet}")
            assert d == 403  # ikinci kez kullanılamaz
            d, _, _ = await iste(port, "GET", "/?bilet=uydurma")
            assert d == 403
            d, _, g = await iste(port, "GET", "/", basliklar={"Cookie": cerez})
            assert d == 200 and "Yönetim paneli" in g.decode() and "Kısıtlama paneli" not in g.decode()
            assert '<link rel="icon" type="image/png" sizes="192x192" href="/ikon-192.png' in g.decode()
            d, hl, g = await iste(port, "GET", "/ikon-192.png?v=2", basliklar={"Cookie": cerez})
            assert d == 200 and g.startswith(b"\x89PNG") and "image/png" in str(hl)
            ok = {"Cookie": cerez, "X-Yonetim": y.csrf}
            # denetim ucu: anahtarsız/yanlış 403, çerez yetmez; ağdan/vekilden zaten 403
            d, _, _ = await iste(port, "POST", "/_denetim/ac", {}, ok)
            assert d == 403
            d, _, _ = await iste(port, "POST", "/_denetim/ac", {}, {"X-Yonetim-Denetim": "yanlis"})
            assert d == 403
            d, _, _ = await iste(port, "POST", "/_denetim/ac", {}, {"X-Yonetim-Denetim": "denetim-123",
                                                                   "X-Forwarded-For": "1.2.3.4"})
            assert d == 403
            d, _, _ = await iste(port, "POST", "/_denetim/ac", {}, {"X-Yonetim-Denetim": "denetim-123",
                                                                   "Host": "kotu.example"})
            assert d == 403
            d, _, _ = await iste(port, "POST", "/_denetim/ac", {}, {"X-Yonetim-Denetim": "denetim-123"})
            assert d == 200 and acilan and "bilet=" in acilan[-1] and "anahtar=" not in acilan[-1]
            # Kasalar: CSRF'siz değişiklik yok
            d, _, _ = await iste(port, "POST", "/api/kasalar", {"kok": str(k.kok)}, {"Cookie": cerez})
            assert d == 403
            d, _, g = await iste(port, "POST", "/api/kasalar", {"kok": str(k.kok), "acilista": True}, ok)
            assert d == 200, g
            d, _, g = await iste(port, "POST", "/api/kasalar", {"kok": str(k.kok)}, ok)
            assert d == 400 and "zaten" in g["hata"]
            d, _, g = await iste(port, "GET", "/api/kasalar", basliklar={"Cookie": cerez})
            assert d == 200 and g["kasalar"][0]["durum"] == "kapali" and g["kasalar"][0]["acilista"] is True
            assert g["kapi"]["anahtar"] == "kapi" and g["baslangic"]["acik"] is False
            assert g["kasalar"][0]["hesaplar"] == []
            y.hesaplar.ekle("misafir", "dogru-parola-123", str(k.kok), False, 9399)  # kasaya başka porttan bağlı
            d, _, g = await iste(port, "GET", "/api/kasalar", basliklar={"Cookie": cerez})
            assert [(h["ad"], h["port"]) for h in g["kasalar"][0]["hesaplar"]] == [("misafir", 9399)]
            d, _, g = await iste(port, "POST", "/api/kasalar/port-esitle", {"kok": str(k.kok)}, ok)
            assert d == 200 and y.hesaplar.liste()[0]["port"] == Ayarlar(k).al("panel.port")
            d, _, g = await iste(port, "POST", "/api/kasalar/islem", {"hedef": str(k.kok), "islem": "uydur"}, ok)
            assert d == 400
            d, _, g = await iste(port, "POST", "/api/kasalar/gunluk", {"hedef": "kapi"}, ok)
            assert d == 200 and "cikti" in g
            d, _, g = await iste(port, "POST", "/api/kasalar/guncelle", {"kok": str(k.kok), "acilista": False}, ok)
            assert d == 200 and g["kasa"]["acilista"] is False
            d, _, g = await iste(port, "POST", "/api/kapi/acilista", {"acik": True}, ok)
            assert d == 200 and y_kasa.liste()["kapi"]["acilista"] is True
            d, _, g = await iste(port, "POST", "/api/baslangic", {"acik": True}, ok)
            assert d == 200 and g["acik"] and (tmp_path / "Baslangic").is_dir()
            d, _, g = await iste(port, "POST", "/api/baslangic", {"acik": False}, ok)
            assert d == 200 and not g["acik"]
            d, _, g = await iste(port, "POST", "/api/kasalar/cikar", {"kok": str(k.kok)}, ok)
            assert d == 200 and y_kasa.liste()["kasalar"] == []
            assert y.hesaplar.liste() == [] and k.kok.is_dir()  # hesabı da silinir, klasör kalır
            # paneli kapat
            d, _, g = await iste(port, "POST", "/api/kapat", {"hepsi": False}, ok)
            assert d == 200
            await asyncio.wait_for(y.kapanis.wait(), 5)
        finally:
            sunucu.close()

    kos(senaryo)


def test_ikinci_baslatma_tarayiciyi_yeniden_acar(tmp_path, monkeypatch):
    """`asistan yonetim baslat` ikinci kez: yeni kopya açılmaz, çalışan kopya tarayıcıyı biletle açar."""
    monkeypatch.setenv("ASISTAN_YAPILANDIRMA", str(tmp_path / "yap"))
    klasor = tmp_path / "yap" / "kapi"
    KapiAyarlari(klasor).ayarla("kapi.yonetim_port", bos_port())
    acilan = []
    import webbrowser
    monkeypatch.setattr(webbrowser, "open", lambda url, *a, **k: acilan.append(url) or True)
    from tavren.kapi.yonetim import calistir
    kilit = baslatici.TekKopya(klasor)
    assert kilit.al()
    kutu: list = []
    mesajlar: list = []
    hazir = threading.Event()
    hata: list = []

    def calis():
        async def ana():
            olay = asyncio.Event()
            gorev = asyncio.create_task(calistir(klasor, None, olay, bilgi=mesajlar.append, tarayici=False,
                                                 kilit=kilit, yonetim_kutusu=kutu))
            await olay.wait()
            hazir.set()
            await gorev
        try:
            asyncio.run(ana())
        except Exception as e:  # pragma: no cover
            hata.append(e)
            hazir.set()

    t = threading.Thread(target=calis, daemon=True)
    t.start()
    assert hazir.wait(15) and not hata
    try:
        assert cli.main(["yonetim", "baslat", "--klasor", str(klasor)]) == 0
        assert len(acilan) == 1 and "bilet=" in acilan[0]
        # terminal yokken (penceresiz) giriş anahtarı hiçbir çıktıya/günlüğe yazılmaz
        assert mesajlar and not any("anahtar=" in m or kutu[0].giris_anahtari in m for m in mesajlar)
        assert cli.main(["yonetim", "kapat", "--klasor", str(klasor)]) == 0
        t.join(10)
        assert not t.is_alive()
    finally:
        kilit.birak()
        if kutu and t.is_alive():
            kutu[0].kapanis.set()


def test_eski_kapi_yonetim_komutu_hala_var():
    a = cli._ayristirici().parse_args(["kapi", "yonetim", "--tarayicisiz", "--port", "8799"])
    assert a.fn is cli._kapi_yonetim and a.tarayicisiz and a.port == 8799
    a = cli._ayristirici().parse_args(["yonetim"])
    assert a.fn is cli._yonetim_baslat
    a = cli._ayristirici().parse_args(["kasa", "yeniden-baslat", "--kasa", "x"])
    assert a.fn is cli._kasa_yeniden_baslat


@pytest.mark.skipif(not platform.WINDOWS, reason="Windows'a özgü konsol davranışı")
def test_pencere_yok_torunlara_gecer(tmp_path):
    """Başlatıcı (pythonw, konsolsuz) → konsol Python + CREATE_NO_WINDOW → bayraksız torun (claude.exe → MCP sunucusu,
    PowerShell komutu gibi): hiçbirinde konsol penceresi yok, torun görünmez konsolu devralır."""
    betik = tmp_path / "zincir.py"
    sonuc = tmp_path / "sonuc.txt"
    betik.write_text(ZINCIR_BETIGI, encoding="utf-8")
    pythonw = platform.penceresiz_python()
    if not pythonw.lower().endswith("pythonw.exe"):
        pytest.skip("pythonw.exe yok")
    subprocess.run([pythonw, str(betik), "ust", str(sonuc), str(BURASI.parent)], timeout=60)
    ust, cocuk, torun, torun_konsol = sonuc.read_text().split()
    assert (ust, cocuk, torun, torun_konsol) == ("0", "0", "0", "1")


ZINCIR_BETIGI = r"""import ctypes, subprocess, sys
k = ctypes.windll.kernel32
rol = sys.argv[1]
if rol == "ust":
    sys.path.insert(0, sys.argv[3])
    from tavren.cekirdek import platform as pf
    r = subprocess.run([pf.konsol_python(), sys.argv[0], "cocuk"], capture_output=True, text=True, **pf.pencere_yok())
    open(sys.argv[2], "w").write(f"{k.GetConsoleWindow()} {r.stdout.strip()}")
elif rol == "cocuk":
    r = subprocess.run([sys.executable, sys.argv[0], "torun"], capture_output=True, text=True)
    print(k.GetConsoleWindow(), r.stdout.strip())
else:
    print(k.GetConsoleWindow(), int(k.GetConsoleCP() != 0))
"""
