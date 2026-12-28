"""Duyma: ses kaydı (ogg/webm/mp4/wav... ne gelirse) -> yazı.

Varsayılan motor yerel faster-whisper: ses bilgisayardan çıkmaz (`groq` motoru seçilirse çıkar). Model ilk kullanımda indirilir
(`<kasa>/Sistem/Modeller/whisper/`), sonra süreç boyunca bellekte kalır. Çağrılar bloklayıcıdır;
asenkron koddan `asyncio.to_thread` ile çağır.
"""

from __future__ import annotations

import importlib.util
import io
import json
import logging
import threading
import urllib.request
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from tavren.cekirdek.platform import uygulama_klasoru

if TYPE_CHECKING:
    from tavren.cekirdek.ayarlar import Ayarlar
    from tavren.cekirdek.kasa import Kasa

log = logging.getLogger(__name__)


class DuymaHatasi(Exception):
    pass


class Duyucu(Protocol):
    def cevir(self, veri: bytes, ipucu: str = "") -> str:
        """`ipucu`: geçmesi muhtemel özel adlar (isimler + ses sözlüğü + sık etiketler, `ses/sozluk.py`)."""
        ...


_KAYIT: dict[str, Callable[["Kasa", "Ayarlar"], Duyucu]] = {}
_KUTUPHANE: dict[str, str] = {}   # motor -> gereken Python modülü (hazır mı kontrolü)
_ORNEKLER: dict[tuple, Duyucu] = {}
_KILIT = threading.Lock()


def kaydet(ad: str, kutuphane: str | None = None):
    def sar(fn):
        _KAYIT[ad] = fn
        if kutuphane:
            _KUTUPHANE[ad] = kutuphane
        return fn
    return sar


def model_klasoru(kasa: "Kasa"):
    return kasa.sistem / "Modeller"


def eksik(ayarlar: "Ayarlar") -> str | None:
    """Duyma kullanılamıyorsa nedeni (kapalı, motor yok, kütüphane kurulu değil); kullanılabiliyorsa None."""
    if not ayarlar.al("ses.duyma"):
        return "ses tanıma kapalı (ayar: ses.duyma)"
    motor = ayarlar.al("ses.duyma_motoru")
    if motor not in _KAYIT:
        return f"bilinmeyen ses tanıma motoru: {motor}"
    modul = _KUTUPHANE.get(motor)
    if modul and importlib.util.find_spec(modul) is None:
        return "ses tanıma kütüphanesi kurulu değil (Kod klasöründe: .venv\\Scripts\\pip install -e .[ses])"
    return None


def duyucu(kasa: "Kasa", ayarlar: "Ayarlar") -> Duyucu:
    if (neden := eksik(ayarlar)) is not None:
        raise DuymaHatasi(neden)
    motor = ayarlar.al("ses.duyma_motoru")
    anahtar = (motor, ayarlar.al("ses.duyma_modeli"), ayarlar.al("ses.duyma_cihazi"),
               ayarlar.al("ses.dil"), str(kasa.kok))
    with _KILIT:  # iki istek aynı anda gelirse model bir kez yüklensin
        if anahtar not in _ORNEKLER:
            _ORNEKLER[anahtar] = _KAYIT[motor](kasa, ayarlar)
        return _ORNEKLER[anahtar]


def yaziya_cevir(kasa: "Kasa", ayarlar: "Ayarlar", veri: bytes) -> str:
    """Bloklayıcı. Boş ses / anlaşılmayan konuşma -> ""."""
    if not veri:
        return ""
    try:
        return duyucu(kasa, ayarlar).cevir(veri, _ipucu(kasa, ayarlar)).strip()
    except DuymaHatasi:
        raise
    except Exception as e:  # kod çözme, model indirme, CUDA...
        log.exception("Ses tanıma başarısız")
        raise DuymaHatasi(f"ses yazıya çevrilemedi: {e.__class__.__name__}: {e}") from e


def _ipucu(kasa: "Kasa", ayarlar: "Ayarlar") -> str:
    from tavren.ses import sozluk
    try:
        return sozluk.ipucu(kasa, ayarlar)
    except Exception:  # ipucu yüzünden tanıma durmasın
        log.exception("Ses ipucu hazırlanamadı")
        return ""


