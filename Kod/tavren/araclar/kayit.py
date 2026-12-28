"""Araç kaydı: Asistan'nın tüm araçları burada toplanır.

Araç tanımı modelden bağımsızdır (ad, açıklama, JSON şema, çalıştırıcı). Claude CLI'ya MCP
sunucusu (`mcp_sunucu.py`) üzerinden verilir; ileride OpenAI uyumlu modellere doğrudan.

İzinler (v0.6): `izin_ayari` olan araçlar her çağrıda o ayara bakar — serbest / onay / kapalı.
Denetim `calistir_denetimli` içinde, aracı çalıştıran tarafta yapılır (modele güvenilmez).
Onay gerekiyorsa `AracBaglami.onay_iste` kullanıcıya sorar (bkz. cekirdek/onay.py).
Yerleşik araçlar (`yerlesik`): sağlayıcının kendi aracı (ör. Claude'un web araması); burada
yalnızca adı, açıklaması ve izin ayarı durur, çalıştırma sağlayıcıdadır.

Toplu çağrı: şemasında `"toplu": TOPLU` alanı olan araç tek çağrıda birden fazla iş yapar. Her öğe
aracın kendi alanlarıdır, `toplu` dışındaki alanlar hepsine ortaktır. Döngü burada: her öğe tekli çağrıyla aynı izin,
onay, işlem günlüğü ve yedek yolundan geçer; aracın kendi kodu değişmez.

Yeni araç: ilgili modülde `AracTanimi` ekle (ya da yeni modül açıp `tumu()`ya ekle) ve
`varsayilanlar/yetenekler.toml`'u güncelle. Arka arkaya birkaç kez çağrılması doğalsa (okuma, ekleme, işaretleme)
şemaya `"toplu": TOPLU` koy; silme, oturum kapatma, cihaz açma gibi geri alınamaz işlere koyma.
"""

from __future__ import annotations

import json
import logging
import os
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

from tavren.hafiza.arsiv import Saat, simdi_utc

log = logging.getLogger("tavren.araclar")

# Toplu çağrı alanı. Mod kodu bunu içe aktarmak yerine aynısını elle de yazabilir.
TOPLU = {"type": "array", "items": {"type": "object"}}
GORSEL_KARAKTER = 3000  # toplu sonucun çıktı sınırında bir görselin kabaca karşılığı

if TYPE_CHECKING:
    from pathlib import Path

    from tavren.cekirdek.ayarlar import Ayarlar
    from tavren.cekirdek.kasa import Kasa
    from tavren.hafiza.arama import Arama

OnayIsteyici = Callable[[str, str, str], "tuple[bool, str]"]  # (araç, özet, ayrıntı) -> (onay, neden)


def _onay_yok(arac: str, ozet: str, ayrinti: str) -> tuple[bool, str]:
    return False, "onay verecek bir arayüz bağlı değil"


