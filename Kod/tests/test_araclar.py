"""v0.6: dosya / komut / web araçları, izin sistemi, onay köprüsü, işlem günlüğü, dışa aktarım."""

import asyncio
import json
import sys
import threading
from datetime import datetime, timezone

import pytest

from tavren.araclar import islem_gunlugu, kayit
from tavren.araclar.kayit import AracBaglami, calistir_denetimli
from tavren.araclar.mcp_sunucu import Sunucu, baglam_kur
from tavren.cekirdek import onay as onay_mod, yetenekler
from tavren.cekirdek.ayarlar import Ayarlar
from tavren.cekirdek.kasa import Kasa
from tavren.cekirdek.onay import OnayYoneticisi
from tavren.cekirdek.orkestrator import Orkestrator
from tavren.istemciler import cli
from tavren.saglayicilar.claude_cli import ClaudeCLI
from tavren.saglayicilar.temel import AracCagrisi, Bitti, MetinParcasi, Saglayici, SohbetIstegi, Yetenekler

Z = datetime(2026, 11, 18, 10, 0, tzinfo=timezone.utc)


@pytest.fixture
def kasa(tmp_path):
    return Kasa.olustur(tmp_path / "K")


@pytest.fixture
def b(kasa):
    baglam = baglam_kur(kasa)
    baglam.saat = lambda: Z
    yield baglam
    baglam.arama.db.close()


def calistir(b, ad, **girdi):
    return calistir_denetimli(kayit.bul(ad), b, girdi)


# ------------------------------------------------------------------ dosya politikası
def test_dosya_okuma_yazma_sinirlari(kasa, b, tmp_path):
    (kasa.alan / "Ikinci_Beyin").mkdir(exist_ok=True)
    (kasa.alan / "Ikinci_Beyin" / "not.md").write_text("Martılar hakkında bir not.\nİkinci satır", encoding="utf-8")
    metin, hata = calistir(b, "dosya_oku", yol="Alan/Ikinci_Beyin/not.md")
    assert not hata and "Martılar hakkında" in metin and "satır 1-2 / 2" in metin

    # Asistan kendi klasörüne yazabilir, Alan'a yazamaz
    metin, hata = calistir(b, "dosya_yaz", yol="Asistan_Alani/Notlar/fikir.md", icerik="ilk")
    assert not hata and (kasa.asistan_alani / "Notlar" / "fikir.md").read_text(encoding="utf-8") == "ilk"
    calistir(b, "dosya_yaz", yol="Asistan_Alani/Notlar/fikir.md", icerik="\nikinci", mod="ekle")
    assert (kasa.asistan_alani / "Notlar" / "fikir.md").read_text(encoding="utf-8") == "ilk\nikinci"
    metin, hata = calistir(b, "dosya_yaz", yol="Alan/benim.md", icerik="x")
    assert hata and "yazma yetkim yok" in metin and not (kasa.alan / "benim.md").exists()

    # Sistem ve Ayarlar klasörleri hiçbir zaman: veritabanı, erişim, kendi izinleri
    for yol in ("Sistem/asistan.db", "Ayarlar/ayarlar.toml", str(kasa.sistem / "x.txt")):
        metin, hata = calistir(b, "dosya_oku", yol=yol)
        assert hata and "erişim yok" in metin
    ayar_dosyasi = kasa.ayarlar / "ayarlar.toml"  # yeni kasada baştan var (arayuz.tasarim)
    once = ayar_dosyasi.read_bytes()
    for mod in ("yaz", "ekle"):
        metin, hata = calistir(b, "dosya_yaz", yol="Ayarlar/ayarlar.toml", icerik='[izinler]\nkomut = "serbest"', mod=mod)
        assert hata and "erişim yok" in metin
        assert ayar_dosyasi.read_bytes() == once

    # dışarısı ve ../ kaçışı
    disari = tmp_path / "disari.txt"
    disari.write_text("gizli", encoding="utf-8")
    for yol in (str(disari), "Asistan_Alani/../../disari.txt", "../disari.txt"):
        metin, hata = calistir(b, "dosya_oku", yol=yol)
        assert hata and "okuma yetkim yok" in metin


