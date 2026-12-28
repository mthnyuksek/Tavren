"""v0.4: web paneli (API, erişim/güvenlik, canlı akış) + Asistan'nın yetenek bilgisi ve eksik_bildir."""

import asyncio
import json
from datetime import datetime, timezone

import pytest

import tavren
from tavren.araclar import kayit, sistem_araclari
from tavren.araclar.kayit import AracBaglami
from tavren.cekirdek import kisilik, yetenekler
from tavren.cekirdek.ayarlar import Ayarlar
from tavren.cekirdek.kasa import Kasa
from tavren.cekirdek.orkestrator import Orkestrator
from tavren.istemciler.panel import http
from tavren.istemciler.panel.api import PanelApi
from tavren.istemciler.panel.erisim import Erisim, ErisimHatasi, yerel_mi
from tavren.istemciler.panel.sunucu import PanelHatasi, calistir
from tavren.saglayicilar.temel import Bitti, MetinParcasi, Saglayici, Yetenekler


class Sahte(Saglayici):
    def __init__(self, arac=False):
        self.istekler = []
        self.yetenekler = Yetenekler(arac=arac)

    @classmethod
    def ayarlardan(cls, model, ayarlar, kasa):
        raise NotImplementedError

    async def sohbet(self, istek):
        self.istekler.append(istek)
        yield MetinParcasi("mer")
        await asyncio.sleep(0.01)
        yield MetinParcasi("haba")
        yield Bitti("merhaba", "sahte")


@pytest.fixture
def kasa(tmp_path):
    return Kasa.olustur(tmp_path / "K")


def hesap_bagla(kasa):
    """Kasa kapıda hesabı varmış gibi görünsün (hesapsız kasa yerel olmayan her isteği reddeder)."""
    (kasa.sistem / "kapi.json").write_text(json.dumps({"ozet": "0" * 64}), encoding="utf-8")


