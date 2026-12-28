"""Tepsili yönetim paneli: menü komutları, uygulama penceresi, tek kopya, Durdur/Çıkış. Derlenmiş exe'nin
kendisi `e2e_tepsi.py` ile denenir."""

import asyncio
import sys
import threading
from pathlib import Path

import pytest

from tavren.cekirdek import platform
from tavren.kapi import baslatici, surecler, tepsi
from test_yonetim import bekle, kasa_kur, bos_port, yonetim_ortami  # noqa: F401 (fixture)

pytestmark = pytest.mark.skipif(not platform.WINDOWS, reason="tepsi yalnızca Windows'ta")


def _gonder(t, mesaj, w=0, l=0):
    t._u.PostMessageW(t.hwnd, mesaj, w, l)


def test_menu_komutlari_ve_cift_tik():
    gelen = []
    t = tepsi.Tepsi("deneme", [("A", lambda: gelen.append("A")), ("B", lambda: 1 / 0), ("C", lambda: gelen.append("C"))])
    try:
        assert t.hwnd
        _gonder(t, t.GERI, 1, 0x0203)     # çift tık = ilk öğe
        _gonder(t, 0x0111, t.ILK + 1)     # hata atan komut döngüyü bozmaz
        _gonder(t, 0x0111, t.ILK + 2)
        _gonder(t, 0x0111, t.ILK + 9)     # bilinmeyen kimlik yok sayılır
        assert bekle(lambda: gelen == ["A", "C"], 5, 0.05)
    finally:
        t.kapat()
    assert not t._is.is_alive()


@pytest.mark.parametrize("kurulu, beklenen", [({"msedge.exe", "chrome.exe"}, "msedge.exe"),
                                               ({"chrome.exe"}, "chrome.exe"), (set(), None)])
def test_pencere_ac_sirasi(monkeypatch, kurulu, beklenen):
    acilan, tarayici = [], []
    monkeypatch.setattr(tepsi, "_program_yolu", lambda e: e if e in kurulu else None)
    monkeypatch.setattr(tepsi.subprocess, "Popen", lambda k, **kw: acilan.append(k))
    monkeypatch.setattr("webbrowser.open", tarayici.append)
    tepsi.pencere_ac("http://127.0.0.1:1/")
    assert acilan == ([[beklenen, "--app=http://127.0.0.1:1/"]] if beklenen else [])
    assert tarayici == ([] if beklenen else ["http://127.0.0.1:1/"])


def test_kasalari_durdur_yeniden_dener_ve_kalani_soyler(monkeypatch):
    class Sahte:
        def __init__(self, *sonuclar):
            self.sonuclar = list(sonuclar)

        def hepsini_durdur(self):
            return self.sonuclar.pop(0)

    async def uyuma(_):
        pass
    monkeypatch.setattr(tepsi.asyncio, "sleep", uyuma)
    durdu = {"ad": "K", "pidler": [], "not": "Durduruldu."}
    surer = {"ad": "K", "pidler": [5], "not": "Durduruldu."}
    hata = {"anahtar": "k2", "durum": "hata", "mesaj": "olmadı"}
    assert asyncio.run(tepsi.kasalari_durdur(Sahte([surer], [durdu]))) == []
    assert asyncio.run(tepsi.kasalari_durdur(Sahte([hata], [hata], [hata]))) == ["k2"]


def test_exe_icinde_python_ve_oturum_acilisi(monkeypatch, tmp_path):
    exe = tmp_path / "Builds" / "Tavren Paneli" / "Tavren Paneli.exe"
    monkeypatch.setattr(platform, "DONMUS", True)
    monkeypatch.setattr(sys, "executable", str(exe))
    monkeypatch.delenv("ASISTAN_PYTHON", raising=False)
    with pytest.raises(FileNotFoundError):
        platform.konsol_python()
    py = tmp_path / "Kod" / ".venv" / "Scripts" / "python.exe"
    py.parent.mkdir(parents=True)
    py.touch()
    assert Path(platform.konsol_python()) == py.resolve()
    assert baslatici.baslangic_komutu(tmp_path) == (str(exe), ["--tarayicisiz", "--klasor", str(tmp_path.resolve())])


