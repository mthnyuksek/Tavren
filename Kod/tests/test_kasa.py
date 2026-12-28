import pytest

from tavren.cekirdek import kisilik, yapilandirma
from tavren.cekirdek.kasa import KASA_SURUMU, Kasa, KasaHatasi
from tavren.depolama import veritabani
from tavren.istemciler import cli


@pytest.fixture(autouse=True)
def gecici_yapilandirma(tmp_path, monkeypatch):
    monkeypatch.setenv("ASISTAN_YAPILANDIRMA", str(tmp_path / "yapilandirma"))


def test_kasa_olustur_ve_ac(tmp_path):
    kasa = Kasa.olustur(tmp_path / "K", ad="Deneme")
    for klasor in (kasa.alan, kasa.asistan_alani / "Skiller", kasa.ayarlar,
                   kasa.ekler, kasa.sesler, kasa.yedekler, kasa.loglar):
        assert klasor.is_dir()
    # v0.13.2: gereksiz varsayılanlar yok
    assert not (kasa.alan / "Ikinci_Beyin").exists() and not (kasa.asistan_alani / "Gunluk").exists()
    assert not (kasa.alan / "BENIOKU.md").exists() and not (kasa.asistan_alani / "BENIOKU.md").exists()
    assert kasa.veritabani_yolu.is_file()

    acilan = Kasa.ac(tmp_path / "K")
    assert acilan == kasa
    assert acilan.surum == KASA_SURUMU


def test_eksik_klasorler_acilista_tamamlanir(tmp_path):
    kasa = Kasa.olustur(tmp_path / "K")
    (kasa.asistan_alani / "Skiller").rmdir()
    (kasa.alan / "benim.txt").write_text("dokunma", encoding="utf-8")
    Kasa.ac(kasa.kok)
    assert (kasa.asistan_alani / "Skiller").is_dir()
    assert (kasa.alan / "benim.txt").read_text(encoding="utf-8") == "dokunma"


def _eski_kasa(tmp_path, gorev_metni="Önce Veyra_Alani/Skiller/plan.md oku"):
    """v0.11 öncesi düzende bir kasa: Veyra_Alani/, kasa sürümü 1, şema 8, bekleyen + biten görev."""
    import sqlite3
    kasa = Kasa.olustur(tmp_path / "K")
    kasa.asistan_alani.rename(kasa.kok / "Veyra_Alani")
    (kasa.kok / "Veyra_Alani" / "Skiller" / "plan.md").write_text("Notlar Veyra_Alani/Gunluk altında", encoding="utf-8")
    (kasa.kok / "Veyra_Alani" / "BENIOKU.md").write_text("# Asistan Alanı\n\neski", encoding="utf-8")
    (kasa.kok / "Veyra_Alani" / "Notlar" / "Yedek").mkdir(parents=True)
    (kasa.kok / "Veyra_Alani" / "Notlar" / "plan.md").write_text("`Veyra_Alani/Plan/bugun.md`", encoding="utf-8")
    (kasa.kok / "Veyra_Alani" / "Notlar" / "Yedek" / "eski.md").write_text("Veyra_Alani", encoding="utf-8")
    dosya = kasa.kok / "kasa.toml"
    dosya.write_text(dosya.read_text(encoding="utf-8").replace(f"surum = {KASA_SURUMU}", "surum = 1"), encoding="utf-8")
    with sqlite3.connect(kasa.veritabani_yolu) as db:
        for durum in ("bekliyor", "bitti"):
            db.execute("INSERT INTO gorevler (tur, metin, zaman, ilk_zaman, durum, olusturma) VALUES "
                       "('gorev', ?, '2026-01-01', '2026-01-01', ?, '2026-01-01')", (gorev_metni, durum))
        db.execute("INSERT INTO olgular (zaman, tur, metin, kalici) VALUES ('2026-01-01', 'bilgi', 'Plan Veyra_Alani/Plan/bugun.md içinde', 1)")
        db.execute("PRAGMA user_version = 8")
    return kasa


def test_asistan_alani_asistan_alanina_tasinir(tmp_path):
    import sqlite3
    eski = _eski_kasa(tmp_path)
    kasa = Kasa.ac(eski.kok)
    assert kasa.surum == KASA_SURUMU and f"surum = {KASA_SURUMU}" in (kasa.kok / "kasa.toml").read_text(encoding="utf-8")
    assert not (kasa.kok / "Veyra_Alani").exists() and kasa.asistan_alani == kasa.kok / "Asistan_Alani"
    assert (kasa.asistan_alani / "Skiller" / "plan.md").read_text(encoding="utf-8") == "Notlar Asistan_Alani/Gunluk altında"
    # v0.14.3: asistanın notları ve etkin olgular da düzelir; yedek klasörüne dokunulmaz
    assert (kasa.asistan_alani / "Notlar" / "plan.md").read_text(encoding="utf-8") == "`Asistan_Alani/Plan/bugun.md`"
    assert (kasa.asistan_alani / "Notlar" / "Yedek" / "eski.md").read_text(encoding="utf-8") == "Veyra_Alani"
    with sqlite3.connect(kasa.veritabani_yolu) as db:
        assert db.execute("SELECT metin FROM olgular").fetchone()[0] == "Plan Asistan_Alani/Plan/bugun.md içinde"
    assert not (kasa.asistan_alani / "BENIOKU.md").exists()  # uygulamanın eski tanıtım dosyası (v0.13.2 temizliği)
    assert list(kasa.yedekler.glob("asistan_asistan_alani_gocu_*.db"))
    veritabani.ac(kasa.veritabani_yolu).close()  # göç 9
    with sqlite3.connect(kasa.veritabani_yolu) as db:
        metinler = dict(db.execute("SELECT durum, metin FROM gorevler").fetchall())
    assert metinler == {"bekliyor": "Önce Asistan_Alani/Skiller/plan.md oku",
                        "bitti": "Önce Veyra_Alani/Skiller/plan.md oku"}  # geçmiş kayıt olduğu gibi kalır
    assert Kasa.ac(kasa.kok) == kasa  # ikinci açılış bir şey yapmaz


