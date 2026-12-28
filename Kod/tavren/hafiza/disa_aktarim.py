"""Markdown dışa aktarım: tüm sohbet geçmişi gün gün okunabilir dosyalar olarak.

Asistan'dan bağımsız bir kopya ve yedek: her gün için `YYYY-AA-GG.md` (o gün başlayan bölümler:
saat aralığı, etiketler, özet, saatli mesajlar) + `Asistan_Sohbetler.md` dizini (uzun vadeli özet,
günlere bağlantılar). Her çalıştırmada dosyalar yeniden yazılır; arşive dokunulmaz.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from tavren.hafiza.arsiv import Arsiv
from tavren.hafiza.baglam import aralik_metni, tarih_metni
from tavren.hafiza.bolumler import Bolumler
from tavren.hafiza.etiketler import Etiketler

DIZIN_ADI = "Asistan_Sohbetler.md"


@dataclass(frozen=True)
class Sonuc:
    klasor: Path
    gun: int
    bolum: int
    mesaj: int


def _gun(iso: str) -> str:
    return datetime.fromisoformat(iso).astimezone().strftime("%Y-%m-%d")


def aktar(arsiv: Arsiv, bolumler: Bolumler, etiketler: Etiketler, hedef: Path,
          kullanici_adi: str, asistan_adi: str) -> Sonuc:
    bolumler.yetis()  # bölümsüz mesaj kalmasın (açık bölüm kapanmaz)
    hedef.mkdir(parents=True, exist_ok=True)
    gunler: dict[str, list[str]] = {}
    toplam_bolum = toplam_mesaj = 0
    for b in bolumler.liste(1_000_000):
        mesajlar = arsiv.bolum_mesajlari(b.id)
        if not mesajlar:
            continue
        toplam_bolum += 1
        toplam_mesaj += len(mesajlar)
        satirlar = [f"## {aralik_metni(b)} · Bölüm {b.id}"]
        adlar = [e.gorunen for e in etiketler.bolumun(b.id)]
        if adlar:
            satirlar.append("Etiketler: " + ", ".join(f"`{a}`" for a in adlar))
        if b.ozet:
            satirlar.append("> " + b.ozet.strip().replace("\n", "\n> "))
        satirlar.append("")
        for m in mesajlar:
            kim = kullanici_adi[:1].upper() + kullanici_adi[1:] if m.rol == "kullanici" else asistan_adi if m.rol == "asistan" else m.rol
            saat = datetime.fromisoformat(m.zaman).astimezone().strftime("%H:%M")
            kanal = f", {m.kanal}" if m.kanal not in ("cli", "panel") else ""
            satirlar.append(f"**{kim}** ({saat}{kanal}):  \n{m.icerik.strip()}\n")
        gunler.setdefault(_gun(b.baslangic), []).append("\n".join(satirlar))

    for gun, bloklar in gunler.items():
        baslik = tarih_metni(f"{gun}T12:00:00", saatli=False)
        (hedef / f"{gun}.md").write_text(f"# {baslik}\n\n" + "\n\n".join(bloklar) + "\n", encoding="utf-8")

    dizin = [f"# {asistan_adi} ile sohbetler", "",
             f"Dışa aktarım: {datetime.now():%Y-%m-%d %H:%M} · {len(gunler)} gün · {toplam_bolum} bölüm · {toplam_mesaj} mesaj", ""]
    if (uzun := bolumler.uzun_ozet()) is not None:
        dizin += ["## Uzun vadeli özet", uzun.icerik.strip(), ""]
    dizin.append("## Günler")
    dizin += [f"- [{tarih_metni(g + 'T12:00:00', saatli=False)}]({g}.md)" for g in sorted(gunler, reverse=True)]
    (hedef / DIZIN_ADI).write_text("\n".join(dizin) + "\n", encoding="utf-8")
    return Sonuc(hedef, len(gunler), toplam_bolum, toplam_mesaj)
