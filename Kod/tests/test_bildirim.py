"""v0.10.1: Web Push (RFC 8291 şifreleme, VAPID, abonelik, önde-iken kuralı, panel olayları) + görev başına
Telegram tercihi ve telegram_atla."""

import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest

from tavren.araclar import kayit
from tavren.araclar.kayit import AracHatasi, calistir_denetimli
from tavren.araclar.mcp_sunucu import baglam_kur
from tavren.cekirdek.ayarlar import Ayarlar
from tavren.cekirdek.gorevler import Gorevler, ozet_satiri
from tavren.cekirdek.kasa import Kasa
from tavren.istemciler.panel import bildirim as bm
from tavren.saglayicilar.temel import Bitti, MetinParcasi, Saglayici, Yetenekler

from test_panel import Panel, _bekle, kos

pytest.importorskip("cryptography")
from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature  # noqa: E402
from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: E402

Z = datetime(2026, 11, 19, 10, 0, tzinfo=timezone.utc)


@pytest.fixture
def kasa(tmp_path):
    return Kasa.olustur(tmp_path / "K")


# ------------------------------------------------------------------ tarayıcı tarafı (test için)
class Tarayici:
    """Bir push aboneliğinin tarayıcı tarafı: anahtarlar + gelen iletiyi çözme (RFC 8291)."""

    def __init__(self):
        self.ozel = ec.generate_private_key(ec.SECP256R1())
        self.acik = self.ozel.public_key().public_bytes(serialization.Encoding.X962,
                                                        serialization.PublicFormat.UncompressedPoint)
        self.auth = b"0123456789abcdef"

    @property
    def anahtarlar(self):
        return {"p256dh": bm.b64(self.acik), "auth": bm.b64(self.auth)}

    def coz(self, ileti: bytes) -> dict:
        tuz, idlen = ileti[:16], ileti[20]
        as_acik = ileti[21:21 + idlen]
        sifreli = ileti[21 + idlen:]
        ortak = self.ozel.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_acik))
        ikm = bm._hkdf(self.auth, ortak, b"WebPush: info\x00" + self.acik + as_acik, 32)
        cek = bm._hkdf(tuz, ikm, b"Content-Encoding: aes128gcm\x00", 16)
        nonce = bm._hkdf(tuz, ikm, b"Content-Encoding: nonce\x00", 12)
        duz = AESGCM(cek).decrypt(nonce, sifreli, None)
        assert duz.endswith(b"\x02")
        return json.loads(duz[:-1])


class Servis:
    """Sahte push servisi: gönderilenleri toplar, istenen durum kodunu döndürür."""

    def __init__(self):
        self.gelenler: list[tuple[str, bytes, str, str]] = []
        self.durum: dict[str, int] = {}

    def __call__(self, endpoint, govde, yetki, aciliyet):
        self.gelenler.append((endpoint, govde, yetki, aciliyet))
        return self.durum.get(endpoint, 201), ""


# ------------------------------------------------------------------ protokol
def test_rfc8291_ornegi():
    """RFC 8291 Ek A'daki resmi örnek, bayt bayt."""
    ozel = ec.derive_private_key(int.from_bytes(bm.b64c("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), "big"),
                                 ec.SECP256R1())
    ileti = bm.sifrele(bm.b64c("V2hlbiBJIGdyb3cgdXAsIEkgd2FudCB0byBiZSBhIHdhdGVybWVsb24"),
                       "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
                       "BTBZMqHH6r4Tts7J_aSIgg", tuz=bm.b64c("DGv6ra1nlYgDCS1FRnbzlw"), gecici_ozel=ozel)
    assert bm.b64(ileti) == (
        "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_y"
        "l95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")
    t = Tarayici()
    assert t.coz(bm.sifrele(json.dumps({"a": "ğüş"}).encode(), **t.anahtarlar)) == {"a": "ğüş"}
    with pytest.raises(bm.BildirimHatasi):
        bm.sifrele(b"x", "kisa", "kisa")


def test_vapid_imza_ve_kalici_anahtar(tmp_path):
    a = bm.Anahtarlar(tmp_path / "bildirim.json")
    assert bm.Anahtarlar(tmp_path / "bildirim.json").acik == a.acik  # dosyadan aynı anahtar
    yetki = a.yetki("https://web.push.apple.com/abc/def", "mailto:asistan@example.org", simdi=1_000_000)
    t_kismi, k_kismi = yetki.removeprefix("vapid t=").split(", k=")
    assert k_kismi == a.acik
    bas, govde, imza = t_kismi.split(".")
    assert json.loads(bm.b64c(bas)) == {"typ": "JWT", "alg": "ES256"}
    iddia = json.loads(bm.b64c(govde))
    assert iddia == {"aud": "https://web.push.apple.com", "exp": 1_000_000 + 12 * 3600, "sub": "mailto:asistan@example.org"}
    ham = bm.b64c(imza)
    acik = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), bm.b64c(a.acik))
    acik.verify(encode_dss_signature(int.from_bytes(ham[:32], "big"), int.from_bytes(ham[32:], "big")),
                f"{bas}.{govde}".encode(), ec.ECDSA(hashes.SHA256()))  # hata yoksa geçerli


