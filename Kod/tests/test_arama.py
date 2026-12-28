"""v0.3: etiketler, tam metin arama, hafıza araçları, MCP sunucusu, zaman damgası."""

import asyncio
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from tavren.araclar import hafiza_araclari, kayit
from tavren.araclar.mcp_sunucu import Sunucu, baglam_kur
from tavren.cekirdek.ayarlar import Ayarlar
from tavren.cekirdek.kasa import Kasa
from tavren.cekirdek.orkestrator import Orkestrator
from tavren.depolama import veritabani
from tavren.depolama.metin import normallestir
from tavren.hafiza.arama import AramaHatasi, yerel_zaman
from tavren.istemciler import cli
from tavren.saglayicilar.claude_cli import ClaudeCLI
from tavren.saglayicilar.temel import (
    Bitti, Mesaj, MetinParcasi, Saglayici, SohbetIstegi, Yetenekler,
)

SAHTE = Path(__file__).with_name("sahte_claude.py")


class Saat:
    def __init__(self):
        self.an = datetime(2026, 3, 10, 9, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.an

    def ilerle(self, **kw):
        self.an += timedelta(**kw)


class Sahte(Saglayici):
    def __init__(self, cevap=lambda istek: "cevap", arac=False):
        self.cevap, self.istekler = cevap, []
        self.yetenekler = Yetenekler(arac=arac)

    @classmethod
    def ayarlardan(cls, model, ayarlar, kasa):
        raise NotImplementedError

    async def sohbet(self, istek):
        self.istekler.append(istek)
        metin = self.cevap(istek)
        yield MetinParcasi(metin)
        yield Bitti(metin, "sahte")


@pytest.fixture
def kasa(tmp_path):
    return Kasa.olustur(tmp_path / "K")


def _ork(kasa, saat, sohbet=None, hafiza=None):
    s = {"claude_cli:sonnet": sohbet or Sahte(), "claude_cli:haiku": hafiza or Sahte()}
    return Orkestrator(kasa, saglayici_uret=lambda tanim, ay, ks: s[tanim], saat=saat)


async def _konus(ork, metin):
    return [o async for o in ork.mesaj(metin)]


def _hafizali_kasa(kasa):
    """Üç bölüm: martılar (Mart), Elif'in doğum günü (Kasım), boş selam (Kasım)."""
    saat = Saat()
    etiketler = iter([
        [{"tur": "konu", "ad": "martılar"}, {"tur": "yer", "ad": "Kadıköy"}],
        [{"tur": "kisi", "ad": "Elif", "takma_adlar": ["kız kardeşim"]}, {"tur": "olay", "ad": "doğum günü"}],
        [],
    ])

    def hafiza_cevap(istek):
        return json.dumps({"ozet": "özet", "olgular": [], "eskiyen": [], "etiketler": next(etiketler)},
                          ensure_ascii=False)

    ork = _ork(kasa, saat, hafiza=Sahte(hafiza_cevap))

    async def senaryo():
        await _konus(ork, "Sahilde MARTILARI izledim, biri simidimi kaptı!")
        await _konus(ork, "Martının adını Kaptan Simit koydum.")
        saat.an = datetime(2026, 11, 17, 12, 0, tzinfo=timezone.utc)
        await _konus(ork, "Kız kardeşimin doğum günü cuma, İSTANBUL'da kutlayacağız.")
        saat.ilerle(hours=5)
        await _konus(ork, "selam")
        saat.ilerle(hours=5)
        await ork.isleri_simdi_yap()
        await ork.kapat()

    asyncio.run(senaryo())
    return saat


# ------------------------------------------------------------------ normalleştirme + FTS
def test_normallestir_turkce():
    assert normallestir("MARTILAR") == normallestir("martılar") == "martilar"
    assert normallestir("İSTANBUL") == normallestir("istanbul") == "istanbul"
    assert normallestir("Şeker Çiğ Öğün") == "seker cig ogun"


def test_fts_goc_eski_mesajlari_dizinler(tmp_path):
    import sqlite3
    yol = tmp_path / "eski.db"
    db = sqlite3.connect(yol)
    db.executescript("BEGIN;" + veritabani.GOCLER[0] + "; PRAGMA user_version = 1; COMMIT;")
    db.execute("INSERT INTO mesajlar (zaman, rol, icerik) VALUES ('2026-01-01T00:00:00.000+00:00', 'kullanici', 'Martı')")
    db.commit()
    db.close()
    db = veritabani.ac(yol)
    db.row_factory = None
    assert db.execute("SELECT rowid FROM mesajlar_fts WHERE mesajlar_fts MATCH '\"mart\"'").fetchall() == [(1,)]
    db.execute("INSERT INTO mesajlar (zaman, rol, icerik) VALUES ('2026-01-02T00:00:00.000+00:00', 'asistan', 'İzmir')")
    db.execute("UPDATE mesajlar SET icerik = 'Kedi' WHERE id = 1")
    assert db.execute("SELECT rowid FROM mesajlar_fts WHERE mesajlar_fts MATCH '\"izmir\"'").fetchall() == [(2,)]
    assert db.execute("SELECT rowid FROM mesajlar_fts WHERE mesajlar_fts MATCH '\"mart\"'").fetchall() == []
    db.close()


# ------------------------------------------------------------------ etiketler
def test_etiketler_takma_ad_ve_buyuk_kucuk_harf(kasa):
    ork = _ork(kasa, Saat())
    e = ork.etiketler
    z = ork.saat()
    a = e.bul_veya_ekle("konu", "Martılar", z)
    assert e.bul_veya_ekle("konu", "MARTILAR", z) == a
    assert e.bul_veya_ekle("konu", "martilar", z) == a
    assert e.bul_veya_ekle("yer", "martılar", z) != a  # tür farklı
    k = e.bul_veya_ekle("kisi", "Elif", z, ["kız kardeşim"])
    assert e.bul_veya_ekle("kisi", "Kız Kardeşim", z) == k
    assert e.bul_veya_ekle("kisi", "Elif Hanım", z, ["Elif"]) == k  # yeni ad eski etikete takma ad olur
    assert e.bul_veya_ekle("uydurma", "x", z) is None
    assert set(e.eslesenler("martı")) == {a, e.bul("yer", "martılar")}
    assert e.eslesenler("konu:martılarımız") == [a]
    assert e.eslesenler("ma") == []
    asyncio.run(ork.kapat())


def test_ozetleme_etiket_atar_ve_bagliamda_gorunur(kasa):
    _hafizali_kasa(kasa)
    ork = _ork(kasa, Saat())
    b1, b2, b3 = ork.bolumler.liste()
    assert [x.gorunen for x in ork.etiketler.bolumun(b1.id)] == ["konu:martılar", "yer:Kadıköy"]
    assert ork.etiketler.bolumun(b3.id) == [] and ork.bolumler.etiketlenecekler() == []
    assert f"[Bölüm {b1.id}]" in ork.sistem() and "konu:martılar, yer:Kadıköy" in ork.sistem()
    asyncio.run(ork.kapat())


def test_eski_ozetli_bolumler_geriye_donuk_etiketlenir(kasa):
    saat = Saat()
    hafiza = Sahte(lambda istek: json.dumps({"ozet": "eski özet"}))  # v0.2 biçimi: etiket yok
    ork = _ork(kasa, saat, hafiza=hafiza)

    async def senaryo():
        await _konus(ork, "Martılar hakkında konuştuk")
        saat.ilerle(hours=5)
        hafiza.cevap = lambda istek: (
            json.dumps({"etiketler": [{"tur": "konu", "ad": "martılar"}]})
            if "etiket atamak" in istek.sistem else json.dumps({"ozet": "x"}))
        await ork.isleri_simdi_yap()
        await ork.kapat()

    asyncio.run(senaryo())
    sistemler = [i.sistem for i in hafiza.istekler]
    assert sum("etiket atamak" in s for s in sistemler) == 1
    assert "Mevcut etiketler" in hafiza.istekler[-1].mesajlar[0].icerik
    ork2 = _ork(kasa, saat)
    assert [e.gorunen for e in ork2.etiketler.bolumun(1)] == ["konu:martılar"]
    asyncio.run(ork2.kapat())


# ------------------------------------------------------------------ arama
def test_arama_etiket_metin_tarih(kasa):
    _hafizali_kasa(kasa)
    ork = _ork(kasa, Saat())
    ar = ork.arama
    b1, b2, _ = ork.bolumler.liste()

    assert [s.bolum.id for s in ar.ara(etiket="martı")] == [b1.id]
    assert [s.bolum.id for s in ar.ara(etiket="kisi:kız kardeşim")] == [b2.id]
    assert [s.bolum.id for s in ar.ara(metin="istanbul")] == [b2.id]       # İSTANBUL yazılmıştı
    sonuc = ar.ara(metin="martı")
    assert [s.bolum.id for s in sonuc] == [b1.id] and len(sonuc[0].eslesen_mesajlar) == 2
    assert [s.bolum.id for s in ar.ara(baslangic="2026-11-01")] == [3, b2.id]
    assert ar.ara(etiket="martı", baslangic="2026-11-01") == []
    assert [s.bolum.id for s in ar.ara(baslangic="2026-03-10", bitis="2026-03-10")] == [b1.id]
    assert ar.ara(etiket="yokboyle") == [] and ar.ara(metin="zürafa") == []
    with pytest.raises(AramaHatasi):
        ar.ara()
    with pytest.raises(AramaHatasi):
        ar.ara(metin="ab")
    with pytest.raises(AramaHatasi):
        ar.ara(baslangic="dün")

    metin = ar.ara_metni(etiket="martılar", metin="simit")
    assert f"[Bölüm {b1.id}]" in metin and "Kaptan Simit" in metin and "Özet: özet" in metin

    dokum = ar.oku_metni(b1.id)
    assert f"[{yerel_zaman(ork.arsiv.bolum_mesajlari(b1.id)[0].zaman)}] Kullanıcı: Sahilde" in dokum
    assert "etiketler: konu:martılar" in dokum
    sayfali = ar.oku_metni(b1.id, sayfa=2, sayfa_token=20)
    assert "sayfa 2/" in sayfali

    liste = ar.listele_metni(baslangic="2026-11-01", bitis="2026-11-30")
    assert f"[Bölüm {b2.id}]" in liste and f"[Bölüm {b1.id}]" not in liste
    assert "kisi:Elif (1 konuşma) — takma adlar: kiz kardesim" in ar.etiketler_metni()
    asyncio.run(ork.kapat())


# ------------------------------------------------------------------ araçlar + MCP
def test_arac_tanimlari_calisir(kasa):
    _hafizali_kasa(kasa)
    b = baglam_kur(kasa)
    assert "Kaptan Simit" in kayit.bul("hafizada_ara").calistir(b, {"metin": "kaptan"})
    assert "Sahilde" in kayit.bul("bolumu_oku").calistir(b, {"bolum": 1})
    assert "Bölüm" in kayit.bul("konusmalari_listele").calistir(b, {})
    assert "konu:martılar" in kayit.bul("etiketleri_listele").calistir(b, {"tur": "konu"})
    b.arama.db.close()


def test_mcp_sunucu_protokolu(kasa):
    _hafizali_kasa(kasa)
    sunucu = Sunucu(baglam_kur(kasa), hafiza_araclari.ADLAR)
    ilk = sunucu.isle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                       "params": {"protocolVersion": "2025-06-18", "capabilities": {}}})
    assert ilk["result"]["protocolVersion"] == "2025-06-18" and "tools" in ilk["result"]["capabilities"]
    assert sunucu.isle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    araclar = sunucu.isle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]
    assert [t["name"] for t in araclar] == list(hafiza_araclari.ADLAR)
    cagri = sunucu.isle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                         "params": {"name": "hafizada_ara", "arguments": {"etiket": "martı"}}})["result"]
    assert not cagri["isError"] and "Bölüm 1" in cagri["content"][0]["text"]
    hatali = sunucu.isle({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                          "params": {"name": "hafizada_ara", "arguments": {}}})["result"]
    assert hatali["isError"] and "ölçüt" in hatali["content"][0]["text"]
    assert sunucu.isle({"jsonrpc": "2.0", "id": 5, "method": "yok"})["error"]["code"] == -32601


