"""v0.19: uyandırma — modun arka plan işlevi / aracı ya da yerel script asistanı kendiliğinden çalıştırır."""

import asyncio
import json

import pytest

from test_panel import Panel, hesap_bagla
from test_telegram import BEN, Ortam, Sahte as TgSahte, bekle

from tavren import modlar
from tavren.araclar import islem_gunlugu, kayit
from tavren.araclar.kayit import AracBaglami, AracHatasi, calistir_denetimli
from tavren.araclar.mcp_sunucu import baglam_kur
from tavren.cekirdek import uyandirma
from tavren.cekirdek.ayarlar import Ayarlar
from tavren.cekirdek.kasa import Kasa
from tavren.istemciler import cli


@pytest.fixture
def kasa(tmp_path):
    k = Kasa.olustur(tmp_path / "K")
    a = Ayarlar(k)
    a.ayarla("telegram.yoklama_saniye", 1)
    a.ayarla("telegram.duzenleme_saniye", 0.5)
    a.ayarla("gorevler.etkin", False)
    return k


def kos(f):
    return asyncio.run(f())


def _gunluk(db):
    return [x for x in islem_gunlugu.liste(db, 100) if x.arac == "uyandir"]


# ------------------------------------------------------------------ kurallar
def test_sinirlayici_kaynak_basina_ve_toplam():
    zaman = [0.0]
    s = uyandirma.Sinirlayici(lambda: zaman[0])
    s.dene("mod:a", 2, 3)
    s.dene("mod:a", 2, 3)
    with pytest.raises(uyandirma.SinirAsildi, match="mod:a"):
        s.dene("mod:a", 2, 3)
    s.dene("mod:b", 2, 3)
    with pytest.raises(uyandirma.SinirAsildi, match="toplam"):
        s.dene("mod:c", 2, 3)
    zaman[0] = 60.0  # pencere kaydı: bir dakika sonra yine olur
    s.dene("mod:a", 2, 3)
    s.dene("mod:c", 2, 3)


def test_izinli_adres_ve_metin():
    assert uyandirma.izinli_adres("127.0.0.1", {})
    assert uyandirma.izinli_adres("::1", {})
    assert uyandirma.izinli_adres("::ffff:127.0.0.1", {})
    assert uyandirma.izinli_adres("100.101.5.7", {})            # Tailscale (CGNAT)
    assert uyandirma.izinli_adres("fd7a:115c:a1e0::12", {})     # Tailscale IPv6
    assert not uyandirma.izinli_adres("192.168.1.20", {})
    assert not uyandirma.izinli_adres("8.8.8.8", {})
    assert not uyandirma.izinli_adres("bozuk", {})
    # Funnel / vekil üzerinden gelen istek yerel görünse de reddedilir
    assert not uyandirma.izinli_adres("127.0.0.1", {"x-forwarded-for": "1.2.3.4"})
    assert not uyandirma.izinli_adres("127.0.0.1", {"tailscale-funnel-request": "?1"})
    assert uyandirma.metni_dogrula("  selam ", 10) == "selam"
    with pytest.raises(uyandirma.UyandirmaHatasi):
        uyandirma.metni_dogrula("   ", 10)
    with pytest.raises(uyandirma.UyandirmaHatasi, match="uzun"):
        uyandirma.metni_dogrula("x" * 11, 10)
    assert uyandirma.kaynak_etiketi("Benim Script'im!") == "benim_script_im_"
    assert uyandirma.kaynak_etiketi("") == "bilinmiyor"


def test_token(tmp_path):
    s = tmp_path / "Sistem"
    assert not uyandirma.token_var(s) and not uyandirma.token_dogru(s, "x")
    t = uyandirma.token_olustur(s, "2026-11-22T10:00:00")
    assert t.startswith("vu_") and uyandirma.token_var(s)
    assert uyandirma.token_dogru(s, t) and not uyandirma.token_dogru(s, t + "x") and not uyandirma.token_dogru(s, None)
    assert t not in (s / uyandirma.DOSYA_ADI).read_text(encoding="utf-8")  # yalnızca özeti saklanır
    t2 = uyandirma.token_olustur(s, "2026-11-22T11:00:00")
    assert not uyandirma.token_dogru(s, t) and uyandirma.token_dogru(s, t2)
    assert uyandirma.token_kaldir(s) and not uyandirma.token_var(s) and not uyandirma.token_kaldir(s)