@kaydet("faster_whisper", "faster_whisper")
class FasterWhisper:
    def __init__(self, kasa: "Kasa", ayarlar: "Ayarlar"):
        from faster_whisper import WhisperModel

        cihaz = ayarlar.al("ses.duyma_cihazi")
        hesap = {"cpu": "int8", "cuda": "float16"}.get(cihaz, "default")
        klasor = model_klasoru(kasa) / "whisper"
        klasor.mkdir(parents=True, exist_ok=True)
        log.info("Whisper modeli yükleniyor: %s (%s)", ayarlar.al("ses.duyma_modeli"), cihaz)
        self.model = WhisperModel(ayarlar.al("ses.duyma_modeli"), device=cihaz, compute_type=hesap,
                                  download_root=str(klasor))
        self.dil = ayarlar.al("ses.dil") or None

    def cevir(self, veri: bytes, ipucu: str = "") -> str:
        parcalar, _ = self.model.transcribe(io.BytesIO(veri), language=self.dil, beam_size=5,
                                           vad_filter=True, condition_on_previous_text=False,
                                           initial_prompt=ipucu or None)
        return " ".join(p.text.strip() for p in parcalar if p.text.strip())


@kaydet("groq")
class Groq:
    """Bulut tanıma (whisper-large-v3-turbo): ses Groq'a gider. Anahtar kasaların dışında,
    `~/.tavren/groq.key`. Anahtar, internet ya da limit sorununda yerel faster-whisper devreye girer."""

    ADRES = "https://api.groq.com/openai/v1/audio/transcriptions"
    MODEL = "whisper-large-v3-turbo"
    ZAMAN_ASIMI_SN = 10

    def __init__(self, kasa: "Kasa", ayarlar: "Ayarlar"):
        self._kasa, self._ayarlar = kasa, ayarlar
        self.dil = ayarlar.al("ses.dil") or None
        self._yerel: Duyucu | None = None
        self._yerel_kilidi = threading.Lock()

    def cevir(self, veri: bytes, ipucu: str = "") -> str:
        try:
            return self._uzak(veri, ipucu)
        except Exception as e:
            neden = f"{e.__class__.__name__}: {e}"
            log.warning("Groq ses tanıma başarısız, yerel Whisper deneniyor (%s)", neden)
            if importlib.util.find_spec("faster_whisper") is None:
                raise DuymaHatasi(f"Groq çalışmadı ({neden}); yerel tanıma kurulu değil") from e
        with self._yerel_kilidi:
            if self._yerel is None:
                self._yerel = FasterWhisper(self._kasa, self._ayarlar)
        return self._yerel.cevir(veri, ipucu)

    def _uzak(self, veri: bytes, ipucu: str) -> str:
        anahtar = groq_anahtar_yolu().read_text(encoding="utf-8-sig").strip()
        alanlar = {"model": self.MODEL, "response_format": "verbose_json", "temperature": "0"}
        if self.dil:
            alanlar["language"] = self.dil
        if ipucu:
            alanlar["prompt"] = ipucu[:800]
        sinir = uuid.uuid4().hex
        govde = b"".join(f'--{sinir}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
                         for k, v in alanlar.items())
        govde += (f'--{sinir}\r\nContent-Disposition: form-data; name="file"; filename="ses.{_uzanti(veri)}"\r\n'
                  "Content-Type: application/octet-stream\r\n\r\n").encode() + veri + f"\r\n--{sinir}--\r\n".encode()
        istek = urllib.request.Request(self.ADRES, data=govde, headers={
            "Authorization": f"Bearer {anahtar}", "User-Agent": "Asistan",
            "Content-Type": f"multipart/form-data; boundary={sinir}"})
        with urllib.request.urlopen(istek, timeout=self.ZAMAN_ASIMI_SN) as cevap:
            sonuc = json.load(cevap)
        if "segments" not in sonuc:
            return str(sonuc.get("text") or "").strip()
        # Sessizlikte uydurulan cümleleri at (Whisper'ın kendi eşikleri).
        return " ".join(p["text"].strip() for p in sonuc["segments"]
                        if not (p.get("no_speech_prob", 0) > 0.6 and p.get("avg_logprob", 0) < -1)
                        and p.get("text", "").strip())


def groq_anahtar_yolu() -> Path:
    return uygulama_klasoru(Path.home(), ".tavren", ".asistan") / "groq.key"


def _uzanti(veri: bytes) -> str:
    """Groq dosya türünü addan anlar; ilk baytlardan tahmin et."""
    for bas, uzanti in ((b"OggS", "ogg"), (b"RIFF", "wav"), (b"fLaC", "flac"), (b"ID3", "mp3")):
        if veri.startswith(bas):
            return uzanti
    return "m4a" if veri[4:8] == b"ftyp" else "webm"


def bilgi(ayarlar: "Ayarlar") -> dict[str, Any]:
    return {"hazir": eksik(ayarlar) is None, "neden": eksik(ayarlar), "motor": ayarlar.al("ses.duyma_motoru"),
            "model": ayarlar.al("ses.duyma_modeli"), "cihaz": ayarlar.al("ses.duyma_cihazi")}
