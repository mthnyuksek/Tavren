"""v0.13.2: sohbette mesaj menüsü (favori) ve sohbete dosya ekleme (dosya Alan/'a iner, modele yalnızca yolu gider)."""

import asyncio
from urllib.parse import quote

import pytest

from tavren.cekirdek.ayarlar import Ayarlar
from tavren.cekirdek.kasa import Kasa
from tavren.cekirdek.orkestrator import ek_notu

from test_panel import Panel, Sahte, _bekle

HAM = {"Content-Type": "application/octet-stream"}


@pytest.fixture
def kasa(tmp_path):
    return Kasa.olustur(tmp_path / "K")


async def _cevap_bitsin(p):
    for _ in range(200):
        if not p.api._kilit.locked() and p.ork.arsiv.sayi() >= 2:
            return
        await asyncio.sleep(0.02)


def test_favori_ekle_cikar_listele(kasa):
    async def f():
        async with Panel(kasa) as p:
            akis = await p.akis()
            assert (await p.iste("POST", "/api/mesaj", {"metin": "bunu sakla"}))[0] == 202
            await _cevap_bitsin(p)
            d, v = await p.iste("GET", "/api/mesajlar")
            kullanici, asistan = v["mesajlar"]
            assert not kullanici["favori"] and not asistan["favori"]

            d, v = await p.iste("PUT", f"/api/mesajlar/{asistan['id']}/favori", {"favori": True})
            assert d == 200 and v["favori"]
            assert (await _bekle(akis, "favori")) == {"id": asistan["id"], "favori": True}  # diğer cihazlar da görür
            d, v = await p.iste("GET", "/api/mesajlar")
            assert [m["favori"] for m in v["mesajlar"]] == [False, True]
            d, v = await p.iste("GET", "/api/favoriler")
            assert [m["icerik"] for m in v["mesajlar"]] == ["merhaba"]

            assert (await p.iste("PUT", f"/api/mesajlar/{asistan['id']}/favori", {"favori": False}))[0] == 200
            assert (await p.iste("GET", "/api/favoriler"))[1]["mesajlar"] == []
            assert (await p.iste("PUT", "/api/mesajlar/9999/favori", {"favori": True}))[0] == 404
    asyncio.run(f())


def test_sohbete_dosya_eki_yalnizca_referans_gider(kasa):
    sahte = Sahte()

    async def f():
        async with Panel(kasa, sahte) as p:
            d, v = await p.iste("POST", "/api/sohbet/ek?ad=" + quote("rapor.pdf"), basliklar=HAM, ham_govde=b"%PDF-" + b"x" * 2048)
            assert d == 201 and v["yol"] == "Alan/Sohbet_Ekleri/rapor.pdf" and v["boyut"] == 2053
            assert (kasa.alan / "Sohbet_Ekleri" / "rapor.pdf").is_file()
            d, v2 = await p.iste("POST", "/api/sohbet/ek?ad=rapor.pdf", basliklar=HAM, ham_govde=b"ikinci")
            assert v2["yol"] == "Alan/Sohbet_Ekleri/rapor (2).pdf"  # üzerine yazmaz

            d, _ = await p.iste("POST", "/api/mesaj", {"metin": "şuna bak", "ekler": [{"yol": v["yol"]}]})
            assert d == 202
            await _cevap_bitsin(p)
            mesaj = p.ork.arsiv.sayfa(None, 10)[0]
            assert mesaj.icerik == "şuna bak"  # arşivde metin aynen; ek ayrı
            assert mesaj.ek["dosyalar"] == [{"ad": "rapor.pdf", "yol": "Alan/Sohbet_Ekleri/rapor.pdf", "boyut": 2053}]
            giden = sahte.istekler[-1].mesajlar[-1].icerik
            assert "şuna bak" in giden and "`Alan/Sohbet_Ekleri/rapor.pdf` (2 KB)" in giden
            assert "%PDF" not in giden  # içerik gönderilmez; okumaya asistan karar verir
            d, v = await p.iste("GET", "/api/mesajlar")
            assert v["mesajlar"][0]["ek"]["dosyalar"][0]["ad"] == "rapor.pdf"

            # yalnızca dosya (metinsiz) mesaj da olur
            assert (await p.iste("POST", "/api/mesaj", {"metin": "", "ekler": [{"yol": v2["yol"]}]}))[0] == 202
            await asyncio.sleep(0.2)
            # kasa dışı / olmayan / Alan dışı yollar reddedilir
            for kotu in ("Alan/../Sistem/asistan.db", "Alan/yok.txt", "Sistem/asistan.db", "Asistan_Alani/Skiller"):
                d, h = await p.iste("POST", "/api/mesaj", {"metin": "x", "ekler": [{"yol": kotu}]})
                assert d in (400, 403), (kotu, d, h)
            # form gövdesi kabul edilmez (CSRF)
            d, _ = await p.iste("POST", "/api/sohbet/ek?ad=y.txt", basliklar={"Content-Type": "text/plain"}, ham_govde=b"y")
            assert d == 415
    asyncio.run(f())


def test_sohbet_ek_klasoru_ayari_alan_disina_cikamaz(kasa):
    Ayarlar(kasa).ayarla("dosyalar.sohbet_ek_klasoru", "../Sistem")

    async def f():
        async with Panel(kasa) as p:
            d, _ = await p.iste("POST", "/api/sohbet/ek?ad=x.txt", basliklar=HAM, ham_govde=b"x")
            assert d == 400 and not (kasa.sistem / "x.txt").exists()
    asyncio.run(f())


def test_ek_notu_bicimi():
    metin = ek_notu([{"yol": "Alan/Sohbet_Ekleri/a.txt", "boyut": 12}, {"yol": "Alan/Sohbet_Ekleri/b.pdf", "boyut": 4096}])
    assert "`Alan/Sohbet_Ekleri/a.txt` (12 bayt)" in metin and "`Alan/Sohbet_Ekleri/b.pdf` (4 KB)" in metin
    assert "gerekmiyorsa okuma" in metin