@dataclass
class AracBaglami:
    """Araçların çalışırken eriştiği şeyler."""
    kasa: "Kasa"
    arama: "Arama"
    saat: Saat = simdi_utc
    onay_iste: OnayIsteyici = _onay_yok
    kopru: Callable[[dict], dict] | None = None  # ana Asistan sürecine istek (ör. ses gönder); yoksa None
    kaynak: str = "asistan"                      # v0.17: aracı kim çalıştırıyor: asistan / kullanici (mod sekmesi)
    # v0.19 uyandırma: panel sürecinde doğrudan (metin, telegram, kaynak[, sessiz=True]) -> sonuç metni; yoksa köprüden.
    uyandirici: Callable[..., str] | None = None
    mod: str | None = None                       # v0.19: modun arka plan işlevi çalışıyorsa mod adı
    # v0.29, yalnızca panel sürecinde (sekme aracı, arka plan işlevi); MCP'de None. İstemci
    # istemciler/panel/mod_yurutucu.py: asistan_sor(metin, sistem_eki, ...) ana sohbete yazmayan ayrı oturum,
    # hafiza_sor(sistem, metin), program_notu(satir), arka_planda(anahtar, fn(baglam)) -> bool, suruyor(anahtar).
    yurutucu: Any = None
    toplu_sira: int = 0                          # toplu çağrının kaçıncı öğesi (1'den); tekli çağrıda 0

    def ayarlar(self) -> "Ayarlar":
        """Her çağrıda taze: kullanıcı izinleri değiştirince hemen geçerli olsun."""
        from tavren.cekirdek.ayarlar import Ayarlar
        return Ayarlar(self.kasa)

    def uyandir(self, metin: str, telegram: bool = False, sessiz: bool = False) -> str:
        """Asistana talimat bırakır: zamanlanmış görev gibi hemen (sıra gelince) yapar; cevap sohbete/panele,
        `telegram=True` ise Telegram'a da gider. Yalnızca panel açıkken. Sınır aşılırsa ya da kabul edilmezse
        `AracHatasi`. Dönen metin: kabul bilgisi.

        v0.20 `sessiz=True`: asistan ayrı bir oturumda uyanır, araçlarını kullanır; talimat da cevap da sohbete
        girmez, Telegram'a gitmez (telegram=True açıkça istenmedikçe). İz işlem günlüğünde ('sessiz_is'); dönen
        metinde iş kimliği olur ("iş: s3"), sekme `v.isBekle(...)` ile bitişini bekleyebilir."""
        kaynak = f"mod:{self.mod}" if self.mod else f"{self.kaynak}:arac"
        if self.uyandirici is not None:
            if sessiz:
                return self.uyandirici(str(metin), bool(telegram), kaynak, sessiz=True)
            return self.uyandirici(str(metin), bool(telegram), kaynak)
        if self.kopru is None:
            raise AracHatasi("Uyandırma yalnızca panel (asistan panel) açıkken çalışır.")
        istek = {"tur": "uyandir", "metin": str(metin), "telegram": bool(telegram), "kaynak": kaynak}
        if sessiz:
            istek["sessiz"] = True
        try:
            cevap = self.kopru(istek)
        except (OSError, ValueError) as e:
            raise AracHatasi(f"Uyandırma iletilemedi ({e}).") from e
        if not cevap.get("tamam"):
            raise AracHatasi(str(cevap.get("neden") or "Uyandırma kabul edilmedi."))
        return str(cevap.get("neden") or "Uyandırma kuyruğa alındı.")

    # --- v0.20: mod sekmesinden yüklenen dosyalar (Sistem/Mod_Verisi/<mod>/yuklemeler/)
    def yuklenenler(self) -> list[dict]:
        """Bu modun yüklenen dosyaları: [{"yol": "yuklemeler/...", "boyut": bayt}, ...]."""
        from tavren.modlar import yukleme
        return yukleme.listele(self.veri_klasoru())

    def yuklenen_oku(self, yol: str, azami_karakter: int = 20_000) -> str:
        """Yüklenen dosyanın içeriği metin olarak (modele döndürmek için). .zip ise içindeki metin dosyaları;
        ikili dosyada 'okunamaz' notu. Yol `v.yukle`nin döndürdüğü göreli yol."""
        from tavren.modlar import yukleme
        try:
            return yukleme.oku(self.veri_klasoru(), yol, azami_karakter)
        except yukleme.YuklemeHatasi as e:
            raise AracHatasi(str(e)) from e

    def yuklenen_gorsel(self, yol: str) -> "GorselSonuc":
        """Yüklenen görseli (png/jpg/gif/webp) modele görsel olarak döndürür: aracın sonucu olarak `return` et."""
        from tavren.araclar.dosya_araclari import GORSEL_TURLERI
        from tavren.modlar import yukleme
        try:
            p = yukleme.coz(self.veri_klasoru(), yol)
        except yukleme.YuklemeHatasi as e:
            raise AracHatasi(str(e)) from e
        tur = GORSEL_TURLERI.get(p.suffix.lower())
        veri = p.read_bytes()
        if tur is None or not tur[1](veri[:16]):
            raise AracHatasi("Bu dosya desteklenen bir görsel değil (png, jpg, gif, webp).")
        return GorselSonuc(f"{p.name} · {tur[0]} · {len(veri) / 1024:.0f} KB (görsel aşağıda)", ((tur[0], veri),))

    def veri_klasoru(self) -> "Path":
        """Modun kalıcı durum klasörü (ör. 'bugün uyardım mı'): <kasa>/Sistem/Mod_Verisi/<mod>/. Arka plan işlevinde
        ve mod araçlarında (mod adı biliniyorsa) kullanılır; onay özetine girmez."""
        if not self.mod:
            raise AracHatasi("veri_klasoru yalnızca bir modun içinden (arka plan işlevi) kullanılabilir.")
        klasor = self.kasa.sistem / "Mod_Verisi" / self.mod
        klasor.mkdir(parents=True, exist_ok=True)
        return klasor


@dataclass(frozen=True)
class GorselSonuc:
    """Metnin yanında görsel de döndüren araç sonucu (v0.15.2, `gorsel_oku`). MCP'de `image` içeriği olur;
    günlüğe ve metin bekleyen yerlere yalnızca `metin` gider."""
    metin: str
    gorseller: tuple[tuple[str, bytes], ...]  # (mime türü, ham bayt)

    def __str__(self) -> str:
        return self.metin


class AracHatasi(ValueError):
    """Modelin göreceği, kullanıcı/izin kaynaklı hata (yol izinli değil, onay verilmedi...)."""