def test_endpoint_dogrulama():
    assert bm.endpoint_dogrula("https://fcm.googleapis.com/fcm/send/x").startswith("https://fcm")
    for kotu in ("http://fcm.googleapis.com/x", "https://localhost/x", "https://127.0.0.1/x", "https://192.168.1.5/x",
                 "https://[::1]/x", "https://yazici.local/x", "", "ftp://a/b"):
        with pytest.raises(bm.BildirimHatasi):
            bm.endpoint_dogrula(kotu)


# ------------------------------------------------------------------ Bildirici
def _bildirici(kasa, servis):
    b = baglam_kur(kasa)
    a = Ayarlar(kasa)
    return bm.Bildirici(b.arama.db, kasa.sistem / "bildirim.json", lambda ad: Ayarlar(kasa).al(ad), lambda: Z, servis), a


def test_bildirici_hedefler_onde_iken_ve_hatalar(kasa):
    servis = Servis()
    b, a = _bildirici(kasa, servis)
    tel, pc = Tarayici(), Tarayici()
    b.abone_ekle("https://push.example/tel", **tel.anahtarlar, cihaz="tel", ad="iPhone · Safari")
    b.abone_ekle("https://push.example/pc", **pc.anahtarlar, cihaz="pc", ad="Windows · Edge")
    b.abone_ekle("https://push.example/tel", **tel.anahtarlar, cihaz="tel", ad="iPhone · Safari")  # aynı: güncellenir
    assert len(b.abonelikler()) == 2

    async def senaryo():
        assert await b.bildir("cevap", "Asistan", "Merhaba " + "uzun " * 200, "cevap", "/#sohbet") == 2
        endpoint, ileti, yetki, aciliyet = servis.gelenler[0]
        v = tel.coz(ileti) if endpoint.endswith("tel") else pc.coz(ileti)
        assert v["baslik"] == "Asistan" and v["url"] == "/#sohbet" and v["tur"] == "cevap"
        assert len(v["govde"]) <= 300 and v["govde"].endswith("…") and aciliyet == "normal"
        assert yetki.startswith("vapid t=")

        # panel bilgisayarda önde: "hepsi" kipinde kimseye gitmez, "cihaz" kipinde yalnız telefona
        servis.gelenler.clear()
        b.gorunurluk("pc", True)
        assert await b.bildir("hatirlatma", "⏰", "su iç") == 0
        a.ayarla("bildirim.onde_iken", "cihaz")
        assert await b.bildir("hatirlatma", "⏰", "su iç") == 1 and servis.gelenler[0][0].endswith("tel")
        assert servis.gelenler[0][3] == "high"
        b.gorunurluk("pc", False)
        servis.gelenler.clear()
        assert await b.bildir("deneme", "x", "y") == 2

        # tür ayarı kapalı / genel kapalı / Telegram cevapları varsayılan kapalı
        a.ayarla("bildirim.cevaplar", False)
        assert await b.bildir("cevap", "x", "y") == 0
        assert await b.bildir("telegram_cevap", "x", "y") == 0
        a.ayarla("bildirim.etkin", False)
        assert await b.bildir("onay", "x", "y") == 0
        assert await b.bildir("deneme", "x", "y") == 2  # deneme her zaman
        a.ayarla("bildirim.etkin", True)

        # 410 = abonelik geçersiz: silinir; diğer hatalar sayılır, HATA_SINIRI'nda silinir
        servis.durum["https://push.example/pc"] = 410
        servis.durum["https://push.example/tel"] = 500
        await b.bildir("onay", "x", "y")
        kalan = b.abonelikler()
        assert [x.cihaz for x in kalan] == ["tel"] and kalan[0].hata_sayisi == 1 and "500" in kalan[0].son_hata
        for _ in range(bm.HATA_SINIRI):
            await b.bildir("onay", "x", "y")
        assert b.abonelikler() == []
    asyncio.run(senaryo())
    b.db.close()


