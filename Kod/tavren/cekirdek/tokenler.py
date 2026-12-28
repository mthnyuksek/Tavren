"""Token kullanımı (v0.10.2): her cevabın ve arka plan hafıza işinin harcadığı token.

Kaynak sağlayıcının kendi bildirdiği sayılar (`Bitti.kullanim` = turun toplamı, `Bitti.adimlar` = tur içindeki
her model çağrısı). Girdi üçe ayrılır: yeni girdi, önbellekten okunan (ucuz) ve önbelleğe yazılan. Araç
çalıştırmalarının kendisi token harcamaz; sonucu bir sonraki model çağrısının girdisine eklenir. Bu yüzden
işlem günlüğünde araç sonucunun tahmini boyutu tutulur (`islemler.tahmini_token`), cevabın adım dökümünde de
hangi araçtan sonra girdinin ne kadar büyüdüğü görünür.

Panel (İşlemler) ve Asistan'nın `token_kullanimi` aracı aynı özeti kullanır.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from tavren.hafiza.arsiv import zaman_metni
from tavren.saglayicilar.temel import Adim, Kullanim


@dataclass(frozen=True)
class Kayit:
    id: int
    zaman: str
    tur: str
    ayrinti: str | None
    mesaj_id: int | None
    kanal: str | None
    model: str | None
    girdi: int
    cikti: int
    onbellek_okuma: int
    onbellek_yazma: int
    dusunme: int
    adimlar: list[dict] = field(default_factory=list)
    maliyet_usd: float | None = None

    @property
    def toplam_girdi(self) -> int:
        return self.girdi + self.onbellek_okuma + self.onbellek_yazma

    @property
    def onbellek_orani(self) -> float:
        return self.onbellek_okuma / self.toplam_girdi if self.toplam_girdi else 0.0

    def sozluk(self) -> dict:
        return {"id": self.id, "zaman": self.zaman, "tur": self.tur, "ayrinti": self.ayrinti,
                "mesaj_id": self.mesaj_id, "kanal": self.kanal, "model": self.model, "girdi": self.girdi,
                "cikti": self.cikti, "onbellek_okuma": self.onbellek_okuma, "onbellek_yazma": self.onbellek_yazma,
                "dusunme": self.dusunme, "toplam_girdi": self.toplam_girdi,
                "onbellek_orani": round(self.onbellek_orani, 4), "adimlar": self.adimlar,
                "maliyet_usd": self.maliyet_usd}


_SUTUNLAR = ("id, zaman, tur, ayrinti, mesaj_id, kanal, model, girdi, cikti, onbellek_okuma, onbellek_yazma, "
             "dusunme, adimlar, maliyet_usd")


def _kayit(s) -> Kayit:
    s = list(s)
    s[12] = json.loads(s[12] or "[]")
    return Kayit(*s)


def _adim(a: Adim) -> dict:
    k = a.kullanim
    return {"girdi": k.girdi, "cikti": k.cikti, "onbellek_okuma": k.onbellek_okuma,
            "onbellek_yazma": k.onbellek_yazma, "araclar": list(a.araclar)}


def kaydet(db: sqlite3.Connection, zaman: datetime, tur: str, model: str | None, kullanim: Kullanim,
           adimlar: tuple[Adim, ...] = (), mesaj_id: int | None = None, kanal: str | None = None,
           ayrinti: str | None = None, maliyet_usd: float | None = None) -> int | None:
    """Sağlayıcı hiç sayı vermediyse (ör. kullanım bildirmeyen yerel sunucu) kayıt açılmaz."""
    if not (kullanim.toplam_girdi or kullanim.cikti):
        return None
    imlec = db.execute(
        f"INSERT INTO token_kullanimi ({_SUTUNLAR.split(', ', 1)[1]}) VALUES ({', '.join('?' * 13)})",
        (zaman_metni(zaman), tur, ayrinti, mesaj_id, kanal, model, kullanim.girdi, kullanim.cikti,
         kullanim.onbellek_okuma, kullanim.onbellek_yazma, kullanim.dusunme,
         json.dumps([_adim(a) for a in adimlar]) if adimlar else None, maliyet_usd))
    db.commit()
    return imlec.lastrowid


def liste(db: sqlite3.Connection, adet: int = 100, tur: str | None = None) -> list[Kayit]:
    kosul, arg = ("WHERE tur = ?", (tur,)) if tur else ("", ())
    return [_kayit(s) for s in db.execute(
        f"SELECT {_SUTUNLAR} FROM token_kullanimi {kosul} ORDER BY id DESC LIMIT ?", (*arg, adet))]


def mesajin(db: sqlite3.Connection, mesaj_id: int) -> Kayit | None:
    s = db.execute(f"SELECT {_SUTUNLAR} FROM token_kullanimi WHERE mesaj_id = ?", (mesaj_id,)).fetchone()
    return _kayit(s) if s else None


# ------------------------------------------------------------------ özet
def _toplam(satirlar) -> dict:
    t = {"adet": 0, "girdi": 0, "cikti": 0, "onbellek_okuma": 0, "onbellek_yazma": 0, "dusunme": 0,
         "maliyet_usd": 0.0, "adim": 0}
    for k in satirlar:
        t["adet"] += 1
        for a in ("girdi", "cikti", "onbellek_okuma", "onbellek_yazma", "dusunme"):
            t[a] += getattr(k, a)
        t["maliyet_usd"] += k.maliyet_usd or 0.0
        t["adim"] += len(k.adimlar) or 1
    t["toplam_girdi"] = t["girdi"] + t["onbellek_okuma"] + t["onbellek_yazma"]
    t["onbellek_orani"] = round(t["onbellek_okuma"] / t["toplam_girdi"], 4) if t["toplam_girdi"] else 0.0
    t["maliyet_usd"] = round(t["maliyet_usd"], 4)
    return t


def ozet(db: sqlite3.Connection, simdi: datetime, gun: int = 7) -> dict:
    """Son `gun` günün toplamı, türe göre dağılım, en pahalı cevaplar ve en büyük araç sonuçları."""
    bas = zaman_metni(simdi - timedelta(days=gun))
    kayitlar = [_kayit(s) for s in db.execute(
        f"SELECT {_SUTUNLAR} FROM token_kullanimi WHERE zaman >= ? ORDER BY id", (bas,))]
    turler = {}
    for k in kayitlar:
        anahtar = k.tur if k.tur != "hafiza" else f"hafiza:{k.ayrinti or '?'}"
        turler.setdefault(anahtar, []).append(k)
    sohbet = [k for k in kayitlar if k.tur == "sohbet"]
    en_buyuk = sorted(sohbet, key=lambda k: k.toplam_girdi + k.cikti, reverse=True)[:5]
    araclar = [{"arac": a, "adet": n, "toplam": t or 0, "en_buyuk": m or 0} for a, n, t, m in db.execute(
        "SELECT arac, COUNT(*), SUM(tahmini_token), MAX(tahmini_token) FROM islemler "
        "WHERE zaman >= ? AND tahmini_token IS NOT NULL GROUP BY arac ORDER BY SUM(tahmini_token) DESC LIMIT 8",
        (bas,))]
    return {
        "gun": gun,
        "toplam": _toplam(kayitlar),
        "turler": {ad: _toplam(ks) for ad, ks in sorted(turler.items())},
        "sohbet_ortalama_girdi": round(sum(k.toplam_girdi for k in sohbet) / len(sohbet)) if sohbet else 0,
        "en_buyuk_cevaplar": [k.sozluk() for k in en_buyuk],
        "araclar": araclar,
    }


def _sayi(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def ozet_metni(db: sqlite3.Connection, simdi: datetime, gun: int = 7, son: int = 5) -> str:
    """Asistan'nın aracı için düz metin."""
    o = ozet(db, simdi, gun)
    t = o["toplam"]
    if not t["adet"]:
        return f"Son {gun} günde token kaydı yok."
    satirlar = [
        f"Son {gun} gün: {t['adet']} model çağrısı kaydı.",
        f"Girdi toplam {_sayi(t['toplam_girdi'])} token: önbellekten {_sayi(t['onbellek_okuma'])} "
        f"(%{t['onbellek_orani'] * 100:.0f}), önbelleğe yazılan {_sayi(t['onbellek_yazma'])}, yeni {_sayi(t['girdi'])}.",
        f"Çıktı {_sayi(t['cikti'])} token (düşünme {_sayi(t['dusunme'])}).",
    ]
    if t["maliyet_usd"]:
        satirlar.append(f"Liste fiyatı karşılığı ~${t['maliyet_usd']:.2f} (abonelikte ayrıca ödenmez; karşılaştırma için).")
    satirlar.append("Türe göre:")
    for ad, x in o["turler"].items():
        satirlar.append(f"- {ad}: {x['adet']} kez, girdi {_sayi(x['toplam_girdi'])} (önbellek %{x['onbellek_orani'] * 100:.0f}), "
                        f"çıktı {_sayi(x['cikti'])}")
    if o["sohbet_ortalama_girdi"]:
        satirlar.append(f"Sohbette cevap başına ortalama girdi: {_sayi(o['sohbet_ortalama_girdi'])} token.")
    if o["araclar"]:
        satirlar.append("Bağlama en çok ekleyen araç sonuçları (tahmini):")
        satirlar += [f"- {a['arac']}: {a['adet']} kez, toplam ~{_sayi(a['toplam'])}, en büyük ~{_sayi(a['en_buyuk'])}"
                     for a in o["araclar"]]
    kayitlar = liste(db, son, "sohbet")
    if kayitlar:
        satirlar.append(f"Son {len(kayitlar)} cevap (yeniden eskiye):")
        for k in kayitlar:
            adim = f", {len(k.adimlar)} adım" if len(k.adimlar) > 1 else ""
            from tavren.hafiza.arama import yerel_zaman
            satirlar.append(f"- {yerel_zaman(k.zaman)}: girdi {_sayi(k.toplam_girdi)} "
                            f"(önbellek %{k.onbellek_orani * 100:.0f}), çıktı {_sayi(k.cikti)}{adim}")
    return "\n".join(satirlar)


