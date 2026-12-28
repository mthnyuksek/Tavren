"""Kasa sıfırlama (v0.13.1): önce yedek, bağlantı ayarları kalır, sohbet ve içerik silinir; panel, CLI, kısıtlı mod."""

import asyncio
import json
import sqlite3
import zipfile
from datetime import datetime, timezone

import pytest

from test_panel import Panel, _bekle, hesap_bagla
from tavren.cekirdek import kisilik, kisitlama, sifirlama
from tavren.cekirdek.ayarlar import Ayarlar
from tavren.cekirdek.kasa import Kasa
from tavren.istemciler import cli

Z = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)
ILERI = datetime(2099, 1, 1, tzinfo=timezone.utc)


@pytest.fixture
def kasa(tmp_path):
    return Kasa.olustur(tmp_path / "K")


def doldur(kasa, ork):
    """Sıfırlanacak ve korunacak her şeyden biraz."""
    ork.arsiv.ekle("kullanici", "martılar hakkında gizli bir sır", "panel")
    ork.arsiv.ekle("asistan", "tamam", "panel")
    ork.olgular.ekle("bilgi", "Kullanıcı martıları sever", True, Z)
    ork._db.execute("INSERT INTO gorevler (tur, metin, zaman, ilk_zaman, olusturma) VALUES ('hatirlatma', 'su iç', ?, ?, ?)",
                    (ILERI.isoformat(), ILERI.isoformat(), Z.isoformat()))  # geçmişte olsa panel zamanlayıcısı çalıştırır
    ork._db.execute("INSERT INTO bildirim_abonelikleri (endpoint, p256dh, auth, olusturma) VALUES ('https://p/1', 'x', 'y', ?)",
                    (Z.isoformat(),))
    ork._db.commit()
    (kasa.alan / "Ikinci_Beyin").mkdir()
    (kasa.alan / "Ikinci_Beyin" / "not.md").write_text("notum", encoding="utf-8")
    (kasa.asistan_alani / "Gunluk").mkdir()
    (kasa.asistan_alani / "Gunluk" / "gun.md").write_text("günlük", encoding="utf-8")
    (kasa.asistan_alani / "Skiller" / "kural.md").write_text("---\nad: kural\naciklama: x\n---\nk", encoding="utf-8")
    (kasa.ekler / "Ses").mkdir(parents=True, exist_ok=True)
    (kasa.ekler / "Ses" / "1.ogg").write_bytes(b"OggS")
    (kasa.sistem / "Modlar" / "zar").mkdir(parents=True)
    (kasa.sistem / "Modlar" / "zar" / "mod.toml").write_text('ad = "zar"', encoding="utf-8")
    (kasa.sistem / "telegram.json").write_text('{"token": "t"}', encoding="utf-8")
    kisilik.kaydet(kasa, {"ad": "Krayen"})
    (kasa.ayarlar / "profil_foto.png").write_bytes(b"\x89PNG")
    a = Ayarlar(kasa)
    a.ayarla("panel.port", 8799)
    a.ayarla("modeller.sohbet", "claude_cli:haiku")
    a.ayarla("bildirim.etkin", False)


def test_sifirla_yedek_ve_korunanlar(kasa):
    from test_panel import Sahte
    from tavren.cekirdek.orkestrator import Orkestrator
    ork = Orkestrator(kasa, saglayici_uret=lambda t, a, k: Sahte())
    doldur(kasa, ork)
    asyncio.run(ork.kapat())
    kimlik = Kasa.ac(kasa.kok).kimlik
    kisitlama.olustur(kasa.kok)

    sonuc = sifirlama.sifirla(kasa, datetime(2026, 11, 20, 12, 0))
    assert sonuc["hatalar"] == []
    yedek = kasa.yedekler / "sifirlama_20261120_120000.zip"
    assert sonuc["yedek"] == str(yedek)
    with zipfile.ZipFile(yedek) as z:
        adlar = set(z.namelist())
        assert {"Alan/Ikinci_Beyin/not.md", "Asistan_Alani/Skiller/kural.md", "Sistem/telegram.json",
                "Ayarlar/profil_foto.png", "Sistem/asistan.db", "kasa.toml"} <= adlar
        assert not any(a.startswith("Sistem/Yedekler/") for a in adlar)
        z.extract("Sistem/asistan.db", kasa.kok.parent / "acilan")
    with sqlite3.connect(kasa.kok.parent / "acilan" / "Sistem" / "asistan.db") as db:  # yedekteki sohbet duruyor
        assert db.execute("SELECT COUNT(*) FROM mesajlar").fetchone()[0] == 2

    with sqlite3.connect(kasa.veritabani_yolu) as db:
        for tablo in ("mesajlar", "olgular", "gorevler", "mesajlar_fts"):
            assert db.execute(f"SELECT COUNT(*) FROM {tablo}").fetchone()[0] == 0, tablo
        assert db.execute("SELECT COUNT(*) FROM bildirim_abonelikleri").fetchone()[0] == 1
    assert not (kasa.alan / "Ikinci_Beyin").exists() and not (kasa.asistan_alani / "Gunluk").exists()
    assert kasa.alan.is_dir() and (kasa.asistan_alani / "Skiller").is_dir()
    assert not (kasa.asistan_alani / "Skiller" / "kural.md").exists() and not (kasa.ekler / "Ses").exists()
    assert not (kasa.sistem / "Modlar" / "zar").exists()
    assert not (kasa.ayarlar / "profil_foto.png").exists() and not (kasa.ayarlar / "kisilik.toml").exists()
    a = Ayarlar(kasa)
    assert a.al("panel.port") == 8799 and a.al("bildirim.etkin") is False
    assert a.al("modeller.sohbet") == "claude_cli:sonnet"
    assert (kasa.sistem / "telegram.json").is_file() and kisitlama.yukle(kasa.kok).etkin
    assert Kasa.ac(kasa.kok).kimlik == kimlik


