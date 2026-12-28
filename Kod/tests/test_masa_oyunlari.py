"""v0.29 Masa Oyunları modu: kural motoru (satranç, python-chess ile karşılaştırma; Marseille uç durumları), oyun
oturumu (sahte model: geçersiz hamle, hata/limit, sohbet, beraberlik, pes, bayat cevap, hafıza) ve panel (ana sohbet
kirlenmez, kısıtlı modda misafir, kapanış). Gerçek model çağrılmaz."""

import asyncio
import json
import random

import pytest

chess = pytest.importorskip("chess")

from test_panel import Panel, hesap_bagla  # noqa: E402
from tavren import modlar  # noqa: E402
from tavren.araclar import kayit  # noqa: E402
from tavren.araclar.kayit import calistir_denetimli  # noqa: E402
from tavren.araclar.mcp_sunucu import baglam_kur  # noqa: E402
from tavren.cekirdek import kisitlama, sifirlama, tokenler  # noqa: E402
from tavren.cekirdek.ayarlar import Ayarlar  # noqa: E402
from tavren.cekirdek.kasa import Kasa  # noqa: E402
from tavren.cekirdek.orkestrator import Orkestrator  # noqa: E402
from tavren.hafiza.olgular import Olgular  # noqa: E402
from tavren.modlar.masa_oyunlari import araclar as mo  # noqa: E402
from tavren.saglayicilar.temel import Bitti, Kullanim, LimitHatasi, MetinParcasi, Saglayici, Yetenekler  # noqa: E402

MOD = "masa_oyunlari"


# ====================================================================== kural motoru
def oyna(k, *hamleler):
    kayitlar = []
    for s in hamleler:
        h = k.coz(s)
        assert h is not None, f"{s} yasal değil: {k.yasal_yazimlar()} ({k.tahta.fen()})"
        kayitlar.append(k.oyna(h))
    return kayitlar


def marseille(fen, tur=3):
    return mo.SatrancKonumu.fenden(True, fen, tur)


def satranc(fen=None):
    return mo.SatrancKonumu.fenden(False, fen) if fen else mo.SatrancKonumu(cift=False)


def uciler(k):
    return {h.uci() for h in k.yasal()}


def test_satranc_rastgele_oyunlar_kutuphaneyle_birebir():
    for tohum in range(25):
        r = random.Random(tohum)
        k, t = satranc(), chess.Board()
        while k.sonuc is None and len(t.move_stack) < 400:
            assert uciler(k) == {m.uci() for m in t.legal_moves}, t.fen()
            m = r.choice(sorted(t.legal_moves, key=str))
            san = t.san(m)
            assert k.coz(san) == m
            kayit_ = k.oyna(m)
            t.push(m)
            assert kayit_["san"] == san and kayit_["tahta"] == t.board_fen()
        if t.is_checkmate():
            beklenen = "mat"
        elif t.is_stalemate():
            beklenen = "pat"
        elif t.is_insufficient_material():
            beklenen = "materyal"
        elif t.halfmove_clock >= 100:
            beklenen = "elli"
        elif t.is_repetition(3):
            beklenen = "tekrar"
        else:
            beklenen = None
        assert (k.sonuc[1] if k.sonuc else None) == beklenen, (tohum, t.fen())


def test_satranc_mat_pat_tekrar_elli_materyal():
    k = satranc()
    assert oyna(k, "f3", "e5", "g4", "Qh4")[-1]["san"] == "Qh4#" and k.sonuc == ("siyah", "mat")
    assert not k.yasal()
    assert satranc("k7/2Q5/8/8/8/8/8/4K3 b - - 0 1").sonuc == (None, "pat")
    k = satranc()
    oyna(k, "Nf3", "Nf6", "Ng1", "Ng8", "Nf3", "Nf6", "Ng1")
    assert k.sonuc is None
    oyna(k, "Ng8")
    assert k.sonuc == (None, "tekrar")
    k = satranc("4k3/8/8/8/8/8/3q4/4K3 w - - 0 1")
    oyna(k, "Kxd2")
    assert k.sonuc == (None, "materyal")
    k = satranc("4k2r/8/8/8/8/8/8/R3K3 w - - 0 1")
    k.sakin_tur = 98
    oyna(k, "Ra2")
    assert k.sonuc is None
    oyna(k, "Rh7")
    assert k.sonuc == (None, "elli")
    # 100. sessiz hamle mat ediyorsa mat sayılır
    k = satranc("6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1")
    k.sakin_tur = 99
    oyna(k, "Ra8")
    assert k.sonuc == ("beyaz", "mat")


def test_rok_terfi_gecerken_ve_yazim_bicimleri():
    k = satranc("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")
    for s in ("O-O", "0-0", "e1g1", "e1-g1"):
        assert k.coz(s).uci() == "e1g1"
    assert k.coz("O-O-O").uci() == "e1c1"
    oyna(k, "O-O", "O-O-O")
    assert k.tahta.board_fen() == "2kr3r/8/8/8/8/8/8/R4RK1"
    k = satranc("8/P6k/8/8/8/8/8/4K3 w - - 0 1")
    assert {"a7a8q", "a7a8r", "a7a8b", "a7a8n"} <= uciler(k)
    assert k.coz("a8=Q").uci() == "a7a8q" and k.coz("a8N").uci() == "a7a8n" and k.coz("a7a8r").uci() == "a7a8r"
    assert k.coz("a8") is None  # terfi taşı belirtilmeli
    k = satranc()
    assert k.coz("1. e4").uci() == "e2e4" and k.coz("Ng1f3").uci() == "g1f3" and k.coz("nf3").uci() == "g1f3"
    assert k.coz("e5") is None and k.coz("") is None and k.coz("--") is None and k.coz("0000") is None
    oyna(k, "e4", "a6", "e5", "d5")
    assert oyna(k, "exd6")[0]["san"] == "exd6" and k.tahta.piece_at(chess.D5) is None
    # FEN'deki geçerken alma karesi
    assert "d4e3" in uciler(satranc("4k3/8/8/8/3pP3/8/8/4K3 b - e3 0 1"))
    with pytest.raises(ValueError):
        satranc().oyna(chess.Move.from_uci("e2e5"))