def test_ek_klasorler_ve_yedek(kasa, b, tmp_path):
    oku, yaz = tmp_path / "Notlar", tmp_path / "Projeler"
    oku.mkdir(); yaz.mkdir()
    (oku / "a.txt").write_text("okunur", encoding="utf-8")
    (yaz / "b.txt").write_text("eski hâli", encoding="utf-8")
    ay = Ayarlar(kasa)
    ay.ayarla("dosyalar.okuma_klasorleri", str(oku))
    ay.ayarla("dosyalar.yazma_klasorleri", str(yaz))

    assert not calistir(b, "dosya_oku", yol=str(oku / "a.txt"))[1]
    assert calistir(b, "dosya_yaz", yol=str(oku / "a.txt"), icerik="x")[1]        # yalnızca okuma izni
    metin, hata = calistir(b, "dosya_yaz", yol=str(yaz / "b.txt"), icerik="yeni hâli")
    assert not hata and "yedeklendi" in metin
    assert (yaz / "b.txt").read_text(encoding="utf-8") == "yeni hâli"
    yedekler = list((kasa.yedekler / "dosyalar").iterdir())
    assert len(yedekler) == 1 and yedekler[0].read_text(encoding="utf-8") == "eski hâli"
    metin, _ = calistir(b, "dosya_listele")
    assert str(oku) in metin and str(yaz) in metin and "Asistan_Alani" in metin


def test_pdf_ikili_ve_uzun_dosya(kasa, b):
    (kasa.alan / "belge.pdf").write_bytes(b"%PDF-1.4 ...")
    (kasa.alan / "resim.bin").write_bytes(b"\x00\x01\x02")
    assert "PDF okuyamıyorum" in calistir(b, "dosya_oku", yol="Alan/belge.pdf")[0]
    (kasa.alan / "rapor.docx").write_bytes(b"PK")
    assert "word_oku" in calistir(b, "dosya_oku", yol="Alan/rapor.docx")[0]
    assert "metin dosyası değil" in calistir(b, "dosya_oku", yol="Alan/resim.bin")[0]
    (kasa.alan / "uzun.txt").write_text("\n".join("x" * 1000 for _ in range(100)), encoding="utf-8")
    metin, _ = calistir(b, "dosya_oku", yol="Alan/uzun.txt")
    assert "devamı için baslangic=" in metin
    metin, _ = calistir(b, "dosya_oku", yol="Alan/uzun.txt", baslangic=99)
    assert "satır 99-100 / 100" in metin


def test_dosyada_ara(kasa, b):
    (kasa.alan / "Ikinci_Beyin").mkdir(exist_ok=True)
    (kasa.alan / "Ikinci_Beyin" / "gunluk.md").write_text("Bugün İSTANBUL'da yağmur vardı.\nMARTI gördüm.", encoding="utf-8")
    (kasa.asistan_alani / "notum.txt").write_text("marti notu", encoding="utf-8")
    (kasa.alan / ".gizli").mkdir()
    (kasa.alan / ".gizli" / "x.md").write_text("martı", encoding="utf-8")
    metin, hata = calistir(b, "dosyada_ara", metin="martı")
    assert not hata
    assert "gunluk.md:2: MARTI gördüm." in metin and "notum.txt:1" in metin and ".gizli" not in metin
    assert "istanbul" not in calistir(b, "dosyada_ara", metin="istanbul", klasor="Asistan_Alani")[0].lower().split("'")[0]
    assert "bulunamadı" in calistir(b, "dosyada_ara", metin="zürafa")[0]
    assert calistir(b, "dosyada_ara", metin="asistan", klasor="Sistem")[1]  # sistem klasöründe aranamaz


