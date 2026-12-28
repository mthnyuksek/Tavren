"""Panelden mod ekleme (modlar/ekleme.py + POST /api/mod-ekle): onaysız çalışmaz, yol kaçışı, sessiz üzerine yazma yok."""

import asyncio
import base64
import io
import os
import subprocess
import sys
import zipfile

import pytest

from tavren import modlar
from tavren.cekirdek.ayarlar import SEMA, Ayarlar
from tavren.cekirdek.kasa import Kasa
from tavren.modlar import ekleme
from test_panel import Panel, hesap_bagla


@pytest.fixture
def kasa(tmp_path):
    k = Kasa.olustur(tmp_path / "K")
    modlar.kasa_ayarla(k.kok)
    yield k
    modlar.kasa_ayarla(None)


def dosyalar(ad="ornek", ek=""):
    return {"mod.toml": f'ad = "{ad}"\nbaslik = "Örnek"\naciklama = "deneme"\n{ek}',
            # çalıştırılırsa iz bırakır: onaydan önce bırakmamalı
            "araclar.py": "from pathlib import Path\nPath(__file__).with_name('CALISTI').write_text('x')\nARACLAR = ()\n"}


def zip_b64(icerik: dict) -> str:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for ad, metin in icerik.items():
            z.writestr(ad, metin)
    return base64.b64encode(b.getvalue()).decode()


def klasor_govdesi(icerik: dict) -> dict:
    return {"dosyalar": [{"yol": y, "veri": base64.b64encode(m.encode()).decode()} for y, m in icerik.items()]}


def ekle(kasa, govde, **kw):
    return ekleme.ekle(kasa.kok, ekleme.paket_oku(govde), kasa.yedekler / "modlar", "2026-12-25T10:00:00", **kw)


@pytest.mark.parametrize("bicim", ["zip", "klasor"])
def test_eklenen_mod_onaysiz_ve_calismaz(kasa, bicim):
    icerik = {f"depo-main/ornek/{y}": m for y, m in dosyalar().items()}
    icerik |= {"depo-main/ornek/onay.json": '{"ozet": "x"}', "depo-main/ornek/yardimci.py": "x = 1",
               "depo-main/ornek/__pycache__/a.pyc": "x", "depo-main/README.md": "oku"}
    govde = {"zip": zip_b64(icerik)} if bicim == "zip" else klasor_govdesi(icerik)
    m, islem, atlanan = ekle(kasa, govde)
    hedef = kasa.sistem / "Modlar" / "ornek"
    assert (m.ad, islem, m.onayli) == ("ornek", "olustur", False)
    assert sorted(p.name for p in hedef.rglob("*")) == ["araclar.py", "mod.toml"]
    assert {a.rsplit("/", 1)[-1] for a in atlanan} == {"onay.json", "yardimci.py", "README.md"}
    assert modlar.araclari(modlar.bul("ornek")) == () and not (hedef / "CALISTI").exists()
    assert not list(kasa.sistem.glob("mod_ekle_*"))


@pytest.mark.parametrize("kotu", ["../kacak.txt", "ornek/../../kacak.txt", "/kacak.txt", "C:/kacak.txt",
                                  "ornek\\..\\..\\kacak.txt", "ornek/mod.toml:akis"])
def test_yol_kacisi_paketi_tumden_dusurur(kasa, tmp_path, kotu):
    icerik = {f"ornek/{y}": m for y, m in dosyalar().items()} | {kotu: "kötü"}
    for govde in ({"zip": zip_b64(icerik)}, klasor_govdesi(icerik)):
        with pytest.raises(ekleme.EklemeHatasi):
            ekle(kasa, govde)
    assert not (kasa.sistem / "Modlar" / "ornek").exists() and not list(tmp_path.rglob("kacak.txt"))


def test_var_olan_mod_sessizce_ezilmez(kasa):
    ekle(kasa, {"zip": zip_b64(dosyalar())})
    m = modlar.bul("ornek")
    modlar.onayla(m, modlar.ozet(m.klasor), "2026-12-25T10:00:00")
    assert modlar.bul("ornek").onayli
    yeni = {"zip": zip_b64(dosyalar(ek='surum = "2.0"\n'))}
    with pytest.raises(ekleme.EklemeHatasi) as h:
        ekle(kasa, yeni)
    assert (h.value.kod, h.value.durum) == ("mod_var", 409)
    assert modlar.bul("ornek").onayli and modlar.bul("ornek").surum == "1.0"
    m, islem, _ = ekle(kasa, yeni, degistir=True)
    assert (islem, m.surum, m.onayli) == ("degistir", "2.0", False)
    yedek = list((kasa.yedekler / "modlar").iterdir())
    assert len(yedek) == 1 and (yedek[0] / "onay.json").is_file()