def test_marseille_ilk_tur_tek_sonra_iki_hamle():
    k = mo.SatrancKonumu(cift=True)
    assert k.tur_uzunlugu == 1
    oyna(k, "e4")
    assert k.sira_rengi == "siyah" and k.tur_uzunlugu == 2 and k.yapilan == 0
    oyna(k, "e5")
    assert k.sira_rengi == "siyah" and k.yapilan == 1
    oyna(k, "Nc6")
    assert k.sira_rengi == "beyaz" and k.tur_no == 3 and k.yapilan == 0
    oyna(k, "Nf3", "Ng5")  # aynı taşla iki hamle
    assert k.sira_rengi == "siyah"


def test_marseille_ilk_hamle_sah_cekerse_tur_biter():
    k = marseille("4k3/p7/8/8/8/8/8/3QK3 w - - 0 1")
    kayit_ = oyna(k, "Qe2")[0]
    assert kayit_["san"] == "Qe2+" and kayit_["sah"] == "e8" and k.sira_rengi == "siyah" and k.yapilan == 0
    # şah altındaki ilk hamlede çıkmak zorunda
    assert k.coz("a6") is None
    for h in k.yasal():
        d = k.kopya()
        d.oyna(h)
        assert not d.tahta.attackers(chess.WHITE, d.tahta.king(chess.BLACK))
    oyna(k, "Kd7", "a6")  # çıktıktan sonra ikinci hamle serbest
    assert k.sira_rengi == "beyaz"


def test_marseille_ikinci_hamle_sah_ceker():
    k = marseille("4k3/8/8/8/8/8/8/3QK3 w - - 0 1")
    oyna(k, "Kf1")
    assert k.sira_rengi == "beyaz"
    assert oyna(k, "Qe2")[0]["san"] == "Qe2+"
    assert k.sira_rengi == "siyah" and k.tahta.is_check()


def test_marseille_hicbir_hamlede_sah_acik_kalamaz():
    k = marseille("3rk3/8/8/8/8/8/8/4K3 w - - 0 1")
    assert k.coz("Kd2") is None and k.coz("Kd1") is None  # ikinci hamleyle geri çıkacak olsa da
    k = marseille("4r2k/8/8/8/8/8/4R3/4K3 w - - 0 1")
    assert k.coz("Ra2") is None  # açmazdaki taş ilk hamlede ayrılamaz
    oyna(k, "Re3")
    assert k.coz("Ra3") is None and k.coz("Rxe8") is not None  # ikinci hamlede de


def test_marseille_mat_ilk_ve_ikinci_hamlede():
    k = marseille("6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1")
    assert oyna(k, "Ra8")[0]["san"] == "Ra8#" and k.sonuc == ("beyaz", "mat")
    k = marseille("6k1/5ppp/8/8/8/8/1R6/6K1 w - - 0 1")
    kayitlar = oyna(k, "Kf1", "Rb8")
    assert kayitlar[1]["san"] == "Rb8#" and k.sonuc == ("beyaz", "mat")


def test_marseille_tur_tamamlanamiyorsa_pat():
    # tek yasal ilk hamle h6; sonra piyon h5'e takılı, şah kıpırdayamaz
    fen = "k7/2Q4p/8/7P/8/8/8/4K3 b - - 0 1"
    assert marseille(fen, 2).sonuc == (None, "pat")
    assert satranc(fen).sonuc is None                      # klasik satrançta h6 oynanır
    assert marseille(fen, 1).sonuc is None                 # tek hamlelik turda pat değil
    # şah altında: şahtan çıkan hamle var ama turu tamamlayan yok → mat değil, pat
    k = marseille("7k/8/7K/3p4/8/P7/1B4R1/6N1 b - - 0 1", 2)
    assert k.tahta.is_check() and k.sonuc == (None, "pat")
    assert satranc("7k/8/7K/3p4/8/P7/1B4R1/6N1 b - - 0 1").sonuc is None
    # tur ortasında pat: oyuncu ikinci hamle bırakmayan ilk hamleyi seçer
    fen = "k7/2Q3p1/8/8/6P1/8/8/4K3 b - - 0 1"
    k = marseille(fen, 2)
    assert k.sonuc is None
    d = k.kopya()
    oyna(d, "g6", "g5")
    assert d.sonuc is None and d.sira_rengi == "beyaz"
    oyna(k, "g5")
    assert k.sonuc == (None, "pat") and not k.yasal()


def test_marseille_gecerken_alma_tek_cift_adim():
    for beyaz in (("e4", "Kd1"), ("Kd1", "e4")):  # iki kare ilk ya da ikinci hamlede
        k = marseille("4k3/8/8/8/3p4/8/4P3/4K3 w - - 0 1")
        oyna(k, *beyaz)
        assert "d4e3" in uciler(k)
        d = k.kopya()
        assert oyna(d, "dxe3")[0]["san"] == "dxe3" and d.tahta.piece_at(chess.E4) is None
    # yalnızca turun ilk hamlesinde
    oyna(k, "Kd7")
    assert "d4e3" not in uciler(k) and k.yapilan == 1
    # bir sonraki turda hak kalmaz
    oyna(k, "Kc7")
    oyna(k, "Kc2", "Kb3")
    assert "d4e3" not in uciler(k)