@dataclass(frozen=True)
class AracTanimi:
    ad: str
    aciklama: str
    sema: dict[str, Any]
    calistir: Callable[[AracBaglami, dict[str, Any]], str] | None
    grup: str                                   # hafiza / skill / sistem / dosya / komut / web / ses / gorev / mod / ic
    izin_ayari: str | None = None               # "izinler.komut" gibi; yoksa her zaman serbest
    ozetle: Callable[[dict[str, Any]], tuple[str, str]] | None = None  # onay sorusu: (özet, ayrıntı)
    yerlesik: str | None = None                 # sağlayıcının kendi aracı (ör. "WebSearch")
    gunlukle: bool = False                      # işlem günlüğüne yazılsın mı
    mod: str | None = None                      # bir moddan geliyorsa mod adı (tavren/modlar; açık + kurulu değilse verilmez)

    @property
    def kisa_aciklama(self) -> str:
        return self.aciklama.split(". ")[0].rstrip(".") + "."

    @property
    def toplu_destekli(self) -> bool:
        alan = (self.sema.get("properties") or {}).get("toplu")
        return isinstance(alan, dict) and alan.get("type") == "array" and (alan.get("items") or {}).get("type") == "object"

    @property
    def model_semasi(self) -> dict[str, Any]:
        """Modele giden şema: toplu araçta `required` düşer (alanlar öğelerde gelebilir; öğe başına burada
        denetlenir)."""
        if not self.toplu_destekli:
            return self.sema
        return {a: d for a, d in self.sema.items() if a != "required"}


def tumu() -> tuple[AracTanimi, ...]:
    from tavren.araclar import (dosya_araclari, gorev_araclari, hafiza_araclari, komut_araclari, mod_araclari,
                               ses_araclari, sistem_araclari, skill_araclari, web_araclari)
    from tavren import modlar
    return (hafiza_araclari.ARACLAR + skill_araclari.ARACLAR + dosya_araclari.ARACLAR + web_araclari.ARACLAR
            + komut_araclari.ARACLAR + ses_araclari.ARACLAR + gorev_araclari.ARACLAR + sistem_araclari.ARACLAR + mod_araclari.ARACLAR
            + modlar.tum_araclar())


def bul(ad: str) -> AracTanimi | None:
    """Mod anlık görüntüsü açıkken sözlükten (klasörler yeniden taranmaz); aynı ad iki kez varsa ilki."""
    from tavren import modlar
    if (g := modlar.etkin_goruntu()) is None:
        return next((t for t in tumu() if t.ad == ad), None)
    if g.arac_sozlugu is None:
        g.arac_sozlugu = {t.ad: t for t in reversed(tumu())}
    return g.arac_sozlugu.get(ad)


def gruptakiler(grup: str) -> tuple[str, ...]:
    return tuple(t.ad for t in tumu() if t.grup == grup)


def izin_seviyesi(arac: AracTanimi, ayarlar: "Ayarlar") -> str:
    return ayarlar.al(arac.izin_ayari) if arac.izin_ayari else "serbest"


def calistir_denetimli(arac: AracTanimi, baglam: AracBaglami, girdi: dict[str, Any]) -> tuple["str | GorselSonuc", bool]:
    """İzni denetler, gerekirse onay ister, çalıştırır, günlüğe yazar. (sonuç, hata_mi) döndürür; sonuç metin ya da
    `GorselSonuc`. Toplu araçta `girdi["toplu"]` doluysa her öğe ayrı ayrı bu yoldan geçer."""
    if arac.toplu_destekli and "toplu" in girdi:
        ortak = {a: d for a, d in girdi.items() if a != "toplu"}
        if girdi["toplu"] not in (None, []):
            return _toplu_calistir(arac, baglam, ortak, girdi["toplu"])
        girdi = ortak
    return _tek_calistir(arac, baglam, girdi)