def test_baglam_uyandir_kopru_ve_hatalar(kasa):
    b = AracBaglami(kasa=kasa, arama=None)
    with pytest.raises(AracHatasi, match="panel"):
        b.uyandir("x")
    with pytest.raises(AracHatasi, match="veri_klasoru"):
        b.veri_klasoru()
    giden = []
    b.kopru = lambda istek: giden.append(istek) or {"tamam": True, "neden": "kuyrukta"}
    assert b.uyandir("bak", telegram=True) == "kuyrukta"
    assert giden == [{"tur": "uyandir", "metin": "bak", "telegram": True, "kaynak": "asistan:arac"}]
    b.kopru = lambda istek: {"tamam": False, "neden": "Sınır: çok sık"}
    with pytest.raises(AracHatasi, match="Sınır"):
        b.uyandir("bak")
    b.mod = "deneme"
    assert b.veri_klasoru() == kasa.sistem / "Mod_Verisi" / "deneme" and b.veri_klasoru().is_dir()
    cagri = []
    b.uyandirici = lambda m, t, k: cagri.append((m, t, k)) or "tamam"
    assert b.uyandir("x") == "tamam" and cagri == [("x", False, "mod:deneme")]


# ------------------------------------------------------------------ panel: çalıştırma, Telegram, günlük, sınır
def test_uyandirma_telegram_sohbet_gunluk_ve_sinir(kasa):
    async def f():
        async with Ortam(kasa, TgSahte(("Bugün 7 saati ", "geçtin, mola ver."))) as o:
            sonuc = await o.api.uyandir("Ekran süresi 7 saati geçti; kullanıcıyı uyar.", True, "mod:ekran_suresi")
            assert "Telegram" in sonuc
            await bekle(lambda: o.tg.gonderilen(BEN) == ["Bugün 7 saati geçtin, mola ver."])
            son = o.ork.arsiv.son(10)
            assert [(m.rol, m.kanal) for m in son] == [("kullanici", "uyandirma"), ("asistan", "uyandirma")]
            assert son[0].ek == {"uyandirma": True, "kaynak": "mod:ekran_suresi"}
            # model talimatı kaynağıyla etiketli görür
            assert o.saglayici.istekler[-1].mesajlar[-1].icerik.endswith(
                "· uyandırma: mod:ekran_suresi] Ekran süresi 7 saati geçti; kullanıcıyı uyar.")
            # telegram=False: yalnızca sohbete
            await o.api.uyandir("ikinci", False, "mod:ekran_suresi")
            await bekle(lambda: o.ork.arsiv.sayi() == 4)
            await asyncio.sleep(0.2)
            assert len(o.tg.gonderilen(BEN)) == 1
            # üçüncüsü aynı dakikada: sınır
            with pytest.raises(uyandirma.SinirAsildi):
                await o.api.uyandir("üçüncü", True, "mod:ekran_suresi")
            g = _gunluk(o.ork._db)
            assert [x.durum for x in g] == ["reddedildi", "serbest", "serbest"]
            assert g[-1].girdi["kaynak"] == "mod:ekran_suresi" and g[-1].girdi["telegram"] is True
            # boş metin ve kapalı ayar reddedilir
            with pytest.raises(uyandirma.UyandirmaHatasi):
                await o.api.uyandir("  ", False, "mod:baska")
            o.ork.ayarlar.ayarla("uyandirma.etkin", False)
            with pytest.raises(uyandirma.UyandirmaHatasi, match="kapalı"):
                await o.api.uyandir("x", False, "mod:baska")
    kos(f)


def test_telegram_atla_uyandirmada_calisir(kasa):
    async def f():
        async with Ortam(kasa) as o:
            o.ork._tur_kanal = "uyandirma"
            assert (await o.ork._teslim_istegi({}))["tamam"] is True
            o.ork._tur_kanal = "panel"
            assert (await o.ork._teslim_istegi({}))["tamam"] is False
    kos(f)


def test_kopru_isleyicisi(kasa):
    async def f():
        async with Panel(kasa) as p:
            assert "uyandir" in p.ork.onay.isleyiciler
            c = await p.api._uyandir_koprusu({"metin": "selam", "telegram": False, "kaynak": "asistan:arac"})
            assert c["tamam"] is True
            await bekle(lambda: p.ork.arsiv.sayi() == 2)
            await p.api._uyandir_koprusu({"metin": "a", "kaynak": "asistan:arac"})
            c = await p.api._uyandir_koprusu({"metin": "b", "kaynak": "asistan:arac"})
            assert c["tamam"] is False and "Sınır" in c["neden"]
    kos(f)