# ------------------------------------------------------------------ izin + onay + günlük
def test_izin_seviyeleri_ve_gunluk(kasa, b):
    ay = Ayarlar(kasa)
    sorular = []
    b.onay_iste = lambda arac, ozet, ayrinti: (sorular.append((arac, ozet, ayrinti)) or True, "tamam")

    ay.ayarla("izinler.dosya_yaz", "kapali")
    metin, hata = calistir(b, "dosya_yaz", yol="Asistan_Alani/a.md", icerik="x")
    assert hata and "kapatılmış" in metin and not (kasa.asistan_alani / "a.md").exists()

    ay.ayarla("izinler.dosya_yaz", "onay")
    metin, hata = calistir(b, "dosya_yaz", yol="Asistan_Alani/a.md", icerik="merhaba")
    assert not hata and sorular[0][0] == "dosya_yaz" and "Asistan_Alani/a.md" in sorular[0][1] and sorular[0][2] == "merhaba"

    b.onay_iste = lambda *a: (False, "kullanıcı reddetti")
    metin, hata = calistir(b, "dosya_yaz", yol="Asistan_Alani/b.md", icerik="x")
    assert hata and "onay vermedi (kullanıcı reddetti)" in metin and not (kasa.asistan_alani / "b.md").exists()

    durumlar = [(i.arac, i.durum) for i in reversed(islem_gunlugu.liste(b.arama.db))]
    assert durumlar == [("dosya_yaz", "kapali"), ("dosya_yaz", "onaylandi"), ("dosya_yaz", "reddedildi")]
    assert islem_gunlugu.liste(b.arama.db)[1].girdi["yol"] == "Asistan_Alani/a.md"


def test_varsayilan_onay_kanali_yoksa_reddeder(kasa, b):
    metin, hata = calistir(b, "komut_calistir", komut="echo x")  # komut varsayılan "onay"
    assert hata and "arayüz bağlı değil" in metin


def test_komut_calistir(kasa, b):
    Ayarlar(kasa).ayarla("izinler.komut", "serbest")
    metin, hata = calistir(b, "komut_calistir", komut="echo merhaba_asistan")
    assert not hata and "Çıkış kodu: 0" in metin and "merhaba_asistan" in metin
    metin, _ = calistir(b, "komut_calistir", komut="echo türkçe_ğüşiöç")
    assert "türkçe_ğüşiöç" in metin
    metin, _ = calistir(b, "komut_calistir", komut="exit 3")
    assert "Çıkış kodu: 3" in metin

    gercek = b.ayarlar
    b.ayarlar = lambda: type("A", (), {"al": lambda self, k: 1 if k == "komut.zaman_asimi" else gercek().al(k)})()
    uyku = f'"{sys.executable}" -c "import time; time.sleep(5)"'
    if sys.platform == "win32":
        uyku = "& " + uyku
    metin, hata = calistir(b, "komut_calistir", komut=uyku)
    assert hata and "bitmedi" in metin


# ------------------------------------------------------------------ onay yöneticisi + köprü
def test_onay_yoneticisi():
    async def senaryo():
        o = OnayYoneticisi(lambda: 1)
        assert (await o.iste("komut_calistir", "ls", "ls")) == (False, "onay verecek bir arayüz bağlı değil")
        gelen, kapanan = [], []
        o.dinle(lambda i: gelen.append(i), lambda k: kapanan.append(k))
        gorev = asyncio.create_task(o.iste("komut_calistir", "ls", "ayrıntı"))
        await asyncio.sleep(0.01)
        assert gelen[0].sozluk() == {"kimlik": 1, "arac": "komut_calistir", "ozet": "ls", "ayrinti": "ayrıntı"}
        assert o.karar(1, True) and not o.karar(1, False)
        assert (await gorev) == (True, "kullanıcı onayladı") and kapanan == [1]
        assert (await o.iste("komut_calistir", "x", "x"))[0] is False   # süre doldu
        assert not o.karar(2, True)
    asyncio.run(senaryo())


