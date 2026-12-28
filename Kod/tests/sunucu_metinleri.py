"""Sunucunun kullanıcı için yazdığı ve panelde görünen metinler: diller/sunucu_<dil>.js'in anahtarları.

Çoğu koddan toplanır: ayar şeması, mod tanımları, sağlayıcı açıklamaları ve hata sınıflarına verilen metinler. Kalanı
(durum sözcükleri, özetler) SABIT listesindedir; test, her birinin kaynakta durduğunu denetler.
Kapının yönetim panelinin kendi katalogları vardır (kapi/diller/): yonetim_tumu().
Dışarıda kalanlar: modele giden araç sonuçları, terminal komutları, tepsi, Telegram ve günlükler.
"""

import ast
import re
import tomllib
from functools import cache
from pathlib import Path

ASISTAN = Path(__file__).resolve().parents[1] / "tavren"

_HATA_DOSYALARI = (
    *(f"cekirdek/{a}.py" for a in ("ayarlar", "gorevler", "kisilik", "orkestrator", "sifirlama", "skiller")),
    *(f"hafiza/{a}.py" for a in ("arama", "bakim", "etiketler", "olgular", "sikistirma")),
    *(f"istemciler/panel/{a}.py" for a in ("api", "bildirim", "dosyalar", "erisim", "http", "mod_yurutucu", "telefon")),
    *(f"modlar/{a}.py" for a in ("__init__", "ekleme", "yukleme")),
    *(f"modlar/{a}/araclar.py" for a in ("ajanlar", "ingilizce", "masa_oyunlari", "takvim", "yapilacaklar")),
    "saglayicilar/*.py", "ses/duyma.py", "ses/konusma.py",
)
# Bu işlev ve alanlardaki cümleler de ekrana çıkar (sağlayıcı seçici, uyarılar, kurulum aşamaları).
_ALANLAR = {
    "saglayicilar/*.py": ("etiket", "aciklama", "uyarilar", "katalog", "MODELLER", "_ANAHTAR_GEREK"),
    "cekirdek/tokenler.py": ("onbellek_sagligi",), "cekirdek/skiller.py": ("boyut_uyarisi",),
    "istemciler/panel/telefon.py": ("kur", "_kur", "durum"), "istemciler/panel/bildirim.py": ("eksik",),
    "ses/duyma.py": ("eksik",), "ses/konusma.py": ("eksik",),
    "cekirdek/kisilik.py": ("ALANLAR",),
    "modlar/masa_oyunlari/araclar.py": ("TURLER", "_SATRANC_KURALLARI", "_MARSEILLE_KURALLARI"),
    "modlar/ajanlar/araclar.py": ("gizlilik",),
}
_ATLA = re.compile(r"^(Bearer |Attempt |message=)|^(Claude|OpenAI) API$")