def test_marseille_iki_piyon_gecerken():
    k = marseille("4k3/8/8/8/2p1p3/8/1P3P2/4K3 w - - 0 1")
    # (c4 piyonu b4'ü, e4 piyonu f4'ü geçerken alabilir)
    oyna(k, "b4", "f4")
    assert {"c4b3", "e4f3"} <= uciler(k)
    d = k.kopya()
    oyna(d, "cxb3")
    assert "e4f3" in uciler(d)  # birincisi geçerken alındıysa ikincisi de
    oyna(d, "exf3")
    assert d.tahta.piece_at(chess.B4) is None and d.tahta.piece_at(chess.F4) is None
    d = k.kopya()
    oyna(d, "exf3")
    assert "c4b3" in uciler(d)
    oyna(d, "Kd7")  # ikinci hamle serbest, almak zorunda değil
    assert d.sira_rengi == "beyaz"
    d = k.kopya()
    oyna(d, "Kd7")
    assert not {"c4b3", "e4f3"} & uciler(d)  # ilk hamle geçerken değilse ikincide hiçbiri


def test_marseille_gecerken_alinamayan_durumlar():
    # piyon aynı turda yeniden oynadı
    k = marseille("4k3/8/8/8/3p4/8/4P3/4K3 w - - 0 1")
    oyna(k, "e4", "e5")
    assert "d4e3" not in uciler(k)
    # atlanan kareye başka taş geldi: normal alış olur, iki kare ilerleyen piyon yerinde kalır
    k = marseille("4k3/8/8/8/3p4/8/4P3/4KN2 w - - 0 1")
    oyna(k, "e4", "Ne3")
    oyna(k, "dxe3")
    assert k.tahta.piece_at(chess.E4) == chess.Piece(chess.PAWN, chess.WHITE)
    # geçerken alma kendi şahını açıyorsa yasak
    k = marseille("8/8/8/8/k2p3R/8/4P3/4K3 w - - 0 1")
    oyna(k, "e4", "Kd1")
    assert "d4e3" not in uciler(k)


def test_marseille_gecerken_alma_sahtan_kurtarir():
    # ilk hamle iki kare ilerleyip şah çeker: tur biter; rakip geçerken alarak çıkabilir
    k = marseille("8/8/8/3k4/1p6/8/2P5/4K3 w - - 0 1")
    kayit_ = oyna(k, "c4")[0]
    assert kayit_["san"] == "c4+" and k.sira_rengi == "siyah"
    assert "b4c3" in uciler(k)
    oyna(k, "bxc3")
    assert not k.tahta.attackers(chess.WHITE, k.tahta.king(chess.BLACK))


def test_marseille_tekrar_materyal_elli():
    k = mo.SatrancKonumu(cift=True)
    oyna(k, "Nc3")
    for _ in range(2):
        assert k.sonuc is None
        oyna(k, "Nc6", "Nb8")
        oyna(k, "Na4", "Nc3")
    assert k.sonuc == (None, "tekrar")
    k = marseille("4k3/8/8/8/8/8/3q4/4K3 w - - 0 1")
    oyna(k, "Kxd2")
    assert k.sonuc == (None, "materyal") and not k.yasal()
    k = marseille("4k2r/8/8/8/8/8/8/R3K3 w - - 0 1")
    k.sakin_tur = 98
    oyna(k, "Ra2", "Ra3")
    assert k.sonuc is None and k.sakin_tur == 99
    oyna(k, "Rh7", "Rh6")
    assert k.sonuc == (None, "elli")


def test_marseille_rastgele_oyunlar_degismezler():
    """Rastgele oyunlar: hiçbir hamle kendi şahını açık bırakmaz, şah çeken hamle turu bitirir, oyun süren her
    konumda yasal hamle vardır ve kayıttan yeniden oynatma aynı konumu verir."""
    for tohum in range(20):
        r = random.Random(1000 + tohum)
        k = mo.SatrancKonumu(cift=True)
        kayitlar = []
        while k.sonuc is None and len(kayitlar) < 250:
            yasallar = k.yasal()
            assert yasallar, k.tahta.fen()
            renk = k.tahta.turn
            h = r.choice(sorted(yasallar, key=str))
            kayit_ = k.oyna(h)
            kayitlar.append(kayit_)
            assert not k.tahta.attackers(not renk, k.tahta.king(renk)), (tohum, k.tahta.fen())
            if kayit_["sah"] and k.sonuc is None:
                assert k.tahta.turn != renk and k.yapilan == 0
        d = mo.konum_kur({"tur": "marseille", "kimlik": "x", "hamleler": kayitlar})
        assert d.tahta.board_fen() == k.tahta.board_fen() and d.sonuc == k.sonuc and uciler(d) == uciler(k)


# ====================================================================== oyun oturumu (sahte model)
def j(*hamleler, mesaj="", beraberlik=None):
    return json.dumps({"hamleler": list(hamleler), "mesaj": mesaj, "beraberlik": beraberlik}, ensure_ascii=False)