def test_gorunurluk_suresi_dolar(kasa, monkeypatch):
    b, _ = _bildirici(kasa, Servis())
    b.gorunurluk("pc", True)
    assert b.onde_olanlar() == {"pc"}
    t = bm.time.monotonic() + bm.GORUNURLUK_SURESI + 1
    monkeypatch.setattr(bm.time, "monotonic", lambda: t)
    assert b.onde_olanlar() == set()
    b.db.close()


# ------------------------------------------------------------------ panel
class SahteTelegram:
    def __init__(self):
        self.gidenler = []

    async def bildir(self, metin):
        self.gidenler.append(metin)

    async def sesli_bildir(self, dosya):
        self.gidenler.append(("ses", dosya))


async def _gelsin(servis, adet=1, zaman=3.0):
    for _ in range(int(zaman / 0.05)):
        if len(servis.gelenler) >= adet:
            return
        await asyncio.sleep(0.05)
    raise AssertionError(f"{adet} bildirim beklendi, {len(servis.gelenler)} geldi")


def test_panel_bildirim_api_ve_olaylar(kasa):
    async def senaryo():
        async with Panel(kasa) as p:
            servis = Servis()
            p.api.bildirici._gonderici = servis
            tel = Tarayici()

            d, g = await p.iste("GET", "/api/bildirim")
            assert d == 200 and g["kurulu"] and len(bm.b64c(g["acik_anahtar"])) == 65 and g["abonelikler"] == []
            assert g["https"]  # localhost güvenli bağlam
            d, g = await p.iste("POST", "/api/bildirim/abone",
                                {"abonelik": {"endpoint": "http://127.0.0.1:9/x", "keys": tel.anahtarlar}, "cihaz": "tel"})
            assert d == 400  # yerel/https olmayan adres reddedilir
            d, g = await p.iste("POST", "/api/bildirim/abone", {"abonelik": {"endpoint": "https://push.example/tel",
                                "keys": tel.anahtarlar}, "cihaz": "tel", "ad": "iPhone · Safari"})
            assert d == 200
            d, g = await p.iste("GET", "/api/bildirim")
            assert g["abonelikler"][0]["ad"] == "iPhone · Safari" and g["abonelikler"][0]["servis"] == "push.example"

            d, g = await p.iste("POST", "/api/bildirim/dene")
            assert g == {"gonderilen": 1, "abonelik": 1} and tel.coz(servis.gelenler[-1][1])["tur"] == "deneme"

            # panelden mesaj -> cevap bildirimi (metin görünür)
            servis.gelenler.clear()
            akis = await p.akis()
            assert (await p.iste("POST", "/api/mesaj", {"metin": "selam"}))[0] == 202
            await _bekle(akis, "bitti")
            await _gelsin(servis)
            v = tel.coz(servis.gelenler[0][1])
            assert v["tur"] == "cevap" and v["govde"] == "merhaba" and v["baslik"] == "Asistan"

            # panel bu cihazda önde: cevap bildirimi gitmez
            servis.gelenler.clear()
            assert (await p.iste("POST", "/api/bildirim/gorunurluk", {"cihaz": "pc", "gorunur": True}))[0] == 200
            await p.iste("POST", "/api/mesaj", {"metin": "yine selam"})
            await _bekle(akis, "bitti")
            await asyncio.sleep(0.3)
            assert servis.gelenler == []
            await p.iste("POST", "/api/bildirim/gorunurluk", {"cihaz": "pc", "gorunur": False})

            # onay sorusu -> bildirim
            soru = asyncio.create_task(p.ork.onay.iste("komut_calistir", "Komut: dir", "dir"))
            await _gelsin(servis)
            v = tel.coz(servis.gelenler[0][1])
            assert v["tur"] == "onay" and v["govde"] == "Komut: dir" and servis.gelenler[0][3] == "high"
            soru.cancel()

            # Asistan'nın skill değişikliği -> bildirim (panelin kendi değişikliği değil)
            servis.gelenler.clear()
            b = baglam_kur(kasa)
            calistir_denetimli(kayit.bul("skill_yaz"), b, {"ad": "plan", "aciklama": "Şu durumda oku: plan.", "icerik": "x"})
            b.arama.db.close()
            await _gelsin(servis, zaman=5)
            assert tel.coz(servis.gelenler[0][1])["tur"] == "skill"
            await p.iste("PUT", "/api/skiller/plan", {"aciklama": "Şu durumda oku: plan.", "icerik": "y"})
            await asyncio.sleep(0.3)
            assert len(servis.gelenler) == 1

            # abonelik silme
            no = p.api.bildirici.abonelikler()[0].id
            assert (await p.iste("DELETE", f"/api/bildirim/abone/{no}"))[0] == 200
            assert (await p.iste("DELETE", "/api/bildirim/abone", {"endpoint": "https://push.example/yok"}))[0] == 404

            # statik dosyalar: service worker, manifest, simge
            for yol, tur in (("/sw.js", "javascript"), ("/manifest.webmanifest", "manifest+json"),
                             ("/ikon-192.png", "image/png")):
                r, w = await asyncio.open_connection("127.0.0.1", p.port)
                w.write(f"GET {yol} HTTP/1.1\r\nHost: 127.0.0.1:{p.port}\r\n\r\n".encode())
                await w.drain()
                bas = (await r.read()).partition(b"\r\n\r\n")[0].decode().lower()
                w.close()
                assert " 200 " in bas.split("\r\n")[0] and tur in bas, (yol, bas)
    kos(senaryo)