# ------------------------------------------------------------------ önbellek sağlığı (v0.17.1)
def _okuma_orani(k: Kayit) -> float:
    """Turun ilk adımı: süreç yeniden başladıysa yalnızca Claude Code'un sabit ön eki okunur, gerisi yazılır."""
    a = k.adimlar[0] if k.adimlar else None
    if a is None:
        return k.onbellek_orani
    toplam = a["girdi"] + a["onbellek_okuma"] + a["onbellek_yazma"]
    return a["onbellek_okuma"] / toplam if toplam else 0.0


def onbellek_sagligi(db: sqlite3.Connection, pencere: int, esik: float, sicak_dk: int) -> dict:
    """Son `pencere` SICAK sohbet turunun önbellek okuma oranı (v0.13.2'deki hata günlerce fark edilmemişti).

    Sıcak tur: bir önceki sohbet turundan en fazla `sicak_dk` dakika sonra gelen tur (önbellek henüz soğumamış;
    uzun aradan sonraki ilk mesajın her şeyi yeniden yazması normaldir, sayılmaz). Konuşma sürerken oran
    %80-90 olmalı; yeniden başlatma birkaç turda bir olur. `esik` 0 = uyarı kapalı. En az yarım pencere (en az 5)
    sıcak tur yoksa karar verilmez.
    """
    # v0.29: masa oyunu istekleri ana sohbetin süreci değil (her biri ayrı taze süreç); oranı bozmasın.
    kayitlar = [k for k in reversed(liste(db, max(pencere, 1) * 4, "sohbet")) if k.kanal != "oyun"]
    sicak: list[Kayit] = []
    for onceki, k in zip(kayitlar, kayitlar[1:]):
        fark = datetime.fromisoformat(k.zaman) - datetime.fromisoformat(onceki.zaman)
        if fark <= timedelta(minutes=sicak_dk):
            sicak.append(k)
    sicak = sicak[-pencere:] if pencere > 0 else []
    okuma = sum(k.onbellek_okuma for k in sicak)
    toplam = sum(k.toplam_girdi for k in sicak)
    oran = okuma / toplam if toplam else 0.0
    yeniden = sum(1 for k in sicak if _okuma_orani(k) < 0.5)
    yeterli = len(sicak) >= max(5, pencere // 2)
    uyari = bool(esik > 0 and yeterli and oran < esik)
    mesaj = None
    if uyari:
        mesaj = (f"Önbellek okuma oranı düşük: son {len(sicak)} sıcak turda %{oran * 100:.0f} (beklenen %{esik * 100:.0f}+; "
                 f"{yeniden} turda süreç baştan yazıldı). Claude süreci büyük olasılıkla her mesajda yeniden başlıyor ve "
                 "token boşa gidiyor. İşlemler sekmesine bak; hafiza.baglam_esigi / baglam_payi ayarlarını kontrol et.")
    return {"tur": len(sicak), "oran": round(oran, 4), "yeniden_baslama": yeniden, "esik": esik,
            "yeterli": yeterli, "uyari": uyari, "mesaj": mesaj}