def test_yedek_alinamazsa_hicbir_sey_silinmez(kasa, monkeypatch):
    (kasa.alan / "dokunma.md").write_text("x", encoding="utf-8")

    def bozuk(*a, **k):
        raise OSError("disk dolu")
    monkeypatch.setattr(zipfile, "ZipFile", bozuk)
    with pytest.raises(sifirlama.SifirlamaHatasi, match="hiçbir şey silinmedi"):
        sifirlama.sifirla(kasa, datetime(2026, 11, 20, 12, 0))
    assert (kasa.alan / "dokunma.md").is_file() and not list(kasa.yedekler.glob("sifirlama_*"))


def test_panelden_sifirlama(kasa):
    async def f():
        async with Panel(kasa) as p:
            doldur(kasa, p.ork)
            akis = await p.akis()
            assert (await p.iste("POST", "/api/kasa/sifirla", {}))[0] == 400  # onay metni yok
            assert (await p.iste("POST", "/api/kasa/sifirla", {"onay": "evet"}))[0] == 400
            assert p.ork.arsiv.sayi() == 2
            d, v = await p.iste("POST", "/api/kasa/sifirla", {"onay": "SIFIRLA"})
            assert d == 200 and v["yedek"].endswith(".zip") and v["hatalar"] == []
            assert (await _bekle(akis, "kasa_sifirlandi"))["yedek"] == v["yedek"]
            d, v = await p.iste("GET", "/api/mesajlar")
            assert d == 200 and v["mesajlar"] == []
            # sıfırlamadan sonra sohbet çalışır, eski sohbet modele gitmez
            d, _ = await p.iste("POST", "/api/mesaj", {"metin": "selam"})
            assert d == 202
            await _bekle(akis, "bitti")
            istek = p.saglayici.istekler[-1]
            assert "martılar" not in json.dumps([m.icerik for m in istek.mesajlar], ensure_ascii=False)
            assert "martılar" not in istek.sistem and p.ork.arsiv.sayi() == 2
    asyncio.run(f())


def test_kisitli_modda_uzaktan_sifirlanamaz(kasa):
    kisitlama.olustur(kasa.kok)

    async def f():
        async with Panel(kasa) as p:
            hesap_bagla(p.ork.kasa)
            p.erisim.sifre_belirle("cok-gizli-sifre")
            uzak = {"Authorization": f"Bearer {p.erisim.oturum_ac('t')}", "X-Forwarded-For": "100.64.0.9"}
            d, _ = await p.iste("POST", "/api/kasa/sifirla", {"onay": "SIFIRLA"}, basliklar=uzak)
            assert d == 403 and not list(kasa.yedekler.glob("sifirlama_*"))
            assert p.erisim.sifre_var  # şifre de korunur (yerelden sıfırlamada)
            d, _ = await p.iste("POST", "/api/kasa/sifirla", {"onay": "SIFIRLA"},
                                basliklar={"Authorization": uzak["Authorization"]})
            assert d == 200 and p.erisim.sifre_var
    asyncio.run(f())


def test_cli_sifirla(kasa, monkeypatch, capsys):
    monkeypatch.setenv("ASISTAN_YAPILANDIRMA", str(kasa.kok.parent / "yap"))
    (kasa.alan / "a.md").write_text("x", encoding="utf-8")
    with pytest.raises(SystemExit, match="--evet"):
        cli.main(["kasa", "sifirla", str(kasa.kok)])
    assert (kasa.alan / "a.md").exists()
    cli.main(["kasa", "sifirla", str(kasa.kok), "--evet"])
    assert "Kasa sıfırlandı. Yedek:" in capsys.readouterr().out and not (kasa.alan / "a.md").exists()
