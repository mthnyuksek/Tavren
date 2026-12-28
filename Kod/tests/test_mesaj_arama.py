"""Panel sohbetinde mesaj araması: Türkçe harf eşleşmesi, gizli promptlar, sayfalama, parça, çevre, yetki/kasa ayrımı."""

import asyncio
from urllib.parse import quote

import pytest

from tavren.cekirdek.kasa import Kasa
from tavren.hafiza.arama import AramaHatasi

from test_panel import Panel, hesap_bagla


@pytest.fixture
def kasa(tmp_path):
    return Kasa.olustur(tmp_path / "K")


def _ara(yol_sorgu: str, **ek) -> str:
    return "/api/mesajlar/ara?q=" + quote(yol_sorgu) + "".join(f"&{k}={v}" for k, v in ek.items())


def _idler(sonuclar):
    return [s.mesaj.id for s in sonuclar]


def test_turkce_harf_ve_buyuk_kucuk(kasa):
    async def f():
        async with Panel(kasa) as p:
            ekle, ara = p.ork.arsiv.ekle, p.ork.arama.mesaj_ara
            a = ekle("kullanici", "İSTANBUL'da IŞIK şöleni", "panel")
            b = ekle("asistan", "istanbul ışıkları ve DAĞ havası", "panel")
            for sorgu in ("istanbul", "İSTANBUL", "Istanbul", "ışık", "IŞIK", "isik"):
                assert _idler(ara(sorgu)[0]) == [b, a], sorgu  # yeniden eskiye
            assert _idler(ara("dağ")[0]) == _idler(ara("DAĞ")[0]) == _idler(ara("dag")[0]) == [b]
            assert _idler(ara("ŞÖLEN istanbul")[0]) == [a]       # kelimelerin hepsi
            assert ara("istanbul ankara")[0] == []
            # ayrık yazılmış (NFD) harfler de eşleşir
            assert _idler(ara("şölen")[0]) == [a]
    asyncio.run(f())


def test_kisa_kelime_ozel_karakter_ve_gecersiz_sorgu(kasa):
    async def f():
        async with Panel(kasa) as p:
            ekle, ara = p.ork.arsiv.ekle, p.ork.arama.mesaj_ara
            a = ekle("kullanici", "Su iç", "panel")
            b = ekle("kullanici", 'indirim %50 "özel" a_b (x) AND y*', "panel")
            assert _idler(ara("su")[0]) == [a]
            assert _idler(ara("su iç")[0]) == [a]
            assert _idler(ara("a su")[0]) == [a]  # tek harf yok sayılır
            for sorgu in ("%50", '"özel"', "a_b", "(x)", "AND y*"):
                assert _idler(ara(sorgu)[0]) == [b], sorgu
            assert ara("%%")[0] == [] and ara("__")[0] == []  # joker sayılmaz
            assert ara("x\x00yz")[0] == []
            for bos in ("", "  ", "a", "a b"):
                with pytest.raises(AramaHatasi):
                    ara(bos)
    asyncio.run(f())


def test_gizli_promptlar_ve_diger_roller_cikmaz(kasa):
    async def f():
        async with Panel(kasa) as p:
            ekle = p.ork.arsiv.ekle
            gorev = ekle("kullanici", "zambak talimatı", "zamanlayici")
            uyandirma = ekle("kullanici", "zambak uyandırması", "uyandirma", None, {"kaynak": "x"})
            sistem = ekle("sistem", "zambak sistem", "panel")
            cevap = ekle("asistan", "zambak cevabı", "zamanlayici")
            tg = ekle("kullanici", "zambak telegramdan", "telegram")
            assert _idler(p.ork.arama.mesaj_ara("zambak")[0]) == [tg, cevap]
            for gizli in (gorev, uyandirma, sistem, 9999):
                assert p.ork.arama.mesaj_cevresi(gizli) is None
                assert (await p.iste("GET", f"/api/mesajlar/{gizli}/cevre"))[0] == 404
            liste, _ = p.ork.arama.mesaj_cevresi(cevap)
            assert [m.id for m in liste] == [cevap, tg]
    asyncio.run(f())