def test_tasinamazsa_eski_klasorle_devam(tmp_path, monkeypatch):
    eski = _eski_kasa(tmp_path)
    from pathlib import Path

    def hata(self, hedef):
        raise PermissionError("dosya açık")
    monkeypatch.setattr(Path, "rename", hata)
    kasa = Kasa.ac(eski.kok)
    assert kasa.surum == 1 and kasa.asistan_alani == kasa.kok / "Veyra_Alani"
    assert not (kasa.kok / "Asistan_Alani").exists()  # boş yeni klasör kurulmaz
    # v0.14.3: taşınamamış kasada araç iki adı da diskteki eski klasöre çözer ("izin yok" hatası vermez)
    from tavren.araclar.dosya_araclari import Politika
    from tavren.araclar.kayit import AracBaglami
    kapsam = Politika(AracBaglami(kasa, None))
    for ad in ("Veyra_Alani", "Asistan_Alani"):
        assert kapsam.coz(f"{ad}/Notlar/plan.md") == (kasa.kok / "Veyra_Alani" / "Notlar" / "plan.md").resolve()
    monkeypatch.undo()
    assert Kasa.ac(eski.kok).surum == KASA_SURUMU  # sonraki açılışta taşınır


def test_eski_ad_arac_yolunda_calisir(tmp_path):
    from tavren.araclar.dosya_araclari import Politika
    from tavren.araclar.kayit import AracBaglami
    kasa = Kasa.olustur(tmp_path / "K")
    kapsam = Politika(AracBaglami(kasa, None))
    assert kapsam.coz("Veyra_Alani/not.md", yazma=True) == (kasa.asistan_alani / "not.md").resolve()


def test_turkce_ad(tmp_path):
    kasa = Kasa.olustur(tmp_path / "K", ad='Şükrü\'nün "kasası"')
    assert Kasa.ac(kasa.kok).ad == 'Şükrü\'nün "kasası"'


def test_dolu_klasore_kasa_kurulmaz(tmp_path):
    (tmp_path / "K").mkdir()
    (tmp_path / "K" / "dosya.txt").write_text("x")
    with pytest.raises(KasaHatasi):
        Kasa.olustur(tmp_path / "K")


def test_kasa_olmayan_klasor(tmp_path):
    with pytest.raises(KasaHatasi):
        Kasa.ac(tmp_path)


def test_yeni_surum_kasa_reddedilir(tmp_path):
    kasa = Kasa.olustur(tmp_path / "K")
    dosya = kasa.kok / "kasa.toml"
    dosya.write_text(dosya.read_text(encoding="utf-8").replace(f"surum = {KASA_SURUMU}", "surum = 999"),
                     encoding="utf-8")
    with pytest.raises(KasaHatasi):
        Kasa.ac(kasa.kok)


def test_veritabani_sema_ve_tekrar_acma(tmp_path):
    kasa = Kasa.olustur(tmp_path / "K")
    db = veritabani.ac(kasa.veritabani_yolu)
    assert veritabani.surum(db) == len(veritabani.GOCLER)
    db.execute("INSERT INTO mesajlar (zaman, rol, icerik) VALUES ('2026-11-17T00:00:00Z', 'kullanici', 'merhaba')")
    db.commit()
    db.close()
    db = veritabani.ac(kasa.veritabani_yolu)  # göçler tekrar çalışmamalı
    assert db.execute("SELECT COUNT(*) FROM mesajlar").fetchone()[0] == 1
    db.close()


def test_cli_olustur_etkin_kasayi_ayarlar(tmp_path, capsys):
    assert cli.main(["kasa", "olustur", str(tmp_path / "K")]) == 0
    assert yapilandirma.etkin_kasa() == (tmp_path / "K").resolve()
    assert cli.main(["kasa", "bilgi"]) == 0
    assert "Mesaj:       0" in capsys.readouterr().out


