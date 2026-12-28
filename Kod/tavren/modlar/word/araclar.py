"""Word modunun araçları: okuma `word_basliklar`, `word_oku`, `word_ara`; yazma (v0.24) `word_olustur`, `word_yaz`.

Yazma `tavren/araclar/belge_yazma.py` akışıyla (dosya_yaz ile aynı politika/izin, yedek, kilit, atomik kayıt).


Belge gövdesi sırasıyla numaralı "parça"lara bölünür: her dolu paragraf bir parça, her tablo (büyükse
`TABLO_PARCA_SATIR` satırlık dilimler) bir parça. Başlık paragrafları `#` ile, liste maddeleri `- ` ile yazılır.
Asistan önce başlık haritasına ya da aramaya bakıp yalnızca gereken parçaları okur (token yakmasın).

Dosya araçlarının izin kurallarını kullanır ve önce `belge_guvenligi.belge_yolu` denetiminden geçer (boyut, zip
bombası, DTD). python-docx yalnızca araç çalışırken içe aktarılır. Okunmayanlar: üst/alt bilgi, dipnot, yorum,
metin kutusu, resim.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from tavren.araclar.belge_guvenligi import belge_yolu, kirp
from tavren.araclar.kayit import TOPLU, AracBaglami, AracHatasi, AracTanimi
from tavren.depolama.metin import normallestir

UZANTILAR = (".docx",)
TABLO_PARCA_SATIR = 40
AZAMI_HUCRE_KARAKTER = 400
AZAMI_ARAMA_SONUCU = 50
AZAMI_HARITA_SATIRI = 200


@dataclass
class Parca:
    tur: str      # paragraf / baslik / tablo
    metin: str
    duzey: int = 0  # başlık düzeyi
    etiket: str = ""
    el: object = None  # v0.24: gövdedeki XML öğesi (araya ekleme için)


def _belge(b: AracBaglami, yol: str | None):
    try:
        import docx
    except ImportError as e:
        raise AracHatasi("Word modu kurulu değil (python-docx yok). Kullanıcı panelde Ayarlar → Modlar'dan kurabilir.") from e
    pol, p = belge_yolu(b, yol, UZANTILAR, "mod_word")
    try:
        belge = docx.Document(str(p))
    except Exception as e:  # bozuk/beklenmedik içerik: ayrıştırıcının her hatası araç hatası olsun
        raise AracHatasi(f"Word belgesi açılamadı: {e.__class__.__name__}: {e}") from e
    return pol, p, belge


def _baslik_duzeyi(paragraf) -> int:
    try:
        ad = (paragraf.style.name or "") if paragraf.style is not None else ""
    except Exception:
        return 0
    if ad == "Title":
        return 1
    if m := re.match(r"(?:Heading|Başlık|Baslik)\s*(\d)", ad, re.IGNORECASE):
        return int(m.group(1))
    return 0


def _liste_mi(paragraf) -> bool:
    ppr = paragraf._p.pPr
    if ppr is not None and ppr.numPr is not None:
        return True
    try:
        return "List" in (paragraf.style.name or "")
    except Exception:
        return False


def _tablo_satirlari(tablo) -> list[str]:
    satirlar = []
    for satir in tablo.rows:
        hucreler, onceki = [], None
        try:
            hucre_listesi = satir.cells
        except Exception:  # bozuk birleştirme
            continue
        for h in hucre_listesi:
            if onceki is not None and h._tc is onceki:  # birleştirilmiş hücre tekrar etmesin
                continue
            onceki = h._tc
            hucreler.append(kirp(h.text.replace("|", "/"), AZAMI_HUCRE_KARAKTER))
        if any(hucreler):
            satirlar.append("| " + " | ".join(hucreler) + " |")
    return satirlar


def parcalar(belge) -> list[Parca]:
    from docx.table import Table
    sonuc: list[Parca] = []
    tablo_no = 0
    for oge in belge.iter_inner_content():
        if isinstance(oge, Table):
            tablo_no += 1
            satirlar = _tablo_satirlari(oge)
            if not satirlar:
                continue
            dilim_sayisi = (len(satirlar) + TABLO_PARCA_SATIR - 1) // TABLO_PARCA_SATIR
            for d in range(dilim_sayisi):
                dilim = satirlar[d * TABLO_PARCA_SATIR:(d + 1) * TABLO_PARCA_SATIR]
                etiket = f"tablo {tablo_no}"
                if dilim_sayisi > 1:
                    etiket += f", satır {d * TABLO_PARCA_SATIR + 1}-{d * TABLO_PARCA_SATIR + len(dilim)} / {len(satirlar)}"
                sonuc.append(Parca("tablo", "\n".join(dilim), etiket=etiket, el=oge._tbl))
            continue
        metin = (oge.text or "").strip()
        if not metin:
            continue
        if duzey := _baslik_duzeyi(oge):
            sonuc.append(Parca("baslik", metin, duzey, el=oge._p))
        else:
            sonuc.append(Parca("paragraf", ("- " if _liste_mi(oge) else "") + metin, el=oge._p))
    return sonuc


def _yaz(no: int, parca: Parca) -> str:
    if parca.tur == "baslik":
        return f"[{no}] {'#' * min(parca.duzey, 6)} {parca.metin}"
    if parca.tur == "tablo":
        return f"[{no}] ({parca.etiket})\n{parca.metin}"
    return f"[{no}] {parca.metin}"


def _ust(pol, p, belge, liste: list[Parca]) -> str:
    ust = f"{pol.gorunen(p)} · {len(liste)} parça · ~{sum(len(x.metin) for x in liste)} karakter"
    try:
        if baslik := (belge.core_properties.title or "").strip():
            ust += f" · başlık: {kirp(baslik, 120)}"
    except Exception:
        pass
    return ust


# ------------------------------------------------------------------ araçlar
def _basliklar(b: AracBaglami, g: dict) -> str:
    pol, p, belge = _belge(b, g.get("yol"))
    liste = parcalar(belge)
    satirlar = [_ust(pol, p, belge, liste)]
    harita = []
    for no, x in enumerate(liste, 1):
        if x.tur == "baslik":
            harita.append(f"{'  ' * (min(x.duzey, 6) - 1)}[{no}] {kirp(x.metin, 150)}")
        elif x.tur == "tablo" and ("satır 1-" in x.etiket or "," not in x.etiket):
            toplam = x.etiket.rsplit("/", 1)[1].strip() if "/" in x.etiket else x.metin.count("\n") + 1
            harita.append(f"[{no}] ({x.etiket.split(',')[0]}, {toplam} satır)")
    if not any(x.tur == "baslik" for x in liste):
        satirlar.append("Belgede başlık biçimli paragraf yok; word_ara ile ara ya da word_oku ile baştan oku.")
    satirlar += harita[:AZAMI_HARITA_SATIRI]
    if len(harita) > AZAMI_HARITA_SATIRI:
        satirlar.append(f"… {len(harita) - AZAMI_HARITA_SATIRI} satır daha (word_ara ile daralt)")
    return "\n".join(satirlar)


def _oku(b: AracBaglami, g: dict) -> str:
    pol, p, belge = _belge(b, g.get("yol"))
    liste = parcalar(belge)
    azami = int(b.ayarlar().al("mod_word.azami_karakter"))
    try:
        bas = int(g.get("baslangic") or 1)
        bitis = int(g["bitis"]) if g.get("bitis") not in (None, "") else len(liste)
    except (TypeError, ValueError) as e:
        raise AracHatasi("baslangic ve bitis parça numarası (tam sayı) olmalı.") from e
    ust = _ust(pol, p, belge, liste)
    if not liste:
        return ust + "\nBelgede okunabilir metin yok (yalnızca resim, metin kutusu ya da boş olabilir)."
    if bas < 1 or bas > len(liste) or bitis < bas:
        raise AracHatasi(f"Belgede {len(liste)} parça var; geçerli bir aralık ver (baslangic 1-{len(liste)}).")
    bitis = min(bitis, len(liste))
    bloklar, uzunluk, son = [], 0, bas - 1
    for no in range(bas, bitis + 1):
        blok = _yaz(no, liste[no - 1])
        if bloklar and uzunluk + len(blok) > azami:
            break
        bloklar.append(blok[:azami])
        uzunluk += len(blok)
        son = no
    ust += f" · parça {bas}-{son}"
    if son < bitis:
        ust += f" · sınıra gelindi, devamı için baslangic={son + 1}"
    return ust + "\n\n" + "\n\n".join(bloklar)


def _ara(b: AracBaglami, g: dict) -> str:
    aranan = normallestir(str(g.get("metin") or "")).strip()
    if len(aranan) < 2:
        raise AracHatasi("Aranacak metin en az 2 harf olmalı.")
    pol, p, belge = _belge(b, g.get("yol"))
    liste = parcalar(belge)
    bulunan = []
    for no, x in enumerate(liste, 1):
        normal = normallestir(x.metin)
        if (k := normal.find(aranan)) >= 0:
            bas = max(0, k - 120)
            alinti = " ".join(x.metin[bas:k + len(aranan) + 120].split())
            tur = f" ({x.etiket})" if x.tur == "tablo" else (" (başlık)" if x.tur == "baslik" else "")
            bulunan.append(f"- parça {no}{tur} ({normal.count(aranan)} kez): …{alinti}…")
            if len(bulunan) >= AZAMI_ARAMA_SONUCU:
                break
    if not bulunan:
        return f"{pol.gorunen(p)}: '{g.get('metin')}' bulunamadı ({len(liste)} parça)."
    ek = " (sınıra gelindi; daha fazlası olabilir)" if len(bulunan) >= AZAMI_ARAMA_SONUCU else ""
    return f"{pol.gorunen(p)}: {len(bulunan)} parçada bulundu{ek}\n" + "\n".join(bulunan)


ARACLAR = (
    AracTanimi(
        "word_basliklar",
        "Word (.docx) başlık haritası ve tablolar, parça numaralarıyla.",
        {"type": "object", "properties": {"yol": {"type": "string"}}, "required": ["yol"]},
        _basliklar, "dosya", "izinler.dosya_oku", gunlukle=True),
    AracTanimi(
        "word_oku",
        "Word belgesini parça numarasıyla okur.",
        {"type": "object", "properties": {
            "yol": {"type": "string"},
            "baslangic": {"type": "integer"},
            "bitis": {"type": "integer"},
            "toplu": TOPLU,
        }, "required": ["yol"]},
        _oku, "dosya", "izinler.dosya_oku", gunlukle=True),
    AracTanimi(
        "word_ara",
        "Word belgesinde (tablolar dahil) arar; parça no + alıntı.",
        {"type": "object", "properties": {
            "yol": {"type": "string"},
            "metin": {"type": "string"},
        }, "required": ["yol", "metin"]},
        _ara, "dosya", "izinler.dosya_oku", gunlukle=True),
)


# ------------------------------------------------------------------ yazma (v0.24)
# python-docx bilinmeyen parçaları (resim, üst/alt bilgi, grafik, yorum) olduğu gibi geri yazar. Risk metin
# değiştirmede: eşleşme birden çok "run"a yayılırsa ilk run'ın biçimi kullanılır (sonuçta bildirilir); resim/alan
# içeren run'lara ve izlenen değişikliklere dokunulmaz.
AZAMI_OGE = 2000
_METIN_DISI = ("drawing", "pict", "object", "fldChar", "instrText", "fldSimple")


def _yazilabilir(b: AracBaglami, yol, yeni: bool):
    from tavren.araclar import belge_yazma
    try:
        import docx
    except ImportError as e:
        raise AracHatasi("Word modu kurulu değil (python-docx yok). Kullanıcı panelde Ayarlar → Modlar'dan kurabilir.") from e
    pol, p = belge_yazma.hedef_coz(b, yol, UZANTILAR, "mod_word", yeni=yeni)
    if yeni:
        return pol, p, docx.Document()
    try:
        return pol, p, docx.Document(str(p))
    except Exception as e:
        raise AracHatasi(f"Word belgesi açılamadı: {e.__class__.__name__}: {e}") from e


def _kaydet(b: AracBaglami, pol, p, belge, yeni: bool) -> str:
    from tavren.araclar import belge_yazma
    import docx
    yedek = "" if yeni else f" Eski hâli yedeklendi: {belge_yazma.yedekle(b, pol, p)}."
    belge_yazma.kaydet(pol, p, lambda yol: belge.save(str(yol)), lambda yol: docx.Document(str(yol)))
    return yedek


def _ogeler(ham, azami_karakter: int) -> list[dict]:
    if isinstance(ham, (str, dict)):
        ham = [ham]
    if not isinstance(ham, list) or not ham:
        raise AracHatasi("ogeler boş; ör. [{\"tur\": \"baslik\", \"metin\": \"Giriş\"}, \"bir paragraf\"].")
    if len(ham) > AZAMI_OGE:
        raise AracHatasi(f"Tek seferde en fazla {AZAMI_OGE} öğe.")
    sonuc, toplam = [], 0
    for o in ham:
        o = {"tur": "paragraf", "metin": o} if isinstance(o, str) else o
        if not isinstance(o, dict):
            raise AracHatasi("Her öğe metin ya da {tur, metin} olmalı.")
        tur = o.get("tur") or "paragraf"
        if tur not in ("paragraf", "baslik", "madde", "tablo"):
            raise AracHatasi("tur 'paragraf', 'baslik', 'madde' ya da 'tablo' olmalı.")
        if tur == "tablo":
            satirlar = o.get("satirlar")
            if not isinstance(satirlar, list) or not satirlar or not all(isinstance(s, list) and s for s in satirlar):
                raise AracHatasi("tablo öğesinde satirlar [[...], [...]] olmalı.")
            toplam += sum(len(str(v)) for s in satirlar for v in s)
        else:
            if not str(o.get("metin") or "").strip():
                raise AracHatasi(f"{tur} öğesinin metni boş.")
            toplam += len(str(o["metin"]))
        sonuc.append({**o, "tur": tur})
    if toplam > azami_karakter:
        raise AracHatasi(f"Tek seferde en fazla {azami_karakter} karakter eklenir; parçalara böl.")
    return sonuc


def _oge_ekle(belge, o: dict) -> tuple[object, str | None]:
    """Öğeyi belge sonuna ekler; (XML öğesi, uyarı)."""
    tur = o["tur"]
    if tur == "baslik":
        duzey = min(max(int(o.get("duzey") or 1), 1), 9)
        try:
            return belge.add_heading(str(o["metin"]), level=duzey)._p, None
        except KeyError:
            par = belge.add_paragraph()
            par.add_run(str(o["metin"])).bold = True
            return par._p, "belgede başlık stili yok; kalın paragraf yazıldı"
    if tur == "madde":
        try:
            return belge.add_paragraph(str(o["metin"]), style="List Bullet")._p, None
        except KeyError:
            return belge.add_paragraph("• " + str(o["metin"]))._p, "belgede madde stili yok; '•' ile yazıldı"
    if tur == "tablo":
        satirlar = o["satirlar"]
        tablo = belge.add_table(rows=len(satirlar), cols=max(len(s) for s in satirlar))
        uyari = None
        try:
            tablo.style = "Table Grid"
        except (KeyError, ValueError):
            uyari = "belgede 'Table Grid' stili yok; tablo çerçevesiz"
        for i, s in enumerate(satirlar):
            for j, v in enumerate(s):
                tablo.cell(i, j).text = "" if v is None else str(v)
        return tablo._tbl, uyari
    return belge.add_paragraph(str(o["metin"]))._p, None


def _yerlestir(belge, yeni_ogeler: list, sonra: int | None) -> str:
    """Belge sonuna eklenmiş öğeleri `sonra` parçasının arkasına taşır (0 = en başa, None = sonda kalır)."""
    if sonra is None:
        return "belge sonuna"
    liste = parcalar(belge)
    eklenen = {id(e) for e in yeni_ogeler}
    liste = [x for x in liste if id(x.el) not in eklenen]
    if sonra == 0:
        govde = belge.element.body
        ilk = next((c for c in govde.iterchildren() if id(c) not in eklenen), None)
        if ilk is None or ilk.tag.endswith("}sectPr"):
            return "belge sonuna"
        ilk.addprevious(yeni_ogeler[0])
        capa = yeni_ogeler[0]
        for e in yeni_ogeler[1:]:
            capa.addnext(e)
            capa = e
        return "belge başına"
    if not 1 <= sonra <= len(liste):
        raise AracHatasi(f"Belgede {len(liste)} parça var; sonra 0-{len(liste)} olmalı (boşsa sona).")
    capa = liste[sonra - 1].el
    for e in yeni_ogeler:
        capa.addnext(e)
        capa = e
    return f"parça {sonra} arkasına"


def _olustur(b: AracBaglami, g: dict) -> str:
    pol, p, belge = _yazilabilir(b, g.get("yol"), yeni=True)
    if baslik := str(g.get("baslik") or "").strip():
        belge.core_properties.title = baslik[:255]
    uyarilar = []
    if g.get("ogeler"):
        for o in _ogeler(g["ogeler"], int(b.ayarlar().al("mod_word.azami_yazma_karakter"))):
            if (u := _oge_ekle(belge, o)[1]) and u not in uyarilar:
                uyarilar.append(u)
    _kaydet(b, pol, p, belge, yeni=True)
    return f"Oluşturuldu: {pol.gorunen(p)}." + (f" Not: {'; '.join(uyarilar)}." if uyarilar else "")


def _metin_disi_var(run) -> bool:
    return any(c.tag.rsplit("}", 1)[-1] in _METIN_DISI for c in run._r.iterchildren())


def _paragraf_degistir(par, bul: str, yeni: str, uygula: bool) -> tuple[int, int, bool]:
    """(değiştirilen, atlanan, birden çok run birleşti mi)."""
    runs = par.runs
    metinler = [r.text for r in runs]
    tam = "".join(metinler)
    konumlar, i = [], tam.find(bul)
    while i >= 0:
        konumlar.append(i)
        i = tam.find(bul, i + len(bul))
    atlanan = max(0, (par.text or "").count(bul) - len(konumlar))  # bağlantı/alan içindekiler
    degisen, birlesik = 0, False
    for bas in reversed(konumlar):
        son = bas + len(bul)
        baslar, k = [], 0
        for m in metinler:
            baslar.append(k)
            k += len(m)
        ri = next(j for j in range(len(runs)) if baslar[j] <= bas < baslar[j] + len(metinler[j]))
        rj = next(j for j in range(len(runs)) if baslar[j] <= son - 1 < baslar[j] + len(metinler[j]))
        if any(_metin_disi_var(runs[j]) for j in range(ri, rj + 1)):
            atlanan += 1
            continue
        if ri == rj:
            m = metinler[ri]
            metinler[ri] = m[:bas - baslar[ri]] + yeni + m[son - baslar[ri]:]
        else:
            birlesik = True
            metinler[ri] = metinler[ri][:bas - baslar[ri]] + yeni
            for j in range(ri + 1, rj):
                metinler[j] = ""
            metinler[rj] = metinler[rj][son - baslar[rj]:]
        degisen += 1
    if uygula:
        for r, m in zip(runs, metinler):
            if r.text != m:
                r.text = m
    return degisen, atlanan, birlesik


def _tum_paragraflar(belge):
    from docx.oxml.ns import qn
    from docx.text.paragraph import Paragraph
    return [Paragraph(p, belge._body) for p in belge.element.body.iter(qn("w:p"))]


def _belge_yaz(b: AracBaglami, g: dict) -> str:
    islem = g.get("islem") or "ekle"
    if islem not in ("ekle", "degistir"):
        raise AracHatasi("islem 'ekle' ya da 'degistir' olmalı.")
    azami = int(b.ayarlar().al("mod_word.azami_yazma_karakter"))
    if islem == "ekle":
        ogeler = _ogeler(g.get("ogeler"), azami)
        sonra = g.get("sonra")
        try:
            sonra = None if sonra in (None, "") else int(sonra)
        except (TypeError, ValueError) as e:
            raise AracHatasi("sonra bir parça numarası olmalı (0 = en başa).") from e
        pol, p, belge = _yazilabilir(b, g.get("yol"), yeni=False)
        eklenen, uyarilar = [], []
        for o in ogeler:
            el, u = _oge_ekle(belge, o)
            eklenen.append(el)
            if u and u not in uyarilar:
                uyarilar.append(u)
        yer = _yerlestir(belge, eklenen, sonra)
        ek = _kaydet(b, pol, p, belge, yeni=False)
        not_ = f" Not: {'; '.join(uyarilar)}." if uyarilar else ""
        return f"{len(ogeler)} öğe eklendi ({yer}) → {pol.gorunen(p)}.{ek}{not_}"
    bul, yeni = str(g.get("bul") or ""), str(g.get("yeni") if g.get("yeni") is not None else "")
    if not bul:
        raise AracHatasi("degistir için bul metnini ver (büyük/küçük harf duyarlı, birebir).")
    if len(yeni) > azami:
        raise AracHatasi("yeni metin çok uzun.")
    pol, p, belge = _yazilabilir(b, g.get("yol"), yeni=False)
    from docx.oxml.ns import qn
    govde = belge.element.body
    if (next(govde.iter(qn("w:ins")), None) is not None or next(govde.iter(qn("w:del")), None) is not None) \
            and g.get("kayip_kabul") is not True:
        raise AracHatasi("Belgede izlenen değişiklikler (track changes) var; metin değiştirmek onları bozabilir. "
                         "Yazmadım. Kullanıcı kabul ederse kayip_kabul=true ile yeniden dene ya da önce değişiklikleri "
                         "Word'de kabul etsin.")
    paragraflar = _tum_paragraflar(belge)
    sayim = [_paragraf_degistir(par, bul, yeni, uygula=False) for par in paragraflar]
    toplam, atlanan = sum(s[0] for s in sayim), sum(s[1] for s in sayim)
    if toplam == 0:
        ek = f" ({atlanan} eşleşme bağlantı/alan/resim içinde, değiştirilemez)" if atlanan else ""
        raise AracHatasi(f"'{kirp(bul, 80)}' belgede bulunamadı{ek}. Birebir (büyük/küçük harf duyarlı) aranır; önce word_ara.")
    if toplam > 1 and g.get("tumu") is not True:
        raise AracHatasi(f"'{kirp(bul, 80)}' {toplam} yerde geçiyor; hepsi için tumu=true ver ya da daha uzun, tek "
                         "geçen bir metin seç.")
    birlesik = False
    for par, (n, _, _) in zip(paragraflar, sayim):
        if n:
            birlesik |= _paragraf_degistir(par, bul, yeni, uygula=True)[2]
    ek = _kaydet(b, pol, p, belge, yeni=False)
    notlar = []
    if birlesik:
        notlar.append("bazı eşleşmeler farklı biçimli parçalara yayılıyordu; yeni metin ilk parçanın biçimini aldı")
    if atlanan:
        notlar.append(f"{atlanan} eşleşme bağlantı/alan/resim içinde olduğu için değiştirilmedi")
    return (f"{toplam} yerde değiştirildi → {pol.gorunen(p)}.{ek}" + (f" Not: {'; '.join(notlar)}." if notlar else ""))


def _yaz_ozet(g: dict) -> tuple[str, str]:
    import json
    if (g.get("islem") or "ekle") == "degistir":
        return (f"Word'de metin değiştirme: {g.get('yol')}" + (" (tümü)" if g.get("tumu") else ""),
                f"bul: {str(g.get('bul'))[:600]}\nyeni: {str(g.get('yeni'))[:600]}")
    yer = "sona" if g.get("sonra") in (None, "") else f"parça {g.get('sonra')} arkasına"
    return f"Word'e ekleme ({yer}): {g.get('yol')}", json.dumps(g.get("ogeler"), ensure_ascii=False)[:1500]


def _olustur_ozet(g: dict) -> tuple[str, str]:
    import json
    return f"Yeni Word belgesi: {g.get('yol')}", json.dumps(g.get("ogeler"), ensure_ascii=False)[:1500]


_OGELER = {"type": "array", "items": {}, "description": "metin ya da {tur: paragraf|baslik|madde|tablo, metin, duzey, satirlar}"}
ARACLAR = ARACLAR + (
    AracTanimi(
        "word_olustur",
        "Yeni .docx oluşturur (varsa yazmaz).",
        {"type": "object", "properties": {"yol": {"type": "string"}, "baslik": {"type": "string"}, "ogeler": _OGELER},
         "required": ["yol"]},
        _olustur, "dosya", "izinler.dosya_yaz", ozetle=_olustur_ozet, gunlukle=True),
    AracTanimi(
        "word_yaz",
        "Var olan Word'e yazar: ekle (sona ya da sonra=parça no), degistir (bul → yeni). Önce yedek.",
        {"type": "object", "properties": {
            "yol": {"type": "string"}, "islem": {"type": "string", "enum": ["ekle", "degistir"]},
            "ogeler": _OGELER, "sonra": {"type": "integer"},
            "bul": {"type": "string"}, "yeni": {"type": "string"}, "tumu": {"type": "boolean"},
            "kayip_kabul": {"type": "boolean"}, "toplu": TOPLU}, "required": ["yol"]},
        _belge_yaz, "dosya", "izinler.dosya_yaz", ozetle=_yaz_ozet, gunlukle=True),
)