def _toplu_calistir(arac: AracTanimi, baglam: AracBaglami, ortak: dict[str, Any],
                    liste: Any) -> tuple["str | GorselSonuc", bool]:
    """Öğeleri sırayla çalıştırır; biri hata verse de ötekiler sürer. hata_mi yalnızca hiçbiri olmadıysa True."""
    a = baglam.ayarlar()
    azami, sure, kalan = (a.al(f"araclar.toplu_{x}") for x in ("azami", "sure", "azami_cikti"))
    if not isinstance(liste, list):
        return "Hata: 'toplu' bir liste olmalı: [{alanlar}, ...]. Hiçbir işlem yapılmadı.", True
    if len(liste) > azami:
        return f"Hata: tek çağrıda en fazla {azami} işlem ({len(liste)} verildi). Hiçbir işlem yapılmadı; böl.", True
    n, baslangic, tamam = len(liste), time.monotonic(), 0
    parcalar: list[str] = []
    gorseller: list[tuple[str, bytes]] = []
    for i, oge in enumerate(liste, 1):
        if kalan <= 0 or time.monotonic() - baslangic > sure:
            neden = "çıktı" if kalan <= 0 else "süre"
            parcalar.append(f"[{i}-{n}/{n}] YAPILMADI: toplu {neden} sınırı doldu; bunları ayrı çağrıyla yap.")
            break
        sonuc, hata = _oge_calistir(arac, baglam, ortak, oge, i, n)
        metin = str(sonuc)
        if len(metin) > kalan:
            metin = metin[:kalan] + "\n… (toplu çıktı sınırı: kısaltıldı; bu işi tek başına çağır)"
        kalan -= len(str(sonuc))
        if isinstance(sonuc, GorselSonuc):
            gorseller += sonuc.gorseller
            kalan -= GORSEL_KARAKTER * len(sonuc.gorseller)
        tamam += not hata
        parcalar.append(f"[{i}/{n}] {'HATA' if hata else 'tamam'}\n{metin}")
    metin = "\n\n".join([f"Toplu: {n} işlemden {tamam} tamam, {n - tamam} olmadı.", *parcalar])
    return (GorselSonuc(metin, tuple(gorseller)) if gorseller else metin), tamam == 0


def _oge_calistir(arac: AracTanimi, baglam: AracBaglami, ortak: dict[str, Any], oge: Any, i: int,
                  n: int) -> tuple["str | GorselSonuc", bool]:
    if not isinstance(oge, dict) or "toplu" in oge:
        return "Hata: her öğe aracın alanlarını taşıyan bir nesne olmalı.", True
    girdi = {**ortak, **oge}
    if eksik := [x for x in arac.sema.get("required") or () if x not in girdi]:
        return f"Hata: eksik alan: {', '.join(eksik)}.", True
    sor = baglam.onay_iste  # onay sorusunda kaçıncı iş olduğu görünsün
    b = replace(baglam, toplu_sira=i, onay_iste=lambda ad, ozet, ayrinti: sor(ad, f"({i}/{n}) {ozet}", ayrinti))
    try:
        return _tek_calistir(arac, b, girdi)
    except Exception as e:  # tek öğe bütün sonuçları yutmasın
        log.exception("Toplu araç öğesi: %s", arac.ad)
        _gunluk(arac, b, girdi, f"Beklenmeyen hata: {e}", "hata", time.monotonic())
        return f"Beklenmeyen hata: {e}", True


def _tek_calistir(arac: AracTanimi, baglam: AracBaglami, girdi: dict[str, Any]) -> tuple["str | GorselSonuc", bool]:
    if arac.calistir is None:
        return f"{arac.ad} bu sağlayıcının yerleşik aracı; burada çalıştırılamaz.", True
    if arac.mod and baglam.mod != arac.mod:  # v0.19: mod aracı kendi adıyla (veri_klasoru, uyandırma kaynağı)
        baglam = replace(baglam, mod=arac.mod)
    seviye = izin_seviyesi(arac, baglam.ayarlar())
    durum = "serbest"
    baslangic = time.monotonic()
    if seviye == "kapali":
        metin = f"Bu araç ({arac.ad}) kullanıcı tarafından kapatılmış; yetkim yok."
        _gunluk(arac, baglam, girdi, metin, "kapali", baslangic)
        return metin, True
    if seviye == "onay":
        ozet, ayrinti = arac.ozetle(girdi) if arac.ozetle else (arac.ad, json.dumps(girdi, ensure_ascii=False))
        onay, neden = baglam.onay_iste(arac.ad, ozet, ayrinti)
        if not onay:
            metin = f"Kullanıcı onay vermedi ({neden}). İşlem yapılmadı."
            _gunluk(arac, baglam, girdi, metin, "reddedildi", baslangic)
            return metin, True
        durum = "onaylandi"
    try:
        metin = arac.calistir(baglam, girdi)
        hata = False
    except (AracHatasi, ValueError, TypeError, KeyError, OSError) as e:
        metin, hata, durum = f"Hata: {e}", True, "hata"
    _gunluk(arac, baglam, girdi, str(metin), durum, baslangic)
    return metin, hata


def _gunluk(arac: AracTanimi, baglam: AracBaglami, girdi: dict, sonuc: str, durum: str, baslangic: float) -> None:
    if not arac.gunlukle and durum == "serbest":
        return
    from tavren.araclar import islem_gunlugu
    from tavren.hafiza.arsiv import tahmini_token
    try:
        # Sonucun tamamı modele gider (günlükte kısaltılmış hâli durur): bağlama eklediği yaklaşık token.
        islem_gunlugu.ekle(baglam.arama.db, baglam.saat(), arac.ad, girdi, sonuc, durum,
                           int((time.monotonic() - baslangic) * 1000), tahmini_token(sonuc or "") if sonuc else None)
    except Exception:  # günlük yazılamadı diye araç sonucu kaybolmasın
        pass
