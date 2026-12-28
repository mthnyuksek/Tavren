"""Arayüz seçimi (arayuz.tasarim): yeni kurulumda yeni, eski arayüz aynen, eskiye dönüş Ayarlar'dan."""

import asyncio

import pytest

from tavren.cekirdek.ayarlar import AyarHatasi, Ayarlar
from tavren.cekirdek.kasa import Kasa
from tavren.istemciler.panel.api import statik_klasor
from test_panel import Panel, _ham, hesap_bagla


@pytest.fixture
def kasa(tmp_path):
    return Kasa.olustur(tmp_path / "K")


def test_yeni_kurulum_yeni_arayuz_eski_secimi_korunur(kasa):
    a = Ayarlar(kasa)
    assert a.al("arayuz.tasarim") == "yeni"
    a.ayarla("arayuz.tasarim", "eski")
    assert Ayarlar(Kasa.ac(kasa.kok)).al("arayuz.tasarim") == "eski"
    # güncellemeden önce kurulmuş kasa (ayar hiç yazılmamış): seçimi neyse (eski) öyle kalır
    a._dosya().unlink(missing_ok=True)
    assert Ayarlar(Kasa.ac(kasa.kok)).al("arayuz.tasarim") == "eski"
    with pytest.raises(AyarHatasi):
        a.ayarla("arayuz.tasarim", "baska")


def test_sayfa_secime_gore_ve_kacis_yolu(kasa):
    async def sayfa(p, yol="/"):
        d, _, govde = await _ham(p.port, yol)
        assert d == 200
        return govde.decode()

    def eski_mi(html):
        return '<html lang="tr">' in html and "/yeni/" not in html and "eski-kacis" not in html

    async def f():
        async with Panel(kasa) as p:
            assert (await p.iste("PUT", "/api/ayarlar/arayuz.tasarim", {"deger": "eski"}))[0] == 200
            assert eski_mi(await sayfa(p))
            assert (await p.iste("GET", "/api/arayuz"))[1]["tasarim"] == "eski"
            assert (await p.iste("PUT", "/api/ayarlar/arayuz.tasarim", {"deger": "yeni"}))[0] == 200
            html = await sayfa(p)
            assert 'data-arayuz="yeni"' in html and "/yeni/stil.css" in html and "/yeni/kabuk.js" in html
            assert "eski-kacis" not in html and "arayuz=eski" not in html  # eskiye dönüş yalnızca Ayarlar'dan
            assert eski_mi(await sayfa(p, "/?arayuz=eski"))  # ayar yeni kalsa da bu açılışta eski
            for yol in ("/yeni/stil.css", "/yeni/kabuk.js"):
                assert (await _ham(p.port, yol))[0] == 200, yol
            # sohbete yazılan sayfa parçaları şablonla karışmaz
            p.ork.arsiv.ekle("kullanici", "\n<body></head>", "panel")
            assert (await sayfa(p)).count("/yeni/kabuk.js") == 1
            assert (await p.iste("PUT", "/api/ayarlar/arayuz.tasarim", {"deger": "eski"}))[0] == 200
            assert eski_mi(await sayfa(p))

    asyncio.run(f())


def test_uzaktaki_misafir_arayuzu_degistirebilir(kasa):
    (kasa.kok / "kisitlama.toml").write_text("", encoding="utf-8")

    async def f():
        async with Panel(kasa) as p:
            hesap_bagla(p.ork.kasa)
            p.erisim.sifre_belirle("cok-gizli-sifre")
            uzak = {"Authorization": f"Bearer {p.erisim.oturum_ac('test')}", "X-Forwarded-For": "100.64.0.9"}
            for deger in ("yeni", "eski"):
                d, v = await p.iste("PUT", "/api/ayarlar/arayuz.tasarim", {"deger": deger}, basliklar=uzak)
                assert d == 200, v
            d, _ = await p.iste("PUT", "/api/ayarlar/izinler.web_ara", {"deger": "onay"}, basliklar=uzak)
            assert d == 403

    asyncio.run(f())


def test_eski_dosyalar_yeni_klasore_bagli_degil():
    """Eski arayüzün dosyaları yeni arayüzü içe aktarmaz; yeni kabuk ortak modülleri kopyalamaz, içe aktarır."""
    kok = statik_klasor()
    for p in [kok / "index.html", kok / "stil.css", *sorted((kok / "js").rglob("*.js"))]:
        assert "yeni/" not in p.read_text(encoding="utf-8"), p.name
    kabuk = (kok / "yeni" / "kabuk.js").read_text(encoding="utf-8")
    assert 'from "../js/api.js"' in kabuk and "fetch(" not in kabuk
    assert "yeni-eskiye" not in kabuk and "arayuz.tasarim\"" not in kabuk  # ekranda eskiye dönüş düğmesi yok