class Yurutucu:
    """Panel yürütücüsünün eşzamanlı sahtesi: arka plan işleri `isle` ile çalışır."""

    def __init__(self):
        self.cevaplar, self.istekler, self.hafiza_cevaplari, self.hafiza_istekleri = [], [], [], []
        self.notlar, self.kuyruk = [], {}

    def asistan_sor(self, metin, sistem_eki, **kw):
        self.istekler.append((metin, sistem_eki, kw))
        assert self.cevaplar, "beklenmeyen model isteği:\n" + metin
        c = self.cevaplar.pop(0)
        if callable(c):
            c = c()
        if isinstance(c, Exception):
            raise c
        return c

    def hafiza_sor(self, sistem, metin):
        self.hafiza_istekleri.append((sistem, metin))
        c = self.hafiza_cevaplari.pop(0)
        if isinstance(c, Exception):
            raise c
        return c

    def program_notu(self, satir):
        self.notlar.append(satir)

    def arka_planda(self, anahtar, fn):
        if anahtar in self.kuyruk:
            return False
        self.kuyruk[anahtar] = fn
        return True

    def suruyor(self, anahtar):
        return anahtar in self.kuyruk


@pytest.fixture
def kasa(tmp_path):
    yield Kasa.olustur(tmp_path / "K")
    modlar.kasa_ayarla(None)


def ac(kasa) -> Ayarlar:
    modlar.kasa_ayarla(kasa.kok)
    m = modlar.bul(MOD)
    modlar.onayla(m, modlar.ozet(m.klasor), "2026-11-28T10:00:00")
    a = Ayarlar(kasa)
    modlar.ayarla(a, MOD, True)
    return a


class Oturum:
    def __init__(self, kasa):
        ac(kasa)
        self.b = baglam_kur(kasa)
        self.b.yurutucu = self.y = Yurutucu()
        self.b.mod = MOD

    def cagir(self, arac, **girdi):
        s, hata = calistir_denetimli(kayit.bul(arac), self.b, girdi)
        assert not hata, s
        return json.loads(s)

    def ret(self, arac, **girdi) -> str:
        s, hata = calistir_denetimli(kayit.bul(arac), self.b, girdi)
        assert hata, s
        return s

    def isle(self, *cevaplar):
        """Kuyruktaki işleri çalıştırır; model cevapları sırayla verilir."""
        self.y.cevaplar += cevaplar
        while self.y.kuyruk:
            anahtar = next(iter(self.y.kuyruk))
            self.y.kuyruk.pop(anahtar)(self.b)
        assert not self.y.cevaplar, f"kullanılmayan cevap: {self.y.cevaplar}"

    def yeni(self, tur="satranc", renk="beyaz"):
        return self.cagir("masa_yeni", tur=tur, renk=renk)

    def durum(self, d):
        return self.cagir("masa_durum", kimlik=d["kimlik"])

    def hamle(self, d, uci):
        d = self.durum(d)
        return self.cagir("masa_hamle", kimlik=d["kimlik"], hamle=uci, adet=len(d["hamleler"]))


@pytest.fixture
def o(kasa):
    o = Oturum(kasa)
    yield o
    o.b.arama.db.close()


def test_mod_varsayilan_kapali_onayli_ve_araclari_modele_gitmez(kasa):
    modlar.kasa_ayarla(kasa.kok)
    m = modlar.bul(MOD)
    assert m.kaynak == "yerlesik" and m.onay_gerekli and not m.onayli and m.sekmesi_var
    assert [b.modul for b in m.bagimliliklar] == ["chess"]
    assert not modlar.acik_mi(Ayarlar(kasa), MOD) and MOD not in [s["mod"] for s in modlar.sekmeler(Ayarlar(kasa))]
    assert kayit.bul("masa_hamle") is None
    ayarlar = ac(kasa)
    assert modlar.kullanilabilir_mi(ayarlar, MOD) and modlar.sekmeler(ayarlar)[-1]["baslik"] == "Oyunlar"
    ork = Orkestrator(kasa, saglayici_uret=lambda *a: None)
    verilen = ork.araclar(type("S", (), {"yetenekler": Yetenekler(arac=True)})())
    assert verilen and not [a for a in verilen if a.startswith("masa_")]
    # ana sohbetin sistem promptu da modele verilmeyen sekme araçlarını saymaz (Modlar listesi)
    prompt = ork.sistem(verilen)
    assert "Masa Oyunları (`masa_oyunlari`)" in prompt and "masa_hamle" not in prompt and "masa_yeni" not in prompt
    assert next(m for m in modlar.durum(ayarlar) if m["ad"] == MOD)["araclar"] == []
    asyncio.run(ork.kapat())


def test_panelsiz_baglamda_anlasilir_hata(kasa):
    ac(kasa)
    b = baglam_kur(kasa)
    s, hata = calistir_denetimli(kayit.bul("masa_listele"), b, {})
    assert hata and "yeniden başlatılması" in s
    b.arama.db.close()