def test_api_sonuc_parca_sayfalama_ve_cevre(kasa):
    async def f():
        async with Panel(kasa) as p:
            ekle = p.ork.arsiv.ekle
            uzun = ekle("asistan", "dolgu " * 100 + "\nIĞDIR\n" + "son " * 100, "panel")
            digerleri = [ekle("kullanici", f"ığdır notu {n}", "panel") for n in range(4)]

            d, v = await p.iste("GET", _ara("iğdır", adet=3))  # i/ı farkı gözetilmez
            assert d == 200 and v["daha_var"] and [s["id"] for s in v["sonuclar"]] == digerleri[:0:-1]
            ilk = v["sonuclar"][0]
            assert set(ilk) == {"id", "zaman", "rol", "kanal", "parca"} and ilk["rol"] == "kullanici"
            assert ilk["parca"] == [["ığdır", True], [" notu 3", False]]

            d, v = await p.iste("GET", _ara("ığdır", adet=3, once=v["sonuclar"][-1]["id"]))
            assert [s["id"] for s in v["sonuclar"]] == [digerleri[0], uzun] and not v["daha_var"]
            parca = v["sonuclar"][-1]["parca"]
            metin = "".join(m for m, _ in parca)
            assert metin.startswith("…") and metin.endswith("…") and len(metin) <= 162
            assert [m for m, e in parca if e] == ["IĞDIR"]  # özgün yazım vurgulanır

            d, v = await p.iste("GET", f"/api/mesajlar/{uzun}/cevre")
            assert d == 200 and v["uzaklik"] == 5 and v["mesajlar"][0]["id"] == uzun
            assert "\nIĞDIR\n" in v["mesajlar"][0]["icerik"]  # tam metin
            for n in range(20):
                ekle("asistan", f"ek {n}", "panel")
            d, v = await p.iste("GET", f"/api/mesajlar/{digerleri[-1]}/cevre")
            assert [m["id"] for m in v["mesajlar"]] == list(range(uzun, digerleri[-1] + 6)) and v["uzaklik"] == 21

            assert (await p.iste("GET", _ara("a")))[0] == 400
            assert (await p.iste("GET", "/api/mesajlar/ara"))[0] == 400
            assert (await p.iste("GET", _ara("ığdır", once="abc")))[0] == 400
    asyncio.run(f())


def test_yetki_kisitli_mod_ve_kasa_ayrimi(tmp_path):
    bir, iki = Kasa.olustur(tmp_path / "Bir"), Kasa.olustur(tmp_path / "Iki")
    (bir.kok / "kisitlama.toml").write_text("panel_ayarlari = false\n", encoding="utf-8")
    uzak = {"X-Forwarded-For": "203.0.113.7"}

    async def f():
        async with Panel(bir) as p1, Panel(iki) as p2:
            hesap_bagla(p1.ork.kasa)
            gizli = p1.ork.arsiv.ekle("kullanici", "menekşe sırrı", "panel")
            yollar = (_ara("menekşe"), f"/api/mesajlar/{gizli}/cevre")

            # kasa ayrımı: her panel yalnızca kendi arşivini arar
            assert (await p2.iste("GET", yollar[0]))[1]["sonuclar"] == []
            assert (await p2.iste("GET", yollar[1]))[0] == 404

            for yol in yollar:  # şifresiz panel: uzaktan yok
                assert (await p1.iste("GET", yol, basliklar=uzak))[0] == 403
            p1.erisim.sifre_belirle("cok-gizli-parola")
            for yol in yollar:  # şifre varken oturumsuz yok (yerelden de)
                assert (await p1.iste("GET", yol))[0] == 401
                assert (await p1.iste("GET", yol, basliklar=uzak))[0] == 401
                assert (await p1.iste("GET", yol, basliklar={"X-Asistan-Kapi": "sahte"}))[0] == 403
            p1.cerez = f"{p1.api.cerez_adi}={p1.erisim.oturum_ac('test')}"
            for yol in yollar:  # kısıtlı modda oturumlu misafir, sohbeti okuyabildiği gibi arayabilir
                assert (await p1.iste("GET", yol, basliklar=uzak))[0] == 200
            # bir kasanın oturumu ötekinde geçmez
            p2.erisim.sifre_belirle("baska-bir-parola")
            p2.cerez = p1.cerez
            assert (await p2.iste("GET", yollar[0]))[0] == 401
    asyncio.run(f())