# ------------------------------------------------------------------ görevlerde Telegram tercihi
class GorevSaglayici(Saglayici):
    """Görev talimatına göre telegram_atla'yı (köprüdeki işleyiciyi) çağıran sahte model."""

    def __init__(self):
        self.ork = None
        self.yetenekler = Yetenekler(arac=False)

    @classmethod
    def ayarlardan(cls, model, ayarlar, kasa):
        raise NotImplementedError

    async def sohbet(self, istek):
        son = istek.mesajlar[-1].icerik
        if "SESSIZ" in son:
            cevap = await self.ork._teslim_istegi({"tur": "teslim", "telegram": False})
            assert cevap["tamam"]
        yield MetinParcasi("yağmur yok")
        yield Bitti("yağmur yok", "sahte")


def test_gorev_telegram_tercihi_ve_telegram_atla(kasa):
    async def senaryo():
        model = GorevSaglayici()
        async with Panel(kasa, model) as p:
            model.ork = p.ork
            tg = SahteTelegram()
            p.api.telegram = tg
            servis = Servis()
            p.api.bildirici._gonderici = servis
            p.api.bildirici.abone_ekle("https://push.example/tel", **Tarayici().anahtarlar, cihaz="tel", ad="tel")
            gr = Gorevler(p.ork._db)
            simdi = datetime.now(timezone.utc)
            yerel = (simdi + timedelta(hours=1)).astimezone().replace(tzinfo=None)

            h1 = gr.ekle("hatirlatma", "Su iç.", yerel, simdi)
            h2 = gr.ekle("hatirlatma", "Sessiz hatırlatma.", yerel, simdi, telegram=False)
            assert h1.telegram and not h2.telegram and "[Telegram'a gitmez]" in ozet_satiri(h2)
            await p.api.gorev_calistir(h1, timedelta(0))
            await p.api.gorev_calistir(h2, timedelta(0))
            assert tg.gidenler == ["⏰ Su iç."]
            await _gelsin(servis, 2)  # iki hatırlatma da push olarak gider (Telegram tercihinden bağımsız)

            # görev: Asistan telegram_atla derse o seferlik Telegram'a gitmez, sohbete ve bildirime gider
            tg.gidenler.clear()
            g1 = gr.ekle("gorev", "Hava durumuna bak SESSIZ", yerel, simdi)
            g2 = gr.ekle("gorev", "Hava durumuna bak", yerel, simdi)
            assert await p.api.gorev_calistir(g1, timedelta(0)) is None
            assert tg.gidenler == []
            assert await p.api.gorev_calistir(g2, timedelta(0)) is None
            assert tg.gidenler == ["yağmur yok"]

            # konuşma sırasında telegram_atla anlamsız
            assert not (await p.ork._teslim_istegi({}))["tamam"]

            # genel ayar kapalıysa hiçbiri
            tg.gidenler.clear()
            p.ork.ayarlar.ayarla("gorevler.telegram", False)
            await p.api.gorev_calistir(gr.ekle("hatirlatma", "x", yerel, simdi), timedelta(0))
            assert tg.gidenler == []

            # panel API: oluştururken ve sonradan
            d, g = await p.iste("POST", "/api/gorevler", {"tur": "hatirlatma", "metin": "y",
                                "zaman": f"{yerel:%Y-%m-%dT%H:%M}", "telegram": False})
            assert d == 201 and g["gorev"]["telegram"] is False
            no = g["gorev"]["id"]
            assert (await p.iste("PUT", f"/api/gorevler/{no}", {"telegram": True}))[0] == 200
            assert gr.al(no).telegram
            assert (await p.iste("PUT", f"/api/gorevler/{no}", {}))[0] == 400
            assert (await p.iste("PUT", "/api/gorevler/99999", {"telegram": True}))[0] == 404
    kos(senaryo)


