"""Yönetim panelinin yeni akışları: yeni kasa, var olan kasayı ekleme, tek hesap, ortak port, listeden
kaldırma, ayarların tek seferde kaydı. Süreç başlatan testler geçici kasa, boş port ve sahte claude kullanır."""

import asyncio
import json
import os
import socket
from contextlib import asynccontextmanager
from pathlib import Path

import pytest

from tavren.cekirdek import yapilandirma
from tavren.cekirdek.ayarlar import Ayarlar
from tavren.cekirdek.kasa import Kasa
from tavren.istemciler.panel import http
from tavren.kapi.ayarlar import KapiAyarlari
from tavren.kapi.hesaplar import kasa_anahtari
from tavren.kapi.yonetim import Yonetim
from test_kapi import iste
from test_yonetim import bos_port, kasa_kur, yonetim_ortami  # noqa: F401  (fixture)

PAROLA = "uzun-parola-123"


@pytest.fixture(autouse=True)
def _baslangic(tmp_path, monkeypatch):
    monkeypatch.setenv("ASISTAN_BASLANGIC_KLASORU", str(tmp_path / "Baslangic"))
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).parents[1]))  # kasa süreçleri de bu kodu çalıştırsın


@asynccontextmanager
async def panel(ortam):
    y = Yonetim(ortam.klasor, 0, ortam.ayarlar, giris_anahtari="a", kasalar=ortam)
    sunucu = await http.baslat("127.0.0.1", 0, y.isle)
    y.port = sunucu.sockets[0].getsockname()[1]

    async def api(yol, govde=None, kod=200):
        d, _, g = await iste(y.port, "GET" if govde is None else "POST", yol, govde or (b"" if govde is None else {}),
                             {"Cookie": "kapi_yonetim=a", "X-Yonetim": y.csrf})
        assert d == kod, (yol, d, g)
        return g
    try:
        yield y, api
    finally:
        sunucu.close()


def test_yeni_kasa(tmp_path, yonetim_ortami):  # noqa: F811
    async def f():
        async with panel(yonetim_ortami) as (y, api):
            port, kok = bos_port(), tmp_path / "Yeni Kasa"
            temel = {"ad": "Yeni  Kasa", "kok": str(kok), "port": port, "acilista": True}
            dolu = tmp_path / "Dolu"
            dolu.mkdir()
            (dolu / "not.txt").write_text("x")
            var = Kasa.olustur(tmp_path / "Var")
            for bozuk, metin in (({"ad": " "}, "bir ad ver"), ({"kok": "goreli/yol"}, "tam yolunu"), ({"kok": ""}, "tam yolunu"),
                                 ({"kok": str(dolu)}, "boş değil"), ({"kok": str(var.kok)}, "zaten bir kasa"),
                                 ({"kok": str(var.kok / "ic")}, "zaten bir kasa"), ({"port": 80}, "1024"),
                                 ({"port": yonetim_ortami.ayarlar.al("kapi.port")}, "zaten kullanılıyor"),
                                 ({"hesap": {"ad": "misafir", "parola": "kisa"}}, "Parola"),
                                 ({"hesap": {"ad": "Kötü Ad", "parola": PAROLA}}, "")):
                g = await api("/api/kasalar/yeni", {**temel, **bozuk}, 400)
                assert metin in g["hata"], (bozuk, g)
                assert not kok.exists() and y.kasalar.liste()["kasalar"] == []
            g = await api("/api/kasalar/yeni", {**temel, "hesap": {"ad": "misafir", "parola": PAROLA, "sahip": True}})
            assert g["hesap_hatasi"] is None and g["anahtar"] == kasa_anahtari(kok)
            assert Ayarlar(Kasa.ac(kok)).al("panel.port") == port and (kok / "kasa.toml").is_file()
            k, = (await api("/api/kasalar"))["kasalar"]
            assert (k["ad"], k["port"], k["acilista"], k["durum"], k["kisitli"]) == ("Yeni Kasa", port, True, "kapali", False)
            h, = k["hesaplar"]
            assert (h["ad"], h["port"], h["bagli"], h["yalniz_ozel_ag"]) == ("misafir", port, True, True)
            # ikinci kasa: aynı port olmaz
            iki = {"ad": "İki", "kok": str(tmp_path / "Iki"), "port": port}
            assert "zaten kullanılıyor" in (await api("/api/kasalar/yeni", iki, 400))["hata"]
            g = await api("/api/kasalar/yeni", {**iki, "port": bos_port(), "hesap": {"ad": "misafir", "parola": PAROLA}}, 400)
            assert not (tmp_path / "Iki").exists()  # dolu ad önceden yakalanır, yarım kasa kalmaz
    asyncio.run(f())


