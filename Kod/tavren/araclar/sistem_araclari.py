"""Sistem araçları: Asistan'nın kendisiyle ilgili işler.

`eksik_bildir`: Asistan yapamadığı bir şeyle karşılaşınca (yetkisi/aracı yok) bunu kendi klasörüne,
`Asistan_Alani/Eksikler.md`'ye not eder. Kullanıcı listeyi panelde ve dosyada görür; yeni sürümde
neyin ekleneceğine buradan karar verilir. Yazdığı tek yer Asistan'nın kendi alanıdır.
`eksik_sil` (v0.15.1, kullanıcı isteği): eksik giderildiyse ya da yanlış bildirildiyse Asistan satırı kendisi
kaldırır; silinen satırlar `Sistem/Yedekler/eksikler_silinen.md`'ye eklenir (geri alınabilsin).
"""

from __future__ import annotations

import contextlib
import re
from dataclasses import dataclass
from pathlib import Path

from tavren.araclar.kayit import AracBaglami, AracTanimi

DOSYA_ADI = "Eksikler.md"
_BASLIK = ("# Eksikler\n\nAsistan'nın yapmak isteyip yetkisi ya da aracı olmadığı için yapamadığı şeyler.\n"
           "Asistan bu dosyaya kendisi yazar ve giderilenleri kendisi siler; satırı silmek kaydı kaldırır.\n\n")
_SATIR = re.compile(r"^- \[(?P<zaman>[^\]]+)\] (?P<ne>.+?)(?: — (?P<neden>.+))?$")


@dataclass(frozen=True)
class Eksik:
    zaman: str
    ne: str
    neden: str | None


def dosya(kasa) -> Path:
    return kasa.asistan_alani / DOSYA_ADI


def eksikler(kasa) -> list[Eksik]:
    yol = dosya(kasa)
    if not yol.is_file():
        return []
    sonuc = []
    for satir in yol.read_text(encoding="utf-8").splitlines():
        if (m := _SATIR.match(satir.strip())):
            sonuc.append(Eksik(m["zaman"], m["ne"], m["neden"]))
    return sonuc


def _normal(metin: str) -> str:
    from tavren.depolama.metin import normallestir
    return " ".join(normallestir(metin).split())


def sil(kasa, ara: str | None = None, tumu: bool = False, tam: Eksik | None = None,
        kim: str = "Asistan", zaman: str = "") -> list[Eksik]:
    """Eksik satırlarını siler. `tam`: tek bir kaydı (zaman + ne) birebir; `ara`: "ne" kısmında geçen metin
    (Türkçe harf/büyük-küçük farkı yok). Birden fazla eşleşir ve `tumu` değilse hiçbirini silmez, ValueError.
    Silinenler kasanın yedek klasörüne yazılır."""
    yol = dosya(kasa)
    if not yol.is_file():
        return []
    satirlar = yol.read_text(encoding="utf-8").splitlines(keepends=True)
    eslesen: list[int] = []
    for i, satir in enumerate(satirlar):
        if not (m := _SATIR.match(satir.strip())):
            continue
        e = Eksik(m["zaman"], m["ne"], m["neden"])
        if (tam is not None and (e.zaman, e.ne) == (tam.zaman, tam.ne)) or (
                tam is None and ara and _normal(ara) in _normal(e.ne)):
            eslesen.append(i)
    if len(eslesen) > 1 and not tumu and tam is None:
        adaylar = "; ".join(_SATIR.match(satirlar[i].strip())["ne"] for i in eslesen)
        raise ValueError(f"Birden fazla eksik eşleşti: {adaylar}. Daha belirgin yaz ya da tumu=true ver.")
    if not eslesen:
        return []
    silinen = [Eksik(**_SATIR.match(satirlar[i].strip()).groupdict()) for i in eslesen]
    yedek = kasa.yedekler / "eksikler_silinen.md"
    yedek.parent.mkdir(parents=True, exist_ok=True)
    with yedek.open("a", encoding="utf-8") as f:
        for i in eslesen:
            f.write(f"{satirlar[i].rstrip()}  (silen: {kim}{', ' + zaman if zaman else ''})\n")
    yol.write_text("".join(s for i, s in enumerate(satirlar) if i not in set(eslesen)), encoding="utf-8")
    return silinen


def _sil(b: AracBaglami, g: dict) -> str:
    ara = " ".join(str(g.get("ne") or "").split())
    liste = eksikler(b.kasa)
    if not ara:
        if not liste:
            return "Eksikler listesi boş."
        return "Eksikler listesi (silmek için ne'ye bunlardan birini yaz):\n" + "\n".join(
            f"- [{e.zaman}] {e.ne}" + (f" — {e.neden}" if e.neden else "") for e in liste)
    zaman = b.saat().astimezone().strftime("%Y-%m-%d %H:%M")
    silinen = sil(b.kasa, ara, bool(g.get("tumu")), zaman=zaman)
    if not silinen:
        return ("Eşleşen eksik yok. Liste: " + "; ".join(e.ne for e in liste)) if liste else "Eksikler listesi zaten boş."
    return f"Silindi ({len(silinen)}): " + "; ".join(e.ne for e in silinen)