def test_onay_koprusu_uctan_uca(monkeypatch):
    async def senaryo():
        o = OnayYoneticisi(lambda: 5)
        o.dinle(lambda i: asyncio.get_running_loop().call_later(0.05, o.karar, i.kimlik, i.ozet == "evet de"))
        await o.baslat()
        for anahtar, deger in o.ortam.items():
            monkeypatch.setenv(anahtar, deger)
        isteyici = onay_mod.ortamdan_isteyici()
        evet = await asyncio.to_thread(isteyici, "komut_calistir", "evet de", "")
        hayir = await asyncio.to_thread(isteyici, "komut_calistir", "hayır de", "")
        monkeypatch.setenv(onay_mod.ORTAM_ANAHTAR, "yanlis")
        sahte = await asyncio.to_thread(onay_mod.ortamdan_isteyici(), "komut_calistir", "evet de", "")
        await o.kapat()
        return evet, hayir, sahte
    evet, hayir, sahte = asyncio.run(senaryo())
    assert evet == (True, "kullanıcı onayladı") and hayir[0] is False and sahte == (False, "geçersiz anahtar")


def test_onay_kanali_yoksa_isteyici_yok(monkeypatch):
    monkeypatch.delenv(onay_mod.ORTAM_PORT, raising=False)
    assert onay_mod.ortamdan_isteyici() is None


# ------------------------------------------------------------------ MCP + izin_iste (yerleşik web)
def test_mcp_yerlesikleri_sunmaz_ve_denetler(kasa, b):
    s = Sunucu(b)
    adlar = [t["name"] for t in s.isle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]]
    assert "web_ara" not in adlar and "komut_calistir" in adlar and "dosya_oku" in adlar
    c = s.isle({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                "params": {"name": "komut_calistir", "arguments": {"komut": "echo x"}}})["result"]
    assert c["isError"] and "onay vermedi" in c["content"][0]["text"]


def test_izin_iste_yerlesik_web(kasa, b):
    ay = Ayarlar(kasa)

    def sor(**g):
        metin, _ = calistir(b, "izin_iste", **g)
        return json.loads(metin)

    assert sor(tool_name="WebSearch", input={"query": "hava"}) == {"behavior": "allow", "updatedInput": {"query": "hava"}}
    ay.ayarla("izinler.web_oku", "kapali")
    assert sor(tool_name="WebFetch", input={"url": "https://x.com"})["behavior"] == "deny"
    ay.ayarla("izinler.web_oku", "onay")
    sorular = []
    b.onay_iste = lambda arac, ozet, ayrinti: (sorular.append(ozet) or True, "ok")
    assert sor(tool_name="WebFetch", input={"url": "https://x.com"})["behavior"] == "allow"
    assert "https://x.com" in sorular[0]
    b.onay_iste = lambda *a: (False, "hayır")
    assert sor(tool_name="WebFetch", input={"url": "https://y.com"})["behavior"] == "deny"
    assert sor(tool_name="Bash", input={"command": "rm -rf /"})["behavior"] == "deny"
    assert sor(tool_name="mcp__asistan__izin_iste", input={})["behavior"] == "deny"
    durumlar = [i.durum for i in reversed(islem_gunlugu.liste(b.arama.db))]
    assert durumlar == ["yerlesik", "kapali", "onaylandi", "reddedildi", "kapali", "kapali"]


