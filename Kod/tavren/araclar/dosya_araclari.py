"""Dosya araçları: listele, oku, ara, yaz — yalnızca izinli klasörlerde.

Klasör politikası:
- Okuma: kasanın `Alan/` (kullanıcının; İkinci Beyin dahil) ve `Asistan_Alani/` klasörleri +
  `dosyalar.okuma_klasorleri` + `dosyalar.yazma_klasorleri`.
- Yazma: yalnızca `Asistan_Alani/` + `dosyalar.yazma_klasorleri`. `Alan/` kullanıcınındır,
  kullanıcı açıkça eklemedikçe yazılmaz.
- Kasanın `Sistem/` (veritabanı, erişim) ve `Ayarlar/` klasörlerine hiçbir zaman dokunulmaz:
  Asistan kendi ayarlarını/izinlerini değiştiremez.
- `Asistan_Alani/Skiller/` okunur ama yazılmaz: skill'ler yalnızca `skill_yaz` ile (yedek + kayıt, v0.10).
- Var olan bir dosyanın üzerine Asistan_Alani dışında yazılırsa önce `Sistem/Yedekler/dosyalar/`e kopyalanır.
- `gorsel_oku` (v0.15.2): okuma izni olan bir görseli (png/jpg/gif/webp) modele resim olarak verir; sohbete eklenen
  görseller de yalnızca yol olarak gider, asistan gerekirse buna bakar.
- Yalnızca metin dosyaları; PDF/Word/Excel ve ikili dosyalar okunmaz (belge türüne göre ilgili modun aracı söylenir).
"""

from __future__ import annotations

import os
import shutil
from datetime import datetime
from pathlib import Path

from tavren.cekirdek.kasa import ASISTAN_ALANI, ESKI_ASISTAN_ALANI
from tavren.araclar.kayit import TOPLU, AracBaglami, AracHatasi, AracTanimi, GorselSonuc
from tavren.depolama.metin import normallestir

AZAMI_OKUMA_KARAKTER = 60_000
AZAMI_YAZMA_KARAKTER = 1_000_000
AZAMI_ARAMA_DOSYA_BOYUTU = 2 * 1024 * 1024
AZAMI_TARANAN_DOSYA = 10_000
AZAMI_ARAMA_SONUCU = 40
METIN_UZANTILARI = {".md", ".markdown", ".txt", ".csv", ".tsv", ".json", ".yaml", ".yml", ".toml", ".ini",
                    ".cfg", ".log", ".py", ".js", ".ts", ".html", ".css", ".xml", ".sql", ".sh", ".ps1",
                    ".bat", ".c", ".cpp", ".h", ".hpp", ".cs", ".java", ".rs", ".go", ".srt", ".tex", ".org", ""}
ATLANAN_KLASORLER = {"node_modules", "__pycache__", ".git", ".venv", "venv", ".obsidian", ".trash"}


def _klasorler(ayar: str) -> list[Path]:
    return [Path(os.path.expanduser(p.strip())).resolve() for p in ayar.split(";") if p.strip()]


class Politika:
    def __init__(self, b: AracBaglami):
        a = b.ayarlar()
        k = b.kasa
        yazma_ek = _klasorler(a.al("dosyalar.yazma_klasorleri"))
        self.kasa_kok = k.kok.resolve()
        self.asistan_kok = k.asistan_alani.resolve()
        self.yazma = [k.asistan_alani.resolve(), *yazma_ek]
        from tavren.cekirdek import kisitlama
        alan = [k.alan.resolve()] if kisitlama.yukle(k.kok).alan_okuma else []
        self.okuma = [*alan, k.asistan_alani.resolve(), *_klasorler(a.al("dosyalar.okuma_klasorleri")), *yazma_ek]
        self.yasak = [k.sistem.resolve(), k.ayarlar.resolve(), kisitlama.dosya(k.kok).resolve()]
        from tavren.cekirdek import skiller
        self.skiller = skiller.klasor(k).resolve()  # okunur ama dosya_yaz ile yazılmaz (yedek + kayıt atlanmasın)
        self.yedek = k.yedekler / "dosyalar"

    def coz(self, yol: str | None, yazma: bool = False) -> Path:
        if not yol or not str(yol).strip():
            raise AracHatasi("Yol boş.")
        p = Path(os.path.expanduser(str(yol).strip()))
        if not p.is_absolute() and p.parts and p.parts[0] in (ASISTAN_ALANI, ESKI_ASISTAN_ALANI):
            # İki ad da diskteki gerçek klasöre: eski özetlerde/notlarda v0.11 öncesi ad geçebilir, göç
            # yapılamamış kasada da klasör hâlâ eski adda durur (v0.14.3: "izin yok" hatası buradandı).
            p = self.asistan_kok.joinpath(*p.parts[1:])
        elif not p.is_absolute():
            p = self.kasa_kok / p  # göreli yollar kasaya göre: "Alan/...", "Asistan_Alani/..."
        p = p.resolve()
        if any(p == y or p.is_relative_to(y) for y in self.yasak):
            raise AracHatasi("Bu klasöre (Asistan'nın sistem/ayar klasörü) erişim yok.")
        if yazma and (p == self.skiller or p.is_relative_to(self.skiller)):
            raise AracHatasi("Skill dosyaları dosya_yaz ile değiştirilmez; skill_yaz aracını kullan "
                             "(eski hâl yedeklenir ve kullanıcıya görünür).")
        kokler = self.yazma if yazma else self.okuma
        if not any(p == k or p.is_relative_to(k) for k in kokler):
            ne = "yazma" if yazma else "okuma"
            raise AracHatasi(f"Bu yol için {ne} yetkim yok: {p}. İzinli klasörler: "
                             + ", ".join(str(k) for k in kokler)
                             + ". Kullanıcı Ayarlar → Araçlar'dan klasör ekleyebilir.")
        return p

    def gorunen(self, p: Path) -> str:
        return str(p.relative_to(self.kasa_kok)) if p.is_relative_to(self.kasa_kok) else str(p)