def test_mcp_sunucu_alt_surec(kasa):
    """Claude CLI'nin yapacağı gibi: python -m tavren.araclar.mcp_sunucu, stdio üzerinden JSON satırları."""
    _hafizali_kasa(kasa)
    iletiler = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
         "params": {"name": "hafizada_ara", "arguments": {"metin": "İstanbul"}}},
    ]
    girdi = "".join(json.dumps(i, ensure_ascii=False) + "\n" for i in iletiler)
    sonuc = subprocess.run([sys.executable, "-m", "tavren.araclar.mcp_sunucu", "--kasa", str(kasa.kok)],
                           input=girdi.encode("utf-8"), capture_output=True, timeout=30)
    cevaplar = [json.loads(s) for s in sonuc.stdout.decode("utf-8").splitlines()]
    assert [c["id"] for c in cevaplar] == [1, 2]
    assert "Bölüm 2" in cevaplar[1]["result"]["content"][0]["text"]


def test_claude_cli_araclari_mcp_ile_baglar(tmp_path):
    kasa_yolu = tmp_path / "Kasa"
    c = ClaudeCLI("sonnet", [sys.executable, str(SAHTE)], tmp_path / "calisma", cevap_zaman_asimi=10,
                  kasa_yolu=kasa_yolu, python="py")

    async def senaryo():
        async def tur(metin, araclar, onceki=()):
            istek = SohbetIstegi("S", (*onceki, Mesaj("kullanici", metin)), araclar=araclar)
            return [o async for o in c.sohbet(istek)][-1]
        b1 = await tur("a", ("hafizada_ara",))
        mcp = json.loads(next((tmp_path / "calisma").glob("mcp_*.json")).read_text(encoding="utf-8"))
        b2 = await tur("b", ("hafizada_ara",), (Mesaj("kullanici", "a"), Mesaj("asistan", b1.metin)))
        b3 = await tur("c", ())  # araç kümesi değişti: taze süreç
        await c.kapat()
        return b1, b2, b3, mcp

    b1, b2, b3, mcp = asyncio.run(senaryo())
    assert b1.metin == "[1] a (araçlı)" and b2.metin == "[2] b (araçlı)" and b3.metin == "[1] c"
    assert mcp["mcpServers"]["asistan"] == {
        "command": "py", "args": ["-m", "tavren.araclar.mcp_sunucu", "--kasa", str(kasa_yolu),
                                  "--araclar", "hafizada_ara"], "env": {}}
    assert not list((tmp_path / "calisma").glob("mcp_*.json"))  # kapatınca silinir