def test_yeni_oyun_renk_ve_hamle_turu(o):
    d = o.yeni(renk="beyaz")
    assert d["sira_sende"] and len(d["yasal"]) == 20 and not o.y.kuyruk and not d["dusunuyor"]
    d = o.hamle(d, "e2e4")
    assert not d["sira_sende"] and d["dusunuyor"] and d["yasal"] == []
    assert "kurallara uygun" not in o.ret("masa_hamle", kimlik=d["kimlik"], hamle="d2d4", adet=1)  # sıra sende değil
    o.isle(j("e5"))
    d = o.durum(d)
    assert [h["san"] for h in d["hamleler"]] == ["e4", "e5"] and d["sira_sende"] and d["sohbet"] == []
    metin, sistem, kw = o.y.istekler[0]
    assert "sen siyahsın" in metin and "Yasal hamleler:" in metin and "e5" in metin and "1B: e4" in metin
    assert "JSON" in sistem and kw == {"gecmis_mesaj": 12, "model": "", "kanal": "oyun"}
    # bayat tahta ve kural dışı hamle
    assert "değişti" in o.ret("masa_hamle", kimlik=d["kimlik"], hamle="d2d4", adet=0)
    assert "kurallara uygun değil" in o.ret("masa_hamle", kimlik=d["kimlik"], hamle="e4e6", adet=2)
    # siyah: asistan önce oynar; rastgele iki renkten biri
    d = o.yeni(renk="siyah")
    assert d["dusunuyor"] and not d["sira_sende"]
    o.isle(j("d4"))
    assert o.durum(d)["sira_sende"]
    renkler = set()
    for _ in range(30):
        renkler.add(o.yeni(renk="rastgele")["kullanici_rengi"])
    assert renkler == {"beyaz", "siyah"}
    o.y.kuyruk.clear()
    liste = o.cagir("masa_listele", tur="satranc")
    assert len(liste["gecmis"]) == 32 and [t["kimlik"] for t in liste["turler"]] == ["satranc", "marseille"]
    assert o.cagir("masa_listele", tur="marseille")["gecmis"] == []
    assert "Geçersiz oyun kimliği" in o.ret("masa_durum", kimlik="../../kasa")


def test_gecersiz_hamlede_sinirli_yeniden_deneme_ve_tekrar_dene(o):
    d = o.hamle(o.yeni(), "e2e4")
    o.isle("kararsızım", j("e4"), j("Nf6"))
    assert o.durum(d)["hamleler"][-1]["san"] == "Nf6"
    assert "ÖNCEKİ CEVABIN KULLANILAMADI" in o.y.istekler[-1][0] and "Nc6" in o.y.istekler[-1][0]
    d = o.hamle(d, "d2d4")
    o.isle(j("Ke2"), j("zzz"), j())
    d = o.durum(d)
    assert d["hata"] and "3 denemede" in d["hata"] and len(d["hamleler"]) == 3 and not d["dusunuyor"]
    assert not o.y.kuyruk  # hata varken kendiliğinden yeniden denemez
    d = o.cagir("masa_tekrar", kimlik=d["kimlik"])
    assert d["hata"] is None and d["dusunuyor"]
    o.isle(j("d5"))
    assert len(o.durum(d)["hamleler"]) == 4


def test_limit_hatasi_oyunu_bozmaz(o):
    d = o.hamle(o.yeni(), "e2e4")
    once = o.durum(d)
    o.isle(LimitHatasi("Claude limiti: 5 saatlik"))
    d = o.durum(d)
    assert "limiti" in d["hata"] and d["tahta"] == once["tahta"] and d["sonuc"] is None
    d = o.cagir("masa_tekrar", kimlik=d["kimlik"])
    o.isle(RuntimeError("beklenmedik"))
    assert "beklenmedik" in o.durum(d)["hata"]
    o.cagir("masa_tekrar", kimlik=d["kimlik"])
    o.isle(j("c5"))
    assert [h["san"] for h in o.durum(d)["hamleler"]] == ["e4", "c5"]


def test_yarida_kalan_tur_panel_yeniden_acilinca_surer(o):
    d = o.hamle(o.yeni(), "e2e4")
    o.y.kuyruk.clear()  # panel kapandı
    assert o.durum(d)["dusunuyor"]
    o.isle(j("e5"))


def test_marseille_asistan_turu_butun_olarak_dogrulanir(o):
    d = o.hamle(o.yeni("marseille"), "e2e4")  # beyazın ilk turu tek hamle
    assert d["dusunuyor"] and d["tur_uzunlugu"] == 2
    # ikinci hamle geçersiz → hiçbir hamle kayda girmez, geri bildirimde ikinci hamle listesi
    kontrol = []

    def ikinci():
        kontrol.append(len(o.durum(d)["hamleler"]))
        return j("e5")
    o.isle(j("e5", "Ke6"), ikinci, j("e5", "Nc6"))
    assert kontrol == [1]
    assert "İlk hamlen 'e5' geçerli ama 'Ke6'" in o.y.istekler[1][0]
    assert "bir hamle daha yapmalısın" in o.y.istekler[2][0]
    d = o.durum(d)
    assert [h["san"] for h in d["hamleler"]] == ["e4", "e5", "Nc6"] and d["sira_sende"] and d["tur_uzunlugu"] == 2
    assert "İKİ hamle" in o.y.istekler[0][0]
    # kullanıcı turu hamle hamle: ilk hamleden sonra sıra hâlâ onda, model çağrılmaz
    d = o.hamle(d, "f1c4")
    assert d["sira_sende"] and d["yapilan"] == 1 and not o.y.kuyruk
    # ikinci hamle şah (Bxf7+): tur biter
    d = o.hamle(d, "c4f7")
    assert not d["sira_sende"] and d["hamleler"][-1]["san"] == "Bxf7+"
    # asistanın şah altındaki turu: çıkmayan ilk hamle reddedilir
    o.isle(j("Nf6", "Kxf7"), j("Kxf7", "Nf6"))
    assert [h["san"] for h in o.durum(d)["hamleler"]][-2:] == ["Kxf7", "Nf6"]


def test_marseille_asistan_ilk_hamlede_sah_cekerse_fazlasi_yok_sayilir(o):
    d = o.hamle(o.yeni("marseille"), "f2f3")
    o.isle(j("e5", "Qh4"))  # ikinci hamle şah: iki hamle de geçerli
    d = o.durum(d)
    assert d["hamleler"][-1]["san"] == "Qh4+"
    d = o.hamle(d, "g2g3")
    d = o.hamle(d, "f1g2")
    o.isle(j("Qxg3", "a6", "a5"))  # Qxg3+ şah: sonrası yok sayılır
    d = o.durum(d)
    assert d["hamleler"][-1]["san"].startswith("Qxg3") and d["sira_sende"]