def test_claude_cli_arac_argumanlari(tmp_path):
    c = ClaudeCLI("haiku", ["claude"], tmp_path / "c", kasa_yolu=tmp_path / "K", python="py")
    istek = SohbetIstegi("S", (), araclar=("dosya_oku", "web_ara", "web_oku"), onayli_araclar=("web_oku",),
                         arac_ortami=(("ASISTAN_ONAY_PORT", "1234"),))
    arg = c._arac_argumanlari(c._kume(istek))
    assert arg[arg.index("--tools") + 1] == "WebSearch,WebFetch"
    assert arg[arg.index("--allowedTools") + 1] == "mcp__asistan__dosya_oku,WebSearch"
    assert arg[arg.index("--permission-prompt-tool") + 1] == "mcp__asistan__izin_iste"
    mcp = json.loads((tmp_path / "c" / f"mcp_{c._dosya_eki}.json").read_text(encoding="utf-8"))["mcpServers"]["asistan"]
    assert mcp["args"][-1] == "dosya_oku,izin_iste" and mcp["env"] == {"ASISTAN_ONAY_PORT": "1234"}

    yalniz_web = c._arac_argumanlari(c._kume(SohbetIstegi("S", (), araclar=("web_ara",))))
    assert "--mcp-config" not in yalniz_web and yalniz_web[yalniz_web.index("--allowedTools") + 1] == "WebSearch"
    hic = c._arac_argumanlari(c._kume(SohbetIstegi("S", ())))
    assert hic[:2] == ["--tools", ""] and "--allowedTools" not in hic

    kasasiz = ClaudeCLI("haiku", ["claude"], tmp_path / "d")
    assert kasasiz._kume(istek)[0] == ("web_ara", "web_oku")  # MCP sunucusu yok, yerleşikler kalır


# ------------------------------------------------------------------ orkestratör
class Sahte(Saglayici):
    yetenekler = Yetenekler(arac=True, yerlesik_araclar=frozenset({"web_ara", "web_oku"}))

    def __init__(self):
        self.istekler = []

    @classmethod
    def ayarlardan(cls, model, ayarlar, kasa):
        raise NotImplementedError

    async def sohbet(self, istek):
        self.istekler.append(istek)
        yield AracCagrisi("WebSearch")
        yield MetinParcasi("tamam")
        yield Bitti("tamam", "sahte")


def test_orkestrator_araclari_izinlere_gore(kasa):
    ay = Ayarlar(kasa)
    ay.ayarla("izinler.web_oku", "onay")
    ay.ayarla("izinler.dosya_yaz", "kapali")
    s = Sahte()
    ork = Orkestrator(kasa, saglayici_uret=lambda t, a, k: s, saat=lambda: Z)

    async def senaryo():
        async for _ in ork.mesaj("hava nasıl?"):
            pass
        await ork.kapat()

    asyncio.run(senaryo())
    istek = s.istekler[0]
    assert "web_ara" in istek.araclar and "web_oku" in istek.araclar and "dosya_yaz" not in istek.araclar
    assert "izin_iste" not in istek.araclar
    assert istek.onayli_araclar == ("web_oku",)
    assert dict(istek.arac_ortami).get("ASISTAN_ONAY_PORT")
    assert "kullanıcının onayını isteyenler:" in istek.sistem and "`komut_calistir`" in istek.sistem  # v0.18.3
    assert "`dosya_yaz`: " in istek.sistem and "şu an kapalı" in istek.sistem
    db = Orkestrator(kasa)._db
    assert [(i.arac, i.durum) for i in islem_gunlugu.liste(db)] == [("web_ara", "yerlesik")]


# ------------------------------------------------------------------ dışa aktarım + CLI
def test_disa_aktarim(kasa, capsys):
    saat = [datetime(2026, 3, 10, 9, 0, tzinfo=timezone.utc)]
    s = Sahte()
    ork = Orkestrator(kasa, saglayici_uret=lambda t, a, k: s, saat=lambda: saat[0])

    async def senaryo():
        async for _ in ork.mesaj("martılar simidimi kaptı"):
            pass
        saat[0] = datetime(2026, 11, 18, 9, 0, tzinfo=timezone.utc)
        async for _ in ork.mesaj("bugün yağmur var"):
            pass
        b1 = ork.bolumler.liste()[0]
        ork.bolumler.ozet_yaz(b1.id, "Martı konuşması.", "elle")
        ork.etiketler.bolume_ata(b1.id, [{"tur": "konu", "ad": "martılar"}], saat[0])
        await ork.kapat()

    asyncio.run(senaryo())
    assert cli.main(["disa-aktar", "--kasa", str(kasa.kok)]) == 0
    assert "2 gün, 2 bölüm, 4 mesaj" in capsys.readouterr().out
    klasor = kasa.asistan_alani / "Disa_Aktarim"
    mart = (klasor / "2026-03-10.md").read_text(encoding="utf-8")
    assert mart.startswith("# 10 Mart 2026") and "`konu:martılar`" in mart and "> Martı konuşması." in mart
    assert "**Kullanıcı** (" in mart and "martılar simidimi kaptı" in mart and "**Asistan** (" in mart
    dizin = (klasor / "Asistan_Sohbetler.md").read_text(encoding="utf-8")
    assert dizin.index("2026-11-18.md") < dizin.index("2026-03-10.md")

    assert cli.main(["islemler", "--kasa", str(kasa.kok)]) == 0
    assert "web_ara" in capsys.readouterr().out