def test_kasasiz_claude_cli_aracsiz_calisir(tmp_path):
    c = ClaudeCLI("sonnet", [sys.executable, str(SAHTE)], tmp_path / "c", cevap_zaman_asimi=10)

    async def senaryo():
        olaylar = [o async for o in c.sohbet(SohbetIstegi("S", (Mesaj("kullanici", "a"),), araclar=("x",)))]
        await c.kapat()
        return olaylar[-1]

    assert asyncio.run(senaryo()).metin == "[1] a"


# ------------------------------------------------------------------ orkestratör
def test_zaman_damgasi_ve_araclar_istege_girer(kasa):
    saat = Saat()
    aracli = Sahte(arac=True)
    ork = _ork(kasa, saat, sohbet=aracli)

    async def senaryo():
        await _konus(ork, "selam")
        saat.ilerle(minutes=3, seconds=7)
        await _konus(ork, "naber")
        await ork.kapat()

    asyncio.run(senaryo())
    istek = aracli.istekler[-1]
    beklenen = (saat() - timedelta(minutes=3, seconds=7)).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    assert istek.mesajlar[0].icerik == f"[{beklenen}] selam"
    assert istek.mesajlar[1].icerik == "cevap"  # asistan mesajına damga yok
    assert istek.mesajlar[2].icerik.endswith("] naber")
    assert tuple(a for a in istek.araclar if not a.startswith("pdf_") and a != "sesli_gonder") == hafiza_araclari.ADLAR + ("skill_listele", "skill_oku", "skill_yaz",
        "dosya_listele", "dosya_oku", "gorsel_oku", "dosyada_ara", "dosya_yaz", "komut_calistir", "ses_sozlugu",
        "gorev_kur", "telegram_atla", "gorevleri_listele", "gorev_iptal", "token_kullanimi", "eksik_bildir", "eksik_sil",
        "mod_yaz", "mod_oku")
    assert istek.onayli_araclar == ()  # komut onaylı ama yerleşik değil: onayı aracın kendisi ister
    assert "hafizada_ara" in istek.sistem and "zaman damgası yazma" in istek.sistem
    assert Orkestrator(kasa).arsiv.son(1)[0].icerik == "cevap"  # arşive damga yazılmaz