class Panel:
    """Test için gerçek bir panel sunucusu (rastgele port) + ham HTTP istemcisi."""

    def __init__(self, kasa, saglayici=None):
        self.saglayici = saglayici or Sahte()
        self.ork = Orkestrator(kasa, saglayici_uret=lambda t, a, k: self.saglayici)
        self.erisim = Erisim(kasa.sistem / "erisim.json")
        self.api = PanelApi(self.ork, self.erisim)
        self.cerez = None

    async def __aenter__(self):
        self.sunucu = await http.baslat("127.0.0.1", 0, self.api.isle, self.api.govde_siniri)
        self.port = self.sunucu.sockets[0].getsockname()[1]
        self.api.baslat()
        return self

    async def __aexit__(self, *a):
        self.sunucu.close()
        await self.api.kapat()
        await self.ork.kapat()

    async def iste(self, yontem, yol, govde=None, basliklar=None, ham_govde=None):
        r, w = await asyncio.open_connection("127.0.0.1", self.port)
        b = {"Host": f"127.0.0.1:{self.port}", **(basliklar or {})}
        veri = ham_govde if ham_govde is not None else (json.dumps(govde).encode() if govde is not None else b"")
        if govde is not None and "Content-Type" not in b:
            b["Content-Type"] = "application/json"
        if self.cerez and "Cookie" not in b:
            b["Cookie"] = self.cerez
        b["Content-Length"] = str(len(veri))
        w.write((f"{yontem} {yol} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in b.items()) + "\r\n").encode() + veri)
        await w.drain()
        ham = await r.read()
        w.close()
        bas, _, govde_ham = ham.partition(b"\r\n\r\n")
        satirlar = bas.decode().split("\r\n")
        durum = int(satirlar[0].split()[1])
        basliklar_c = [s.split(": ", 1) for s in satirlar[1:]]
        for ad, deger in basliklar_c:
            if ad.lower() == "set-cookie" and "Max-Age=0" not in deger:
                self.son_cerez = deger.split(";")[0]
        tur = dict((a.lower(), d) for a, d in basliklar_c).get("content-type", "")
        return durum, (json.loads(govde_ham) if "json" in tur and govde_ham else govde_ham)

    async def akis(self):
        """SSE akışına bağlan; (olay, veri) üreten kuyruk döndür."""
        r, w = await asyncio.open_connection("127.0.0.1", self.port)
        cerez = f"Cookie: {self.cerez}\r\n" if self.cerez else ""
        w.write(f"GET /api/akis HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\n{cerez}\r\n".encode())
        await w.drain()
        await r.readuntil(b"\r\n\r\n")
        kuyruk: asyncio.Queue = asyncio.Queue()

        async def oku():
            olay = None
            while (satir := await r.readline()):
                s = satir.decode().rstrip("\n")
                if s.startswith("event: "):
                    olay = s[7:]
                elif s.startswith("data: ") and olay:
                    await kuyruk.put((olay, json.loads(s[6:])))
                    olay = None

        self._okuyucu = asyncio.create_task(oku())
        self._akis_w = w
        return kuyruk


async def _bekle(kuyruk, olay, zaman=5):
    async def dongu():
        while True:
            o, v = await kuyruk.get()
            if o == olay:
                return v
    return await asyncio.wait_for(dongu(), zaman)


def kos(f):
    return asyncio.run(f())


# ------------------------------------------------------------------ statik + erişim
def test_statik_dosyalar_ve_yol_gecisi(kasa):
    async def senaryo():
        async with Panel(kasa) as p:
            d, g = await p.iste("GET", "/")
            assert d == 200 and b"<title>Tavren</title>" in g
            d, g = await p.iste("GET", "/manifest.webmanifest")
            assert d == 200 and g["name"] == "Tavren"   # yüklenen uygulamanın adı
            d, g = await p.iste("GET", "/js/app.js")
            assert d == 200 and b"GORUNUMLER" in g
            assert (await p.iste("GET", "/hafiza/olgular"))[0] == 200     # tek sayfa uygulama
            assert (await p.iste("GET", "/../../erisim.json"))[0] == 404
            assert (await p.iste("GET", "/yok.css"))[0] == 404
            assert (await p.iste("GET", "/api/yok"))[0] == 404
            assert (await p.iste("DELETE", "/api/durum"))[0] == 405
    kos(senaryo)


async def _ham(port, yol, basliklar=None):
    """Başlıklarıyla ham cevap: (durum, {başlık: değer}, gövde)."""
    r, w = await asyncio.open_connection("127.0.0.1", port)
    b = {"Host": f"127.0.0.1:{port}", **(basliklar or {})}
    w.write((f"GET {yol} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in b.items()) + "\r\n").encode())
    await w.drain()
    ham = await r.read()
    w.close()
    bas, _, govde = ham.partition(b"\r\n\r\n")
    satirlar = bas.decode().split("\r\n")
    return int(satirlar[0].split()[1]), {a.lower(): d for a, d in (x.split(": ", 1) for x in satirlar[1:])}, govde


def test_sikistirma_ve_onbellek_dogrulamasi(kasa):
    """v0.16.1: internetten erişimde hız: gzip, ETag → 304."""
    import gzip
    async def senaryo():
        async with Panel(kasa) as p:
            d, b, g = await _ham(p.port, "/stil.css")
            assert d == 200 and "content-encoding" not in b and b["etag"]  # gzip istemeyen düz alır
            d, b2, gz = await _ham(p.port, "/stil.css", {"Accept-Encoding": "gzip, br"})
            assert d == 200 and b2["content-encoding"] == "gzip" and b2["vary"] == "Accept-Encoding"
            assert gzip.decompress(gz) == g and len(gz) < len(g) / 2 and int(b2["content-length"]) == len(gz)
            d, b3, g3 = await _ham(p.port, "/stil.css", {"If-None-Match": b["etag"], "Accept-Encoding": "gzip"})
            assert d == 304 and g3 == b"" and b3["etag"] == b["etag"]
            assert (await _ham(p.port, "/stil.css", {"If-None-Match": '"eski"'}))[0] == 200
            # JSON da sıkıştırılır (eşik üstündeyse); küçük cevap olduğu gibi
            d, b, g = await _ham(p.port, "/api/ayarlar", {"Accept-Encoding": "gzip"})
            assert d == 200 and b["content-encoding"] == "gzip" and json.loads(gzip.decompress(g))["sekmeler"]
            d, b, g = await _ham(p.port, "/api/erisim", {"Accept-Encoding": "gzip"})
            assert d == 200 and "content-encoding" not in b and json.loads(g)["surum"]
    kos(senaryo)


def test_acilis_sayfasi_verisi_gomer(kasa):
    """v0.16.1: index.html modulepreload + açılış verisi (giriş yoksa yalnızca erişim)."""
    import re
    async def senaryo():
        async with Panel(kasa) as p:
            hesap_bagla(p.ork.kasa)
            d, b, g = await _ham(p.port, "/")
            html = g.decode()
            assert d == 200 and "etag" not in b and b["cache-control"] == "no-store"
            assert '<link rel="modulepreload" href="/js/app.js">' in html
            assert '<link rel="modulepreload" href="/js/gorunumler/sohbet.js">' in html
            on = json.loads(re.search(r"window\.ASISTAN_ON=(.*?);</script>", html).group(1))
            assert set(on) == {"erisim", "durum", "arayuz", "mesajlar"} and not on["erisim"]["giris_gerekli"]
            assert on["arayuz"]["telefon"][0] == "sohbet" and on["mesajlar"]["mesajlar"] == []
            # "</script>" içeren mesaj sayfayı bozamaz
            p.ork.arsiv.ekle("kullanici", "</script><script>alert(1)</script>", "panel")
            html = (await _ham(p.port, "/"))[2].decode()
            assert "</script><script>alert(1)" not in html
            on = json.loads(re.search(r"window\.ASISTAN_ON=(.*?);</script>", html).group(1))
            assert on["mesajlar"]["mesajlar"][-1]["icerik"].startswith("</script>")
            # şifre varsa ve giriş yoksa kişisel veri gömülmez
            p.erisim.sifre_belirle("uzunsifre1")
            html = (await _ham(p.port, "/"))[2].decode()
            on = json.loads(re.search(r"window\.ASISTAN_ON=(.*?);</script>", html).group(1))
            assert set(on) == {"erisim"} and on["erisim"]["giris_gerekli"]
            html = (await _ham(p.port, "/", {"X-Forwarded-For": "1.2.3.4"}))[2].decode()
            assert set(json.loads(re.search(r"window\.ASISTAN_ON=(.*?);</script>", html).group(1))) == {"erisim"}
    kos(senaryo)


def test_sifresiz_yalnizca_yerel_ve_vekilsiz(kasa):
    async def senaryo():
        async with Panel(kasa) as p:
            hesap_bagla(p.ork.kasa)
            assert (await p.iste("GET", "/api/durum"))[0] == 200
            d, g = await p.iste("GET", "/api/durum", basliklar={"X-Forwarded-For": "1.2.3.4"})
            assert d == 403 and g["kod"] == "sifre_gerekli"
            d, g = await p.iste("POST", "/api/sifre", {"yeni": "uzunsifre1"}, basliklar={"CF-Connecting-IP": "1.2.3.4"})
            assert d == 403
            d, g = await p.iste("GET", "/api/erisim")
            assert g == {"sifre_var": False, "yerel": True, "hesapli": True, "giris_gerekli": False,
                         "surum": g["surum"]}
    kos(senaryo)


def test_sifre_giris_oturum_ve_deneme_siniri(kasa):
    async def senaryo():
        async with Panel(kasa) as p:
            hesap_bagla(p.ork.kasa)
            d, g = await p.iste("POST", "/api/sifre", {"yeni": "kisa"})
            assert d == 400
            d, g = await p.iste("POST", "/api/sifre", {"yeni": "gizli-sifre-1"})
            assert d == 200 and p.son_cerez.startswith(p.api.cerez_adi + "=") and p.api.cerez_adi.startswith("asistan_oturum_")
            ilk_cerez = p.son_cerez

            d, g = await p.iste("GET", "/api/durum")                   # çerezsiz: yerel bile olsa giriş gerekir
            assert d == 401 and g["kod"] == "giris_gerekli"
            p.cerez = ilk_cerez
            assert (await p.iste("GET", "/api/durum"))[0] == 200
            p.cerez = None

            for _ in range(5):
                assert (await p.iste("POST", "/api/giris", {"sifre": "yanlis"}))[0] == 401
            d, g = await p.iste("POST", "/api/giris", {"sifre": "gizli-sifre-1"})
            assert d == 429                                              # kilitli
            p.erisim._denemeler.clear()
            d, g = await p.iste("POST", "/api/giris", {"sifre": "gizli-sifre-1"})
            assert d == 200
            anahtar = g["anahtar"]
            assert (await p.iste("GET", "/api/durum", basliklar={"Authorization": f"Bearer {anahtar}"}))[0] == 200
            assert (await p.iste("GET", "/api/durum", basliklar={"X-Forwarded-For": "5.6.7.8",
                                                                 "Authorization": f"Bearer {anahtar}"}))[0] == 200

            # şifre değişince eski oturumlar düşer
            p.cerez = ilk_cerez
            d, _ = await p.iste("POST", "/api/sifre", {"yeni": "yeni-sifre-22", "eski": "gizli-sifre-1"})
            assert d == 200
            assert (await p.iste("GET", "/api/durum", basliklar={"Authorization": f"Bearer {anahtar}"}))[0] == 401
            p.cerez = p.son_cerez
            assert (await p.iste("GET", "/api/durum"))[0] == 200
            assert (await p.iste("POST", "/api/cikis", {}))[0] == 200
            assert (await p.iste("GET", "/api/durum"))[0] == 401
    kos(senaryo)


def test_yeniden_giris_eski_oturumun_yerine_gecer_ve_oturum_kapatma(kasa):
    """v0.19.2: aynı tarayıcıda yeniden giriş yeni oturum biriktirmez; tek oturum / diğerleri kapatılabilir."""
    async def senaryo():
        async with Panel(kasa) as p:
            await p.iste("POST", "/api/sifre", {"yeni": "gizli-sifre-1"})
            assert "SameSite=Lax" in [d for a, d in p.api._cerezli(http.Cevap.json({}), _Sahte_istek(), "x").basliklar
                                      if a == "Set-Cookie"][0]
            p.cerez = p.son_cerez
            for _ in range(3):  # telefon girişi tekrarlıyor: çerezi gönderdiği için eskisi kapanır
                d, _ = await p.iste("POST", "/api/giris", {"sifre": "gizli-sifre-1"},
                                    basliklar={"User-Agent": "Telefon"})
                assert d == 200
                p.cerez = p.son_cerez
            d, v = await p.iste("GET", "/api/oturumlar")
            assert len(v["oturumlar"]) == 1 and v["oturumlar"][0]["bu"] and v["oturumlar"][0]["cihaz"] == "Telefon"
            # çerezsiz girişler (başka cihazlar) birikir; tek tek ya da "diğerleri" kapatılır
            bu = p.cerez
            p.cerez = None
            for ua in ("Tablet", "PC"):
                await p.iste("POST", "/api/giris", {"sifre": "gizli-sifre-1"}, basliklar={"User-Agent": ua})
            p.cerez = bu
            d, v = await p.iste("GET", "/api/oturumlar")
            assert [o["cihaz"] for o in v["oturumlar"]][0] in ("Tablet", "PC") and len(v["oturumlar"]) == 3
            tablet = next(o["kimlik"] for o in v["oturumlar"] if o["cihaz"] == "Tablet")
            assert (await p.iste("DELETE", f"/api/oturumlar/{tablet}"))[0] == 200
            assert (await p.iste("DELETE", f"/api/oturumlar/{tablet}"))[0] == 404
            d, v = await p.iste("DELETE", "/api/oturumlar?digerleri=1")
            assert d == 200 and v["kapatilan"] == 1
            d, v = await p.iste("GET", "/api/oturumlar")
            assert [o["cihaz"] for o in v["oturumlar"]] == ["Telefon"]
    kos(senaryo)


class _Sahte_istek:
    basliklar: dict = {}


def test_csrf_korumasi(kasa):
    async def senaryo():
        async with Panel(kasa) as p:
            d, _ = await p.iste("POST", "/api/mesaj", ham_govde=b"metin=selam",
                                basliklar={"Content-Type": "application/x-www-form-urlencoded"})
            assert d == 415
            d, g = await p.iste("POST", "/api/mesaj", {"metin": "selam"}, basliklar={"Origin": "https://kotu.site"})
            assert d == 403 and g["kod"] == "kaynak"
            d, _ = await p.iste("POST", "/api/mesaj", {"metin": "selam"}, basliklar={"Origin": f"http://127.0.0.1:{p.port}"})
            assert d == 202
    kos(senaryo)


def test_erisim_suresi_dolar(kasa):
    saat = [1000.0]
    e = Erisim(kasa.sistem / "erisim.json", oturum_gun=1, saat=lambda: saat[0])
    e.sifre_belirle("12345678")
    a = e.oturum_ac("telefon")
    assert e.oturum_dogrula(a) and not e.oturum_dogrula("uydurma")
    saat[0] += 86400 + 5
    assert not e.oturum_dogrula(a)
    assert "12345678" not in (kasa.sistem / "erisim.json").read_text(encoding="utf-8")
    assert a not in (kasa.sistem / "erisim.json").read_text(encoding="utf-8")
    with pytest.raises(ErisimHatasi):
        e.sifre_belirle("kisa")
    assert yerel_mi("127.0.0.1", {}) and yerel_mi("::1", {})
    assert not yerel_mi("192.168.1.5", {}) and not yerel_mi("127.0.0.1", {"x-forwarded-for": "8.8.8.8"})


def test_agda_acik_adres_sifresiz_reddedilir(kasa):
    with pytest.raises(PanelHatasi, match="şifre yok"):
        asyncio.run(calistir(kasa, adres="0.0.0.0", port=1, bilgi=lambda *_: None))


# ------------------------------------------------------------------ sohbet + canlı akış
def test_sohbet_canli_akis_ve_dis_mesajlar(kasa):
    Ayarlar(kasa).ayarla("panel.yoklama_saniye", 1)

    async def senaryo():
        async with Panel(kasa) as p:
            k = await p.akis()
            merhaba = await _bekle(k, "merhaba")
            assert merhaba["mesgul"] is False
            d, _ = await p.iste("POST", "/api/mesaj", {"metin": "selam Asistan"})
            assert d == 202
            kullanici = await _bekle(k, "mesaj")
            assert kullanici["rol"] == "kullanici" and kullanici["icerik"] == "selam Asistan" and kullanici["kanal"] == "panel"
            assert (await _bekle(k, "parca"))["metin"] == "mer"
            asistan = await _bekle(k, "mesaj")
            assert asistan["rol"] == "asistan" and asistan["icerik"] == "merhaba"
            assert (await _bekle(k, "bitti"))["model"] == "sahte"
            assert (await _bekle(k, "durum"))["mesgul"] is False

            # başka bir süreç (terminal) arşive yazdı: yoklama panele taşır
            p.ork.arsiv.ekle("kullanici", "terminalden yazdım", "cli")
            dis = await _bekle(k, "mesaj", zaman=5)
            assert dis["icerik"] == "terminalden yazdım" and dis["kanal"] == "cli"

            d, g = await p.iste("GET", "/api/mesajlar?adet=2")
            assert [m["icerik"] for m in g["mesajlar"]] == ["merhaba", "terminalden yazdım"] and g["daha_var"]
            d, g = await p.iste("GET", f"/api/mesajlar?once={g['mesajlar'][0]['id']}&adet=10")
            assert [m["icerik"] for m in g["mesajlar"]] == ["selam Asistan"]
            d, g = await p.iste("GET", f"/api/mesajlar?sonra={kullanici['id']}")
            assert [m["icerik"] for m in g["mesajlar"]] == ["merhaba", "terminalden yazdım"]
            assert (await p.iste("POST", "/api/mesaj", {"metin": "  "}))[0] == 400
    kos(senaryo)


def test_terminal_gecmisi_panelde_suruyor(kasa):
    """Asistan'nın isteği: arayüze geçerken tanışıklık baştan başlamasın."""
    async def terminal():
        ork = Orkestrator(kasa, saglayici_uret=lambda t, a, k: Sahte())
        async for _ in ork.mesaj("terminalde tanıştık", kanal="cli"):
            pass
        await ork.kapat()
    asyncio.run(terminal())

    sag = Sahte()

    async def senaryo():
        async with Panel(kasa, sag) as p:
            d, g = await p.iste("GET", "/api/mesajlar")
            assert [m["icerik"] for m in g["mesajlar"]] == ["terminalde tanıştık", "merhaba"]
            k = await p.akis()
            await p.iste("POST", "/api/mesaj", {"metin": "panelden devam"})
            await _bekle(k, "bitti")
    kos(senaryo)
    gecmis = [m.icerik.split("] ", 1)[-1] for m in sag.istekler[-1].mesajlar]
    assert gecmis == ["terminalde tanıştık", "merhaba", "panelden devam"]


# ------------------------------------------------------------------ ayarlar + kişilik
def test_ayarlar_api(kasa):
    async def senaryo():
        async with Panel(kasa) as p:
            d, g = await p.iste("GET", "/api/ayarlar")
            sekmeler = {s["ad"]: s["ayarlar"] for s in g["sekmeler"]}
            assert {"Modeller", "Hafıza", "Araçlar", "Panel"} <= set(sekmeler)
            port = next(a for a in sekmeler["Panel"] if a["anahtar"] == "panel.port")
            assert port["tur"] == "int" and port["yeniden_acilis"] and port["min"] == 1024
            assert (await p.iste("PUT", "/api/ayarlar/hafiza.bolum_ozeti_sayisi", {"deger": 12}))[0] == 200
            assert Ayarlar(kasa).al("hafiza.bolum_ozeti_sayisi") == 12
            assert p.ork.ayarlar.al("hafiza.bolum_ozeti_sayisi") == 12      # orkestratör yeniden okudu
            d, g = await p.iste("PUT", "/api/ayarlar/hafiza.bolum_ozeti_sayisi", {"deger": "on iki"})
            assert d == 400 and "int" in g["hata"]
            assert (await p.iste("PUT", "/api/ayarlar/yok.boyle", {"deger": 1}))[0] == 404
            assert (await p.iste("DELETE", "/api/ayarlar/hafiza.bolum_ozeti_sayisi"))[0] == 200
            assert Ayarlar(kasa).al("hafiza.bolum_ozeti_sayisi") == 8
    kos(senaryo)


def test_kisilik_api(kasa):
    async def senaryo():
        async with Panel(kasa) as p:
            d, g = await p.iste("GET", "/api/kisilik")
            turler = {a["ad"]: a["tur"] for a in g["alanlar"]}
            assert turler["mizah"] == "kaydirici" and turler["emoji"] == "secenek" and turler["serbest_metin"] == "uzun_metin"
            d, g = await p.iste("PUT", "/api/kisilik", {"alanlar": {"mizah": 9, "serbest_metin": 'Satır 1\n"tırnak"'}})
            assert d == 200 and "Neredeyse her fırsatta espri" in g["onizleme"] and '"tırnak"' in g["onizleme"]
            assert kisilik.yukle(kasa)["mizah"] == 9
            assert (await p.iste("PUT", "/api/kisilik", {"alanlar": {"mizah": 11}}))[0] == 400
            assert (await p.iste("PUT", "/api/kisilik", {"alanlar": {"uydurma": 1}}))[0] == 400
            assert kisilik.yukle(kasa)["mizah"] == 9                       # hatalı istek hiçbir şey yazmadı
            await p.iste("DELETE", "/api/kisilik/mizah")
            assert kisilik.yukle(kasa)["mizah"] == kisilik.varsayilan()["mizah"]
            assert kisilik.yukle(kasa)["serbest_metin"] == 'Satır 1\n"tırnak"'
            await p.iste("DELETE", "/api/kisilik")
            assert not (kasa.ayarlar / "kisilik.toml").exists()
    kos(senaryo)


def test_asistan_adi_panelde_kisilikten(kasa):
    async def senaryo():
        async with Panel(kasa) as p:
            assert (await p.iste("GET", "/api/durum"))[1]["asistan_adi"] == kisilik.varsayilan()["ad"]
            assert (await p.iste("PUT", "/api/kisilik", {"alanlar": {"ad": "Krayen"}}))[0] == 200
            assert (await p.iste("GET", "/api/durum"))[1]["asistan_adi"] == "Krayen"   # yeniden başlatmadan
    kos(senaryo)


# ------------------------------------------------------------------ hafıza uç noktaları
def test_hafiza_api(kasa):
    async def senaryo():
        async with Panel(kasa) as p:
            z = datetime(2026, 3, 10, tzinfo=timezone.utc)
            o = p.ork.olgular.ekle("tercih", "Kahveyi sade içer.", True, z)
            b = p.ork.bolumler.ata(p.ork.arsiv.ekle("kullanici", "Martılar simidimi kaptı"))
            p.ork.bolumler.kapat(b, "sessizlik")
            p.ork.bolumler.ozet_yaz(b, "martı özeti", "elle")
            e = p.ork.etiketler
            m1 = e.bul_veya_ekle("konu", "martılar", z)
            m2 = e.bul_veya_ekle("konu", "martı kuşu", z)
            e.bolume_ata(b, [{"tur": "konu", "ad": "martı kuşu"}], z)

            d, g = await p.iste("GET", "/api/olgular")
            assert [x["metin"] for x in g["olgular"]] == ["Kahveyi sade içer."]
            assert (await p.iste("PUT", f"/api/olgular/{o}", {"metin": "Kahveyi sütlü içer.", "kalici": False}))[0] == 200
            assert p.ork.olgular.al(o).metin == "Kahveyi sütlü içer." and not p.ork.olgular.al(o).kalici
            assert (await p.iste("PUT", f"/api/olgular/{o}", {"tur": "uydurma"}))[0] == 400
            assert (await p.iste("DELETE", f"/api/olgular/{o}"))[0] == 200
            assert (await p.iste("DELETE", f"/api/olgular/{o}"))[0] == 404

            d, g = await p.iste("GET", "/api/bolumler")
            assert g["bolumler"][0]["etiketler"] == ["konu:martı kuşu"]
            d, g = await p.iste("GET", f"/api/bolumler/{b}")
            assert g["ozet"] == "martı özeti" and g["mesajlar"][0]["icerik"] == "Martılar simidimi kaptı"
            d, g = await p.iste("GET", "/api/ara?metin=martı")
            assert [s["id"] for s in g["sonuclar"]] == [b] and g["sonuclar"][0]["eslesen"]
            assert (await p.iste("GET", "/api/ara"))[0] == 400

            assert (await p.iste("POST", f"/api/etiketler/{m2}/birlestir", {"hedef": m1}))[0] == 200
            d, g = await p.iste("GET", "/api/etiketler")
            tek = g["etiketler"][0]
            assert len(g["etiketler"]) == 1 and tek["bolum_sayisi"] == 1 and "marti kusu" in tek["takma_adlar"]
            assert (await p.iste("PUT", f"/api/etiketler/{m1}", {"ad": "Martılar"}))[0] == 200
            assert e.liste()[0].ad == "Martılar"
            assert (await p.iste("POST", f"/api/etiketler/{m1}/birlestir", {"hedef": m1}))[0] == 400
            assert (await p.iste("DELETE", f"/api/etiketler/{m1}"))[0] == 200
            assert e.liste() == [] and e.bolumun(b) == []
    kos(senaryo)


# ------------------------------------------------------------------ Asistan'nın 2. isteği: yetenekler + eksik_bildir
def test_yetenekler_metni(kasa):
    hepsi = kayit.gruptakiler("hafiza") + kayit.gruptakiler("sistem")
    m = yetenekler.metin(hepsi, "Metehan")
    assert f"## Yeteneklerin (Tavren {tavren.__version__})" in m
    assert f"Araçların ({len(hepsi)}) tanımlarıyla" in m and "`hafizada_ara` aracı" not in m  # v0.18.3
    assert "Hatırlatma/zamanlanmış görev" in m and "Uyandırma kelimesiyle" in m and "skill'ini oku" not in m
    assert "arama açıkken) (planlanan: v0.9.x)" in m and "sesli_gonder ile" in m and "Hatırlatıcı" not in m
    assert "uygulama-bilgisi` skill'ini oku" in yetenekler.metin(hepsi + ("skill_oku",), "Metehan")
    assert "yetkim / aracım yok" in m and "eksik_bildir` ile not al" in m
    aracsiz = yetenekler.metin((), "Metehan")
    assert "ham dökümünü arayıp okumak" in aracsiz and "eksik_bildir` ile not al" not in aracsiz


def test_eksik_bildir_dosyaya_yazar_ve_okunur(kasa):
    b = AracBaglami(kasa=kasa, arama=None, saat=lambda: datetime(2026, 11, 18, 10, 0, tzinfo=timezone.utc))
    arac = kayit.bul("eksik_bildir")
    assert "Not edildi" in arac.calistir(b, {"ne": "internette arama", "neden": "hava durumu soruldu"})
    arac.calistir(b, {"ne": "hatırlatıcı"})
    with pytest.raises(ValueError):
        arac.calistir(b, {"ne": "  "})
    liste = sistem_araclari.eksikler(kasa)
    assert [(e.ne, e.neden) for e in liste] == [("internette arama", "hava durumu soruldu"), ("hatırlatıcı", None)]
    assert sistem_araclari.dosya(kasa).parent == kasa.asistan_alani



def test_eksik_sil(kasa):
    """v0.15.1 (kullanıcı isteği): asistan eksikleri silebilir; panelden de silinir; silinen yedeğe gider."""
    b = AracBaglami(kasa=kasa, arama=None, saat=lambda: datetime(2026, 11, 21, 9, 0, tzinfo=timezone.utc))
    bildir, sil = kayit.bul("eksik_bildir"), kayit.bul("eksik_sil")
    assert "boş" in sil.calistir(b, {})
    for ne in ("Görsel görme", "Takvime erişim", "Takvim düzenleme"):
        bildir.calistir(b, {"ne": ne})
    assert "Takvime erişim" in sil.calistir(b, {})  # ne boş: listeler, silmez
    assert len(sistem_araclari.eksikler(kasa)) == 3
    assert "Eşleşen eksik yok" in sil.calistir(b, {"ne": "uçak"})
    with pytest.raises(ValueError, match="Birden fazla"):
        sil.calistir(b, {"ne": "takvim"})
    assert sil.calistir(b, {"ne": "GÖRSEL gorme"}) == "Silindi (1): Görsel görme"  # Türkçe harf/büyük-küçük farkı yok
    assert sil.calistir(b, {"ne": "takvim", "tumu": True}).startswith("Silindi (2)")
    assert sistem_araclari.eksikler(kasa) == []
    assert sistem_araclari.dosya(kasa).read_text(encoding="utf-8").startswith("# Eksikler")  # başlık kalır
    yedek = (kasa.yedekler / "eksikler_silinen.md").read_text(encoding="utf-8")
    assert "Görsel görme" in yedek and "silen: Asistan" in yedek

    async def senaryo():
        bildir.calistir(b, {"ne": "Uçuş takibi", "neden": "soruldu"})
        e = sistem_araclari.eksikler(kasa)[0]
        async with Panel(kasa) as p:
            assert (await p.iste("DELETE", "/api/eksikler", {"zaman": e.zaman, "ne": e.ne}))[0] == 200
            assert (await p.iste("DELETE", "/api/eksikler", {"zaman": e.zaman, "ne": e.ne}))[0] == 404
            assert (await p.iste("GET", "/api/eksikler"))[1]["eksikler"] == []
    asyncio.run(senaryo())


def test_sistem_promptunda_yetenekler(kasa):
    s = Sahte(arac=True)
    ork = Orkestrator(kasa, saglayici_uret=lambda t, a, k: s)

    async def senaryo():
        async for _ in ork.mesaj("selam"):
            pass
        await ork.kapat()

    asyncio.run(senaryo())
    istek = s.istekler[0]
    assert "eksik_bildir" in istek.araclar and "## Yeteneklerin" in istek.sistem


# ------------------------------------------------------------------ v0.6: onay, işlem günlüğü, dışa aktarım
def test_panel_onay_islemler_disa_aktar(kasa):
    from tavren.araclar import islem_gunlugu

    async def senaryo():
        async with Panel(kasa) as p:
            k = await p.akis()
            await _bekle(k, "merhaba")
            gorev = asyncio.create_task(p.ork.onay.iste("komut_calistir", "Komut çalıştırma", "dir"))
            o = await _bekle(k, "onay")
            assert o["ozet"] == "Komut çalıştırma" and o["ayrinti"] == "dir"
            d, g = await p.iste("GET", "/api/onaylar")
            assert [x["kimlik"] for x in g["onaylar"]] == [o["kimlik"]]
            assert (await p.iste("POST", f"/api/onaylar/{o['kimlik']}", {"onay": True}))[0] == 200
            assert await gorev == (True, "kullanıcı onayladı")
            assert (await _bekle(k, "onay_kapandi"))["kimlik"] == o["kimlik"]
            assert (await p.iste("POST", f"/api/onaylar/{o['kimlik']}", {"onay": False}))[0] == 404

            islem_gunlugu.ekle(p.ork._db, datetime(2026, 11, 18, tzinfo=timezone.utc), "komut_calistir",
                               {"komut": "dir"}, "Çıkış kodu: 0", "onaylandi", 12)
            d, g = await p.iste("GET", "/api/islemler")
            assert g["islemler"][0]["arac"] == "komut_calistir" and g["islemler"][0]["girdi"] == {"komut": "dir"}

            p.ork.arsiv.ekle("kullanici", "dışa aktarılacak")
            d, g = await p.iste("POST", "/api/disa-aktar", {})
            assert d == 200 and g["mesaj"] == 1 and "Disa_Aktarim" in g["klasor"]
    kos(senaryo)