# uzantı -> (mime, dosya imzası kontrolü)
GORSEL_TURLERI = {
    ".png": ("image/png", lambda b: b.startswith(b"\x89PNG\r\n\x1a\n")),
    ".jpg": ("image/jpeg", lambda b: b.startswith(b"\xff\xd8\xff")),
    ".jpeg": ("image/jpeg", lambda b: b.startswith(b"\xff\xd8\xff")),
    ".gif": ("image/gif", lambda b: b[:6] in (b"GIF87a", b"GIF89a")),
    ".webp": ("image/webp", lambda b: b[:4] == b"RIFF" and b[8:12] == b"WEBP"),
}


def _gorsel_oku(b: AracBaglami, g: dict) -> GorselSonuc:
    pol = Politika(b)
    p = pol.coz(g.get("yol"))
    if not p.is_file():
        raise AracHatasi(f"Dosya yok: {pol.gorunen(p)}")
    tur = GORSEL_TURLERI.get(p.suffix.lower())
    if tur is None:
        raise AracHatasi(f"Görsel değil ya da desteklenmiyor ({p.suffix or 'uzantısız'}); png, jpg, gif, webp okunur.")
    azami = b.ayarlar().al("dosyalar.gorsel_azami_mb") * 1024 * 1024
    boyut = p.stat().st_size
    if boyut > azami:
        raise AracHatasi(f"Görsel çok büyük ({boyut / 1048576:.1f} MB, en fazla {azami // 1048576} MB). "
                         "Kullanıcıdan küçültüp yeniden göndermesini iste.")
    veri = p.read_bytes()
    if not tur[1](veri[:16]):
        raise AracHatasi("Dosyanın içeriği uzantısıyla uyuşmuyor; görsel olarak açılamadı.")
    return GorselSonuc(f"{pol.gorunen(p)} · {tur[0]} · {boyut / 1024:.0f} KB (görsel aşağıda)", ((tur[0], veri),))


# v0.23: ikili belgeler dosya_oku ile okunmaz; hangi modun aracıyla okunacağını söyle.
BELGE_ARACLARI = {
    ".pdf": "PDF okuyamıyorum (dosya_oku ile); pdf_oku / pdf_ara kullan (PDF modu, Ayarlar → Modlar).",
    ".docx": "Word belgesi dosya_oku ile okunmaz; word_oku / word_ara kullan (Word modu, Ayarlar → Modlar).",
    ".xlsx": "Excel dosyası dosya_oku ile okunmaz; excel_sayfalar / excel_oku kullan (Excel modu, Ayarlar → Modlar).",
    ".xlsm": "Excel dosyası dosya_oku ile okunmaz; excel_sayfalar / excel_oku kullan (Excel modu, Ayarlar → Modlar).",
    ".doc": "Eski Word biçimi (.doc) okunmaz; kullanıcı .docx olarak kaydedip Word moduyla okutabilir.",
    ".xls": "Eski Excel biçimi (.xls) okunmaz; kullanıcı .xlsx olarak kaydedip Excel moduyla okutabilir.",
}