def test_var_olan_kasa_onerilir_ve_eklenir(tmp_path, yonetim_ortami):  # noqa: F811
    for yer in ("bir", "iki"):
        (tmp_path / yer).mkdir()
    a, b, c = (kasa_kur(tmp_path / yer, ad, bos_port()) for yer, ad in (("bir", "A"), ("bir", "B"), ("iki", "C")))

    async def f():
        async with panel(yonetim_ortami) as (y, api):
            y.kasalar.kasa_ekle(str(a.kok))
            y.hesaplar.ekle("misafir", PAROLA, c.kok, False, 9399)
            (tmp_path / "bir" / "bos").mkdir()
            g = await api("/api/kasalar/oneriler")
            bulunan = (await api("/api/kasalar/bulunan"))["kasalar"]
            assert {o["kok"] for o in bulunan} == {str(b.kok), str(c.kok)}
            assert g["klasor"] == str(tmp_path / "bir") + os.sep and g["port"] >= 8765
            assert [h["ad"] for h in (await api("/api/kasalar"))["sahipsiz_hesaplar"]] == ["misafir"]
            # inceleme hiçbir şey yazmaz
            g = await api("/api/kasa", {"kok": str(c.kok)})
            assert g["hesaplar"] == ["misafir"] and g["onerilen_port"] == g["port"] and len(y.kasalar.liste()["kasalar"]) == 1
            assert "zaten listede" in (await api("/api/kasa", {"kok": str(a.kok)}, 400))["hata"]
            await api("/api/kasa", {"kok": str(tmp_path / "bir" / "bos")}, 400)
            Ayarlar(b).ayarla("panel.port", Ayarlar(a).al("panel.port"))  # çakışan port yerine boş olan önerilir
            g = await api("/api/kasa", {"kok": str(b.kok)})
            assert g["onerilen_port"] != g["port"]
            # eklenince hesabın portu kasanınkine eşitlenir
            await api("/api/kasalar", {"kok": str(c.kok)})
            d = await api("/api/kasalar")
            assert d["sahipsiz_hesaplar"] == [] and d["kasalar"][1]["hesaplar"][0]["port"] == d["kasalar"][1]["port"]
    assert yapilandirma.etkin_kasa() is None  # geçici yapılandırma: gerçek kasa önerilere karışmaz
    asyncio.run(f())


def test_port_ve_tasima(tmp_path, yonetim_ortami):  # noqa: F811
    a, b = kasa_kur(tmp_path, "A", bos_port()), kasa_kur(tmp_path, "B", bos_port())

    async def f():
        async with panel(yonetim_ortami) as (y, api):
            for k in (a, b):
                await api("/api/kasalar", {"kok": str(k.kok)})
            await api("/api/hesap", {"ad": "misafir", "parola": PAROLA, "kasa": str(a.kok)})
            yeni = bos_port()
            await api("/api/kasalar/guncelle", {"kok": str(a.kok), "port": yeni})
            assert y.hesaplar.liste()[0]["port"] == yeni  # hesabın portu kasayla birlikte değişir
            assert "zaten kullanılıyor" in (await api("/api/kasalar/guncelle", {"kok": str(b.kok), "port": yeni}, 400))["hata"]
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                s.listen()
                g = await api("/api/kasalar/guncelle", {"kok": str(b.kok), "port": s.getsockname()[1]}, 400)
                assert "başka bir programda" in g["hata"]
            await api("/api/kasalar/guncelle", {"kok": str(a.kok), "port": None})
            assert y.hesaplar.liste()[0]["port"] == Ayarlar(a).al("panel.port")
            await api("/api/hesap/misafir", {"kasa": str(b.kok)})
            d = {k["ad"]: k for k in (await api("/api/kasalar"))["kasalar"]}
            assert d["A"]["hesaplar"] == [] and d["B"]["hesaplar"][0]["port"] == Ayarlar(b).al("panel.port")
            # bağlantı dosyası bozulursa görünür, "Onar" düzeltir
            (b.sistem / "kapi.json").write_text("{}", encoding="utf-8")
            assert y.hesaplar.liste()[0]["bagli"] is False
            await api("/api/hesap/misafir/onar", {})
            assert y.hesaplar.liste()[0]["bagli"] is True
    asyncio.run(f())