SABIT = """
beyaz siyah rastgele mat pat pes
low medium high serbest onay kapali hepsi cihaz eski yeni pzt paz cmt
plan duzenle otomatik
tense article preposition spelling agreement punctuation other
tercih karar tarih kisi gorev bilgi
surum mesgul kisitlama kasa bolumler olgular arama saglayici model surec açık kapalı sürüyor çalışıyor
ad hitap dil resmiyet mizah itiraz sicaklik emoji uslup
Erişim Kasa Durum
""".split() + [
    # durum tablosu (alt çizgiler boşluk olarak gelir)
    "asistan adi", "asistan foto", "arsivdeki mesaj", "sohbet modeli", "bekleyen gorev", "hafiza isi", "hafiza hatasi",
    "onbellek uyarisi", "model uyarisi", "surecteki mesaj", "baslatma sayisi", "baglam token", "son api yeniden deneme",
    "{0} (özet bekleyen {1}, özetli {2}, katlanmış {3})",
    # kişilik alan adları
    "kullanici adi", "ozel hitap", "mizah tarzi", "cevap uzunlugu", "serbest metin",
    # masa oyunları, İngilizce, ajanlar
    "word choice", "word order", "anlaşmalı beraberlik", "yetersiz materyal", "üç kez tekrar", "50 hamle kuralı",
    "{0} {1} denemede geçerli bir hamle veremedi.", "{0} {1} denemede geçerli bir cevap veremedi.",
    "Modele ulaşılamadı: {0}", "Beklenmeyen hata: {0}",
    "Model hata veriyor, opencode yeniden deniyor: {0}", "Model hata veriyor, gemini yeniden deniyor: {0}",
    # görev tekrarları
    "bir kez", "her gün", "hafta içi her gün", "her hafta", "her ay", "her {0} saatte bir", "her {0} dakikada bir",
    # hafıza bakımı
    "{0} birleştirme, {1} arşiv", "{0} birleştirme, {1} arşiv, {2} kalıcılık önerisi",
    "{0} birleştirme, {1} arşiv, {2} kalıcılık kaldırma",
    # telefon bildirimleri ve canlı duyurular
    "Onay bekliyor", "Skill değişti", "Mod onay bekliyor", "⏰ Hatırlatma", "Bildirimler çalışıyor.",
    "{0} \"{1}\" skill'ini oluşturdu.", "{0} \"{1}\" skill'ini değiştirdi.", "{0} \"{1}\" skill'ini sildi.",
    "{0} \"{1}\" modunu yazdı; çalışması için Ayarlar → Modlar'dan kodu inceleyip onayla.",
    "Satranç", "Başlıyor…",
    # kapıdan girilen panelde isteğe kapının verdiği cevap
    "Kapı oturumu yok ya da süresi doldu.", "Kasanın paneli şu an çalışmıyor.", "Kasa paneli geçersiz cevap verdi.",
    "Hesap bir kasaya bağlı değil (yönetim panelinden bağla).", "Kapı hatası (log'a bak).",
    "Kapıdan girildiğinde bu işlem yapılmaz (çıkış ve parola kapıda).",
    "Bu hesap internetten (Tailscale Funnel) kullanılamaz; yalnızca bu bilgisayardan ya da Tailscale uygulaması açık bir "
    "cihazdan girilebilir.",
    # hesapsız kasa ve giriş bileti
    "Bu kasanın hesabı yok; yalnızca bu bilgisayardan açılır. Telefondan ya da internetten erişmek için yönetim "
    "panelinde bu kasaya bir hesap ekle.",
    "Bağlantının süresi doldu ya da kullanıldı. Paneli yönetim panelinden ya da terminalden (asistan panel ac) yeniden aç.",
    "Bu panel yalnızca yönetim panelindeki \"Aç\" ile ya da terminalden (asistan panel ac) açılır.",
    # model seçici
    "Yedek model yok", "Sohbet modeliyle aynı", "Durum okunamadı: {0}", "Bağlantıya bakılıyor…",
    # canlı akış
    "Ana model hata verdi, yedek kullanılıyor: {0}",
    # onay soruları
    "Dosyaya yazma: {0} ({1} karakter)", "Dosyaya ekleme: {0} ({1} karakter)",
    "Dosyaya ekleme ('{0}' altına): {1} ({2} karakter)", "Komut çalıştırma ({0})", "Mod yazma: {0} — {1}",
    "Skill yazma: {0} — {1}", "Yeni Excel dosyası: {0}", "Excel'e hücre yazma ({0}): {1}",
    "Excel'e satır ekleme: {0}", "Excel'e sayfa ekleme ('{0}'): {1}", "Yeni Word belgesi: {0}",
    "Word'de metin değiştirme: {0}", "Word'e ekleme ({0}): {1}", "Ajan başlat ({0}, izin: {1}): {2}",
    # yapılacaklar
    "'{0}' silindi.", "'{0}' silindi; {1} kart '{2}' kategorisine taşındı.", "'{0}' artık '{1}'.",
    "'{0}' kategorisi eklendi.",
]


YONETIM_SABIT = [
    "Bu bilgisayar ve kendi Tailscale cihazların.", "Yalnızca bu bilgisayar.", "Zaten çalışıyor; ikinci kopya açılmadı.", "Başlatıldı.",
    "Bu panelin dışında açılmış (ör. cmd penceresi). Durdurulabilir; yeniden başlatınca penceresiz açılır.",
    "Port {0} başka bir programda: {1}. Ona dokunulmaz; portu değiştir ya da o programı kapat.",
    "Süreç çalışıyor, port henüz dinlenmiyor.", "Bu panelin dışında açılmış.", "Durduruldu ({0} süreç).", "Zaten kapalıydı.",
    "Durduruldu ({0} süreç). Port hâlâ meşgul.", "Zaten kapalıydı. Port hâlâ meşgul.",
    "Durduruldu ({0} süreç). Port {1} başka bir programda, ona dokunulmadı.",
    "Zaten kapalıydı. Port {0} başka bir programda, ona dokunulmadı.",
    "Beklenmedik biçimde kapandı. Son günlük satırlarına bak.",
    "Beklenmedik biçimde kapandı (çıkış kodu {0}). Son günlük satırlarına bak.",
]


