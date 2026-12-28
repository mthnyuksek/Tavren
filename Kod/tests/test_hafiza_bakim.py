"""v0.18 hafıza bakımı ve bütçeli hafıza: göç 12, olgu/özet bütçeleri, bakım önerisi doğrulaması,
uygula (yedek) / geri al, arşivin aramada bulunması, otomatik bakım, panel ve CLI."""

import asyncio
import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from tavren.cekirdek.ayarlar import Ayarlar
from tavren.cekirdek.kasa import Kasa
from tavren.cekirdek.orkestrator import Orkestrator
from tavren.depolama import veritabani
from tavren.hafiza.bakim import BakimHatasi, dogrula
from tavren.istemciler import cli
from tavren.saglayicilar.temel import Bitti, MetinParcasi, Saglayici

from test_panel import Panel


class Saat:
    def __init__(self):
        self.an = datetime(2026, 11, 22, 10, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.an

    def ilerle(self, **kw):
        self.an += timedelta(**kw)


class Sahte(Saglayici):
    """Hafıza işlerine `cevap` metnini döndürür; istekleri saklar."""

    def __init__(self, cevap="cevap"):
        self.cevap, self.istekler = cevap, []

    @classmethod
    def ayarlardan(cls, model, ayarlar, kasa):
        raise NotImplementedError

    async def sohbet(self, istek):
        self.istekler.append(istek)
        metin = self.cevap(istek) if callable(self.cevap) else self.cevap
        yield MetinParcasi(metin)
        yield Bitti(metin, "sahte")


@pytest.fixture
def kasa(tmp_path):
    return Kasa.olustur(tmp_path / "K")


@pytest.fixture
def saat():
    return Saat()


def _ork(kasa, saat, hafiza=None):
    s = {"claude_cli:sonnet": Sahte(), "claude_cli:haiku": hafiza or Sahte()}
    return Orkestrator(kasa, saglayici_uret=lambda t, a, k: s[t], saat=saat)


def _oneri(**kw) -> str:
    return json.dumps({"birlestir": [], "arsivle": [], "kalicilik_kaldir": [], "onem": {}, **kw}, ensure_ascii=False)


def _z(saat, gun_once=0):
    return saat() - timedelta(days=gun_once)


# ------------------------------------------------------------------ göç
def test_goc_12_olgulari_korur_yeni_durumlara_izin_verir(tmp_path):
    yol = tmp_path / "eski.db"
    db = sqlite3.connect(yol)
    db.create_function("normal", 1, lambda m: m)
    for no in range(11):
        db.executescript("BEGIN;" + veritabani._sutun_ekle(db, veritabani.GOCLER[no])
                         + f"; PRAGMA user_version = {no + 1}; COMMIT;")
    db.execute("INSERT INTO olgular (zaman, tur, metin, kalici, durum, kaynak, kanal) VALUES "
               "('2026-11-18T10:00:00.000+00:00', 'kisi', 'Naz bir arkadaş.', 1, 'aktif', '[3]', 'sohbet')")
    db.execute("INSERT INTO olgular (zaman, tur, metin, durum) VALUES ('2026-11-18T10:00:00.000+00:00', 'bilgi', 'x', 'silindi')")
    db.commit()
    db.close()

    db = veritabani.ac(yol)
    assert veritabani.surum(db) == len(veritabani.GOCLER)
    yedekler = list((tmp_path / "Yedekler").glob(f"asistan_goc_11-{len(veritabani.GOCLER)}_*.db"))
    assert len(yedekler) == 1  # göçten önce tam yedek
    with sqlite3.connect(yedekler[0]) as y:
        assert y.execute("PRAGMA user_version").fetchone()[0] == 11
        assert y.execute("SELECT metin FROM olgular WHERE id = 1").fetchone()[0] == "Naz bir arkadaş."
    s = db.execute("SELECT id, metin, kalici, durum, kaynak, kanal, kullanim, onem FROM olgular ORDER BY id").fetchall()
    assert [tuple(r) for r in s] == [(1, "Naz bir arkadaş.", 1, "aktif", "[3]", "sohbet", 0, None),
                                     (2, "x", 0, "silindi", None, None, 0, None)]
    db.execute("UPDATE olgular SET durum = 'arsiv' WHERE id = 1")
    db.execute("UPDATE olgular SET durum = 'birlesti' WHERE id = 2")
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("UPDATE olgular SET durum = 'uydurma' WHERE id = 1")
    db.close()


# ------------------------------------------------------------------ bütçeler
def test_olgu_secimi_kalicilar_once_sonra_puan_ve_sure(kasa, saat):
    Ayarlar(kasa).ayarla("hafiza.olgu_token_butcesi", 200)
    Ayarlar(kasa).ayarla("hafiza.gecici_olgu_gun", 30)
    ork = _ork(kasa, saat)
    o = ork.olgular
    eski = o.ekle("gorev", "Çok eski geçici plan.", False, _z(saat, 40))
    o.ekle("bilgi", "Yeni ama önemsiz bilgi.", False, _z(saat, 1))
    sik = o.ekle("bilgi", "Sık aranan bilgi.", False, _z(saat, 10))
    o.kullanim_artir([sik]); o.kullanim_artir([sik])
    o.ekle("tercih", "Eski kalıcı tercih.", True, _z(saat, 90))
    d = ork.hafiza_durumu()
    sistem = ork.sistem()
    assert "Eski kalıcı tercih." in sistem and "Çok eski geçici plan." not in sistem
    bas = sistem.index("bildiklerin")
    assert sistem.index("Eski kalıcı tercih.", bas) < sistem.index("Sık aranan bilgi.", bas)
    assert d["olgu"]["aktif"] == 4 and d["olgu"]["giren"] < 4
    assert "Burada yok: eski/arşivlenmiş olgular" in sistem and "hafıza araçlarınla" in sistem
    assert ork.olgular.al(eski).durum == "aktif"  # prompttan düşmek arşivlemek değil
    asyncio.run(ork.kapat())


def test_ozet_butcesi_en_yeniden_eskiye(kasa, saat):
    Ayarlar(kasa).ayarla("hafiza.ozet_token_butcesi", 160)
    ork = _ork(kasa, saat)
    for i in range(5):
        b = ork.bolumler.ata(ork.arsiv.ekle("kullanici", f"mesaj {i}"))
        ork.bolumler.kapat(b, "sessizlik")
        ork.bolumler.ozet_yaz(b, f"ÖZET-{i} " + "kelime " * 12, "elle")
    sistem = ork.sistem()
    assert "ÖZET-4" in sistem and "ÖZET-3" in sistem and "ÖZET-0" not in sistem
    assert sistem.index("ÖZET-3") < sistem.index("ÖZET-4")  # promptta eskiden yeniye
    d = ork.hafiza_durumu()["ozet"]
    assert d["ozetli"] == 5 and 0 < d["giren"] < 5 and d["disarida"] == 5 - d["giren"]
    assert f"{d['disarida']} eski konuşmanın ayrı özeti" in sistem and "konuşma listesi" in sistem
    asyncio.run(ork.kapat())


# ------------------------------------------------------------------ doğrulama
def test_oneri_dogrulama_kurallari(kasa, saat):
    ork = _ork(kasa, saat)
    o = ork.olgular
    k1 = o.ekle("karar", "Günlük kuralı: günde 25 dakika.", True, _z(saat, 5))
    k2 = o.ekle("karar", "Günlük kuralı: suçlama yok.", True, _z(saat, 4))
    g1 = o.ekle("tarih", "Dişçi 20 Kasım.", False, _z(saat, 3))
    g2 = o.ekle("tarih", "Dişçi 20 Kasım saat 10.", False, _z(saat, 2))
    kal = o.ekle("bilgi", "Kalıcı eski bilgi.", True, _z(saat, 6))
    yeni = o.ekle("bilgi", "Kalıcı bilginin yeni hâli.", False, _z(saat, 1))
    aktif = {x.id: x for x in o.aktifler()}
    v = dogrula({
        "birlestir": [
            {"kaynaklar": [k1, k2], "metin": "Günlük kuralı: günde 25 dakika, suçlama yok.", "tur": "uydurma"},
            {"kaynaklar": [k1, g1], "metin": "Tekrar kullanılan olgu."},          # k1 zaten grupta: tek kaynak kalır
            {"kaynaklar": [g1, g2], "metin": "x" * 200},                          # kaynaklardan uzun
            {"kaynaklar": [g1, 9999], "metin": "olmayan"},                        # tek geçerli kaynak
        ],
        "arsivle": [
            {"id": kal, "sebep": "eski"},                                         # kalıcı, yerine yok: atılır
            {"id": g1, "sebep": "geçti", "yerine": g2},
            {"id": g2, "sebep": "eski", "yerine": g1},                            # yerine daha eski: not düşer
            {"id": k1, "sebep": "grupta"},                                        # birleşmede: atılır
        ],
        "kalicilik_kaldir": [{"id": g2, "sebep": "kalıcı değil"}, {"id": kal, "sebep": "geçici"}],
        "onem": {str(k1): 5, str(g2): 9, "abc": 2, str(kal): 4},
    }, aktif)
    assert [b["kaynaklar"] for b in v["birlestir"]] == [[k1, k2]]
    assert v["birlestir"][0]["tur"] == "karar" and v["birlestir"][0]["kalici"]
    assert [b["metin"] for b in v["birlestir"][0]["eski"]] == ["Günlük kuralı: günde 25 dakika.", "Günlük kuralı: suçlama yok."]
    # g1 arşivde ve g2'yi "yerine" gösteriyor, g2 de arşivde: g1'in notu düşer
    assert {a["id"]: a["yerine"] for a in v["arsivle"]} == {g1: None, g2: None}
    assert [x["id"] for x in v["kalicilik_kaldir"]] == [kal]
    assert v["onem"] == {str(k1): 5, str(kal): 4}
    # kalıcı olgu daha yeni bir olguyla çelişince arşivlenir
    v2 = dogrula({"arsivle": [{"id": kal, "sebep": "çelişki", "yerine": yeni}]}, aktif)
    assert v2["arsivle"][0]["id"] == kal and v2["arsivle"][0]["yerine"] == yeni
    asyncio.run(ork.kapat())


# ------------------------------------------------------------------ öneri / uygula / geri al
def _hazirla(ork, saat):
    o = ork.olgular
    a = o.ekle("karar", "Pi planı: Asistan Pi 5'te çalışacak.", True, _z(saat, 5))
    b = o.ekle("karar", "Pi planı: beyin Claude'da kalacak.", False, _z(saat, 3))
    c = o.ekle("tarih", "20 Kasım cuma namazı hatırlatması kuruldu.", False, _z(saat, 4))
    d = o.ekle("bilgi", "Ekran süresi kodlamaya gidiyor.", True, _z(saat, 2))
    e = o.ekle("bilgi", "Bildirim sorunu çözüldü.", False, _z(saat, 1))
    return a, b, c, d, e


def test_oner_uygula_yedek_ve_geri_al(kasa, saat):
    hafiza = Sahte()
    ork = _ork(kasa, saat, hafiza)
    a, b, c, d, e = _hazirla(ork, saat)
    ork.olgular.kullanim_artir([a, b])
    hafiza.cevap = _oneri(
        birlestir=[{"kaynaklar": [a, b], "metin": "Pi planı: Asistan Pi 5'te, beyin Claude'da.", "tur": "karar"}],
        arsivle=[{"id": c, "sebep": "tarihi geçti"}, {"id": e, "sebep": "çözüldü"}],
        kalicilik_kaldir=[{"id": d, "sebep": "durum bilgisi"}], onem={str(a): 4, str(d): 2})

    k = asyncio.run(ork.bakim_oner())
    assert k.durum == "onizleme" and k.ozet() == "1 birleştirme, 2 arşiv, 1 kalıcılık önerisi"
    assert ork.olgular.sayi() == 5  # önizleme olgulara dokunmaz
    istek = hafiza.istekler[-1]
    assert istek.bagimsiz and "Bugünün tarihi: 2026-11-22" in istek.sistem
    assert f"[{a}] 2026-11-17 karar K Pi planı" in istek.mesajlar[0].icerik

    k = ork.bakim.uygula(k.id, kalicilik=[], arsiv_haric=[e])
    assert k.durum == "uygulandi" and k.yedek and (kasa.kok / k.yedek).is_file()
    yeni = k.uygulanan["birlestir"][0]["yeni"]
    yo = ork.olgular.al(yeni)
    assert yo.durum == "aktif" and yo.kalici and yo.metin == "Pi planı: Asistan Pi 5'te, beyin Claude'da."
    assert yo.zaman == ork.olgular.al(b).zaman and yo.onem == 4 and yo.kullanim == 2
    assert [ork.olgular.al(i).durum for i in (a, b)] == ["birlesti", "birlesti"]
    assert ork.olgular.al(a).birlesen_id == yeni and ork.olgular.al(a).metin.startswith("Pi planı: Asistan Pi 5")
    assert ork.olgular.al(c).durum == "arsiv" and ork.olgular.al(c).arsiv_sebebi == "tarihi geçti"
    assert ork.olgular.al(e).durum == "aktif"   # kullanıcı çıkardı
    assert ork.olgular.al(d).kalici             # kalıcılık seçilmedi
    assert "1 birleştirme, 1 arşiv" == k.ozet()
    # yedek gerçekten uygulama öncesi hâl
    with sqlite3.connect(kasa.kok / k.yedek) as y:
        assert y.execute("SELECT count(*) FROM olgular WHERE durum = 'aktif'").fetchone()[0] == 5
    with pytest.raises(BakimHatasi):
        ork.bakim.uygula(k.id)

    s = ork.bakim.geri_al(k.id)
    assert s == {"geri": 3, "atlanan": 0}
    assert [ork.olgular.al(i).durum for i in (a, b, c)] == ["aktif"] * 3
    assert ork.olgular.al(yeni).durum == "arsiv"  # silinmez
    assert ork.olgular.al(a).birlesen_id is None and ork.olgular.al(c).arsiv_sebebi is None
    assert ork.bakim.al(k.id).durum == "geri_alindi"
    with pytest.raises(BakimHatasi):
        ork.bakim.geri_al(k.id)
    asyncio.run(ork.kapat())


def test_oneriden_sonra_degisen_olgu_atlanir_ve_kalicilik_secilince_kalkar(kasa, saat):
    hafiza = Sahte()
    ork = _ork(kasa, saat, hafiza)
    a, b, c, d, e = _hazirla(ork, saat)
    hafiza.cevap = _oneri(birlestir=[{"kaynaklar": [a, b], "metin": "Pi planı birleşik."}],
                          arsivle=[{"id": c, "sebep": "geçti"}], kalicilik_kaldir=[{"id": d}])
    k = asyncio.run(ork.bakim_oner())
    ork.olgular.durum_degistir(b, "silindi")   # kullanıcı önizlemeden sonra sildi
    k = ork.bakim.uygula(k.id, kalicilik=[d, a])  # a öneride yok: yok sayılır
    assert k.uygulanan["atlanan"] == 1 and not k.uygulanan["birlestir"]
    assert ork.olgular.al(a).durum == "aktif" and ork.olgular.al(a).kalici
    assert not ork.olgular.al(d).kalici
    assert ork.olgular.al(c).durum == "arsiv"
    ork.olgular.geri_getir(c)  # elle geri getirildi: geri almada atlanır
    s = ork.bakim.geri_al(k.id)
    assert s == {"geri": 1, "atlanan": 1} and ork.olgular.al(d).kalici
    asyncio.run(ork.kapat())


def test_gecersiz_cevap_ve_yeni_oneri_eskisini_dusurur(kasa, saat):
    hafiza = Sahte("JSON değil")
    ork = _ork(kasa, saat, hafiza)
    with pytest.raises(BakimHatasi):
        asyncio.run(ork.bakim_oner())   # en az iki olgu yok
    _hazirla(ork, saat)
    with pytest.raises(BakimHatasi, match="JSON"):
        asyncio.run(ork.bakim_oner())
    hafiza.cevap = _oneri()
    k1 = asyncio.run(ork.bakim_oner())
    k2 = asyncio.run(ork.bakim_oner())
    assert ork.bakim.al(k1.id).durum == "vazgecildi" and k2.durum == "onizleme"
    with pytest.raises(BakimHatasi):
        ork.bakim.uygula(k1.id)
    assert ork.bakim.vazgec(k2.id) and not ork.bakim.vazgec(k2.id)
    asyncio.run(ork.kapat())


def test_yedek_sayisi_sinirli(kasa, saat):
    Ayarlar(kasa).ayarla("hafiza.bakim_yedek_sayisi", 2)
    ork = _ork(kasa, saat)
    for _ in range(4):
        ork.bakim.yedekle()
        saat.ilerle(seconds=1)
    assert len(list((kasa.yedekler / "hafiza").glob("asistan_*.db"))) == 2
    asyncio.run(ork.kapat())


# ------------------------------------------------------------------ arama
def test_arsivdeki_olgu_aramada_bulunur_kullanim_sayilir(kasa, saat):
    ork = _ork(kasa, saat)
    a = ork.olgular.ekle("bilgi", "Piper ile ilk ses denemesi kötü geldi.", False, _z(saat, 4))
    b = ork.olgular.ekle("bilgi", "Piper eğitimi bekliyor.", False, _z(saat, 2))
    ork.olgular.ekle("bilgi", "Silinmiş Piper notu.", False, _z(saat, 1))
    ork.olgular.durum_degistir(3, "silindi")
    ork._db.execute("UPDATE olgular SET durum = 'arsiv' WHERE id = ?", (a,))
    ork._db.commit()
    metin = ork.arama.ara_metni(metin="pıper")  # Türkçe/ASCII farkı yok sayılır
    assert "Kayıtlı olgular (2" in metin and f"[#{a}, 2026-11-18, arşiv] Piper ile ilk ses" in metin
    assert "Silinmiş" not in metin and "Eşleşen konuşma bulunamadı." in metin
    assert ork.olgular.al(b).kullanim == 1 and ork.olgular.al(a).kullanim == 0  # yalnızca aktif sayılır
    ork.arama.olgu_ara(metin="Piper", say=False)
    assert ork.olgular.al(b).kullanim == 1
    assert ork.arama.ara_metni(etiket="konu:piper").startswith("Kayıtlı olgular")  # etiket adıyla da
    assert ork.arama.ara_metni(metin="yokboylebirsey") == "Eşleşen konuşma ya da olgu bulunamadı."
    asyncio.run(ork.kapat())


# ------------------------------------------------------------------ otomatik bakım
def test_otomatik_bakim_kapaliyken_calismaz_acikken_uygular(kasa, saat):
    hafiza = Sahte()
    ork = _ork(kasa, saat, hafiza)
    a, b, c, d, e = _hazirla(ork, saat)
    hafiza.cevap = _oneri(arsivle=[{"id": c, "sebep": "geçti"}], kalicilik_kaldir=[{"id": d}])
    assert not ork.bakim.otomatik_gerekli()
    ork.isleri_tetikle()
    asyncio.run(ork.isleri_bekle())
    assert hafiza.istekler == []

    ork.ayarlar.ayarla("hafiza.bakim_otomatik", True)

    async def calis():
        ork.isleri_tetikle()
        await ork.isleri_bekle()
    asyncio.run(calis())
    k = ork.bakim.liste()[0]
    assert k.otomatik and k.durum == "uygulandi" and ork.olgular.al(c).durum == "arsiv"
    assert ork.olgular.al(d).kalici  # kalıcılık önerisi otomatik uygulanmaz
    assert not ork.bakim.otomatik_gerekli()  # aralık dolmadı
    saat.ilerle(days=8)
    assert ork.bakim.otomatik_gerekli()
    asyncio.run(ork.kapat())


# ------------------------------------------------------------------ panel
def test_panel_hafiza_durumu_bakim_ve_arsiv(kasa, saat):
    async def senaryo():
        hafiza = Sahte()
        async with Panel(kasa, hafiza) as p:
            o = p.ork.olgular
            a = o.ekle("karar", "Günlük kuralı A.", True, saat())
            b = o.ekle("karar", "Günlük kuralı B.", True, saat())
            c = o.ekle("tarih", "Geçmiş randevu.", False, saat())
            hafiza.cevap = _oneri(birlestir=[{"kaynaklar": [a, b], "metin": "Günlük kuralı A ve B."}],
                                  arsivle=[{"id": c, "sebep": "geçti"}])
            d, g = await p.iste("GET", "/api/hafiza/durum")
            assert d == 200 and g["olgu"]["aktif"] == 3 and g["olgu"]["butce"] == 2500 and g["ozet"]["butce"] == 4000

            d, k = await p.iste("POST", "/api/hafiza/bakim")
            assert d == 200 and k["durum"] == "onizleme" and k["ozet_metni"] == "1 birleştirme, 1 arşiv"
            assert k["oneri"]["birlestir"][0]["eski"][0]["metin"] == "Günlük kuralı A."
            d, g = await p.iste("GET", "/api/hafiza/bakim")
            assert [x["id"] for x in g["bakimlar"]] == [k["id"]] and g["otomatik"] is False

            d, u = await p.iste("POST", f"/api/hafiza/bakim/{k['id']}/uygula", {"arsiv_haric": [], "kalicilik": []})
            assert d == 200 and u["durum"] == "uygulandi" and u["yedek"]
            assert (await p.iste("POST", f"/api/hafiza/bakim/{k['id']}/uygula", {}))[0] == 409

            d, g = await p.iste("GET", "/api/olgular?durum=arsiv")
            assert sorted(x["id"] for x in g["olgular"]) == [a, b, c]
            d, g = await p.iste("GET", "/api/ara?metin=randevu")
            assert [x["id"] for x in g["olgular"]] == [c] and g["olgular"][0]["durum"] == "arsiv"
            assert (await p.iste("POST", f"/api/olgular/{c}/geri"))[0] == 200
            assert o.al(c).durum == "aktif"
            assert (await p.iste("POST", f"/api/olgular/{c}/geri"))[0] == 404

            d, s = await p.iste("POST", f"/api/hafiza/bakim/{k['id']}/geri-al")
            assert d == 200 and s == {"geri": 2, "atlanan": 1}
            assert o.al(a).durum == "aktif" and o.al(b).durum == "aktif"

            hafiza.cevap = "bozuk"
            assert (await p.iste("POST", "/api/hafiza/bakim"))[0] == 422
            hafiza.cevap = _oneri()
            d, k2 = await p.iste("POST", "/api/hafiza/bakim")
            assert (await p.iste("DELETE", f"/api/hafiza/bakim/{k2['id']}"))[0] == 200
            assert (await p.iste("DELETE", f"/api/hafiza/bakim/{k2['id']}"))[0] == 404
    asyncio.run(senaryo())


# ------------------------------------------------------------------ CLI
def test_cli_bakim_ve_olcum(kasa, saat, capsys, monkeypatch):
    ork = _ork(kasa, saat)
    a, b, c, d, e = _hazirla(ork, saat)
    asyncio.run(ork.kapat())
    hafiza = Sahte(_oneri(birlestir=[{"kaynaklar": [a, b], "metin": "Pi planı birleşik."}],
                          arsivle=[{"id": c, "sebep": "geçti"}], kalicilik_kaldir=[{"id": d, "sebep": "durum"}]))
    s = {"claude_cli:sonnet": Sahte(), "claude_cli:haiku": hafiza}
    gercek = Orkestrator
    monkeypatch.setattr("tavren.cekirdek.orkestrator.Orkestrator",
                        lambda k: gercek(k, saglayici_uret=lambda t, a_, k_: s[t], saat=saat))

    assert cli.main(["hafiza", "olcum", "--kasa", str(kasa.kok)]) == 0
    cikti = capsys.readouterr().out
    assert "Olgular : 5/5 aktif" in cikti and "/ 2500 token" in cikti and "Hafıza bölümü toplam" in cikti

    assert cli.main(["hafiza", "bakim", "--kasa", str(kasa.kok)]) == 0
    cikti = capsys.readouterr().out
    assert "Bakım #1 · önizleme" in cikti and "[B0] Birleştir → (kalıcı) Pi planı birleşik." in cikti
    assert f"#{c} (geçti)" in cikti and "--kalicilik ile seç" in cikti and "hiçbir olgu değişmedi" in cikti

    assert cli.main(["hafiza", "bakim", "--uygula", "1", "--kalicilik", str(d), "--kasa", str(kasa.kok)]) == 0
    assert "Uygulandı. Geri almak için: asistan hafiza bakim --geri-al 1" in capsys.readouterr().out
    assert cli.main(["hafiza", "bakim", "--liste", "--kasa", str(kasa.kok)]) == 0
    assert "uygulandi" in capsys.readouterr().out
    assert cli.main(["hafiza", "bakim", "--geri-al", "1", "--kasa", str(kasa.kok)]) == 0
    assert "Geri alındı: 4 değişiklik." in capsys.readouterr().out
    assert cli.main(["hafiza", "bakim", "--geri-al", "1", "--kasa", str(kasa.kok)]) == 0
    assert "geri alınamaz" in capsys.readouterr().err