# ------------------------------------------------------------------ HTTP ucu
def test_http_ucu_yetki_adres_sinir(kasa):
    async def f():
        async with Panel(kasa) as p:
            hesap_bagla(p.ork.kasa)
            govde = {"metin": "Script: yedekleme bitti, kullanıcıya söyle.", "telegram": False, "kaynak": "Yedek"}
            d, v = await p.iste("POST", "/api/uyandir", govde)
            assert d == 401 and "token" in v["hata"]
            token = uyandirma.token_olustur(kasa.sistem, "2026-11-22T10:00:00")
            d, v = await p.iste("POST", "/api/uyandir", govde, {"X-Asistan-Token": token})
            assert d == 202 and v["kaynak"] == "http:127.0.0.1:yedek"
            await bekle(lambda: p.ork.arsiv.sayi() == 2)
            assert p.ork.arsiv.son(2)[0].kanal == "uyandirma"
            d, v = await p.iste("POST", "/api/uyandir", govde, {"Authorization": f"Bearer {token}"})
            assert d == 202
            d, v = await p.iste("POST", "/api/uyandir", govde, {"X-Asistan-Token": token})
            assert d == 429 and v["kod"] == "sinir"
            # başka kaynak adı ayrı sayılır; tünel/vekil başlığı reddedilir
            d, _ = await p.iste("POST", "/api/uyandir", {**govde, "kaynak": "diger"}, {"X-Asistan-Token": token})
            assert d == 202
            d, v = await p.iste("POST", "/api/uyandir", govde,
                                {"X-Asistan-Token": token, "X-Forwarded-For": "5.6.7.8"})
            assert d == 403 and v["kod"] == "adres"
            d, _ = await p.iste("POST", "/api/uyandir", {"metin": ""}, {"X-Asistan-Token": token})
            assert d == 400
            durumlar = [x.durum for x in _gunluk(p.ork._db)]
            assert durumlar.count("serbest") == 3 and durumlar.count("reddedildi") >= 4
            # yanlış token denemeleri kilitlenir
            for _ in range(4):  # ilk tokensiz istek de yanlış deneme sayıldı
                assert (await p.iste("POST", "/api/uyandir", govde, {"X-Asistan-Token": "yanlis"}))[0] == 401
            assert (await p.iste("POST", "/api/uyandir", govde, {"X-Asistan-Token": token}))[0] == 429
    kos(f)


def test_http_ucu_panel_sifresi(kasa):
    async def f():
        async with Panel(kasa) as p:
            p.erisim.sifre_belirle("cok-gizli-sifre")
            govde = {"metin": "selam", "kaynak": "s"}
            assert (await p.iste("POST", "/api/uyandir", govde, {"X-Asistan-Sifre": "yanlis-sifre"}))[0] == 401
            assert (await p.iste("POST", "/api/uyandir", govde, {"X-Asistan-Sifre": "cok-gizli-sifre"}))[0] == 202
            anahtar = p.erisim.oturum_ac("test")
            d, _ = await p.iste("POST", "/api/uyandir", {**govde, "kaynak": "t"}, {"Authorization": f"Bearer {anahtar}"})
            assert d == 202
    kos(f)


# ------------------------------------------------------------------ modun arka plan işlevi
ARKA_PLAN_KODU = '''import json
from tavren.araclar.kayit import AracBaglami, AracHatasi, AracTanimi

ARKA_PLAN_SANIYE = 300


def ARKA_PLAN(b):
    dosya = b.veri_klasoru() / "sayac.json"
    n = json.loads(dosya.read_text("utf-8"))["n"] + 1 if dosya.exists() else 1
    dosya.write_text(json.dumps({"n": n}), "utf-8")
    if n == 1:
        b.uyandir("Eşik aşıldı, kullanıcıya söyle.", telegram=True)


def _dur(b, g):
    return b.uyandir("araçtan uyandırma")


ARACLAR = (AracTanimi("esik_dur", "Uyandırır.", {"type": "object", "properties": {}}, _dur, "mod"),)
'''


