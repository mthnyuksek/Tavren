"""Kapının ayarları: kasa ayarlarıyla aynı `Ayar` şeması, ama ayrı dosya (`<kapı klasörü>/kapi.toml`).

Kapı bir kasaya ait değildir (birden fazla kasanın önünde durur); bu yüzden ayarları kasanın `ayarlar.toml`'unda
değil kapı klasöründe. Dosyada yalnızca varsayılandan farklı değerler durur:

    [kapi]
    port = 8770
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

from tavren.cekirdek import yapilandirma
from tavren.cekirdek.ayarlar import Ayar, AyarHatasi

KAPI_SEMA: dict[str, Ayar] = {}


def _tanimla(anahtar: str, varsayilan: Any, aciklama: str, **kw: Any) -> None:
    KAPI_SEMA[anahtar] = Ayar(anahtar, varsayilan, "Kapı", aciklama, **kw)


_tanimla("kapi.adres", "127.0.0.1",
         "127.0.0.1 = bu bilgisayar; Tailscale buraya bağlanır. 0.0.0.0 ev ağına da açar; oradan gelen internetten gelmiş sayılır.")
_tanimla("kapi.port", 8770, "Tailscale bu porta bağlanır.", min=1024, max=65535)
_tanimla("kapi.yonetim_port", 8771, "Yalnızca bu bilgisayarda dinler.", min=1024, max=65535)
_tanimla("yonetim.uzak_port", 0,
         "0 = kapalı. Yalnızca kendi Tailscale cihazların girebilir (tailscale serve portu). 443, 8443 ve 10000 olamaz.", min=0, max=65535)
_tanimla("kapi.oturum_gun", 30, "Bu kadar gün kullanılmayan oturum kapanır.", min=1, max=365)
_tanimla("kapi.en_kisa_parola", 10, "Hesap parolasının en az uzunluğu.", min=8, max=128)
_tanimla("kapi.deneme_siniri", 5, "Hesap ve cihaz başına. Aşılınca bekletilir.",
         min=1, max=100)
_tanimla("kapi.kilit_saniye", 60, "Her yeni yanlış denemede iki katına çıkar.", min=1, max=3600)
_tanimla("kapi.kilit_azami_saniye", 900, "Bekletme bu süreyi geçmez.", min=1, max=86400)
_tanimla("kapi.deneme_penceresi_saniye", 900, "Bu süreden eski yanlış denemeler unutulur.", min=60, max=86400)
_tanimla("kapi.azami_govde_mb", 64, "Hesapla girilen kasaya tek seferde gönderilebilen veri.",
         min=1, max=2048)
_tanimla("kapi.arka_baglanti_saniye", 5, "Kasa bu sürede cevap vermezse kapalı sayılır.", min=1, max=60)

# Yönetim paneli: kasaları/kapıyı penceresiz başlatma (v0.22)
_tanimla("yonetim.gunluk_azami_kb", 2048, "Geçince yeni dosyaya başlanır.",
         min=64, max=102400)
_tanimla("yonetim.gunluk_yedek", 2, "Kaç eski dosya tutulsun.", min=0, max=10)
_tanimla("yonetim.son_satir", 40, "Günlük penceresindeki son satır sayısı.", min=5, max=500)
_tanimla("yonetim.durdurma_bekleme_saniye", 10, "Portun boşalması için.",
         min=1, max=120)
_tanimla("yonetim.baslatma_bekleme_saniye", 45, "Kasanın portunun açılması için.",
         min=5, max=600)
_tanimla("yonetim.yeniden_baslat_bekleme", 3, "Asistan cevabını bitirebilsin diye beklenir.", min=0, max=120)


def varsayilan_klasor() -> Path:
    return yapilandirma.klasor() / "kapi"


class KapiAyarlari:
    DOSYA_ADI = "kapi.toml"

    def __init__(self, klasor: Path):
        self.klasor = Path(klasor)
        self._degerler = self._oku()

    @property
    def dosya(self) -> Path:
        return self.klasor / self.DOSYA_ADI

    def _oku(self) -> dict[str, Any]:
        if not self.dosya.is_file():
            return {}
        try:
            ham = tomllib.loads(self.dosya.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as e:
            raise AyarHatasi(f"{self.dosya} bozuk: {e}") from e
        sonuc: dict[str, Any] = {}
        for bolum, icerik in ham.items():
            if not isinstance(icerik, dict):
                continue
            for ad, deger in icerik.items():
                anahtar = f"{bolum}.{ad}"
                if anahtar in KAPI_SEMA:
                    sonuc[anahtar] = KAPI_SEMA[anahtar].dogrula(deger)
        return sonuc

    def al(self, anahtar: str) -> Any:
        if anahtar not in KAPI_SEMA:
            raise AyarHatasi(f"Bilinmeyen kapı ayarı: {anahtar}")
        return self._degerler.get(anahtar, KAPI_SEMA[anahtar].varsayilan)

    def ayarla(self, anahtar: str, deger: Any) -> None:
        if anahtar not in KAPI_SEMA:
            raise AyarHatasi(f"Bilinmeyen kapı ayarı: {anahtar}")
        deger = KAPI_SEMA[anahtar].dogrula(deger)
        if deger == KAPI_SEMA[anahtar].varsayilan:
            self._degerler.pop(anahtar, None)
        else:
            self._degerler[anahtar] = deger
        self.klasor.mkdir(parents=True, exist_ok=True)
        satirlar = ["# Kapı ayarları: yalnızca varsayılandan farklı olanlar."]
        bolumler: dict[str, list[str]] = {}
        for a in sorted(self._degerler):
            v = self._degerler[a]
            metin = ("true" if v else "false") if isinstance(v, bool) else (repr(v) if isinstance(v, (int, float))
                                                                             else '"' + str(v).replace('"', '') + '"')
            bolum, ad = a.split(".", 1)
            bolumler.setdefault(bolum, []).append(f"{ad} = {metin}")
        for bolum in sorted(bolumler, key=lambda b: (b != "kapi", b)):
            satirlar += ["", f"[{bolum}]", *bolumler[bolum]]
        self.dosya.write_text("\n".join(satirlar) + "\n", encoding="utf-8")