def test_panel_tepsi_tek_kopya_durdur_cikis(yonetim_ortami, tmp_path, monkeypatch):  # noqa: F811
    """Gerçek sunucu + tepsi + geçici kasa: ikinci açılış çalışanın panelini açar, Durdur paneli bırakır, Çıkış kapatır."""
    y = yonetim_ortami
    k = kasa_kur(tmp_path, "Kasa", bos_port())
    y.kasa_ekle(str(k.kok), None, True)
    h = y.kasa_hedefi(str(k.kok))
    acilan, simgeler, asil = [], [], tepsi.Tepsi
    monkeypatch.setattr(tepsi, "pencere_ac", acilan.append)
    monkeypatch.setattr(tepsi, "Tepsi", lambda *a: simgeler.append(asil(*a)) or simgeler[-1])
    kilit = tepsi.kilidi_al_ya_da_ac(y.klasor)
    assert kilit is not None
    ana = threading.Thread(target=lambda: asyncio.run(tepsi.calistir(y.klasor, None, kilit)))
    ana.start()
    try:
        assert bekle(lambda: len(acilan) == 1) and "?bilet=" in acilan[0]
        assert bekle(lambda: y.durum(h)["durum"] == "calisiyor")
        assert tepsi.kilidi_al_ya_da_ac(y.klasor) is None       # ikinci açılış
        assert len(acilan) == 2
        t = simgeler[0]
        _gonder(t, 0x0111, t.ILK)                                # Paneli uygulama olarak aç
        assert bekle(lambda: len(acilan) == 3, 10)
        _gonder(t, 0x0111, t.ILK + 1)                            # Durdur
        assert bekle(lambda: y.durum(h)["durum"] == "kapali")
        assert ana.is_alive() and baslatici.calisan_kopya(y.klasor)
        y.baslat(h)
        assert bekle(lambda: y.durum(h)["durum"] == "calisiyor")
    finally:
        _gonder(simgeler[0], 0x0111, simgeler[0].ILK + 2)        # Çıkış
        ana.join(40)
        kilit.birak()
    assert not ana.is_alive()
    assert y.durum(h)["pidler"] == []
    assert not [s for s in surecler.tablo().values() if str(k.kok).lower() in s.komut.lower()]


def test_kilitli_ama_cevapsiz_kopya_hata_verir(tmp_path):
    k = baslatici.TekKopya(tmp_path)
    assert k.al()
    try:
        with pytest.raises(RuntimeError):
            tepsi.kilidi_al_ya_da_ac(tmp_path, sure=0.1)
        assert tepsi.kilidi_al_ya_da_ac(tmp_path, pencere=False) is None
    finally:
        k.birak()


def test_sohbet_penceresi_ve_ikinci_acilis(yonetim_ortami, tmp_path, monkeypatch):  # noqa: F811
    """`--sohbet`: kasanın paneli (yönetim paneli değil) açılır; ikinci açılış yeni sunucu başlatmaz."""
    y = yonetim_ortami
    k = kasa_kur(tmp_path, "Kasa", bos_port())
    y.kasa_ekle(str(k.kok), None, False)  # açılışta işaretli değil: sohbet yine de başlatır
    h = y.kasa_hedefi(str(k.kok))
    acilan, simgeler, asil = [], [], tepsi.Tepsi
    monkeypatch.setattr(tepsi, "pencere_ac", acilan.append)
    monkeypatch.setattr(tepsi, "Tepsi", lambda *a: simgeler.append(asil(*a)) or simgeler[-1])
    kilit = tepsi.kilidi_al_ya_da_ac(y.klasor)
    ana = threading.Thread(target=lambda: asyncio.run(tepsi.calistir(y.klasor, None, kilit, sohbet=True)))
    ana.start()
    sohbet_adresi = f"http://localhost:{h.port}/?bilet="
    try:
        assert bekle(lambda: len(acilan) == 1) and acilan[0].startswith(sohbet_adresi)
        pidler = y.durum(h)["pidler"]
        assert tepsi.kilidi_al_ya_da_ac(y.klasor, sohbet=True) is None
        assert len(acilan) == 2 and acilan[1].startswith(sohbet_adresi) and acilan[1] != acilan[0]
        assert y.durum(h)["pidler"] == pidler
        t = simgeler[0]
        _gonder(t, 0x0111, t.ILK + 1)                            # Paneli uygulama olarak aç
        assert bekle(lambda: len(acilan) == 3, 10) and acilan[2].startswith("http://127.0.0.1:")
    finally:
        _gonder(simgeler[0], 0x0111, simgeler[0].ILK + 3)        # Çıkış
        ana.join(40)
        kilit.birak()
    assert not ana.is_alive() and y.durum(h)["pidler"] == []