def test_mod_arka_plan_islevi(kasa):
    async def f():
        async with Panel(kasa) as p:
            b = baglam_kur(kasa)
            try:
                metin, hata = calistir_denetimli(kayit.bul("mod_yaz"), b, {
                    "ad": "esik", "baslik": "Eşik", "aciklama": "eşik izler", "kod": ARKA_PLAN_KODU})
                assert not hata, metin
            finally:
                b.arama.db.close()
            sayac = kasa.sistem / "Mod_Verisi" / "esik" / "sayac.json"
            # onaysız mod: arka plan işlevi çalışmaz
            assert p.api.arka_plan_turu(1000.0) == [] and not sayac.exists()
            m = modlar.bul("esik")
            modlar.onayla(m, modlar.kod(m)["ozet"], "2026-11-22T10:00:00")
            assert p.api.arka_plan_turu(1000.0) == []          # onaylı ama kapalı
            modlar.ayarla(p.ork.ayarlar, "esik", True)
            assert p.api.arka_plan_turu(1000.0) == ["esik"]
            await bekle(lambda: p.ork.arsiv.sayi() == 2)
            k = p.ork.arsiv.son(2)[0]
            assert k.kanal == "uyandirma" and k.icerik == "Eşik aşıldı, kullanıcıya söyle." and k.ek["kaynak"] == "mod:esik"
            assert json.loads(sayac.read_text("utf-8")) == {"n": 1}
            await bekle(lambda: not p.api._arka_calisan)
            assert p.api.arka_plan_turu(1100.0) == []           # aralık dolmadı (300 sn)
            assert p.api.arka_plan_turu(1300.0) == ["esik"]
            await bekle(lambda: json.loads(sayac.read_text("utf-8")) == {"n": 2})
            await bekle(lambda: not p.api._arka_calisan)
            assert p.ork.arsiv.sayi() == 2                      # ikinci turda uyandırmadı: model çağrılmadı
            p.ork.ayarlar.ayarla("uyandirma.arka_plan", False)
            assert p.api.arka_plan_turu(9999.0) == []
            # mod sekmesinden aracı: aynı kaynak (mod:esik) sınırına tabi
            d, v = await p.iste("POST", "/api/modlar/esik/arac/esik_dur", {"girdi": {}})
            assert d == 200 and not v["hata"] and "kuyruğa" in v["sonuc"]
            d, v = await p.iste("POST", "/api/modlar/esik/arac/esik_dur", {"girdi": {}})
            assert d == 200 and v["hata"] and "Sınır" in v["sonuc"]
            # kod güncellenince onay düşer ve arka plan işlevi durur
            b = baglam_kur(kasa)
            try:
                calistir_denetimli(kayit.bul("mod_yaz"), b, {"ad": "esik", "baslik": "Eşik", "aciklama": "x",
                                                            "kod": ARKA_PLAN_KODU.replace("n == 1", "n == 3")})
            finally:
                b.arama.db.close()
            p.ork.ayarlar.ayarla("uyandirma.arka_plan", True)
            assert p.api.arka_plan_turu(99999.0) == []
    kos(f)


def test_mod_oku_rehberi_ve_yalniz_arka_plan_modu(kasa):
    b = baglam_kur(kasa)
    try:
        rehber, _ = calistir_denetimli(kayit.bul("mod_oku"), b, {})
        assert "b.uyandir(" in rehber and "ARKA_PLAN" in rehber and "veri_klasoru" in rehber
        kod = "def ARKA_PLAN(b):\n    pass\n"
        metin, hata = calistir_denetimli(kayit.bul("mod_yaz"), b, {"ad": "sessiz", "baslik": "S", "aciklama": "s",
                                                                  "kod": kod})
        assert not hata, metin
        metin, hata = calistir_denetimli(kayit.bul("mod_yaz"), b, {"ad": "bos", "baslik": "B", "aciklama": "b",
                                                                  "kod": "x = 1\n"})
        assert hata and "ARKA_PLAN" in metin
    finally:
        b.arama.db.close()


def test_cli_uyandirma(kasa, capsys):
    yol = str(kasa.kok)
    cli.main(["uyandirma", "durum", "--kasa", yol])
    assert "Token: yok" in capsys.readouterr().out
    cli.main(["uyandirma", "token", "--kasa", yol])
    cikti = capsys.readouterr().out
    token = next(s.strip() for s in cikti.splitlines() if s.strip().startswith("vu_"))
    assert uyandirma.token_dogru(kasa.sistem, token) and "/api/uyandir" in cikti
    cli.main(["uyandirma", "token", "--kasa", yol])
    assert "Zaten" in capsys.readouterr().out and uyandirma.token_dogru(kasa.sistem, token)
    cli.main(["uyandirma", "token", "--yenile", "--kasa", yol])
    capsys.readouterr()
    assert not uyandirma.token_dogru(kasa.sistem, token)
    cli.main(["uyandirma", "kaldir", "--kasa", yol])
    assert "silindi" in capsys.readouterr().out and not uyandirma.token_var(kasa.sistem)