def _metin_mi(p: Path) -> bool:
    if (ipucu := BELGE_ARACLARI.get(p.suffix.lower())) is not None:
        raise AracHatasi(ipucu)
    try:
        with p.open("rb") as f:
            return b"\x00" not in f.read(4096)
    except OSError as e:
        raise AracHatasi(f"Okunamadı: {e}") from e


# ------------------------------------------------------------------ araçlar
def _listele(b: AracBaglami, g: dict) -> str:
    pol = Politika(b)
    if not g.get("yol"):
        satirlar = ["Okuyabildiğin klasörler:"] + [f"- {pol.gorunen(k)}" for k in pol.okuma]
        satirlar += ["Yazabildiğin klasörler:"] + [f"- {pol.gorunen(k)}" for k in pol.yazma]
        return "\n".join(satirlar)
    p = pol.coz(g["yol"])
    if not p.is_dir():
        raise AracHatasi(f"Klasör değil ya da yok: {pol.gorunen(p)}")
    ogeler = sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))
    satirlar = [f"{pol.gorunen(p)} ({len(ogeler)} öğe)"]
    for x in ogeler[:300]:
        if x.is_dir():
            satirlar.append(f"[klasör] {x.name}/")
        else:
            st = x.stat()
            satirlar.append(f"{x.name}  ({st.st_size} bayt, {datetime.fromtimestamp(st.st_mtime):%Y-%m-%d %H:%M})")
    if len(ogeler) > 300:
        satirlar.append(f"... ve {len(ogeler) - 300} öğe daha")
    return "\n".join(satirlar)


def _oku(b: AracBaglami, g: dict) -> str:
    pol = Politika(b)
    p = pol.coz(g.get("yol"))
    if not p.is_file():
        raise AracHatasi(f"Dosya yok: {pol.gorunen(p)}")
    if p.suffix.lower() in GORSEL_TURLERI:
        raise AracHatasi("Bu bir görsel; gorsel_oku ile bak.")
    if not _metin_mi(p):
        raise AracHatasi("Bu bir metin dosyası değil; okuyamıyorum.")
    satirlar = p.read_text(encoding="utf-8", errors="replace").splitlines()
    bas = max(1, int(g.get("baslangic") or 1))
    secilen, toplam = [], 0
    son = bas - 1
    for i in range(bas - 1, len(satirlar)):
        toplam += len(satirlar[i]) + 1
        if secilen and toplam > AZAMI_OKUMA_KARAKTER:
            break
        secilen.append(satirlar[i])
        son = i + 1
    ust = f"{pol.gorunen(p)} · satır {bas}-{son} / {len(satirlar)}"
    if son < len(satirlar):
        ust += f" (devamı için baslangic={son + 1})"
    return ust + "\n\n" + "\n".join(secilen)


