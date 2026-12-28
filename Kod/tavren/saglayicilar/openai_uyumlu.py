"""OpenAI uyumlu sohbet API'si: LM Studio, Ollama, OpenAI, OpenRouter, Gemini (uyumlu uç)...

Bağımlılık yok: standart kütüphanedeki urllib ile SSE akışı okunur. İstek bloklayan bir
iş parçacığında yapılır, parçalar asyncio kuyruğuyla aktarılır.
"""

from __future__ import annotations

import asyncio
import json
import os
import threading
import urllib.error
import urllib.request
from collections.abc import AsyncIterator
from typing import TYPE_CHECKING, Any

from tavren.saglayicilar.kayit import kaydet
from tavren.saglayicilar.temel import (
    Bitti,
    Katalog,
    Kullanim,
    LimitHatasi,
    MetinParcasi,
    Olay,
    Saglayici,
    SaglayiciHatasi,
    SohbetIstegi,
    YapilandirmaHatasi,
    Yetenekler,
)

if TYPE_CHECKING:
    from tavren.cekirdek.ayarlar import Ayarlar
    from tavren.cekirdek.kasa import Kasa

_ROL = {"kullanici": "user", "asistan": "assistant"}
_BITIS = object()


@kaydet("openai_uyumlu")
class OpenAIUyumlu(Saglayici):
    etiket = "Yerel / OpenAI uyumlu sunucu"
    aciklama = ("LM Studio, Ollama, OpenRouter gibi bir sunucu (adres: openai_uyumlu.adres). Yalnızca yazışır: araç "
                "kullanamaz.")
    yetenekler = Yetenekler(akis=True, arac=False, gorsel=False, durumlu=False)

    def __init__(self, model: str, adres: str, anahtar: str | None = None, zaman_asimi: float = 180):
        self.model = model
        self.adres = adres.rstrip("/")
        self.anahtar = anahtar
        self.zaman_asimi = zaman_asimi

    @classmethod
    def ayarlardan(cls, model: str, ayarlar: "Ayarlar", kasa: "Kasa | None") -> "OpenAIUyumlu":
        degisken = ayarlar.al("openai_uyumlu.anahtar_degiskeni")
        anahtar = None
        if degisken:
            anahtar = os.environ.get(degisken)
            if not anahtar:
                raise YapilandirmaHatasi(f"{degisken} ortam değişkeni tanımlı değil (API anahtarı).")
        return cls(model, ayarlar.al("openai_uyumlu.adres"), anahtar, ayarlar.al("openai_uyumlu.zaman_asimi"))

    @classmethod
    def katalog(cls, ayarlar: "Ayarlar") -> Katalog:
        adres = ayarlar.al("openai_uyumlu.adres").rstrip("/")
        degisken = ayarlar.al("openai_uyumlu.anahtar_degiskeni")
        anahtar = os.environ.get(degisken) if degisken else None
        if degisken and not anahtar:
            return Katalog(False, f"{degisken} ortam değişkeni tanımlı değil (API anahtarı).")
        istek = urllib.request.Request(f"{adres}/models",
                                       headers={"Authorization": f"Bearer {anahtar}"} if anahtar else {})
        try:
            with urllib.request.urlopen(istek, timeout=4) as yanit:
                adlar = sorted(str(m["id"]) for m in json.load(yanit)["data"])
        except (OSError, ValueError, KeyError, TypeError):
            return Katalog(False, f"{adres} adresinden model listesi alınamadı. Sunucu açık mı?")
        if not adlar:
            return Katalog(False, f"{adres} açık ama yüklü model yok.")
        return Katalog(True, f"Adres: {adres}", tuple((a, a) for a in adlar))

    def _govde(self, istek: SohbetIstegi) -> dict[str, Any]:
        mesajlar = [{"role": "system", "content": istek.sistem}] if istek.sistem else []
        mesajlar += [{"role": _ROL[m.rol], "content": m.icerik} for m in istek.mesajlar]
        govde: dict[str, Any] = {
            "model": self.model,
            "messages": mesajlar,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if istek.azami_cikti:
            govde["max_tokens"] = istek.azami_cikti
        return govde

    async def sohbet(self, istek: SohbetIstegi) -> AsyncIterator[Olay]:
        dongu = asyncio.get_running_loop()
        kuyruk: asyncio.Queue = asyncio.Queue()
        iptal = threading.Event()

        def koy(x: Any) -> None:
            dongu.call_soon_threadsafe(kuyruk.put_nowait, x)

        def calis() -> None:
            try:
                for parca in self._akis(self._govde(istek), iptal):
                    koy(parca)
            except BaseException as e:  # iş parçacığındaki hata ana tarafa taşınır
                koy(e)
            finally:
                koy(_BITIS)

        threading.Thread(target=calis, daemon=True, name="asistan-openai").start()

        parcalar: list[str] = []
        kullanim = Kullanim()
        durdurma = "bitti"
        gercek_model = self.model
        try:
            while (x := await kuyruk.get()) is not _BITIS:
                if isinstance(x, BaseException):
                    raise x
                gercek_model = x.get("model") or gercek_model
                if x.get("usage"):
                    u = x["usage"]
                    kullanim = Kullanim(girdi=u.get("prompt_tokens") or 0, cikti=u.get("completion_tokens") or 0)
                for secim in x.get("choices") or []:
                    metin = (secim.get("delta") or {}).get("content")
                    if metin:
                        parcalar.append(metin)
                        yield MetinParcasi(metin)
                    if secim.get("finish_reason") == "length":
                        durdurma = "uzunluk"
        finally:
            iptal.set()
        yield Bitti("".join(parcalar), f"openai_uyumlu:{gercek_model}", kullanim, durdurma)

    def _akis(self, govde: dict[str, Any], iptal: threading.Event):
        basliklar = {"Content-Type": "application/json", "Accept": "text/event-stream"}
        if self.anahtar:
            basliklar["Authorization"] = f"Bearer {self.anahtar}"
        istek = urllib.request.Request(
            f"{self.adres}/chat/completions", data=json.dumps(govde).encode("utf-8"),
            headers=basliklar, method="POST",
        )
        try:
            yanit = urllib.request.urlopen(istek, timeout=self.zaman_asimi)
        except urllib.error.HTTPError as e:
            ayrinti = e.read().decode("utf-8", "replace")[:500]
            if e.code == 429:
                raise LimitHatasi(f"{self.adres}: limit (429) {ayrinti}") from e
            hata = SaglayiciHatasi(f"{self.adres}: HTTP {e.code} {ayrinti}")
            hata.yeniden_denenebilir = e.code >= 500
            raise hata from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise SaglayiciHatasi(f"{self.adres} adresine bağlanılamadı ({e}). Sunucu açık mı?") from e
        with yanit:
            for ham in yanit:
                if iptal.is_set():
                    return
                satir = ham.decode("utf-8", "replace").strip()
                if not satir.startswith("data:"):
                    continue
                veri = satir[5:].strip()
                if veri == "[DONE]":
                    return
                try:
                    yield json.loads(veri)
                except json.JSONDecodeError:
                    continue