def test_calisan_kasa_port_degisimi_acma_ve_kaldirma(tmp_path, yonetim_ortami):  # noqa: F811
    """Gerçek kasa süreciyle: Aç kapalı kasayı başlatır; port değişince eski süreç tanınır; kaldırınca durur."""
    eski, yeni = bos_port(), bos_port()
    a = kasa_kur(tmp_path, "A", eski)

    async def f():
        async with panel(yonetim_ortami) as (y, api):
            acilan = []
            y.adres_ac = acilan.append
            await api("/api/kasalar", {"kok": str(a.kok)})
            await api("/api/hesap", {"ad": "misafir", "parola": PAROLA, "kasa": str(a.kok)})
            assert await api("/api/kasalar/ac", {"kok": str(a.kok)}) == {"tamam": True}
            assert acilan[0].startswith(f"http://localhost:{eski}/?bilet=")
            yol = acilan[0].split(str(eski), 1)[1]
            assert (await iste(eski, "GET", yol))[0] == 303  # bilet gerçek kasada geçerli
            await api("/api/kasalar/guncelle", {"kok": str(a.kok), "port": yeni})
            k, = (await api("/api/kasalar"))["kasalar"]
            assert (k["durum"], k["port"], k["calisan_port"]) == ("calisiyor", yeni, eski)
            await api("/api/kasalar/ac", {"kok": str(a.kok)})  # ikinci kopya açılmaz, çalışan porta gider
            assert f":{eski}/" in acilan[1]
            await api("/api/kasalar/islem", {"hedef": str(a.kok), "islem": "yeniden"})
            await api("/api/kasalar/ac", {"kok": str(a.kok)})
            assert f":{yeni}/" in acilan[2]
            await api("/api/kasalar/cikar", {"kok": str(a.kok), "durdur": True})
            d = await api("/api/kasalar")
            assert d["kasalar"] == [] and str(a.kok) not in [b["kok"] for b in d["listede_olmayan_calisanlar"]] and y.hesaplar.liste() == []
            assert (a.kok / "kasa.toml").is_file() and not (a.sistem / "kapi.json").exists()
    asyncio.run(f())


def test_klasoru_gitmis_kasa_kaldirilir(tmp_path, yonetim_ortami):  # noqa: F811
    a = kasa_kur(tmp_path, "A", bos_port())

    async def f():
        async with panel(yonetim_ortami) as (y, api):
            await api("/api/kasalar", {"kok": str(a.kok)})
            await api("/api/hesap", {"ad": "misafir", "parola": PAROLA, "kasa": str(a.kok)})
            a.kok.rename(tmp_path / "Tasindi")
            k, = (await api("/api/kasalar"))["kasalar"]
            assert k["yok"] and k["durum"] == "hata" and [h["ad"] for h in k["hesaplar"]] == ["misafir"]
            await api("/api/kasalar/cikar", {"kok": str(a.kok)})
            assert y.hesaplar.liste() == [] and y.kasalar.liste()["kasalar"] == []
            await api("/api/kasalar/cikar", {"kok": str(a.kok)}, 400)
    asyncio.run(f())


def test_ayarlar_ya_hepsi_ya_hicbiri(tmp_path, yonetim_ortami):  # noqa: F811
    a = kasa_kur(tmp_path, "A", bos_port())

    async def f():
        async with panel(yonetim_ortami) as (y, api):
            await api("/api/kasalar", {"kok": str(a.kok)})
            onceki = {x["anahtar"]: x["deger"] for x in (await api("/api/durum"))["ayarlar"]}
            iyi = {"kapi.oturum_gun": "9"}
            for bozuk in ({"kapi.port": "abc"}, {"kapi.port": "99999999"}, {"uydurma": "1"}, {"kapi.adres": " "},
                          {"yonetim.uzak_port": "443"}, {"yonetim.uzak_port": "10000"},
                          {"kapi.port": str(onceki["kapi.yonetim_port"])}, {"kapi.port": str(Ayarlar(a).al("panel.port"))}):
                await api("/api/ayarlar", {"degerler": {**iyi, **bozuk}}, 400)
                assert {x: KapiAyarlari(y.klasor).al(x) for x in onceki} == onceki, bozuk
            await api("/api/ayarlar", {"degerler": "x"}, 400)
            await api("/api/ayarlar", {"degerler": {**iyi, "kapi.en_kisa_parola": "14"}})
            assert KapiAyarlari(y.klasor).al("kapi.oturum_gun") == 9 and KapiAyarlari(y.klasor).al("kapi.en_kisa_parola") == 14
    asyncio.run(f())


def test_klasor_silme_yolu_yok(yonetim_ortami):  # noqa: F811
    from tavren.kapi import yonetim_sayfasi
    kaynak = json.dumps(yonetim_sayfasi.BETIK, ensure_ascii=False)
    assert "klasorSil" not in kaynak and "klasörü sil" not in kaynak.lower()
