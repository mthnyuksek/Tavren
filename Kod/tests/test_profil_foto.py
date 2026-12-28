"""Asistanın profil fotoğrafı (v0.10.5): kasada saklama, biçim denetimi, panel API'si."""

import base64

import pytest

from tavren.cekirdek import kisilik
from tavren.cekirdek.kasa import Kasa

from test_panel import Panel, kos

PNG = b"\x89PNG\r\n\x1a\n" + bytes(40)
JPG = b"\xff\xd8\xff\xe0" + bytes(40)
WEBP = b"RIFF" + bytes(4) + b"WEBPVP8 " + bytes(20)


@pytest.fixture
def kasa(tmp_path):
    return Kasa.olustur(tmp_path / "K")


def _b64(veri: bytes) -> str:
    return base64.b64encode(veri).decode()


def test_kaydet_bicim_ve_sinir(kasa):
    assert kisilik.foto_yolu(kasa) is None
    assert kisilik.foto_kaydet(kasa, WEBP).name == "profil_foto.webp"
    assert kisilik.foto_kaydet(kasa, PNG).name == "profil_foto.png"
    assert [f.name for f in kasa.ayarlar.glob("profil_foto.*")] == ["profil_foto.png"]  # eskisi kalmaz
    for kotu in (b"", b"<svg xmlns='http://www.w3.org/2000/svg'/>", PNG[:8] + bytes(kisilik.FOTO_AZAMI_BAYT)):
        with pytest.raises(kisilik.KisilikHatasi):
            kisilik.foto_kaydet(kasa, kotu)
    assert kisilik.foto_yolu(kasa).read_bytes() == PNG  # reddedilen yükleme mevcut fotoğrafı silmez
    kisilik.foto_sil(kasa)
    assert kisilik.foto_yolu(kasa) is None


def test_panel_api(kasa):
    async def senaryo():
        async with Panel(kasa) as p:
            assert (await p.iste("GET", "/api/durum"))[1]["asistan_foto"] is None
            assert (await p.iste("GET", "/api/kisilik"))[1]["foto"] is None
            assert (await p.iste("GET", "/api/kisilik/foto"))[0] == 404

            d, v = await p.iste("PUT", "/api/kisilik/foto", {"veri": _b64(PNG)})
            assert d == 200 and v["foto"].startswith("/api/kisilik/foto?v=")
            assert (await p.iste("GET", "/api/durum"))[1]["asistan_foto"] == v["foto"]
            assert (await p.iste("GET", "/api/kisilik"))[1]["foto"] == v["foto"]
            assert await p.iste("GET", v["foto"]) == (200, PNG)

            assert (await p.iste("PUT", "/api/kisilik/foto", {"veri": _b64(b"merhaba")}))[0] == 400
            assert (await p.iste("PUT", "/api/kisilik/foto", {"veri": "!!!"}))[0] == 400

            # DELETE /api/kisilik/foto, genel "kişilik alanını sıfırla" yoluna düşmemeli
            assert (await p.iste("DELETE", "/api/kisilik/foto"))[0] == 200
            assert kisilik.foto_yolu(kasa) is None
            assert (await p.iste("GET", "/api/durum"))[1]["asistan_foto"] is None
    kos(senaryo)


def test_foto_claude_surecini_yeniden_baslatmaz(kasa):
    async def senaryo():
        async with Panel(kasa) as p:
            cagrildi = []
            eski = p.ork.yeniden_baslat

            async def izle():
                cagrildi.append(1)
                await eski()
            p.ork.yeniden_baslat = izle
            assert (await p.iste("PUT", "/api/kisilik/foto", {"veri": _b64(JPG)}))[0] == 200
            assert (await p.iste("DELETE", "/api/kisilik/foto"))[0] == 200
            assert not cagrildi
    kos(senaryo)