def test_kisilik_varsayilan_promptu():
    prompt = kisilik.sistem_promptu()
    assert "Asistan; kullanıcı için çalışan" in prompt and "Metehan" not in prompt  # v0.13.2: gömülü ad yok
    assert "diye hitap et" not in prompt  # ad yokken adla hitap cümlesi de yok
    assert "{" not in prompt  # doldurulmamış yer tutucu kalmamalı


def test_kisilik_kullanici_adi_ve_turkce_ekler(tmp_path):
    kasa = Kasa.olustur(tmp_path / "K")
    (kasa.ayarlar / "kisilik.toml").write_text(
        'kullanici_adi = "Ece"\nserbest_metin = "{kullanici_adi_in} projelerini takip et."\n', encoding="utf-8")
    prompt = kisilik.sistem_promptu(kasa)
    assert "Ece için çalışan" in prompt and "Ece diye hitap et" in prompt and "Ece'nin projelerini" in prompt
    e = kisilik.ad_eki
    assert [e(a, "in") for a in ("Metehan", "Asistan", "Mert", "Oğuz", "kullanıcı")] == [
        "Metehan'ın", "Asistan'ın", "Mert'in", "Oğuz'un", "kullanıcının"]
    assert [e(a, "e") for a in ("Metehan", "Ece", "Ümit", "kullanıcı")] == ["Metehan'a", "Ece'ye", "Ümit'e", "kullanıcıya"]


def test_kisilik_kasa_degisikligi_ve_sifirlama(tmp_path):
    kasa = Kasa.olustur(tmp_path / "K")
    dosya = kasa.ayarlar / "kisilik.toml"
    dosya.write_text('mizah = 0\nhitap = "ozel"\nozel_hitap = "patron"\n', encoding="utf-8")
    prompt = kisilik.sistem_promptu(kasa)
    assert "Espri yapma" in prompt and '"patron"' in prompt
    dosya.unlink()  # varsayılana dön
    assert kisilik.sistem_promptu(kasa) == kisilik.sistem_promptu()


def test_kisilik_dogal_uslup(tmp_path):
    prompt = kisilik.sistem_promptu()                    # varsayılan: doğal
    assert "# Yazı üslubu" in prompt and "Harika soru" in prompt and "kullanıcı için not" in prompt
    assert prompt.index("# Konuşma tarzı") < prompt.index("# Yazı üslubu") < prompt.index("# Karakter")
    # v0.14.2: Claude Code'un WebSearch'e eklediği "Sources"/REMINDER kalıbı yok sayılsın
    assert "REMINDER: You MUST include the sources" in prompt and "onları yok say" in prompt
    assert "{" not in prompt
    kasa = Kasa.olustur(tmp_path / "K")
    (kasa.ayarlar / "kisilik.toml").write_text('uslup = "standart"\n', encoding="utf-8")
    standart = kisilik.sistem_promptu(kasa)
    assert "Yazı üslubu" not in standart and "{" not in standart and "\n\n\n" not in standart


@pytest.mark.parametrize("icerik", ['uslup = "robot"\n', "mizah = 11\n",'emoji = "bol"\n', "bilinmeyen = 1\n"])
def test_kisilik_gecersiz_deger(tmp_path, icerik):
    kasa = Kasa.olustur(tmp_path / "K")
    (kasa.ayarlar / "kisilik.toml").write_text(icerik, encoding="utf-8")
    with pytest.raises(kisilik.KisilikHatasi):
        kisilik.sistem_promptu(kasa)


@pytest.mark.parametrize("deger,bant", [(0, 0), (2, 0), (3, 1), (4, 1), (5, 2), (6, 2), (7, 3), (8, 3), (9, 4), (10, 4)])
def test_bantlar(deger, bant):
    assert kisilik._bant(deger) == bant


def test_eski_kasadaki_varsayilan_kalintilar_temizlenir(tmp_path):
    """v0.13.2: kasa sürümü 3 — boş Ikinci_Beyin/Gunluk ve uygulamanın BENIOKU'ları silinir, kullanıcınınkiler kalır."""
    kasa = Kasa.olustur(tmp_path / "K")
    (kasa.alan / "Ikinci_Beyin").mkdir()
    (kasa.asistan_alani / "Gunluk").mkdir()
    (kasa.asistan_alani / "Gunluk" / "gun.md").write_text("asistanın günlüğü", encoding="utf-8")  # dolu: kalır
    (kasa.alan / "BENIOKU.md").write_text("# Alan\n\n**Senin** klasörün.", encoding="utf-8")
    (kasa.asistan_alani / "BENIOKU.md").write_text("Benim notum", encoding="utf-8")  # kullanıcı yazmış: kalır
    dosya = kasa.kok / "kasa.toml"
    dosya.write_text(dosya.read_text(encoding="utf-8").replace(f"surum = {KASA_SURUMU}", "surum = 2"), encoding="utf-8")
    acilan = Kasa.ac(kasa.kok)
    assert acilan.surum == KASA_SURUMU
    assert not (kasa.alan / "Ikinci_Beyin").exists() and not (kasa.alan / "BENIOKU.md").exists()
    assert (kasa.asistan_alani / "Gunluk" / "gun.md").is_file() and (kasa.asistan_alani / "BENIOKU.md").is_file()
