"""Kasaları kendiliğinden bulma: sınırlı arama, bozuk dosyalar, geçmiş."""

from pathlib import Path

import pytest

from tavren.cekirdek import yapilandirma
from tavren.kapi import kasa_arama
from tavren.kapi.hesaplar import kasa_anahtari


def _kasa(klasor: Path, ad: str = "K") -> Path:
    klasor.mkdir(parents=True, exist_ok=True)
    (klasor / "kasa.toml").write_text(f'[kasa]\nad = "{ad}"\n', encoding="utf-8")
    return klasor.resolve()


@pytest.fixture
def yerler(monkeypatch, tmp_path):
    monkeypatch.setenv("ASISTAN_KASA_ARAMA", str(tmp_path / "ara"))
    monkeypatch.setenv("ASISTAN_YAPILANDIRMA", str(tmp_path / "yap"))
    (tmp_path / "ara").mkdir()
    return tmp_path


def _kokler(sonuc):
    return {Path(k["kok"]) for k in sonuc}


def test_sinirli_derinlik_ve_atlananlar(yerler):
    ara = yerler / "ara"
    yakin, derin = _kasa(ara / "a" / "yakin"), _kasa(ara / "a" / "b" / "derin")
    _kasa(ara / ".gizli")
    _kasa(ara / "node_modules" / "x")
    _kasa(yakin / "icerdeki")  # kasanın içine inilmez
    _kasa(yerler / "baska" / "uzak")  # arama yerlerinin dışında
    assert _kokler(kasa_arama.bul([])) == {yakin}
    assert derin not in _kokler(kasa_arama.bul([]))


def test_bilinen_kasanin_yani_ve_haric(yerler):
    a, b = _kasa(yerler / "d" / "A", "A"), _kasa(yerler / "d" / "B", "B")
    assert _kokler(kasa_arama.bul([a])) == {a, b}
    assert kasa_arama.bul([a], haric=[kasa_anahtari(a)]) == [{"kok": str(b), "ad": "B"}]
    assert _kokler(kasa_arama.bul([yerler / "d" / "silinmis"])) == {a, b}  # gitmiş kasanın yanı


def test_bozuk_kasa_dosyasi_aramayi_bozmaz(yerler):
    iyi = _kasa(yerler / "ara" / "iyi")
    for ad, icerik in (("ikili", b"\xff\xfe\x00"), ("tablo_degil", b"kasa = 1\n"), ("bos", b"")):
        (yerler / "ara" / ad).mkdir()
        (yerler / "ara" / ad / "kasa.toml").write_bytes(icerik)
    assert _kokler(kasa_arama.bul([])) == {iyi}


def test_klasor_siniri_bilinenlere_once_bakar(yerler, monkeypatch):
    bilinen = _kasa(yerler / "d" / "A")
    _kasa(yerler / "ara" / "B")
    monkeypatch.setattr(kasa_arama, "AZAMI_KLASOR", 1)
    assert _kokler(kasa_arama.bul([bilinen])) == {bilinen}


def test_gecmis(yerler):
    for n in range(yapilandirma.GECMIS_AZAMI + 2):
        yapilandirma.kasa_hatirla(f"k{n}")
    yapilandirma.kasa_hatirla("k5")
    g = yapilandirma.gecmis_kasalar()
    assert g[0] == Path("k5") and len(g) == yapilandirma.GECMIS_AZAMI and g.count(Path("k5")) == 1
    (yapilandirma.klasor() / yapilandirma.GECMIS).write_text("{bozuk", encoding="utf-8")
    assert yapilandirma.gecmis_kasalar() == []
