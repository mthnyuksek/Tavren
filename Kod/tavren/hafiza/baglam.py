"""Katmanlı bağlam: modele giden hafıza (Mimari §6.2).

    [ kişilik ]                      kisilik.sistem_promptu
    [ bildiklerin (olgular/profil) ] olgu bütçesi kadar, kalıcılar önce (v0.18: geçiciler önem+kullanım puanıyla)
    [ uzun vadeli özet ]             katlanmış eski bölümler
    [ son bölüm özetleri ]           katlanmamış özetli bölümler, özet bütçesi kadar en yeniden (v0.18)
    [ not ]                          prompta girmeyen eski özet/olgu varsa: hafıza araçlarıyla bak
    [ ham son mesajlar ]             token bütçesi kadar, birebir (sistem promptunda değil, mesaj olarak)

Hafıza kısmı sistem promptuna eklenir. Bilinçli olarak yalnızca arka plan işi bitince değişir
(bir bölüm özetlenince/katlanınca); her mesajda değişseydi kalıcı Claude süreci her turda
yeniden başlardı.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from tavren.hafiza.arsiv import tahmini_token
from tavren.hafiza.bolumler import Bolum, Bolumler
from tavren.hafiza.etiketler import Etiketler
from tavren.hafiza.olgular import Olgu, Olgular

if TYPE_CHECKING:
    from tavren.cekirdek.ayarlar import Ayarlar

_AYLAR = ("Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran",
          "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık")


def tarih_metni(iso: str, saatli: bool = True) -> str:
    """ISO-UTC zamanı yerel saatle Türkçe yazar: '17 Kasım 2026, 14:03'."""
    an = datetime.fromisoformat(iso).astimezone()
    gun = f"{an.day} {_AYLAR[an.month - 1]} {an.year}"
    return f"{gun}, {an:%H:%M}" if saatli else gun


def aralik_metni(bolum: Bolum) -> str:
    bas, son = datetime.fromisoformat(bolum.baslangic).astimezone(), datetime.fromisoformat(bolum.bitis).astimezone()
    if bas.date() == son.date():
        return f"{tarih_metni(bolum.baslangic)}–{son:%H:%M}"
    return f"{tarih_metni(bolum.baslangic)} – {tarih_metni(bolum.bitis)}"


def olgu_satiri(o: Olgu) -> str:
    return f"- {o.metin}"


def _olgu_tokeni(o: Olgu) -> int:
    return tahmini_token(o.metin) + 2


def _gecici_puani(o: Olgu) -> tuple:
    """Geçici olguların sırası: önem (bakım modeli, yoksa 3) + kullanım (en fazla 5) yüksek olan, eşitse yeni olan."""
    return ((o.onem or 3) + min(o.kullanim, 5), o.id)


def secili_olgular(olgular: Olgular, butce: int, simdi: datetime | None = None, gecici_gun: int = 0) -> list[Olgu]:
    """Prompta girecek olgular (v0.18): önce kalıcılar (yeniden eskiye), sonra geçiciler puana göre; bütçe dolunca
    durur. `gecici_gun` > 0 ise bu kadar günden eski geçici olgu prompta girmez (aktif kalır, aramada bulunur;
    bakım onu arşive alana kadar)."""
    aktif = olgular.aktifler()
    kalicilar = [o for o in aktif if o.kalici]
    geciciler = [o for o in aktif if not o.kalici]
    if gecici_gun > 0 and simdi is not None:
        sinir = simdi - timedelta(days=gecici_gun)
        geciciler = [o for o in geciciler if datetime.fromisoformat(o.zaman) >= sinir]
    geciciler.sort(key=_gecici_puani, reverse=True)
    secilen, toplam = [], 0
    for o in kalicilar + geciciler:
        t = _olgu_tokeni(o)
        if toplam + t > butce:
            if o.kalici:
                continue  # uzun bir kalıcı sığmadıysa kısa olanlar yine girebilir
            break
        secilen.append(o)
        toplam += t
    return secilen


def secili_ozetler(bolumler: Bolumler, butce: int) -> list[Bolum]:
    """Katlanmamış özetli bölümlerden en yeniden eskiye bütçeye sığanlar; dönüş eskiden yeniye."""
    secilen, toplam = [], 0
    for b in reversed(bolumler.ozetliler()):
        t = tahmini_token(b.ozet or "") + 20  # başlık + etiket satırı
        if toplam + t > butce:
            break
        secilen.append(b)
        toplam += t
    return list(reversed(secilen))


@dataclass(frozen=True)
class HafizaSecimi:
    olgular: list[Olgu]
    aktif_olgu: int
    ozetler: list[Bolum]
    ozetli_bolum: int
    disarida_bolum: int          # prompta girmeyen konuşma bölümü (özetli ama bütçe dışı + katlanmış)
    arsiv_olgu: int


def secim(bolumler: Bolumler, olgular: Olgular, ayarlar: "Ayarlar", simdi: datetime | None = None) -> HafizaSecimi:
    secilen = secili_olgular(olgular, ayarlar.al("hafiza.olgu_token_butcesi"), simdi,
                             ayarlar.al("hafiza.gecici_olgu_gun"))
    ozetliler = bolumler.ozetliler()
    ozetler = secili_ozetler(bolumler, ayarlar.al("hafiza.ozet_token_butcesi"))
    sayilar = bolumler.sayilar()
    return HafizaSecimi(secilen, olgular.sayi(), ozetler, len(ozetliler),
                        len(ozetliler) - len(ozetler) + sayilar.get("katlandi", 0),
                        olgular.sayi("arsiv") + olgular.sayi("birlesti"))


def hafiza_metni(bolumler: Bolumler, olgular: Olgular, ayarlar: "Ayarlar", kullanici_adi: str,
                 etiketler: "Etiketler | None" = None, simdi: datetime | None = None) -> str:
    """Sistem promptunun sonuna eklenecek hafıza bölümü. Hafıza boşsa boş metin."""
    return hafiza_parcalari(bolumler, olgular, ayarlar, kullanici_adi, etiketler, simdi)[0]


def hafiza_parcalari(bolumler: Bolumler, olgular: Olgular, ayarlar: "Ayarlar", kullanici_adi: str,
                     etiketler: "Etiketler | None" = None,
                     simdi: datetime | None = None) -> tuple[str, HafizaSecimi, dict[str, int]]:
    """(metin, seçim, parça başına tahmini token: olgular / uzun_ozet / ozetler / not)."""
    s = secim(bolumler, olgular, ayarlar, simdi)
    parcalar: dict[str, str] = {}

    if s.olgular:
        parcalar["olgular"] = (f"## {kullanici_adi[:1].upper() + kullanici_adi[1:]} hakkında bildiklerin\n"
                               + "\n".join(olgu_satiri(o) for o in s.olgular))

    uzun = bolumler.uzun_ozet()
    if uzun is not None:
        parcalar["uzun_ozet"] = "## Eski konuşmalarınızın genel özeti\n" + uzun.icerik.strip()

    if s.ozetler:
        satirlar = ["## Son konuşmalarınızın özetleri (eskiden yeniye)"]
        for b in s.ozetler:
            etiket = ""
            if etiketler is not None:
                adlar = [e.gorunen for e in etiketler.bolumun(b.id)]
                etiket = f" · {', '.join(adlar)}" if adlar else ""
            satirlar.append(f"### [Bölüm {b.id}] {aralik_metni(b)}{etiket}\n{(b.ozet or '').strip()}")
        parcalar["ozetler"] = "\n\n".join(satirlar)

    eksik = []
    if s.disarida_bolum:
        eksik.append(f"{s.disarida_bolum} eski konuşmanın ayrı özeti")
    if s.aktif_olgu > len(s.olgular) or s.arsiv_olgu:
        eksik.append("eski/arşivlenmiş olgular")
    if eksik:
        parcalar["not"] = ("(Burada yok: " + ", ".join(eksik) + ". Gerekince hafıza araçlarınla (arama, konuşma "
                           "listesi, bölüm okuma) bak; tahmin etme.)")

    tokenler = {ad: tahmini_token(m) for ad, m in parcalar.items()}
    return "\n\n".join(parcalar.values()), s, tokenler


def hafiza_durumu(bolumler: Bolumler, olgular: Olgular, ayarlar: "Ayarlar", kullanici_adi: str,
                  etiketler: "Etiketler | None" = None, simdi: datetime | None = None) -> dict:
    """Panel/CLI için: prompta giren olgu ve özet sayısı, tahmini token, bütçeler."""
    metin, s, t = hafiza_parcalari(bolumler, olgular, ayarlar, kullanici_adi, etiketler, simdi)
    return {
        "olgu": {"giren": len(s.olgular), "aktif": s.aktif_olgu, "arsiv": s.arsiv_olgu,
                 "token": t.get("olgular", 0), "butce": ayarlar.al("hafiza.olgu_token_butcesi")},
        "ozet": {"giren": len(s.ozetler), "ozetli": s.ozetli_bolum, "disarida": s.disarida_bolum,
                 "token": t.get("ozetler", 0), "butce": ayarlar.al("hafiza.ozet_token_butcesi")},
        "uzun_ozet_token": t.get("uzun_ozet", 0),
        "toplam_token": tahmini_token(metin),
    }