def _doldur(dugum) -> list[str]:
    """Metin sabiti, f-metin (boşluklar {0}, {1}), koşullu ya da toplanan metin."""
    if isinstance(dugum, ast.Constant):
        return [dugum.value] if isinstance(dugum.value, str) else []
    if isinstance(dugum, ast.JoinedStr):
        parcalar, sayi = [], 0
        for p in dugum.values:
            if isinstance(p, ast.Constant):
                parcalar.append(p.value)
            else:
                parcalar.append(f"{{{sayi}}}")
                sayi += 1
        return ["".join(parcalar)]
    if isinstance(dugum, ast.IfExp):
        return _doldur(dugum.body) + _doldur(dugum.orelse)
    if isinstance(dugum, ast.BinOp) and isinstance(dugum.op, ast.Add):
        return [sol + re.sub(r"\{(\d+)\}", lambda m: f"{{{int(m[1]) + len(re.findall(r'{[0-9]+}', sol))}}}", sag)
                for sol in _doldur(dugum.left) or ["{0}"] for sag in _doldur(dugum.right) or ["{0}"]]
    return []


def _cumle(metin: str) -> bool:
    return bool(re.search(r"[a-zçğıöşü]{2}", metin)) and " " in metin.strip() and not _ATLA.search(metin)


@cache
def _agac(yol: Path) -> ast.Module:
    return ast.parse(yol.read_text(encoding="utf-8"))


def _hatalar(yol: Path) -> list[str]:
    bulunan = []
    for d in ast.walk(_agac(yol)):
        if isinstance(d, ast.Call):
            ad = getattr(d.func, "id", getattr(d.func, "attr", ""))
            if ad.endswith(("Hatasi", "Hata")) or ad == "ValueError":
                bulunan += [m for a in d.args for m in _doldur(a) if _cumle(m)]
    return bulunan


def _alandaki(yol: Path, adlar: tuple[str, ...]) -> list[str]:
    bulunan = []
    for d in ast.walk(_agac(yol)):
        hedef = d.targets[0] if isinstance(d, ast.Assign) else getattr(d, "target", None)
        if (getattr(d, "name", None) or getattr(hedef, "id", None)) not in adlar:
            continue
        belge = ast.get_docstring(d, clean=False) if isinstance(d, (ast.FunctionDef, ast.AsyncFunctionDef)) else None
        icteki: set[int] = set()  # birleşik metnin parçaları ayrıca sayılmasın
        for n in ast.walk(d):
            if isinstance(n, (ast.JoinedStr, ast.BinOp)) and id(n) not in icteki:
                icteki |= {id(x) for x in ast.walk(n) if x is not n}
            if id(n) not in icteki or isinstance(n, ast.expr) and id(n) not in icteki:
                bulunan += [m for m in _doldur(n) if m != belge and _cumle(m)] if isinstance(
                    n, (ast.Constant, ast.JoinedStr, ast.BinOp)) else []
    return bulunan


def yonetim_tumu() -> list[str]:
    """Kapının yönetim panelinde görünen sunucu metinleri."""
    from tavren.cekirdek import kisitlama
    from tavren.kapi import ayarlar, yonetim

    metinler = [a.aciklama for a in ayarlar.KAPI_SEMA.values()] + list(kisitlama.ACIKLAMALAR.values())
    metinler += yonetim.SABIT_KURALLAR + YONETIM_SABIT
    for yol in ("cekirdek/kisitlama.py", *(f"kapi/{a}.py" for a in ("ayarlar", "baslatici", "hesaplar", "kasa_yonetimi",
                                                                    "surecler", "uzak", "yonetim"))):
        metinler += _hatalar(ASISTAN / yol)
    return list(dict.fromkeys(metinler))


def tumu() -> list[str]:
    """Çevrilecek sunucu metinleri, kaynaktaki sırayla ve tekrarsız."""
    from tavren.cekirdek import ayarlar

    metinler = []
    for a in ayarlar.SEMA.values():
        if not a.anahtar.startswith("mod_"):
            metinler += [a.sekme, a.aciklama]
    for yol in sorted(ASISTAN.glob("modlar/*/mod.toml")):
        mod = tomllib.loads(yol.read_text(encoding="utf-8"))
        metinler += [mod["baslik"], mod["aciklama"], mod.get("sekme", {}).get("baslik") or mod["baslik"]]
        metinler += [a["aciklama"] for a in mod.get("ayar", [])]
    metinler += SABIT
    for kalip, adlar in _ALANLAR.items():
        for yol in sorted(ASISTAN.glob(kalip)):
            metinler += _alandaki(yol, adlar)
    for kalip in _HATA_DOSYALARI:
        for yol in sorted(ASISTAN.glob(kalip)):
            metinler += _hatalar(yol)
    return list(dict.fromkeys(metinler))


def kaynak_metni() -> str:
    """Bütün Python kaynağı; SABIT'in hâlâ kullanıldığını denetlemek için."""
    return "\n".join(y.read_text(encoding="utf-8") for y in sorted(ASISTAN.rglob("*.py")))