def test_gorev_kur_telegram_parametresi_ve_telegram_atla_araci(kasa):
    b = baglam_kur(kasa)
    metin, hata = calistir_denetimli(kayit.bul("gorev_kur"), b,
                                     {"metin": "Su iç.", "dakika_sonra": 30, "telegram": False})
    assert not hata and "[Telegram'a gitmez]" in metin
    assert not Gorevler(b.arama.db).bekleyenler()[0].telegram
    metin, hata = calistir_denetimli(kayit.bul("gorev_kur"), b, {"metin": "Çay.", "dakika_sonra": 30, "telegram": "false"})
    assert not Gorevler(b.arama.db).bekleyenler()[1].telegram
    b.kopru = None
    metin, hata = calistir_denetimli(kayit.bul("telegram_atla"), b, {"neden": "yağmur yok"})
    assert hata and "ana sürecine" in metin
    b.kopru = lambda istek: {"tamam": True, "neden": "Tamam"} if istek == {"tur": "teslim", "telegram": False,
                                                                         "neden": "yağmur yok"} else {}
    assert calistir_denetimli(kayit.bul("telegram_atla"), b, {"neden": "yağmur yok"}) == ("Tamam", False)
    b.arama.db.close()


def test_paket_yokken_panel_calisir(kasa, monkeypatch):
    monkeypatch.setattr(bm, "eksik", lambda: "Bildirim paketi kurulu değil")

    async def senaryo():
        async with Panel(kasa) as p:
            d, g = await p.iste("GET", "/api/bildirim")
            assert d == 200 and not g["kurulu"] and g["acik_anahtar"] is None and "kurulu değil" in g["neden"]
            assert (await p.iste("POST", "/api/bildirim/dene"))[0] == 400
            akis = await p.akis()
            await p.iste("POST", "/api/mesaj", {"metin": "selam"})
            await _bekle(akis, "bitti")  # sohbet etkilenmez
    kos(senaryo)