def test_sohbet_cevabi_zorunlu_ve_kendiliginden_mesaj_seyrek(o):
    d = o.hamle(o.yeni(), "e2e4")
    o.isle(j("e5", mesaj="Hadi bakalım!"))
    for uci, san in (("g1f3", "Nc6"), ("f1c4", "Bc5"), ("e1g1", "Nf6")):
        o.hamle(d, uci)
        o.isle(j(san, mesaj="Bir şey daha"))
    assert [m["metin"] for m in o.durum(d)["sohbet"]] == ["Hadi bakalım!"]  # aralık 4: arada susar
    o.hamle(d, "d2d3")
    o.isle(j("d6", mesaj="Şimdi söyleyebilirim"))
    assert len(o.durum(d)["sohbet"]) == 2
    # kullanıcı sırası kendisindeyken yazar: cevap gelir, hamle yapılmaz
    d = o.cagir("masa_mesaj", kimlik=d["kimlik"], metin="Yarın sınavım var")
    o.isle(j(mesaj=""), j("a3", mesaj="Başarılar!"))
    d = o.durum(d)
    assert d["sohbet"][-1] == {**d["sohbet"][-1], "kim": "asistan", "metin": "Başarılar!"}
    assert len(d["hamleler"]) == 10 and "hamle yapma" in o.y.istekler[-2][0]
    assert "Yarın sınavım var" in o.y.istekler[-1][0]
    # kendi turunda yazılana hamleyle birlikte cevap
    d = o.hamle(d, "c2c3")
    o.cagir("masa_mesaj", kimlik=d["kimlik"], metin="Nasıl hamle ama?")
    n = len(o.y.istekler)
    o.isle(j("a6", mesaj="Fena değil."))
    assert len(o.y.istekler) == n + 1 and o.durum(d)["sohbet"][-1]["metin"] == "Fena değil."
    # hamle cevabında mesaj boşsa ayrıca sohbet isteği yapılır
    d = o.hamle(d, "h2h3")
    o.cagir("masa_mesaj", kimlik=d["kimlik"], metin="Orada mısın?")
    o.isle(j("h6", mesaj=""), j(mesaj="Buradayım."))
    assert o.durum(d)["sohbet"][-1]["metin"] == "Buradayım."
    assert "Boş mesaj" in o.ret("masa_mesaj", kimlik=d["kimlik"], metin="  ")
    son = d["sohbet"][-1]["no"]
    o.cagir("masa_okundu", kimlik=d["kimlik"], no=999)
    assert o.durum(d)["okunan"] >= son


def test_beraberlik_teklifleri(o):
    d = o.yeni()
    d = o.cagir("masa_beraberlik", kimlik=d["kimlik"], eylem="teklif")
    assert d["teklif"] == "kullanici" and "zaten cevap bekliyor" in o.ret("masa_beraberlik", kimlik=d["kimlik"], eylem="teklif")
    o.isle(j(), j(beraberlik="ret", mesaj="Daha yeni başladık."))
    d = o.durum(d)
    assert d["teklif"] is None and d["sonuc"] is None and "reddetti" in d["sohbet"][-1]["metin"]
    # asistan teklif eder; kullanıcı hamle yaparak reddeder; hemen yeniden teklif edemez
    d = o.hamle(d, "e2e4")
    o.isle(j("e5", beraberlik="teklif"))
    assert o.durum(d)["teklif"] == "asistan"
    d = o.hamle(d, "d2d4")
    assert d["teklif"] is None
    o.isle(j("d5", beraberlik="teklif"))
    assert o.durum(d)["teklif"] is None
    assert "Cevap bekleyen" in o.ret("masa_beraberlik", kimlik=d["kimlik"], eylem="kabul")
    # kabul
    d = o.cagir("masa_beraberlik", kimlik=d["kimlik"], eylem="teklif")
    o.isle(j(beraberlik="kabul", mesaj="Olur."))
    d = o.durum(d) if not o.y.kuyruk else d
    assert d["sonuc"]["neden"] == "anlasma" and d["sonuc"]["kazanan"] is None
    assert "bitti" in o.ret("masa_hamle", kimlik=d["kimlik"], hamle="a2a3", adet=4)


def test_asistan_teklifi_kabul_ve_kendi_turunda_teklife_cevap(o):
    d = o.hamle(o.yeni(), "e2e4")
    o.isle(j("e5", beraberlik="teklif"))
    d = o.cagir("masa_beraberlik", kimlik=d["kimlik"], eylem="kabul")
    assert d["sonuc"]["neden"] == "anlasma"
    o.isle()
    d = o.hamle(o.yeni(), "e2e4")
    o.cagir("masa_beraberlik", kimlik=d["kimlik"], eylem="teklif")
    o.isle(j(beraberlik="kabul"))
    d = o.durum(d)
    assert d["sonuc"]["neden"] == "anlasma" and len(d["hamleler"]) == 1