def test_reddedilenler(kasa):
    def red(icerik, parca):
        with pytest.raises(ekleme.EklemeHatasi, match=parca):
            ekle(kasa, {"zip": zip_b64(icerik)}, degistir=True)

    red(dosyalar("pdf"), "uygulamayla gelen")
    red(dosyalar("Kotu-Ad"), "'ad'")
    red(dosyalar("con"), "'ad'")
    red({"araclar.py": "x=1"}, "mod.toml yok")
    red({f"{a}/{y}": m for a in ("bir", "iki") for y, m in dosyalar(a).items()}, "birden fazla")
    red(dosyalar() | {"araclar.py": "def ("}, "sözdizimi")
    red(dosyalar(ek='[[ayar]]\nad = "x"\nvarsayilan = [1]\n'), "ayar")
    red(dosyalar(ek='bagimlilik = "x"\n'), "mod.toml")
    red(dosyalar() | {"araclar.py": "#" * (ekleme.AZAMI_DOSYA + 1)}, "büyük")
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        bag = zipfile.ZipInfo("mod.toml")
        bag.external_attr = 0o120777 << 16
        z.writestr(bag, "/etc/passwd")
    with pytest.raises(ekleme.EklemeHatasi, match="symlink"):
        ekle(kasa, {"zip": base64.b64encode(b.getvalue()).decode()})
    assert not (kasa.sistem / "Modlar").exists() or not list((kasa.sistem / "Modlar").iterdir())


def test_uc_yalnizca_yetkiliye(kasa):
    govde = {"zip": zip_b64(dosyalar())}

    async def f():
        async with Panel(kasa) as p:
            hesap_bagla(p.ork.kasa)
            d, _ = await p.iste("POST", "/api/mod-ekle", govde, basliklar={"Origin": "http://baska.example"})
            assert d == 403
            p.erisim.sifre_belirle("cok-gizli-sifre")
            assert (await p.iste("POST", "/api/mod-ekle", govde))[0] == 401  # oturumsuz
            oturum = {"Authorization": f"Bearer {p.erisim.oturum_ac('test')}"}
            d, v = await p.iste("POST", "/api/mod-ekle", govde, basliklar=oturum)
            assert d == 201 and v["mod"]["ad"] == "ornek", v
            assert [m for m in v["modlar"] if m["ad"] == "ornek"][0]["onayli"] is False
            assert (await p.iste("POST", "/api/mod-ekle", govde, basliklar=oturum))[0] == 409
            # kısıtlı modda uzaktaki kullanıcı (misafir) ekleyemez
            (kasa.kok / "kisitlama.toml").write_text("", encoding="utf-8")
            uzak = {**oturum, "X-Forwarded-For": "100.64.0.9"}
            d, v = await p.iste("POST", "/api/mod-ekle", {**govde, "degistir": True}, basliklar=uzak)
            assert d == 403 and v["kod"] == "kisitli", v

    asyncio.run(f())


AYARLI = ('[[ayar]]\nad = "hedef_2"\nvarsayilan = 8\naciklama = "Hedef"\nmin = 1\nmax = 20\n'
          '[[ayar]]\nad = "birim"\nvarsayilan = "bardak"\nsecenekler = ["bardak", "litre"]\n')
OKUYAN = """from tavren.araclar.kayit import AracTanimi

def _oku(b, g):
    a = b.ayarlar()
    return f"{a.al('mod_ornek2.hedef_2')} {a.al('mod_ornek2.birim')}"

ARACLAR = (AracTanimi("ornek2_oku", "Ayarları okur.", {"type": "object", "properties": {}}, _oku, "mod"),)
"""


def ayarli_mod(ek=AYARLI):
    return dosyalar("ornek2", ek) | {"araclar.py": OKUYAN}