def test_telegram_mesaji_etiketlenir(kasa):
    saat = Saat()
    s = Sahte(arac=False)
    ork = _ork(kasa, saat, sohbet=s)

    async def senaryo():
        await _konus(ork, "masadayım")
        saat.ilerle(minutes=1)
        [o async for o in ork.mesaj("yoldayım", kanal="telegram")]
        await ork.kapat()

    asyncio.run(senaryo())
    istek = s.istekler[-1]
    assert istek.mesajlar[0].icerik.startswith("[2") and "Telegram" not in istek.mesajlar[0].icerik
    assert istek.mesajlar[2].icerik.endswith(" · Telegram] yoldayım")
    assert "Mesajın geldiği yer" in istek.sistem
    assert Orkestrator(kasa).arsiv.son(2)[0].icerik == "yoldayım"  # arşive etiket yazılmaz

    Ayarlar(kasa).ayarla("hafiza.zaman_damgasi", False)
    assert Orkestrator(kasa)._gecmis()[2].icerik == "[Telegram] yoldayım"


def test_aracsiz_saglayiciya_arac_verilmez(kasa):
    Ayarlar(kasa).ayarla("hafiza.zaman_damgasi", False)
    s = Sahte(arac=False)
    ork = _ork(kasa, Saat(), sohbet=s)
    asyncio.run(_konus(ork, "selam"))
    asyncio.run(ork.kapat())
    assert s.istekler[0].araclar == () and "hafizada_ara" not in s.istekler[0].sistem
    assert s.istekler[0].mesajlar[0].icerik == "selam"


def test_cli_ara_oku_etiketler(kasa, capsys):
    _hafizali_kasa(kasa)
    k = ["--kasa", str(kasa.kok)]
    assert cli.main(["hafiza", "ara", "--etiket", "martı", *k]) == 0
    assert "[Bölüm 1]" in capsys.readouterr().out
    assert cli.main(["hafiza", "oku", "2", *k]) == 0
    assert "İSTANBUL" in capsys.readouterr().out
    assert cli.main(["hafiza", "etiketler", "--tur", "kisi", *k]) == 0
    assert "kisi:Elif" in capsys.readouterr().out
    assert cli.main(["hafiza", "ara", *k]) == 0
    assert "ölçüt" in capsys.readouterr().err