def _ara(b: AracBaglami, g: dict) -> str:
    pol = Politika(b)
    aranan = normallestir(str(g.get("metin") or "")).strip()
    if len(aranan) < 2:
        raise AracHatasi("Aranacak metin en az 2 harf olmalı.")
    kokler = [pol.coz(g["klasor"])] if g.get("klasor") else pol.okuma
    sonuclar: list[str] = []
    taranan = 0
    for kok in kokler:
        if not kok.is_dir():
            continue
        for klasor, alt, dosyalar in os.walk(kok):
            alt[:] = [d for d in alt if d not in ATLANAN_KLASORLER and not d.startswith(".")]
            if any(Path(klasor).resolve().is_relative_to(y) for y in pol.yasak):
                alt[:] = []
                continue
            for ad in dosyalar:
                p = Path(klasor) / ad
                if p.suffix.lower() not in METIN_UZANTILARI:
                    continue
                taranan += 1
                if taranan > AZAMI_TARANAN_DOSYA:
                    sonuclar.append(f"(tarama {AZAMI_TARANAN_DOSYA} dosyada durdu; klasörü daralt)")
                    return _ara_sonucu(aranan, sonuclar)
                try:
                    if p.stat().st_size > AZAMI_ARAMA_DOSYA_BOYUTU:
                        continue
                    if aranan in normallestir(p.name):
                        sonuclar.append(f"{pol.gorunen(p)}: (dosya adı)")
                    for no, satir in enumerate(p.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                        if aranan in normallestir(satir):
                            sonuclar.append(f"{pol.gorunen(p)}:{no}: {satir.strip()[:200]}")
                            if len(sonuclar) >= AZAMI_ARAMA_SONUCU:
                                return _ara_sonucu(aranan, sonuclar, kesildi=True)
                except OSError:
                    continue
    return _ara_sonucu(aranan, sonuclar)


def _ara_sonucu(aranan: str, sonuclar: list[str], kesildi: bool = False) -> str:
    if not sonuclar:
        return f"'{aranan}' hiçbir dosyada bulunamadı."
    return "\n".join(sonuclar) + (f"\n(ilk {AZAMI_ARAMA_SONUCU} sonuç; aramayı daralt)" if kesildi else "")


def _baslik_seviyesi(satir: str) -> int:
    s = satir.lstrip()
    n = len(s) - len(s.lstrip("#"))
    return n if 0 < n <= 6 and (len(s) == n or s[n] == " ") else 0


def baslik_altina_ekle(metin: str, baslik: str, icerik: str) -> tuple[str, bool]:
    """v0.18.1: `icerik`i Markdown `baslik`ının bölümünün sonuna (aynı ya da üst seviyedeki sonraki başlıktan
    önce) ekler. Başlık '#'li ya da '#'siz, büyük/küçük harf ve sondaki ':' farkı gözetmeden eşleşir. Başlık yoksa
    dosyanın sonuna başlıkla birlikte eklenir. (yeni metin, başlık bulundu mu)"""
    def anahtar(s: str) -> str:
        return s.strip().lstrip("#").strip().rstrip(":").strip().casefold()

    aranan = anahtar(baslik)
    satirlar = metin.split("\n")
    bas = next((i for i, s in enumerate(satirlar) if _baslik_seviyesi(s) and anahtar(s) == aranan), None)
    parca = icerik.strip("\n")
    if bas is None:
        on = "#" * (_baslik_seviyesi(baslik) or 1) + " " + baslik.strip().lstrip("#").strip()
        govde = metin.rstrip("\n")
        return (govde + "\n\n" if govde else "") + on + "\n" + parca + "\n", False
    seviye = _baslik_seviyesi(satirlar[bas])
    son = next((i for i in range(bas + 1, len(satirlar))
                if (sv := _baslik_seviyesi(satirlar[i])) and sv <= seviye), len(satirlar))
    ekle_yeri = son
    while ekle_yeri > bas + 1 and not satirlar[ekle_yeri - 1].strip():
        ekle_yeri -= 1  # bölüm sonundaki boş satırların önüne
    yeni = satirlar[:ekle_yeri] + parca.split("\n") + satirlar[ekle_yeri:]
    if son < len(satirlar) and ekle_yeri == son:  # sonraki başlığa yapışmasın
        yeni.insert(ekle_yeri + len(parca.split("\n")), "")
    return "\n".join(yeni), True


def _yaz(b: AracBaglami, g: dict) -> str:
    pol = Politika(b)
    p = pol.coz(g.get("yol"), yazma=True)
    icerik = str(g.get("icerik") or "")
    mod = g.get("mod") or "yaz"
    if mod not in ("yaz", "ekle", "baslik"):
        raise AracHatasi("mod 'yaz', 'ekle' ya da 'baslik' olmalı.")
    ekler: list[tuple[str, str]] = []
    if mod == "baslik":
        ham = g.get("ekler") or [{"baslik": g.get("baslik"), "icerik": icerik}]
        ekler = [(str(e.get("baslik") or "").strip(), str(e.get("icerik") or "")) for e in ham if isinstance(e, dict)]
        if not ekler or any(not bs or not ic.strip() for bs, ic in ekler):
            raise AracHatasi("'baslik' modunda başlığı ve içeriği ver: baslik + icerik ya da ekler "
                             "[{baslik, icerik}] (ör. '# Ne Yaptım:').")
        icerik = "\n".join(ic for _, ic in ekler)
    if len(icerik) > AZAMI_YAZMA_KARAKTER:
        raise AracHatasi("İçerik çok büyük.")
    if p.is_dir():
        raise AracHatasi("Bu bir klasör.")
    yedek = ""
    if p.exists() and mod in ("yaz", "baslik") and not p.is_relative_to(pol.yazma[0]):
        pol.yedek.mkdir(parents=True, exist_ok=True)
        damga, sira = f"{b.saat().astimezone():%Y%m%d_%H%M%S}", 1
        hedef = pol.yedek / f"{damga}_{p.name}"
        while hedef.exists():  # aynı saniyede aynı adlı ikinci yedek (toplu yazma) öncekini ezmesin
            hedef, sira = pol.yedek / f"{damga}_{sira}_{p.name}", sira + 1
        shutil.copy2(p, hedef)
        yedek = f" (eski hâli yedeklendi: {hedef})"
    p.parent.mkdir(parents=True, exist_ok=True)
    if mod == "baslik":
        metin = p.read_text(encoding="utf-8") if p.exists() else ""
        yerler = []
        for bs, ic in ekler:
            metin, bulundu = baslik_altina_ekle(metin, bs, ic)
            yerler.append(f"'{bs}' altına" if bulundu else f"'{bs}' yoktu, sona başlıkla")
        with p.open("w", encoding="utf-8", newline="\n") as f:
            f.write(metin)
        return f"Eklendi ({', '.join(yerler)}): {pol.gorunen(p)} ({len(icerik)} karakter){yedek}"
    with p.open("a" if mod == "ekle" else "w", encoding="utf-8", newline="\n") as f:
        f.write(icerik)
    return f"{'Eklendi' if mod == 'ekle' else 'Yazıldı'}: {pol.gorunen(p)} ({len(icerik)} karakter){yedek}"


def _yaz_ozet(g: dict) -> tuple[str, str]:
    icerik = str(g.get("icerik") or "")
    tur = {"ekle": "ekleme", "baslik": f"ekleme ('{g.get('baslik')}' altına)"}.get(g.get("mod"), "yazma")
    return (f"Dosyaya {tur}: {g.get('yol')} ({len(icerik)} karakter)",
            icerik[:1500] + ("\n…" if len(icerik) > 1500 else ""))


ARACLAR: tuple[AracTanimi, ...] = (
    AracTanimi(
        "dosya_listele",
        "Klasördeki dosyaları listeler; yol boşsa izinli klasörleri. Göreli yollar kasaya göre: Alan (kullanıcının), Asistan_Alani (senin).",
        {"type": "object", "properties": {"yol": {"type": "string"}}},
        _listele, "dosya", "izinler.dosya_oku", gunlukle=True),
    AracTanimi(
        "dosya_oku",
        "Metin dosyası okur (md, txt, kod). PDF/Word/Excel ve ikili dosya okunmaz. Uzun dosyada baslangic satırı ver.",
        {"type": "object", "properties": {"yol": {"type": "string"}, "baslangic": {"type": "integer", "description": "varsayılan 1"},
                                          "toplu": TOPLU}, "required": ["yol"]},
        _oku, "dosya", "izinler.dosya_oku", gunlukle=True),
    AracTanimi(
        "gorsel_oku",
        "Görseli (png, jpg, gif, webp) sana resim olarak gösterir. Yalnızca soru görselle ilgiliyse aç; aynı görseli tekrar açma (bağlamda yer kaplar).",
        {"type": "object", "properties": {"yol": {"type": "string", "description": "ör. 'Alan/Sohbet_Ekleri/foto.jpg'"},
                                          "toplu": TOPLU}, "required": ["yol"]},
        _gorsel_oku, "dosya", "izinler.dosya_oku", gunlukle=True),
    AracTanimi(
        "dosyada_ara",
        "İzinli klasörlerdeki metin dosyalarında kelime arar (harf duyarsız); sonra dosya_oku.",
        {"type": "object", "properties": {"metin": {"type": "string"}, "klasor": {"type": "string", "description": "isteğe bağlı"},
                                          "toplu": TOPLU}, "required": ["metin"]},
        _ara, "dosya", "izinler.dosya_oku", gunlukle=True),
    AracTanimi(
        "dosya_yaz",
        "Metin dosyası yazar, sonuna ya da bir başlığın altına ekler; yalnızca yazma izinli klasörlerde (varsayılan Asistan_Alani). Asistan_Alani dışında değişen dosyanın eski hâli kendiliğinden yedeklenir.",
        {"type": "object", "properties": {
            "yol": {"type": "string", "description": "ör. 'Asistan_Alani/Notlar/fikirler.md'"},
            "icerik": {"type": "string"},
            "mod": {"type": "string", "enum": ["yaz", "ekle", "baslik"],
                    "description": "yaz = üzerine, ekle = sonuna, baslik = başlığın bölümünün sonuna"},
            "baslik": {"type": "string", "description": "baslik modunda, ör. '# Ne Yaptım:'"},
            "ekler": {"type": "array", "description": "baslik modunda birkaç başlığa tek çağrıda (icerik boş kalabilir)",
                      "items": {"type": "object", "properties": {"baslik": {"type": "string"}, "icerik": {"type": "string"}}}},
            "toplu": TOPLU},
         "required": ["yol", "icerik"]},
        _yaz, "dosya", "izinler.dosya_yaz", ozetle=_yaz_ozet, gunlukle=True),
)
