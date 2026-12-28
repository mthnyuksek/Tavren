"""İngilizce modu (v0.30): yerleşik keşif, onay, kasadaki aynı adlı modla çakışma, sahte claude ile oturum."""

import json
import sys
from datetime import datetime, timedelta, timezone

import pytest

from tavren import modlar
from tavren.araclar import kayit
from tavren.araclar.kayit import AracBaglami
from tavren.cekirdek import skiller
from tavren.cekirdek.ayarlar import SEMA, Ayarlar
from tavren.cekirdek.kasa import Kasa

SIMDI = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)

# claude yerine: her mesaja puanlı cevap, bitiş isteğine özet; aldığı argümanları dosyaya yazar.
SAHTE = r'''
import json, sys
from pathlib import Path
Path(sys.argv[1]).write_text(json.dumps(sys.argv[2:]), encoding="utf-8")
for satir in sys.stdin:
    m = json.loads(satir)["message"]["content"]
    if m.startswith("[SESSION_END]"):
        r = "Kısa özet."
    else:
        r = 'Nice!\n<degerlendirme>{"puan": 80, "hatalar": [{"tur": "tense", "yanlis": "I go", "dogru": "I went"}]}</degerlendirme>'
    print(json.dumps({"type": "result", "is_error": False, "result": r}), flush=True)
'''


@pytest.fixture
def kasa(tmp_path):
    k = Kasa.olustur(tmp_path / "kasa")
    modlar.kasa_ayarla(k.kok)
    yield k
    modlar.kasa_ayarla(None)


def onayla():
    m = modlar.bul("ingilizce")
    modlar.onayla(m, modlar.kod(m)["ozet"], "z")


def test_yerlesik_onayli_kasaya_ozel_ve_varsayilan_kapali(kasa):
    m = modlar.bul("ingilizce")
    assert m.kaynak == "yerlesik" and m.onay_gerekli and not m.onayli and m.sekmesi_var
    ay = Ayarlar(kasa)
    assert not modlar.acik_mi(ay, "ingilizce")
    assert SEMA["mod_ingilizce.model"].varsayilan == "sonnet" and SEMA["mod_ingilizce.bosta_dk"].varsayilan == 20
    assert not any(t.mod == "ingilizce" for t in kayit.tumu())
    modlar.ayarla(ay, "ingilizce", True)
    assert not modlar.kullanilabilir_mi(ay, "ingilizce")
    onayla()
    assert modlar.kullanilabilir_mi(ay, "ingilizce")
    assert {t.ad for t in kayit.tumu() if t.mod == "ingilizce"} == {"ing_gonder", "ing_durum", "ing_bitir",
                                                                   "ing_istatistik"}
    assert skiller.dizin(kasa)["ingilizce"].startswith("🔒")


def test_kasadaki_ayni_adli_mod_golgede_kalir(kasa):
    eski = kasa.sistem / "Modlar" / "ingilizce"
    eski.mkdir(parents=True)
    (eski / "mod.toml").write_text('ad = "ingilizce"\nbaslik = "Eski"\n', encoding="utf-8")
    (eski / "araclar.py").write_text("raise RuntimeError('çalışmamalı')\n", encoding="utf-8")
    (eski / "onay.json").write_text(json.dumps({"ozet": modlar.ozet(eski)}), encoding="utf-8")
    ayni = [m for m in modlar.hepsi() if m.ad == "ingilizce"]
    assert len(ayni) == 1 and ayni[0].kaynak == "yerlesik"
    assert not ayni[0].onayli                       # kasa modunun onayı yerleşiğe geçmez
    assert (eski / "araclar.py").is_file()          # kasadaki dosyalara dokunulmaz


def test_oturum_veri_korunur_ve_ayarlar_uygulanir(kasa, tmp_path, monkeypatch):
    ay = Ayarlar(kasa)
    ay.ayarla("mod_ingilizce.model", "haiku")
    ay.ayarla("mod_ingilizce.bosta_dk", 5)
    onayla()
    araclar = {t.ad: t for t in kayit.tumu() if t.mod == "ingilizce"}
    modul = sys.modules["tavren.modlar.ingilizce.araclar"]
    sahte, argumanlar = tmp_path / "sahte.py", tmp_path / "arguman.json"
    sahte.write_text(SAHTE, encoding="utf-8")
    monkeypatch.setattr(modul, "_komut", lambda b: [sys.executable, "-X", "utf8", str(sahte), str(argumanlar)])
    zaman = [SIMDI]
    b = AracBaglami(kasa, None, saat=lambda: zaman[0], mod="ingilizce")
    # kasa modundan kalan veri aynı yerden okunur
    eski = {"id": "e", "basladi": "2026-11-01T10:00:00+00:00", "son": "2026-11-01T10:00:00+00:00",
            "bitti": "2026-11-01T10:30:00+00:00", "ozet": "Eski özet.", "mesajlar": []}
    (b.veri_klasoru() / "veri.json").write_text(json.dumps({"oturumlar": [eski]}), encoding="utf-8")

    def cagir(ad, **girdi):
        return json.loads(araclar[ad].calistir(b, girdi))

    try:
        assert cagir("ing_durum")["son_ozet"] == "Eski özet."
        k = cagir("ing_gonder", metin="Yesterday I go home")
        assert k["puan"] == 80 and k["cevap"] == "Nice!" and k["hatalar"][0]["tur"] == "tense"
        arg = json.loads(argumanlar.read_text(encoding="utf-8"))
        assert arg[arg.index("--model") + 1] == "haiku" and arg[arg.index("--effort") + 1] == "low"
        assert modul._motor(b.veri_klasoru()).sayac.interval == 300
        assert cagir("ing_bitir") == {"ozet": "Kısa özet.", "mesaj": 1, "ortalama": 80}
        cagir("ing_gonder", metin="Hello")
        zaman[0] += timedelta(minutes=6)            # boşta süresi doldu
        assert cagir("ing_durum")["acik"] is False
        assert cagir("ing_istatistik")["mesaj"] == 2
    finally:
        modul._hepsini_kapat()
