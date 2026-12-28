"""Testler için sahte ses motorları: model indirmez, gerçek ses tanıma/üretme yapmaz.

Sahte duyucu gelen baytları UTF-8 metin sayar (testte "ses" = söylenen cümlenin kendisi).
Sahte seslendirici 1 sn sessizlik üretir (Ogg/Opus dönüşümü gerçek: PyAV).
"""

from tavren.cekirdek.ayarlar import Ayarlar
from tavren.ses import duyma, konusma


@duyma.kaydet("sahte")
class SahteDuyucu:
    def __init__(self, kasa, ayarlar):
        self.ipuclari = []

    def cevir(self, veri, ipucu=""):
        SahteDuyucu.son_ipucu = ipucu
        return veri.decode("utf-8", "replace")


@konusma.kaydet("sahte")
class SahteSeslendirici:
    metinler: list = []

    def __init__(self, yol):
        self.yol = yol

    def seslendir(self, metin, hiz):
        SahteSeslendirici.metinler.append(metin)
        return b"\x00\x00" * 16000, 16000


def kur(kasa, ses_modeli=True):
    a = Ayarlar(kasa)
    a.ayarla("ses.duyma_motoru", "sahte")
    a.ayarla("ses.konusma_motoru", "sahte")
    if ses_modeli:
        kasa.sesler.mkdir(parents=True, exist_ok=True)
        (kasa.sesler / "sahte_ses.onnx").write_bytes(b"x")
        (kasa.sesler / "sahte_ses.onnx.json").write_text("{}", encoding="utf-8")
    return a
