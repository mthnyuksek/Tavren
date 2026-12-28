"""Sohbet panelinden kasa değiştirme (kapi/gecis.py): yetki sınırı ve gerçek süreçlerle geçiş. Kasalar ve kapı
klasörü geçicidir, claude sahtedir."""

import asyncio
import urllib.parse
from pathlib import Path

import pytest

from tavren.istemciler.panel import bilet
from tavren.istemciler.panel.erisim import Erisim
from tavren.kapi import gecis
from test_kapi import _cerezler, iste
from test_yonetim import bos_port, kasa_kur, yonetim_ortami  # noqa: F401  (fixture)


@pytest.fixture(autouse=True)
def _ortam(tmp_path, monkeypatch):
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).parents[1]))  # kasa süreçleri de bu kodu çalıştırsın
    monkeypatch.setenv("ASISTAN_BASLANGIC_KLASORU", str(tmp_path / "Baslangic"))


def test_liste_ve_kimlik(tmp_path, yonetim_ortami):  # noqa: F811
    y = yonetim_ortami
    a, b = kasa_kur(tmp_path, "Bir", bos_port()), kasa_kur(tmp_path, "Iki", bos_port())
    y.kasa_ekle(str(a.kok)), y.kasa_ekle(str(b.kok))
    liste = gecis.liste(y.klasor, a.kok)
    assert [(k["klasor"], k["etkin"]) for k in liste] == [("Bir", True), ("Iki", False)]
    assert str(tmp_path) not in str(liste)  # sayfaya klasör yolu gitmez
    assert gecis.kok_bul(y.klasor, liste[1]["kimlik"]) == str(b.kok)
    for kotu in ("", "yok", str(b.kok)):
        with pytest.raises(gecis.GecisHatasi):
            gecis.kok_bul(y.klasor, kotu)


def test_biletli_oturum(tmp_path):
    e = Erisim(tmp_path / "erisim.json")
    sifreli, biletli = e.oturum_ac("a"), e.oturum_ac("b", biletli=True)
    assert not e.biletli_mi(sifreli) and e.biletli_mi(biletli)
    assert not e.biletli_mi(None) and not e.biletli_mi("uydurma")
    e.biletli_yap(sifreli)
    assert Erisim(tmp_path / "erisim.json").biletli_mi(sifreli)  # diske yazıldı
    e.oturum_kapat(sifreli)
    assert not e.biletli_mi(sifreli)


def test_gecis_uctan_uca(tmp_path, yonetim_ortami):  # noqa: F811
    y = yonetim_ortami
    pa, pb = bos_port(), bos_port()
    a, b = kasa_kur(tmp_path, "Bir", pa), kasa_kur(tmp_path, "Iki", pb)
    y.kasa_ekle(str(a.kok)), y.kasa_ekle(str(b.kok))
    ha, hb = y.kasa_hedefi(str(a.kok)), y.kasa_hedefi(str(b.kok))
    assert y.acik_olsun(ha) == pa

    async def biletle(port, adres):
        u = urllib.parse.urlsplit(adres)
        d, hl, g = await iste(port, "GET", f"{u.path}?{u.query}")
        assert d == 303, g
        (ad, deger), = _cerezler(hl).items()
        return f"{ad}={deger}"

    async def f():
        cerez = {"Cookie": await biletle(pa, bilet.adres(a.sistem, pa))}

        # oturumsuz: liste boş, geçiş yok
        d, _, g = await iste(pa, "GET", "/api/gecis")
        assert d == 200 and g == {"izin": False, "kasalar": []}
        d, _, g = await iste(pa, "GET", "/api/gecis", basliklar=cerez)
        assert d == 200 and g["izin"] and [k["etkin"] for k in g["kasalar"]] == [True, False]
        hedef = g["kasalar"][1]["kimlik"]

        # vekil / uzak adla gelen istek: geçerli çerezle bile reddedilir (hesapsız kasa)
        for ek in ({"X-Forwarded-For": "100.64.0.2"}, {"Host": "makine.ornek.ts.net"}):
            for yontem, yol, govde in (("GET", "/api/gecis", b""), ("POST", "/api/gecis", {"kimlik": hedef}),
                                       ("POST", "/api/gecis/yonetim", {})):
                d, _, g = await iste(pa, yontem, yol, govde, {**cerez, **ek})
                assert d == 403, (ek, yol, g)

        # çerezsiz, başka kökenli ve listede olmayan istekler
        d, _, _g = await iste(pa, "POST", "/api/gecis", {"kimlik": hedef})
        assert d == 403
        d, _, _g = await iste(pa, "POST", "/api/gecis", {"kimlik": hedef}, {**cerez, "Origin": "http://kotu.ornek"})
        assert d == 403
        d, _, g = await iste(pa, "POST", "/api/gecis", {"kimlik": "yok"}, cerez)
        assert d == 409, g
        assert y.durum(hb)["durum"] == "kapali"

        # geçiş: kapalı kasa başlatılır, dönen bilet o kasada oturum açar ve oradan geri de dönülebilir
        u = urllib.parse.urlsplit(await gecis_iste(hedef, cerez))
        assert u.port == pb
        cerez_b = {"Cookie": await biletle(pb, u.geturl())}
        d, _, g = await iste(pb, "GET", "/api/gecis", basliklar=cerez_b)
        assert d == 200 and g["izin"] and [k["etkin"] for k in g["kasalar"]] == [False, True]

    async def gecis_iste(kimlik, cerez):
        d, _, g = await asyncio.wait_for(_uzun_iste(pa, kimlik, cerez), 90)
        assert d == 200, g
        return g["adres"]

    asyncio.run(f())
    # ilk kasa durdurulunca yeni açılan kasa onunla birlikte kapanmaz (alt süreci değil)
    y.durdur(ha)
    assert y.durum(ha)["durum"] == "kapali" and y.durum(hb)["durum"] == "calisiyor"


async def _uzun_iste(port, kimlik, cerez):
    """Başlatma `iste`nin 10 sn sınırını aşabilir."""
    import json
    govde = json.dumps({"kimlik": kimlik}).encode()
    r, w = await asyncio.open_connection("127.0.0.1", port)
    bas = {"Host": f"127.0.0.1:{port}", "Content-Type": "application/json", "Content-Length": len(govde), **cerez}
    w.write(("POST /api/gecis HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in bas.items()) + "\r\n").encode()
            + govde)
    await w.drain()
    ham = await r.read()
    w.close()
    ust, _, g = ham.partition(b"\r\n\r\n")
    return int(ust.split()[1]), None, json.loads(g)
