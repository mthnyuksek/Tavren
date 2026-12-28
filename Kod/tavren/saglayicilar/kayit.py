"""Sağlayıcı kaydı: `"claude_cli:sonnet"` gibi bir tanımdan sağlayıcı örneği üretir."""

from __future__ import annotations

import threading
import time
from typing import TYPE_CHECKING

from tavren.saglayicilar.temel import Katalog, Saglayici, YapilandirmaHatasi

if TYPE_CHECKING:
    from tavren.cekirdek.ayarlar import Ayarlar
    from tavren.cekirdek.kasa import Kasa

_KAYIT: dict[str, type[Saglayici]] = {}

# Ayarlar'da elle yazılmayıp listeden seçilen model ayarları. "tam" = "bağlantı:model"; `bos` varsa ayar boş da
# bırakılabilir ve bu ad gösterilir; "claude" = yalnızca Claude model adı (mod kendi claude sürecini açar).
MODEL_AYARLARI: dict[str, dict[str, str]] = {
    "modeller.sohbet": {"tur": "tam"},
    "modeller.hafiza": {"tur": "tam"},
    "modeller.yedek": {"tur": "tam", "bos": "Yedek model yok"},
    "mod_masa_oyunlari.model": {"tur": "tam", "bos": "Sohbet modeliyle aynı"},
    "mod_ingilizce.model": {"tur": "claude"},
}
_SIRA = ("claude_cli", "claude_api", "codex_cli", "codex_api", "gemini_cli", "gemini", "opencode", "openai_uyumlu")


# Model listesi: bağlantılar aynı anda sorulur ve en çok bu kadar beklenir. Kapalı bir yerel sunucu 4 sn'de "yok"
# der; liste onu beklemez, sonucu arkadan gelir (`bekliyor`).
KATALOG_BEKLEME = 0.4
_kilit = threading.Lock()
_son_katalog: dict[tuple, Katalog] = {}
_sorulan: dict[tuple, threading.Event] = {}


def kaydet(ad: str):
    def sar(sinif: type[Saglayici]) -> type[Saglayici]:
        sinif.ad = ad
        _KAYIT[ad] = sinif
        return sinif

    return sar


def _yukle_yerlesikler() -> None:
    # İçe aktarma, @kaydet dekoratörlerini çalıştırır.
    from tavren.saglayicilar import (claude_api, claude_cli, codex_cli, gemini, gemini_cli, openai_uyumlu,  # noqa: F401
                                      opencode)


def kayitlilar() -> list[str]:
    _yukle_yerlesikler()
    return sorted(_KAYIT)


def _katalog_sor(anahtar: tuple, sinif: type[Saglayici], ayarlar: "Ayarlar") -> threading.Event:
    """Bağlantının kataloğunu arka planda sorar; aynı ayarlarla süren bir soru varsa ona katılır."""
    with _kilit:
        if anahtar in _sorulan:
            return _sorulan[anahtar]
        bitti = _sorulan[anahtar] = threading.Event()

    def calis() -> None:
        try:
            katalog = sinif.katalog(ayarlar)
        except Exception as e:  # noqa: BLE001 - bir bağlantının hatası listeyi boşaltmasın
            katalog = Katalog(False, f"Durum okunamadı: {e}")
        with _kilit:
            for eski in [k for k in _son_katalog if k[0] == anahtar[0]]:
                del _son_katalog[eski]
            _son_katalog[anahtar] = katalog
            del _sorulan[anahtar]
        bitti.set()

    threading.Thread(target=calis, daemon=True, name=f"asistan-katalog-{sinif.ad}").start()
    return bitti


def baglantilar(ayarlar: "Ayarlar", bekleme: float | None = None) -> list[dict]:
    """Model seçicinin listesi: her bağlantının adı, hazır olup olmadığı ve modelleri. En çok `bekleme` sn sürer;
    yetişmeyen bağlantı son bilinen modelleriyle, hiç bilinmiyorsa `bekliyor` işaretiyle döner."""
    from tavren.cekirdek.ayarlar import SEMA
    _yukle_yerlesikler()
    sira = [a for a in _SIRA if a in _KAYIT] + sorted(set(_KAYIT) - set(_SIRA))
    # Bağlantı ayarı (adres, komut...) değişince eski sonuç kullanılmaz.
    imza = tuple((k, str(ayarlar.al(k))) for k in list(SEMA) if k.partition(".")[0] in _KAYIT)
    sorular = {ad: _katalog_sor((ad, imza), _KAYIT[ad], ayarlar) for ad in sira}
    son = time.monotonic() + (KATALOG_BEKLEME if bekleme is None else bekleme)
    sonuc = []
    for ad in sira:
        sinif, bitti = _KAYIT[ad], sorular[ad].wait(max(0.0, son - time.monotonic()))
        with _kilit:
            katalog = _son_katalog.get((ad, imza))
        bekliyor = not bitti and not (katalog and katalog.hazir)
        katalog = katalog or Katalog(False, "Bağlantıya bakılıyor…")
        sonuc.append({"kimlik": ad, "ad": sinif.etiket or ad, "aciklama": sinif.aciklama, "hazir": katalog.hazir,
                      "durum": katalog.durum, "arac": sinif.yetenekler.arac, "bekliyor": bekliyor,
                      "modeller": [{"model": m, "ad": g} for m, g in katalog.modeller]})
    return sonuc


def coz(tanim: str) -> tuple[str, str]:
    ad, ayrac, model = tanim.strip().partition(":")
    if not ayrac or not ad or not model:
        raise YapilandirmaHatasi(f'Model tanımı "saglayici:model" biçiminde olmalı, şu an: {tanim!r}')
    return ad, model


def uyarilar(ayarlar: "Ayarlar") -> list[str]:
    """Seçili modellerin kullanıcıya gösterilecek uyarıları. Model ayarları adla değil değerle bulunur
    ("saglayici:model"); böylece modların model ayarları da kapsanır."""
    from tavren.cekirdek.ayarlar import SEMA
    _yukle_yerlesikler()
    yerler: dict[str, list[str]] = {}
    for anahtar in list(SEMA):
        deger = ayarlar.al(anahtar)
        if isinstance(deger, str) and (ad := deger.strip().partition(":")[0]) in _KAYIT and ":" in deger:
            yerler.setdefault(ad, []).append(anahtar)
    return [u for ad, y in yerler.items() for u in _KAYIT[ad].uyarilar(ayarlar, tuple(y))]


def olustur(tanim: str, ayarlar: "Ayarlar", kasa: "Kasa | None" = None) -> Saglayici:
    _yukle_yerlesikler()
    ad, model = coz(tanim)
    if ad not in _KAYIT:
        raise YapilandirmaHatasi(f"Bilinmeyen sağlayıcı: {ad}. Kayıtlı olanlar: {', '.join(sorted(_KAYIT))}")
    return _KAYIT[ad].ayarlardan(model, ayarlar, kasa)
