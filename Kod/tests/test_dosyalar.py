"""Panelin Dosyalar sekmesi (v0.11): gezinme, indirme, yalnızca Alan'a yükleme, kök dışına çıkmama, kısıtlı mod."""

import asyncio
from urllib.parse import quote

import pytest

from test_panel import Panel, hesap_bagla
from tavren.cekirdek import kisitlama
from tavren.cekirdek.ayarlar import Ayarlar
from tavren.cekirdek.kasa import Kasa
from tavren.istemciler.panel import dosyalar


@pytest.fixture
def kasa(tmp_path):
    k = Kasa.olustur(tmp_path / "K")
    (k.alan / "Notlar").mkdir()
    (k.alan / "Notlar" / "şiir.md").write_text("merhaba", encoding="utf-8")
    (k.alan / "benioku.txt").write_text("dosya", encoding="utf-8")
    (k.alan / ".obsidian").mkdir()
    (k.asistan_alani / "rapor.html").write_text("<script>alert(1)</script>", encoding="utf-8")
    (tmp_path / "disari.txt").write_text("gizli", encoding="utf-8")
    return k


def _istek_satiri(p, yol):
    return f"GET {yol} HTTP/1.1\r\nHost: 127.0.0.1:{p.port}\r\n\r\n".encode()


async def _reddedildi(p, yol, basliklar, govde):
    """Sunucu büyük gövdeyi okumadan 413 der ve bağlantıyı kapatır; istemci yazarken bağlantı kopabilir."""
    try:
        d, _ = await p.iste("POST", yol, basliklar=basliklar, ham_govde=govde)
    except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
        return True
    return d == 413


def test_coz_kok_disina_cikmaz(kasa, tmp_path):
    assert dosyalar.coz(kasa, "alan", "Notlar/şiir.md") == (kasa.alan / "Notlar" / "şiir.md").resolve()
    for kotu in ("../disari.txt", "Notlar/../../disari.txt", "../Sistem/asistan.db"):
        with pytest.raises(dosyalar.DosyaHatasi):
            dosyalar.coz(kasa, "alan", kotu)
    assert dosyalar.coz(kasa, "alan", "/Notlar") == (kasa.alan / "Notlar").resolve()  # baştaki / köke göre
    for kotu in (str(tmp_path / "disari.txt"), "C:/Windows/win.ini"):
        with pytest.raises(dosyalar.DosyaHatasi):
            dosyalar.coz(kasa, "alan", kotu)
    with pytest.raises(dosyalar.DosyaHatasi):
        dosyalar.coz(kasa, "sistem", "")


def test_guvenli_ad():
    assert dosyalar.guvenli_ad("../../kötü:ad?.pdf") == "kötü_ad_.pdf"
    assert dosyalar.guvenli_ad("CON.txt") == "_CON.txt"
    for kotu in ("", "...", ".gizli", "a/"):
        with pytest.raises(dosyalar.DosyaHatasi):
            dosyalar.guvenli_ad(kotu)


