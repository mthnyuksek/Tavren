"""Görev araçları (v0.9): Asistan hatırlatma ve zamanlanmış görev kurar, listeler, iptal eder.

Kayıt veritabanına yazılır; çalıştıran `asistan panel` sürecindeki zamanlayıcıdır (cekirdek/zamanlayici.py).
"""

from __future__ import annotations

from datetime import timedelta

from tavren.araclar.kayit import TOPLU, AracBaglami, AracHatasi, AracTanimi
from tavren.cekirdek.gorevler import GorevHatasi, Gorevler, insan_zamani, ozet_satiri, zaman_coz


def _kur(b: AracBaglami, g: dict) -> str:
    simdi = b.saat()
    if g.get("dakika_sonra") not in (None, ""):
        try:
            dk = float(g["dakika_sonra"])
        except (TypeError, ValueError):
            raise AracHatasi("'dakika_sonra' sayı olmalı.") from None
        if dk <= 0:
            raise AracHatasi("'dakika_sonra' 0'dan büyük olmalı.")
        zaman = (simdi + timedelta(minutes=dk)).astimezone().replace(tzinfo=None, microsecond=0)
    elif g.get("zaman"):
        zaman = zaman_coz(str(g["zaman"]))
    else:
        raise AracHatasi("'zaman' ya da 'dakika_sonra' gerekli.")
    try:
        gorev = Gorevler(b.arama.db).ekle(str(g.get("tur") or "hatirlatma"), str(g.get("metin") or ""), zaman,
                                          simdi, str(g.get("tekrar") or ""), "asistan", _evet(g.get("telegram"), True))
    except GorevHatasi as e:
        raise AracHatasi(str(e)) from e
    return f"Kuruldu: {ozet_satiri(gorev)}\nİlk çalışma: {insan_zamani(gorev.zaman)}."


def _evet(deger, varsayilan: bool) -> bool:
    if deger is None or deger == "":
        return varsayilan
    if isinstance(deger, str):
        return deger.strip().lower() not in ("false", "0", "hayir", "hayır", "no")
    return bool(deger)


def _telegram_atla(b: AracBaglami, g: dict) -> str:
    if b.kopru is None:
        raise AracHatasi("Asistan'nın ana sürecine bağlı değilim; bu ayar şu an yapılamaz.")
    try:
        cevap = b.kopru({"tur": "teslim", "telegram": False, "neden": str(g.get("neden") or "")[:200]})
    except (OSError, ValueError) as e:
        raise AracHatasi(f"Asistan'nın ana sürecine ulaşılamadı ({e}).") from e
    if not cevap.get("tamam"):
        raise AracHatasi(str(cevap.get("neden") or "yapılamadı"))
    return str(cevap.get("neden"))


def _listele(b: AracBaglami, g: dict) -> str:
    bekleyen = Gorevler(b.arama.db).bekleyenler()
    if not bekleyen:
        return "Bekleyen hatırlatma ya da görev yok."
    return "Bekleyenler (zaman sırasıyla):\n" + "\n".join(ozet_satiri(x) for x in bekleyen)


def _iptal(b: AracBaglami, g: dict) -> str:
    try:
        kimlik = int(g.get("no"))
    except (TypeError, ValueError):
        raise AracHatasi("'no' bir görev numarası olmalı (gorevleri_listele ile bak).") from None
    gorevler = Gorevler(b.arama.db)
    gorev = gorevler.al(kimlik)
    if gorev is None or not gorevler.iptal(kimlik):
        raise AracHatasi(f"#{kimlik} numaralı bekleyen bir görev yok.")
    return f"İptal edildi: {ozet_satiri(gorev)}"


ARACLAR = (
    AracTanimi(
        "gorev_kur",
        "Hatırlatma ya da zamanlanmış görev kurar. hatirlatma: zamanı gelince metin AYNEN senin mesajın olarak gider; ona söyleyeceğin cümleyi yaz ('Su içme vakti.'; 'Kullanıcıya hatırlat' değil). gorev: metin o an sana talimat olur, araçlarla yaparsın, cevabın gider; bağlamı hatırlamayacakmış gibi açık yaz. Basit hatırlatmaya gorev kullanma. Zamanı son mesajın damgasına göre hesapla, göreli istekte dakika_sonra. Belirsizse sor; kurunca zamanı söyle.",
        {"type": "object", "properties": {
            "tur": {"type": "string", "enum": ["hatirlatma", "gorev"], "description": "varsayılan hatirlatma"},
            "metin": {"type": "string", "description": "hatirlatma: kullanıcıya aynen giden cümle; gorev: kendine talimat"},
            "zaman": {"type": "string", "description": "yerel 'YYYY-AA-GG SS:DD'"},
            "dakika_sonra": {"type": "number", "description": "zaman yerine"},
            "tekrar": {"type": "string", "description": "boş = bir kez; gunluk, haftaici, haftalik, haftalik:pzt,car (pzt sal car per cum cmt paz), aylik, aralik:<dk> (en az 5)"},
            "telegram": {"type": "boolean", "description": "varsayılan true; önemsiz/sık işte false"},
            "toplu": TOPLU,
        }, "required": ["metin"]},
        _kur, "gorev", izin_ayari="izinler.gorev", gunlukle=True,
    ),
    AracTanimi(
        "telegram_atla",
        "YALNIZCA 'zamanlanmış görev' ya da 'uyandırma' talimatını yaparken: bu sonuç Telegram'a gitmesin (söylenecek önemli bir şey yok, gece vb.). Sohbette yine görünür.",
        {"type": "object", "properties": {"neden": {"type": "string", "description": "kısa"}}},
        _telegram_atla, "gorev", izin_ayari="izinler.gorev", gunlukle=True,
    ),
    AracTanimi(
        "gorevleri_listele",
        "Bekleyen hatırlatma ve zamanlanmış görevleri numaralarıyla listeler.",
        {"type": "object", "properties": {}},
        _listele, "gorev", izin_ayari="izinler.gorev",
    ),
    AracTanimi(
        "gorev_iptal",
        "Bekleyen hatırlatma/görevi numarasıyla iptal eder (tekrarlıysa hepsi). Numara için gorevleri_listele; değiştirmek = iptal + yeni.",
        {"type": "object", "properties": {"no": {"type": "integer"}},
         "required": ["no"]},
        _iptal, "gorev", izin_ayari="izinler.gorev", gunlukle=True,
    ),
)
