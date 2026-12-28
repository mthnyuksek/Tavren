"""Google Gemini API: `gemini:<model>`. Yalnızca yazışma ve özetleme; araç çağrısı yok.

Bağımlılık yok: urllib ile SSE akışı (openai_uyumlu ile aynı düzen). Anahtar yalnızca ortam değişkeninden okunur ve
yalnızca `x-goog-api-key` başlığında gider; adrese, günlüğe ve hata metnine yazılmaz.
"""

from __future__ import annotations

import asyncio
import http.client
import json
import os
import re
import threading
import urllib.error
import urllib.parse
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

_ROL = {"kullanici": "user", "asistan": "model"}
_BITIS = object()
_YEREL = ("127.0.0.1", "localhost", "::1")


class _Yonlendirmesiz(urllib.request.HTTPRedirectHandler):
    """urllib yönlendirmede başlıkları da taşır: anahtar başka bir sunucuya gitmesin."""

    def redirect_request(self, *a: Any, **k: Any) -> None:
        return None


def _anahtari_oku(degisken: str) -> str:
    # Ayara yanlışlıkla anahtarın kendisi yapıştırılmış olabilir: değeri mesajda tekrarlama.
    if not re.fullmatch(r"[A-Z_][A-Z0-9_]*", degisken):
        raise YapilandirmaHatasi(
            "gemini.anahtar_degiskeni bir ortam değişkeninin ADI olmalı (büyük harf, rakam, alt çizgi; ör. "
            "GEMINI_API_KEY). Oraya anahtarın kendisini yazdıysan ayarı varsayılana döndür ve anahtarı yenile.")
    anahtar = (os.environ.get(degisken) or "").strip()
    if not anahtar:
        raise YapilandirmaHatasi(
            f"Gemini anahtarı yok: {degisken} ortam değişkeni tanımlı değil. Tanımladıysan Tavren'i (yönetim paneli "
            "dahil) tamamen kapatıp yeniden aç.")
    if not re.fullmatch(r"[!-~]+", anahtar):
        raise YapilandirmaHatasi(f"{degisken} ortam değişkenindeki Gemini anahtarı bozuk (boşluk ya da geçersiz harf var).")
    return anahtar