# ------------------------------------------------------------------ v0.15.2: görsel okuma
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40


def test_gorsel_oku_ve_mcp_resim_icerigi(kasa, b, tmp_path):
    klasor = kasa.alan / "Sohbet_Ekleri"
    klasor.mkdir(parents=True, exist_ok=True)
    (klasor / "foto.png").write_bytes(PNG)
    sonuc, hata = calistir(b, "gorsel_oku", yol="Alan/Sohbet_Ekleri/foto.png")
    assert not hata and isinstance(sonuc, kayit.GorselSonuc)
    assert sonuc.gorseller == (("image/png", PNG),) and "image/png" in str(sonuc)
    # MCP: metin + image içeriği
    s = Sunucu(b, ("gorsel_oku",))
    c = s.isle({"jsonrpc": "2.0", "id": 9, "method": "tools/call",
                "params": {"name": "gorsel_oku", "arguments": {"yol": "Alan/Sohbet_Ekleri/foto.png"}}})
    icerik = c["result"]["content"]
    assert [x["type"] for x in icerik] == ["text", "image"] and icerik[1]["mimeType"] == "image/png"
    import base64
    assert base64.b64decode(icerik[1]["data"]) == PNG and not c["result"]["isError"]
    # günlüğe yalnızca metin
    assert islem_gunlugu.liste(b.arama.db, 1)[0].arac == "gorsel_oku"
    # dosya_oku görseli gorsel_oku'ya yönlendirir
    metin, hata = calistir(b, "dosya_oku", yol="Alan/Sohbet_Ekleri/foto.png")
    assert hata and "gorsel_oku" in metin
    # uzantı/içerik uyuşmazlığı, desteklenmeyen tür, çok büyük, izinsiz yer
    (klasor / "sahte.jpg").write_bytes(PNG)
    assert "uyuşmuyor" in calistir(b, "gorsel_oku", yol="Alan/Sohbet_Ekleri/sahte.jpg")[0]
    (klasor / "x.bmp").write_bytes(b"BM" + b"\x00" * 10)
    assert "desteklenmiyor" in calistir(b, "gorsel_oku", yol="Alan/Sohbet_Ekleri/x.bmp")[0]
    Ayarlar(kasa).ayarla("dosyalar.gorsel_azami_mb", 1)
    (klasor / "buyuk.png").write_bytes(PNG + b"\x00" * (1024 * 1024 + 1))
    assert "çok büyük" in calistir(b, "gorsel_oku", yol="Alan/Sohbet_Ekleri/buyuk.png")[0]
    (tmp_path / "dis.png").write_bytes(PNG)
    metin, hata = calistir(b, "gorsel_oku", yol=str(tmp_path / "dis.png"))
    assert hata and "okuma yetkim yok" in metin


def test_ek_notu_gorseli_anlatir():
    from tavren.cekirdek.orkestrator import ek_notu
    assert "gorsel_oku" in ek_notu([{"yol": "Alan/Sohbet_Ekleri/a.jpg", "boyut": 2048}])
