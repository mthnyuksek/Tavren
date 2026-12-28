"""Sohbet panelinden kasa değiştirme: yönetim panelindeki "Aç" (başlatma + bilet) ile aynı yol.

Başlatma kasa panelinin içinde değil, kısa ömürlü bir yardımcı süreçte (`asistan yonetim _gecis`) yapılır. Kasa paneli
yeni kasayı doğrudan başlatsaydı yeni süreç onun alt süreci olur, ilk kasa durdurulunca o da kapanırdı. Yardımcı işini
bitirip çıktığı için zincir kopar.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import subprocess
from pathlib import Path

from tavren.cekirdek import platform
from tavren.kapi import baslatici, gunluk, surecler
from tavren.kapi.ayarlar import KapiAyarlari, varsayilan_klasor
from tavren.kapi.hesaplar import HesapHatasi, kasa_anahtari, kasa_bilgisi
from tavren.kapi.kasa_yonetimi import KasaYonetimi, YonetimHatasi

log = logging.getLogger(__name__)

KLASOR_ORTAMI = "ASISTAN_KAPI_KLASORU"  # yönetimin başlattığı kasa, hangi listeye ait olduğunu buradan bilir
_DEVRALINMAYAN = ("ASISTAN_CIKTI_", "ASISTAN_ONAY_", "ASISTAN_KASA")  # bu kasaya özel değişkenler


class GecisHatasi(Exception):
    pass


def kapi_klasoru() -> Path:
    ortam = os.environ.get(KLASOR_ORTAMI)
    return Path(ortam) if ortam else varsayilan_klasor()


def _kimlik(kok: str) -> str:
    """Sayfaya klasör yolu yerine verilen kısa kimlik."""
    return hashlib.sha256(kasa_anahtari(kok).encode("utf-8")).hexdigest()[:16]


def liste(klasor: Path, etkin_kok: Path) -> list[dict]:
    """Yönetim panelinde kayıtlı, klasörü okunabilen kasalar."""
    etkin = _kimlik(str(etkin_kok))
    sonuc = []
    for k in KasaYonetimi(klasor).liste()["kasalar"]:
        try:
            kb = kasa_bilgisi(k["kok"])
        except (HesapHatasi, OSError):
            continue
        kimlik = _kimlik(kb["kok"])
        sonuc.append({"kimlik": kimlik, "ad": kb["ad"], "klasor": Path(kb["kok"]).name, "etkin": kimlik == etkin})
    return sonuc


def kok_bul(klasor: Path, kimlik: str) -> str:
    """Yalnızca listedeki kasalar açılabilir: istemciden klasör yolu alınmaz."""
    for k in KasaYonetimi(klasor).liste()["kasalar"]:
        if _kimlik(k["kok"]) == kimlik:
            return k["kok"]
    raise GecisHatasi("Kasa listede yok.")


def yardimci_calistir(klasor: Path, kok: str | None = None) -> dict:
    """`kok` verilirse o kasayı açık hâle getirir ({"port": n}); verilmezse yönetim panelini açar."""
    ayarlar = KapiAyarlari(klasor)
    arguman = [platform.konsol_python(), "-m", "tavren", "yonetim", "_gecis", "--klasor", str(klasor)]
    if kok is not None:
        arguman += ["--kasa", kok]
    ortam = {k: v for k, v in os.environ.items() if not k.startswith(_DEVRALINMAYAN)}
    klasor.mkdir(parents=True, exist_ok=True)
    try:
        s = subprocess.run(arguman, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           stdin=subprocess.DEVNULL, cwd=klasor, env={**ortam, "PYTHONIOENCODING": "utf-8"},
                           timeout=float(ayarlar.al("yonetim.baslatma_bekleme_saniye")) + 45, **platform.pencere_yok())
        sonuc = json.loads(s.stdout.strip().splitlines()[-1])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError) as e:
        log.warning("Kasa geçiş yardımcısı çalışmadı: %s", e)
        raise GecisHatasi("Kasa açılamadı. Günlüğüne bak.") from e
    if sonuc.get("hata"):
        raise GecisHatasi(sonuc["hata"])
    return sonuc


# ------------------------------------------------------------------ yardımcı sürecin içi
def yardimci(klasor: Path, kok: str | None) -> dict:
    try:
        if kok is not None:
            y = KasaYonetimi(klasor)
            return {"port": y.acik_olsun(y.kasa_hedefi(kok))}
        _yonetim_panelini_ac(klasor)
        return {}
    except (YonetimHatasi, HesapHatasi, OSError, ValueError) as e:
        log.warning("Kasa geçişi: %s", e)
        return {"hata": str(e)}


def _yonetim_panelini_ac(klasor: Path) -> None:
    """Başlatıcıya tıklamakla aynı: çalışan panel kendini öne getirir, çalışmıyorsa başlatılır."""
    if (bilgi := baslatici.calisan_kopya(klasor)) is not None:
        baslatici.denetim_istegi(bilgi, "ac", zaman_asimi=15)
        return
    (klasor / "gunlukler").mkdir(parents=True, exist_ok=True)
    cikti = gunluk.ham_gunluk_ac(klasor / "gunlukler" / "yonetim.ham.log")
    try:
        surecler.ayrik_baslat([platform.konsol_python(), "-m", "tavren", "yonetim", "baslat", "--klasor", str(klasor)],
                              cikti, dict(os.environ), cwd=klasor)
    finally:
        cikti.close()