@kaydet("gemini")
class Gemini(Saglayici):
    etiket = "Gemini API (anahtarla)"
    aciklama = ("Google Gemini anahtarıyla (GEMINI_API_KEY ortam değişkeni). Yalnızca yazışır: dosya, görev, hafıza "
                "araması gibi araçları kullanamaz.")
    yetenekler = Yetenekler(akis=True, arac=False, gorsel=False, durumlu=False)

    def __init__(self, model: str, adres: str, anahtar: str, zaman_asimi: float = 180):
        if not re.fullmatch(r"[A-Za-z0-9._-]+", model):
            raise YapilandirmaHatasi(f"Gemini model adı geçersiz: {model!r}. Örnek: gemini:gemini-3.8-flash")
        parca = urllib.parse.urlsplit(adres)
        if parca.scheme != "https" and not (parca.scheme == "http" and parca.hostname in _YEREL):
            raise YapilandirmaHatasi("gemini.adres https:// ile başlamalı (anahtar şifresiz gitmesin).")
        self.model = model
        self.adres = adres.rstrip("/")
        self.zaman_asimi = zaman_asimi
        self._anahtar = anahtar

    @classmethod
    def ayarlardan(cls, model: str, ayarlar: "Ayarlar", kasa: "Kasa | None") -> "Gemini":
        return cls(model, ayarlar.al("gemini.adres"), _anahtari_oku(ayarlar.al("gemini.anahtar_degiskeni").strip()),
                   ayarlar.al("gemini.zaman_asimi"))

    @classmethod
    def katalog(cls, ayarlar: "Ayarlar") -> Katalog:
        yedek = (("gemini-3.8-flash", "gemini-3.8-flash"),)
        try:
            saglayici = cls.ayarlardan("liste", ayarlar, None)
        except YapilandirmaHatasi as e:
            return Katalog(False, str(e), yedek)
        istek = urllib.request.Request(f"{saglayici.adres}/models?pageSize=200",
                                       headers={"x-goog-api-key": saglayici._anahtar})
        try:
            with urllib.request.build_opener(_Yonlendirmesiz).open(istek, timeout=6) as yanit:
                adlar = [str(m["name"]).removeprefix("models/") for m in json.load(yanit)["models"]
                         if "generateContent" in m.get("supportedGenerationMethods", [])]
        except (OSError, ValueError, KeyError, TypeError):
            return Katalog(False, "Anahtar tanımlı ama Google'dan model listesi alınamadı (anahtar ya da bağlantı).",
                           yedek)
        uygun = sorted((a for a in adlar if a.startswith("gemini-")
                        and not any(x in a for x in ("embedding", "image", "tts", "audio", "live"))), reverse=True)
        return Katalog(True, "Anahtar tanımlı.", tuple((a, a) for a in uygun) or yedek)

    @classmethod
    def uyarilar(cls, ayarlar: "Ayarlar", yerler: tuple[str, ...]) -> tuple[str, ...]:
        sonuc = []
        if ayarlar.al("gemini.ucretsiz_anahtar"):
            sonuc.append(
                f"Gizlilik: ücretsiz Gemini anahtarı kullanılıyor ({', '.join(yerler)}). Google gönderilen içeriği "
                "ürünlerini geliştirmek için kullanabilir, insan inceleyiciler okuyabilir. Sohbette hafıza özetin, "
                "hakkındaki bilgiler ve son mesajların her mesajda gider; hafıza modelinde konuşmaların dökümü gider. "
                "Faturalı anahtar kullanıyorsan gemini.ucretsiz_anahtar ayarını kapat.")
        if {"modeller.sohbet", "modeller.yedek"} & set(yerler):
            sonuc.append("Gemini API yalnızca yazışır ve özetler: Tavren'in araçları (dosya, web, komut, görev, hafıza "
                         "araması, modlar) Claude, Codex, Gemini CLI ve opencode ile çalışır.")
        return tuple(sonuc)

    # --- istek ---
    def _govde(self, istek: SohbetIstegi) -> dict[str, Any]:
        icerikler: list[dict[str, Any]] = []
        for m in istek.mesajlar:
            if not m.icerik.strip():
                continue
            rol, parca = _ROL[m.rol], {"text": m.icerik}
            if icerikler and icerikler[-1]["role"] == rol:  # art arda aynı rol: tek içerikte birleştir
                icerikler[-1]["parts"].append(parca)
            else:
                icerikler.append({"role": rol, "parts": [parca]})
        govde: dict[str, Any] = {"contents": icerikler}
        if istek.sistem:
            govde["systemInstruction"] = {"parts": [{"text": istek.sistem}]}
        if istek.azami_cikti:
            govde["generationConfig"] = {"maxOutputTokens": istek.azami_cikti}
        return govde

    async def sohbet(self, istek: SohbetIstegi) -> AsyncIterator[Olay]:
        dongu = asyncio.get_running_loop()
        kuyruk: asyncio.Queue = asyncio.Queue()
        iptal = threading.Event()

        def koy(x: Any) -> None:
            if not iptal.is_set():
                dongu.call_soon_threadsafe(kuyruk.put_nowait, x)

        def calis() -> None:
            try:
                for parca in self._akis(self._govde(istek), iptal):
                    koy(parca)
            except BaseException as e:  # iş parçacığındaki hata ana tarafa taşınır
                koy(e)
            finally:
                koy(_BITIS)

        threading.Thread(target=calis, daemon=True, name="asistan-gemini").start()

        parcalar: list[str] = []
        kullanim = Kullanim()
        bitis = None
        gercek_model = self.model
        try:
            while (x := await kuyruk.get()) is not _BITIS:
                if isinstance(x, BaseException):
                    raise x
                if x.get("error"):
                    raise self._hata(0, x)
                gercek_model = x.get("modelVersion") or gercek_model
                if u := x.get("usageMetadata"):
                    onbellek, dusunme = u.get("cachedContentTokenCount") or 0, u.get("thoughtsTokenCount") or 0
                    kullanim = Kullanim(girdi=max(0, (u.get("promptTokenCount") or 0) - onbellek),
                                        cikti=(u.get("candidatesTokenCount") or 0) + dusunme,
                                        onbellek_okuma=onbellek, dusunme=dusunme)
                if neden := (x.get("promptFeedback") or {}).get("blockReason"):
                    raise SaglayiciHatasi(f"Gemini bu isteği içerik kuralları nedeniyle cevaplamadı ({neden}).")
                for aday in (x.get("candidates") or [])[:1]:
                    for p in (aday.get("content") or {}).get("parts") or []:
                        if p.get("text") and not p.get("thought"):
                            parcalar.append(p["text"])
                            yield MetinParcasi(p["text"])
                    bitis = aday.get("finishReason") or bitis
        finally:
            iptal.set()
        if bitis is None:
            raise SaglayiciHatasi("Gemini bağlantısı cevap bitmeden kesildi. Ağ sorunu olabilir, tekrar dene.")
        if not parcalar:
            raise SaglayiciHatasi(f"Gemini boş cevap verdi ({bitis}).")
        durdurma = {"STOP": "bitti", "MAX_TOKENS": "uzunluk"}.get(bitis, "diger")
        yield Bitti("".join(parcalar), f"gemini:{gercek_model}", kullanim, durdurma)

    def _akis(self, govde: dict[str, Any], iptal: threading.Event):
        istek = urllib.request.Request(
            f"{self.adres}/models/{self.model}:streamGenerateContent?alt=sse", data=json.dumps(govde).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": self._anahtar}, method="POST")
        try:
            with urllib.request.build_opener(_Yonlendirmesiz).open(istek, timeout=self.zaman_asimi) as yanit:
                for ham in yanit:
                    if iptal.is_set():
                        return
                    satir = ham.decode("utf-8", "replace").strip()
                    if not satir.startswith("data:"):
                        continue
                    try:
                        veri = json.loads(satir[5:])
                    except json.JSONDecodeError:
                        continue
                    if isinstance(veri, dict):
                        yield veri
        except urllib.error.HTTPError as e:
            try:
                cevap = json.loads(e.read())
            except (OSError, http.client.HTTPException, ValueError):
                cevap = None
            raise self._hata(e.code, cevap) from None
        except TimeoutError:
            raise SaglayiciHatasi(f"Gemini {self.zaman_asimi:g} saniye içinde cevap vermedi (ağ sorunu ya da yoğunluk).") from None
        except (OSError, http.client.HTTPException) as e:
            raise SaglayiciHatasi(
                f"Gemini'ye bağlanılamadı, internet bağlantını denetle ({self._temiz(getattr(e, 'reason', None) or e)}).") from None

    # --- hatalar ---
    def _temiz(self, metin: Any) -> str:
        """Google bazı hatalarda anahtarı geri yazar ("Consumer 'api_key:...'"): mesaja girmesin."""
        metin = " ".join(str(metin).split()).replace(self._anahtar, "***")
        return re.sub(r"AIza[\w-]+", "***", metin)[:300]

    def _hata(self, kod: int, cevap: Any) -> SaglayiciHatasi:
        if isinstance(cevap, list):
            cevap = cevap[0] if cevap else None
        h = cevap.get("error") if isinstance(cevap, dict) else None
        h = h if isinstance(h, dict) else {}
        kod = kod or (h["code"] if isinstance(h.get("code"), int) else 0)
        durum, mesaj = str(h.get("status") or ""), self._temiz(h.get("message") or "")
        ayrintilar = json.dumps(h.get("details") or [])

        if kod == 429 or durum == "RESOURCE_EXHAUSTED":
            gunluk = "günlük " if "PerDay" in ayrintilar else ""
            bekle = re.search(r'"retryDelay": "(\d+)', ayrintilar)
            return LimitHatasi(f"Gemini {gunluk}kotası/limiti doldu (429)."
                               + (f" {bekle[1]} sn sonra yeniden denenebilir." if bekle and not gunluk else "")
                               + " Bekle ya da başka bir model seç (modeller.sohbet / modeller.hafiza).")
        if kod == 401 or durum == "UNAUTHENTICATED" or (
                kod in (400, 403) and ("API_KEY" in ayrintilar or "api key" in mesaj.lower())):
            return YapilandirmaHatasi("Gemini anahtarı geçersiz, süresi dolmuş ya da engellenmiş. Google AI Studio'dan "
                                      "anahtarı denetle, ortam değişkenini düzelt ve Tavren'i yeniden aç.")
        if kod == 403:
            return YapilandirmaHatasi(f"Gemini bu anahtara izin vermedi (403). {mesaj}".strip())
        if kod == 404:
            return YapilandirmaHatasi(f"Gemini'de {self.model} adlı model bulunamadı (404). Model adını denetle.")
        if kod >= 500:
            return SaglayiciHatasi(f"Gemini şu an yoğun ya da arızalı ({kod}). Biraz sonra tekrar dene.")
        return SaglayiciHatasi(f"Gemini isteği kabul etmedi ({kod or durum or 'bilinmeyen hata'}). {mesaj}".strip())