def test_listele_indir_yukle(kasa):
    async def f():
        async with Panel(kasa) as p:
            d, v = await p.iste("GET", "/api/dosyalar?kok=alan")
            assert d == 200 and v["yuklenebilir"] and v["yol"] == ""
            adlar = [o["ad"] for o in v["ogeler"]]
            assert "Notlar" in adlar and ".obsidian" not in adlar and adlar.index("Notlar") < adlar.index("benioku.txt")
            d, v = await p.iste("GET", "/api/dosyalar?kok=alan&yol=Notlar")
            assert v["ogeler"][0] == {**v["ogeler"][0], "ad": "şiir.md", "yol": "Notlar/şiir.md", "klasor": False, "boyut": 7}
            d, v = await p.iste("GET", "/api/dosyalar?kok=asistan")
            assert not v["yuklenebilir"] and "rapor.html" in [o["ad"] for o in v["ogeler"]]
            assert (await p.iste("GET", "/api/dosyalar?kok=alan&yol=" + quote("../Sistem")))[0] == 403
            assert (await p.iste("GET", "/api/dosyalar?kok=alan&yol=yok"))[0] == 404

            # indirme: Türkçe ad, ek olarak; HTML hiçbir zaman tarayıcıda çalışmaz
            r, w = await asyncio.open_connection("127.0.0.1", p.port)
            w.write(f"GET /api/dosyalar/indir?kok=alan&yol={quote('Notlar/şiir.md')}&goster=1 HTTP/1.1\r\n"
                    f"Host: 127.0.0.1:{p.port}\r\n\r\n".encode())
            ham = (await r.read()).decode()
            w.close()
            assert ham.endswith("merhaba") and "text/plain; charset=utf-8" in ham and "inline" in ham
            assert "filename*=UTF-8''%C5%9Fiir.md" in ham and "Content-Security-Policy: sandbox" in ham
            r, w = await asyncio.open_connection("127.0.0.1", p.port)
            w.write(f"GET /api/dosyalar/indir?kok=asistan&yol=rapor.html&goster=1 HTTP/1.1\r\nHost: 127.0.0.1:{p.port}\r\n\r\n".encode())
            ham = (await r.read()).decode()
            w.close()
            # HTML kod olarak (düz yazı) gösterilir, çalışmaz; göstermeden indirilince ek olarak gelir
            assert "Content-Type: text/plain" in ham and "sandbox" in ham and "nosniff" in ham
            r, w = await asyncio.open_connection("127.0.0.1", p.port)
            w.write(_istek_satiri(p, "/api/dosyalar/indir?kok=asistan&yol=rapor.html"))
            ham = (await r.read()).decode()
            w.close()
            assert "attachment" in ham and "sandbox" in ham

            # yükleme: yalnızca Alan'a, ham gövdeyle; aynı ad üzerine yazmaz
            ham_bas = {"Content-Type": "application/octet-stream"}
            yol = "/api/dosyalar/yukle?kok=alan&yol=Notlar&ad=" + quote("belge.pdf")
            d, v = await p.iste("POST", yol, basliklar=ham_bas, ham_govde=b"%PDF-1")
            assert d == 201 and v == {"ad": "belge.pdf", "yol": "Notlar/belge.pdf", "boyut": 6}
            d, v = await p.iste("POST", yol, basliklar=ham_bas, ham_govde=b"%PDF-2")
            assert v["ad"] == "belge (2).pdf"
            assert (kasa.alan / "Notlar" / "belge.pdf").read_bytes() == b"%PDF-1"
            d, v = await p.iste("POST", "/api/dosyalar/yukle?kok=asistan&ad=x.txt", basliklar=ham_bas, ham_govde=b"x")
            assert d == 403 and not (kasa.asistan_alani / "x.txt").exists()
            d, v = await p.iste("POST", "/api/dosyalar/yukle?kok=alan&yol=..&ad=x.txt", basliklar=ham_bas, ham_govde=b"x")
            assert d in (400, 403) and not (kasa.kok / "x.txt").exists()
            # başka türde gövde (form) kabul edilmez: başka site tarayıcı üzerinden yükleyemesin
            d, _ = await p.iste("POST", "/api/dosyalar/yukle?kok=alan&ad=y.txt", basliklar={"Content-Type": "text/plain"},
                                ham_govde=b"y")
            assert d == 415 and not (kasa.alan / "y.txt").exists()
            d, _ = await p.iste("POST", "/api/dosyalar/yukle?kok=alan&ad=y.txt",
                                basliklar={**ham_bas, "Origin": "https://kotu.example"}, ham_govde=b"y")
            assert d == 403
            # boyut sınırı ayardan (1 MB) — HTTP katmanı da büyük gövdeyi bu yolda kabul eder
            Ayarlar(kasa).ayarla("dosyalar.yukleme_mb", 1)
            await p.api._ayarlari_yenile()
            assert await _reddedildi(p, "/api/dosyalar/yukle?kok=alan&ad=buyuk.bin", ham_bas, b"x" * (1024 * 1024 + 10))
            assert not (kasa.alan / "buyuk.bin").exists()
            d, v = await p.iste("POST", "/api/dosyalar/yukle?kok=alan&ad=orta.bin", basliklar=ham_bas,
                                ham_govde=b"x" * (1024 * 1024))
            assert d == 201
    asyncio.run(f())


def test_buyuk_govde_yalnizca_yukleme_yolunda(kasa):
    async def f():
        async with Panel(kasa) as p:
            Ayarlar(kasa).ayarla("dosyalar.yukleme_mb", 20)
            await p.api._ayarlari_yenile()
            buyuk = b"x" * (13 * 1024 * 1024)
            d, _ = await p.iste("POST", "/api/dosyalar/yukle?kok=alan&ad=b.bin",
                                basliklar={"Content-Type": "application/octet-stream"}, ham_govde=buyuk)
            assert d == 201
            assert await _reddedildi(p, "/api/mesaj", {"Content-Type": "application/json"}, buyuk)
    asyncio.run(f())


def test_kisitli_modda_misafir_yukleyebilir(kasa):
    kisitlama.olustur(kasa.kok)

    async def f():
        async with Panel(kasa) as p:
            hesap_bagla(p.ork.kasa)
            p.erisim.sifre_belirle("cok-gizli-sifre")
            uzak = {"Authorization": f"Bearer {p.erisim.oturum_ac('test')}", "X-Forwarded-For": "100.64.0.9"}
            d, v = await p.iste("GET", "/api/dosyalar?kok=asistan", basliklar=uzak)
            assert d == 200
            d, v = await p.iste("POST", "/api/dosyalar/yukle?kok=alan&ad=misafir.txt",
                                basliklar={**uzak, "Content-Type": "application/octet-stream"}, ham_govde=b"selam")
            assert d == 201 and (kasa.alan / "misafir.txt").read_bytes() == b"selam"
            # oturumsuz uzaktan istek reddedilir
            d, _ = await p.iste("GET", "/api/dosyalar?kok=alan", basliklar={"X-Forwarded-For": "100.64.0.9"})
            assert d == 401
    asyncio.run(f())