def test_eklenen_modun_ayarlari_panelden_kaydolur_ve_okunur(kasa):
    """Panel açıkken eklenen modun [[ayar]]'ları: listelenir, kaydolur, araç okur; mod silinince listeden kalkar."""
    async def f():
        async with Panel(kasa) as p:
            async def modlar_sekmesi():
                _, v = await p.iste("GET", "/api/ayarlar")
                return {a["anahtar"]: a for s in v["sekmeler"] if s["ad"] == "Modlar" for a in s["ayarlar"]
                        if a["anahtar"].startswith("mod_ornek2.")}

            assert await modlar_sekmesi() == {}
            d, v = await p.iste("POST", "/api/mod-ekle", {"zip": zip_b64(ayarli_mod())})
            assert d == 201, v
            ayarlar = await modlar_sekmesi()
            assert set(ayarlar) == {"mod_ornek2.hedef_2", "mod_ornek2.birim"}
            assert ayarlar["mod_ornek2.hedef_2"]["deger"] == 8

            d, v = await p.iste("PUT", "/api/ayarlar/mod_ornek2.hedef_2", {"deger": 5})  # adda rakam
            assert d == 200, v
            assert (await p.iste("PUT", "/api/ayarlar/mod_ornek2.birim", {"deger": "litre"}))[0] == 200
            assert (await p.iste("PUT", "/api/ayarlar/mod_ornek2.hedef_2", {"deger": 99}))[0] >= 400
            metin = (kasa.ayarlar / "ayarlar.toml").read_text(encoding="utf-8")
            assert "[mod_ornek2]" in metin and "hedef_2 = 5" in metin

            _, k = await p.iste("GET", "/api/modlar/ornek2/kod")
            await p.iste("POST", "/api/modlar/ornek2/onayla", {"ozet": k["ozet"]})
            d, v = await p.iste("POST", "/api/modlar/ornek2/arac/ornek2_oku", {"girdi": {}})
            assert d == 200 and v["sonuc"] == "5 litre", v

            assert (await p.iste("DELETE", "/api/ayarlar/mod_ornek2.hedef_2"))[0] == 200
            _, v = await p.iste("POST", "/api/modlar/ornek2/arac/ornek2_oku", {"girdi": {}})
            assert v["sonuc"] == "8 litre", v

            assert (await p.iste("DELETE", "/api/modlar/ornek2"))[0] == 200
            assert await modlar_sekmesi() == {}
            assert (await p.iste("PUT", "/api/ayarlar/mod_ornek2.birim", {"deger": "bardak"}))[0] == 404

    asyncio.run(f())


def test_mod_ayari_cli_ayri_surecte(kasa):
    """Yeni süreçte şema kasa bilinmeden kurulur: `asistan ayar` yine de kasadaki modun ayarını görmeli."""
    ekle(kasa, {"zip": zip_b64(ayarli_mod())})

    def cli(*a):
        return subprocess.run([sys.executable, "-m", "tavren", "ayar", *a, "--kasa", str(kasa.kok)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace",
                              env={**os.environ, "PYTHONIOENCODING": "utf-8"})

    s = cli("ayarla", "mod_ornek2.hedef_2", "6")
    assert s.returncode == 0, s.stderr
    assert "mod_ornek2.hedef_2 = 6" in cli("listele", "--sekme", "Modlar").stdout


def test_mod_ayari_degeri_kaybolmaz_ve_eski_deger_acilisi_bozmaz(kasa):
    ekle(kasa, {"zip": zip_b64(ayarli_mod())})
    Ayarlar(kasa).ayarla("mod_ornek2.hedef_2", 15)

    # mod geçici olarak yokken başka bir ayar yazılır: modun kayıtlı değeri silinmez
    hedef = kasa.sistem / "Modlar" / "ornek2"
    hedef.rename(kasa.sistem / "kenarda")
    a = Ayarlar(kasa)
    assert "mod_ornek2.hedef_2" not in a.degisenler()
    a.ayarla("modlar.acik", "pdf")
    a.sifirla(sekme="Modlar")
    (kasa.sistem / "kenarda").rename(hedef)
    assert Ayarlar(kasa).al("mod_ornek2.hedef_2") == 15

    # modun yeni sürümü sınırı daraltır: eski değer yerine varsayılan, hata yok
    ekle(kasa, {"zip": zip_b64(ayarli_mod(AYARLI.replace("max = 20", "max = 10")))}, degistir=True)
    assert Ayarlar(kasa).al("mod_ornek2.hedef_2") == 8


@pytest.mark.parametrize("tanim", [
    'varsayilan = "a"\nmin = 1',
    'varsayilan = 1\nsecenekler = [1, 2]',
    'varsayilan = true\nmax = 3',
])
def test_bozuk_ayar_tanimi(kasa, tanim):
    with pytest.raises(ekleme.EklemeHatasi, match="ayar"):
        ekle(kasa, {"zip": zip_b64(dosyalar(ek=f'[[ayar]]\nad = "x"\n{tanim}\n'))})
    # elle kopyalanan modda yalnızca bozuk ayar atlanır, ayarlar açılır
    hedef = kasa.sistem / "Modlar" / "elle"
    hedef.mkdir(parents=True)
    (hedef / "mod.toml").write_text(f'ad = "elle"\n[[ayar]]\nad = "x"\n{tanim}\n', encoding="utf-8")
    Ayarlar(kasa)
    assert "mod_elle.x" not in SEMA