def _bildir(b: AracBaglami, g: dict) -> str:
    ne = " ".join(str(g.get("ne") or "").split())
    neden = " ".join(str(g.get("neden") or "").split())
    if not ne:
        raise ValueError("'ne' boş olamaz")
    yol = dosya(b.kasa)
    yol.parent.mkdir(parents=True, exist_ok=True)
    if not yol.is_file():
        yol.write_text(_BASLIK, encoding="utf-8")
    zaman = b.saat().astimezone().strftime("%Y-%m-%d %H:%M")
    with yol.open("a", encoding="utf-8") as f:
        f.write(f"- [{zaman}] {ne}" + (f" — {neden}" if neden else "") + "\n")
    return "Not edildi. Kullanıcı eksikler listesinde görecek."


def _izin_iste(b: AracBaglami, g: dict) -> str:
    """Claude CLI'nın `--permission-prompt-tool`u: yerleşik bir araç (web) "onay" seviyesindeyse CLI
    kullanıcıya sormak için burayı çağırır. Cevap CLI'nın beklediği JSON metnidir."""
    import json
    import time

    from tavren.araclar import islem_gunlugu, kayit

    ad = str(g.get("tool_name") or "")
    girdi = g.get("input") if isinstance(g.get("input"), dict) else {}
    arac = next((t for t in kayit.tumu() if t.yerlesik and t.yerlesik == ad), None)
    baslangic = time.monotonic()

    def sonuc(izin: bool, mesaj: str, durum: str) -> str:
        with contextlib.suppress(Exception):
            islem_gunlugu.ekle(b.arama.db, b.saat(), arac.ad if arac else ad, girdi, mesaj, durum,
                               int((time.monotonic() - baslangic) * 1000))
        if izin:
            return json.dumps({"behavior": "allow", "updatedInput": girdi}, ensure_ascii=False)
        return json.dumps({"behavior": "deny", "message": mesaj}, ensure_ascii=False)

    if arac is None:
        return sonuc(False, f"{ad} için izin verilmiyor.", "kapali")
    seviye = kayit.izin_seviyesi(arac, b.ayarlar())
    if seviye == "serbest":
        return sonuc(True, "serbest", "yerlesik")
    if seviye == "kapali":
        return sonuc(False, "Kullanıcı bu aracı kapatmış; yetkim yok.", "kapali")
    ne = girdi.get("query") or girdi.get("url") or json.dumps(girdi, ensure_ascii=False)
    onay, neden = b.onay_iste(arac.ad, f"{arac.kisa_aciklama.rstrip('.')}: {ne}"[:300], json.dumps(girdi, ensure_ascii=False))
    if onay:
        return sonuc(True, "onaylandı", "onaylandi")
    return sonuc(False, f"Kullanıcı onay vermedi ({neden}).", "reddedildi")


def _token_kullanimi(b: AracBaglami, g: dict) -> str:
    from tavren.cekirdek import tokenler
    try:
        gun = max(1, min(int(g.get("gun") or 7), 365))
        son = max(0, min(int(g.get("son") or 5), 30))
    except (TypeError, ValueError):
        raise ValueError("'gun' ve 'son' sayı olmalı") from None
    return tokenler.ozet_metni(b.arama.db, b.saat(), gun, son)


ARACLAR: tuple[AracTanimi, ...] = (
    AracTanimi(
        "token_kullanimi",
        "Token kullanımını gösterir (son N gün: girdi / önbellek / çıktı, sohbet ve hafıza işleri, büyük araç sonuçları, son cevaplar). Token, maliyet, limit sorulursa kullan.",
        {"type": "object", "properties": {
            "gun": {"type": "integer", "description": "varsayılan 7"},
            "son": {"type": "integer", "description": "ayrıntılı son cevap sayısı (varsayılan 5)"}}},
        _token_kullanimi,
        "sistem",
    ),
    AracTanimi(
        "izin_iste",
        "Asistan'nın iç aracı: yerleşik araçlar için kullanıcı onayı. Bunu sen çağırma.",
        {"type": "object", "properties": {"tool_name": {"type": "string"}, "input": {"type": "object"},
                                          "tool_use_id": {"type": "string"}}},
        _izin_iste,
        "ic",
    ),
    AracTanimi(
        "eksik_bildir",
        "Yetkin ya da aracın olmadığı için yapamadığın şeyi eksikler listesine not eder ('yetkim yok' dediğinde). Aynısını tekrar bildirme.",
        {
            "type": "object",
            "properties": {
                "ne": {"type": "string", "description": "kısa, ör. 'internette arama'"},
                "neden": {"type": "string", "description": "tek cümle"},
            },
            "required": ["ne"],
        },
        _bildir,
        "sistem",
    ),
    AracTanimi(
        "eksik_sil",
        "Eksikler listesinden kayıt siler (giderildiyse, yanlışsa, kullanıcı isterse). ne boş = listele; ne kayıttan bir parça; birden çok eşleşirse tumu=true.",
        {
            "type": "object",
            "properties": {
                "ne": {"type": "string"},
                "tumu": {"type": "boolean"},
            },
        },
        _sil,
        "sistem",
        gunlukle=True,
    ),
)