def test_pes_bayat_cevap_ve_hafiza(o, kasa):
    d = o.hamle(o.yeni("marseille"), "e2e4")
    o.cagir("masa_mesaj", kimlik=d["kimlik"], metin="Cuma günü Ankara'ya gidiyorum.")
    o.y.hafiza_cevaplari.append(json.dumps({"ozet": "Cuma Ankara yolculuğundan söz edildi.", "olgular": [
        {"metin": "Cuma günü Ankara'ya gidecek.", "tur": "tarih", "kalici": False}]}, ensure_ascii=False))

    def dusunurken():
        o.cagir("masa_pes", kimlik=d["kimlik"])  # asistan düşünürken pes
        return j("e5", "Nc6", mesaj="geç kalan mesaj")
    o.isle(dusunurken)
    d = o.durum(d)
    assert d["sonuc"]["neden"] == "pes" and d["sonuc"]["kazandin"] is False and len(d["hamleler"]) == 1
    assert "geç kalan mesaj" not in [m["metin"] for m in d["sohbet"]]
    olgular = [x for x in Olgular(o.b.arama.db).aktifler() if x.kanal == "oyun"]
    metinler = " / ".join(x.metin for x in olgular)
    assert len(olgular) == 2 and "Marseille" in metinler and "pes etti" in metinler and "Ankara'ya gidecek" in metinler
    assert len(o.y.notlar) == 1 and o.y.notlar[0].startswith("[masa oyunu]") and "Ankara yolculuğu" in o.y.notlar[0]
    assert "Cuma günü Ankara" in o.y.hafiza_istekleri[0][1]
    assert o.b.arama.db.execute("SELECT COUNT(*) FROM mesajlar").fetchone()[0] == 0  # ana sohbet temiz
    o.durum(d)
    o.cagir("masa_listele")
    assert not o.y.kuyruk and "bitti" in o.ret("masa_mesaj", kimlik=d["kimlik"], metin="hey")


def test_hafiza_notu_basarisizsa_yalniz_arka_planda_yeniden(o):
    d = o.yeni()
    o.cagir("masa_mesaj", kimlik=d["kimlik"], metin="Selam")
    o.isle(j(mesaj="Selam!"))
    o.y.hafiza_cevaplari.append(LimitHatasi("limit"))
    o.cagir("masa_pes", kimlik=d["kimlik"])
    o.isle()
    olgu_sayisi = lambda: len([x for x in Olgular(o.b.arama.db).aktifler() if x.kanal == "oyun"])  # noqa: E731
    assert olgu_sayisi() == 1 and len(o.y.notlar) == 1
    o.durum(d)
    o.cagir("masa_listele")
    assert not o.y.kuyruk  # sekme yoklaması deneme hakkını tüketmez
    o.y.hafiza_cevaplari.append('{"ozet": "", "olgular": []}')
    mo.ARKA_PLAN(o.b)
    o.isle()
    assert olgu_sayisi() == 1 and len(o.y.notlar) == 1  # sonuç ve iz bir kez
    mo.ARKA_PLAN(o.b)
    assert not o.y.kuyruk


def test_sohbetsiz_oyunda_model_cagrilmadan_sonuc_hafizaya(o):
    d = o.hamle(o.yeni(), "f2f3")
    o.isle(j("e5"))
    o.hamle(d, "g2g4")
    o.isle(j("Qh4"))
    d = o.durum(d)
    assert d["sonuc"]["neden"] == "mat" and d["sonuc"]["kazandin"] is False
    assert not o.y.hafiza_istekleri and "kazandı (mat)" in o.y.notlar[0]
    assert o.cagir("masa_listele")["gecmis"][0]["sonuc"] == {"neden_metni": "mat", "kazandin": False}


def test_kasa_sifirlama_oyunlari_siler(o, kasa):
    o.yeni()
    klasor = kasa.sistem / "Mod_Verisi" / MOD
    assert list(klasor.rglob("*.json"))
    o.b.arama.db.close()
    sifirlama.sifirla(kasa)
    assert not list(klasor.rglob("*.json"))
    o.b = baglam_kur(kasa)


# ====================================================================== panel
class OyunSahte(Saglayici):
    """Oyun isteklerine sıradaki hamle cevabını, diğerlerine düz metin verir."""

    def __init__(self):
        self.istekler, self.oyun_cevaplari, self.kapanan = [], [], 0
        self.takil = False
        self.yetenekler = Yetenekler(arac=True)

    @classmethod
    def ayarlardan(cls, model, ayarlar, kasa):
        raise NotImplementedError

    async def sohbet(self, istek):
        self.istekler.append(istek)
        if "oyun]" in istek.mesajlar[-1].icerik[:80]:
            if self.takil:
                await asyncio.sleep(3600)
            metin = self.oyun_cevaplari.pop(0)
        else:
            metin = "merhaba"
        yield MetinParcasi(metin)
        yield Bitti(metin, "sahte", Kullanim(girdi=10, cikti=5, onbellek_okuma=100))

    async def kapat(self):
        self.kapanan += 1


async def _arac(p, ad, basliklar=None, **girdi):
    d, v = await p.iste("POST", f"/api/modlar/{MOD}/arac/{ad}", {"girdi": girdi}, basliklar=basliklar)
    assert d == 200 and not v["hata"], (d, v)
    return json.loads(v["sonuc"])


async def _bekle_durum(p, kimlik, kosul, basliklar=None):
    for _ in range(200):
        d = await _arac(p, "masa_durum", basliklar, kimlik=kimlik)
        if kosul(d):
            return d
        await asyncio.sleep(0.03)
    raise AssertionError(d)


def test_panelde_oyun_ana_sohbete_karismaz_ve_hafizayi_bilir(kasa):
    from tavren.cekirdek.kisilik import yukle

    async def senaryo():
        s = OyunSahte()
        async with Panel(kasa, s) as p:
            modlar.kasa_ayarla(kasa.kok)
            d, v = await p.iste("GET", f"/api/modlar/{MOD}/sekme.js")
            assert d == 404  # varsayılan kapalı
            m = modlar.bul(MOD)
            d, _ = await p.iste("POST", f"/api/modlar/{MOD}/onayla", {"ozet": modlar.ozet(m.klasor)})
            assert d == 200
            assert (await p.iste("GET", f"/api/modlar/{MOD}/sekme.js"))[0] == 200
            p.ork.arsiv.ekle("kullanici", "En sevdiğim açılış Sicilya.", "panel")
            p.ork.olgular.ekle("tercih", "Satrançta atları sever.", True, p.ork.saat())
            akis = await p.akis()
            telegram = []
            p.api.telegram = type("T", (), {"bildir": lambda *a: telegram.append(a)})()
            p.api._bildir = lambda *a: telegram.append(a)
            s.oyun_cevaplari.append(j("e4", mesaj="Atlarını göreceğiz."))
            d = await _arac(p, "masa_yeni", tur="satranc", renk="siyah")
            d = await _bekle_durum(p, d["kimlik"], lambda x: x["hamleler"] and not x["dusunuyor"])
            istek = s.istekler[-1]
            assert istek.araclar == () and istek.taze and len(istek.mesajlar) == 1
            assert yukle(kasa)["ad"] in istek.sistem and "atları sever" in istek.sistem and "Sicilya" in istek.sistem
            assert "Masa oyunu oturumu" in istek.sistem and s.kapanan >= 1
            # aynı sohbet durumunda ikinci istek aynı sistem promptuyla (önbellek)
            s.oyun_cevaplari.append(j("Nf3"))
            await _arac(p, "masa_hamle", kimlik=d["kimlik"], hamle="c7c5", adet=1)
            d = await _bekle_durum(p, d["kimlik"], lambda x: len(x["hamleler"]) == 3)
            assert s.istekler[-1].sistem == istek.sistem
            assert p.ork.arsiv.sayi() == 1  # yalnızca testin eklediği
            await _arac(p, "masa_pes", kimlik=d["kimlik"])
            for _ in range(100):
                if p.ork._program_notlari:
                    break
                await asyncio.sleep(0.03)
            assert p.ork.arsiv.sayi() == 1 and not telegram
            olaylar = []
            while not akis.empty():
                olaylar.append(akis.get_nowait()[0])
            assert not {"mesaj", "parca", "hatirlatma"} & set(olaylar)
            kayitlar = tokenler.liste(p.ork._db, 10, "sohbet")
            assert [k.kanal for k in kayitlar] == ["oyun", "oyun"]
            assert (await p.iste("POST", "/api/mesaj", {"metin": "Nasıldı?"}))[0] == 202
            for _ in range(100):
                if p.ork.arsiv.sayi() == 3:
                    break
                await asyncio.sleep(0.03)
            son = s.istekler[-1].mesajlar[-1].icerik
            assert "Nasıldı?" in son and "[masa oyunu]" in son and "Program notu" in son
            assert p.ork.arsiv.son(2)[0].icerik == "Nasıldı?"  # not yalnızca modele gider
            assert "pes etti" in p.ork.sistem()  # olgu ana hafızada
    asyncio.run(senaryo())


def test_kisitli_modda_misafir_oynar(kasa):
    kisitlama.olustur(kasa.kok)

    async def senaryo():
        s = OyunSahte()
        async with Panel(kasa, s) as p:
            hesap_bagla(p.ork.kasa)
            p.erisim.sifre_belirle("deneme-sifresi-1")
            uzak = {"Authorization": f"Bearer {p.erisim.oturum_ac('t')}", "X-Forwarded-For": "100.64.0.9"}
            modlar.kasa_ayarla(kasa.kok)
            d, v = await p.iste("GET", f"/api/modlar/{MOD}/kod", basliklar=uzak)
            d, _ = await p.iste("POST", f"/api/modlar/{MOD}/onayla", {"ozet": v["ozet"]}, basliklar=uzak)
            assert d == 200
            s.oyun_cevaplari.append(j("e4"))
            o = await _arac(p, "masa_yeni", uzak, tur="marseille", renk="siyah")
            await _bekle_durum(p, o["kimlik"], lambda x: x["sira_sende"], uzak)
    asyncio.run(senaryo())


def test_panel_model_beklerken_kapanabilir(kasa):
    async def senaryo():
        ac(kasa)
        s = OyunSahte()
        s.takil = True
        async with Panel(kasa, s) as p:
            d = await _arac(p, "masa_yeni", tur="satranc", renk="siyah")
            for _ in range(100):
                if s.istekler:
                    break
                await asyncio.sleep(0.03)
            assert s.istekler and (await _arac(p, "masa_durum", kimlik=d["kimlik"]))["dusunuyor"]
            # ana sohbet oyun düşünürken de çalışır
            assert (await p.iste("POST", "/api/mesaj", {"metin": "selam"}))[0] == 202
            for _ in range(100):
                if p.ork.arsiv.sayi() == 2:
                    break
                await asyncio.sleep(0.03)
            assert p.ork.arsiv.sayi() == 2
        return d["kimlik"]

    async def sinirli():
        return await asyncio.wait_for(senaryo(), 20)
    kimlik = asyncio.run(sinirli())  # asyncio.run iş parçacıkları bitmeden dönmez
    oyun = json.loads((kasa.sistem / "Mod_Verisi" / MOD / "oyunlar" / f"{kimlik}.json").read_text("utf-8"))
    assert oyun["hata"] is None and oyun["hamleler"] == []  # sonraki açılışta kaldığı yerden
