"""Excel modunun araçları: okuma `excel_sayfalar`, `excel_oku`, `excel_ara`; yazma (v0.24) `excel_olustur`, `excel_yaz`.

Yazma `tavren/araclar/belge_yazma.py` akışıyla (dosya_yaz ile aynı yazma politikası ve izin, her değişiklikte yedek,
kilit denetimi, atomik kayıt + doğrulama). openpyxl'in koruyamadığı içerik (grafik, görsel, şekil, dilimleyici...)
varsa `kayip_kabul` olmadan yazılmaz; .xlsm'de VBA `keep_vba` ile korunur ve kayıttan sonra birebir denetlenir.


Dosya araçlarının izin kurallarını kullanır (okunabilir klasörler, izinler.dosya_oku) ve önce
`belge_guvenligi.belge_yolu` denetiminden geçer (boyut, zip bombası, DTD). openpyxl yalnızca araç çalışırken içe
aktarılır: mod kurulu değilken çekirdek yine açılır. Okuma araçları çalışma kitabını salt okunur ve akışla (read_only) açar,
makro yüklenmez. Hücre değeri Excel'in dosyaya kaydettiği değerdir (data_only); formül hücresinde kayıtlı değer
yoksa formülüyle birlikte belirtilir (openpyxl formül hesaplamaz).
"""

from __future__ import annotations

import re
from datetime import date, datetime, time

from tavren.araclar.belge_guvenligi import belge_yolu, kirp
from tavren.araclar.kayit import TOPLU, AracBaglami, AracHatasi, AracTanimi
from tavren.depolama.metin import normallestir

UZANTILAR = (".xlsx", ".xlsm")
AZAMI_HUCRE_KARAKTER = 300
VARSAYILAN_AZAMI_SUTUN = 60
AZAMI_ARAMA_SONUCU = 50


def _ac(p, data_only: bool):
    try:
        from openpyxl import load_workbook
    except ImportError as e:
        raise AracHatasi("Excel modu kurulu değil (openpyxl yok). Kullanıcı panelde Ayarlar → Modlar'dan kurabilir.") from e
    try:
        return load_workbook(p, read_only=True, data_only=data_only, keep_links=False, keep_vba=False)
    except Exception as e:  # bozuk/beklenmedik içerik: ayrıştırıcının her hatası araç hatası olsun
        raise AracHatasi(f"Excel dosyası açılamadı: {e.__class__.__name__}: {e}") from e


def _sayfa(wb, ad: str | None):
    if ad is None or not str(ad).strip():
        ws = wb.worksheets[0] if wb.worksheets else None
    else:
        ad = str(ad).strip()
        if ad in wb.sheetnames:
            ws = wb[ad]
        elif ad.isdigit() and 1 <= int(ad) <= len(wb.sheetnames):
            ws = wb[wb.sheetnames[int(ad) - 1]]
        else:
            eslesen = [s for s in wb.sheetnames if normallestir(s) == normallestir(ad)]
            if not eslesen:
                raise AracHatasi(f"Sayfa yok: {ad!r}. Sayfalar: " + ", ".join(wb.sheetnames))
            ws = wb[eslesen[0]]
    if ws is None or not hasattr(ws, "iter_rows"):
        raise AracHatasi("Bu sayfa hücre içermiyor (grafik sayfası olabilir).")
    return ws


def _deger(v) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "DOĞRU" if v else "YANLIŞ"
    if isinstance(v, datetime):
        return v.date().isoformat() if v.time() == time(0) else v.isoformat(sep=" ", timespec="seconds")
    if isinstance(v, (date, time)):
        return v.isoformat()
    if isinstance(v, float):
        return f"{v:.15g}"
    return kirp(str(v), AZAMI_HUCRE_KARAKTER).replace("\t", " ")


def _satir_araligi(metin: str | None) -> tuple[int, int | None]:
    """"1-50" -> (1, 50); "200-" ve boş -> son None (sayfanın sonuna kadar, sınırla)."""
    if not metin or not str(metin).strip():
        return 1, None
    m = re.fullmatch(r"\s*(\d+)\s*(?:-\s*(\d*)\s*)?", str(metin))
    if not m:
        raise AracHatasi(f"Satır aralığı anlaşılmadı: {metin!r} (ör. '1-50', '120', '200-')")
    bas = int(m.group(1))
    son = None if m.group(2) == "" else int(m.group(2) or bas)
    if bas < 1 or (son is not None and son < bas):
        raise AracHatasi(f"Geçersiz satır aralığı: {metin}")
    return bas, son


def _sutun_araligi(metin: str | None) -> tuple[int, int | None]:
    if not metin or not str(metin).strip():
        return 1, None
    from openpyxl.utils import column_index_from_string
    m = re.fullmatch(r"\s*([A-Za-z]{1,3})\s*(?:[-:]\s*([A-Za-z]{1,3})\s*)?", str(metin))
    if not m:
        raise AracHatasi(f"Sütun aralığı anlaşılmadı: {metin!r} (ör. 'A-F', 'C')")
    bas = column_index_from_string(m.group(1).upper())
    son = column_index_from_string((m.group(2) or m.group(1)).upper())
    if son < bas:
        raise AracHatasi(f"Geçersiz sütun aralığı: {metin}")
    return bas, son


def _boyut(ws) -> str:
    if ws.max_row and ws.max_column:
        from openpyxl.utils import get_column_letter
        return f"{ws.max_row} satır × {ws.max_column} sütun (A1:{get_column_letter(ws.max_column)}{ws.max_row})"
    return "boyut dosyada yazmıyor"


# ------------------------------------------------------------------ araçlar
def _sayfalar(b: AracBaglami, g: dict) -> str:
    pol, p = belge_yolu(b, g.get("yol"), UZANTILAR, "mod_excel")
    wb = _ac(p, data_only=True)
    try:
        satirlar = [f"{pol.gorunen(p)} · {len(wb.sheetnames)} sayfa"]
        for i, ad in enumerate(wb.sheetnames, 1):
            ws = wb[ad]
            durum = getattr(ws, "sheet_state", "visible")
            ek = "" if durum == "visible" else (" · gizli" if durum == "hidden" else " · çok gizli")
            if not hasattr(ws, "iter_rows"):
                satirlar.append(f"{i}. {ad} · grafik sayfası{ek}")
            else:
                satirlar.append(f"{i}. {ad} · {_boyut(ws)}{ek}")
        if p.suffix.lower() == ".xlsm":
            satirlar.append("(makro içerebilir; makrolar okunmaz, çalıştırılmaz)")
        return "\n".join(satirlar)
    finally:
        wb.close()


def _oku(b: AracBaglami, g: dict) -> str:
    pol, p = belge_yolu(b, g.get("yol"), UZANTILAR, "mod_excel")
    a = b.ayarlar()
    azami_kar, azami_satir = int(a.al("mod_excel.azami_karakter")), int(a.al("mod_excel.azami_satir"))
    bas, son = _satir_araligi(g.get("satirlar"))
    sut_bas, sut_son = _sutun_araligi(g.get("sutunlar"))
    degerler, formuller = _ac(p, data_only=True), _ac(p, data_only=False)
    try:
        ws = _sayfa(degerler, g.get("sayfa"))
        wf = formuller[ws.title]
        from openpyxl.utils import get_column_letter
        sutun_kesildi = False
        if sut_son is None:
            sut_son = ws.max_column or VARSAYILAN_AZAMI_SUTUN
            if sut_son - sut_bas + 1 > VARSAYILAN_AZAMI_SUTUN:
                sut_son, sutun_kesildi = sut_bas + VARSAYILAN_AZAMI_SUTUN - 1, True
        istenen_son = son if son is not None else (ws.max_row or bas + azami_satir - 1)
        if ws.max_row:
            istenen_son = min(istenen_son, ws.max_row)
        okunacak_son = min(istenen_son, bas + azami_satir - 1)
        aralik = dict(min_row=bas, max_row=okunacak_son, min_col=sut_bas, max_col=sut_son, values_only=True)
        baslik = "satır\t" + "\t".join(get_column_letter(c) for c in range(sut_bas, sut_son + 1))
        govde, uzunluk, son_okunan, eksik_formul = [], len(baslik), None, 0
        for no, (sd, sf) in enumerate(zip(ws.iter_rows(**aralik), wf.iter_rows(**aralik)), start=bas):
            hucreler = []
            for v, f in zip(sd, sf):
                if isinstance(f, str) and f.startswith("=") and v is None:
                    hucreler.append(f"[formül, kayıtlı değer yok: {kirp(f, 120)}]")
                    eksik_formul += 1
                else:
                    hucreler.append(_deger(v))
            while hucreler and hucreler[-1] == "":
                hucreler.pop()
            if hucreler:
                satir = f"{no}\t" + "\t".join(hucreler)
                if govde and uzunluk + len(satir) + 1 > azami_kar:
                    break
                govde.append(satir[:azami_kar])
                uzunluk += len(satir) + 1
            son_okunan = no
        ust = f"{pol.gorunen(p)} · sayfa {ws.title!r} ({_boyut(ws)})"
        if son_okunan is None:
            return ust + f"\nİstenen aralıkta satır yok (satır {bas}'den başlayarak)."
        ust += f" · satır {bas}-{son_okunan}, sütun {get_column_letter(sut_bas)}-{get_column_letter(sut_son)}"
        if son_okunan < istenen_son or (son is None and ws.max_row is None and son_okunan == okunacak_son):
            devam_son = "" if (son is None and ws.max_row is None) else istenen_son
            ust += f" · sınıra gelindi, devamı için satirlar='{son_okunan + 1}-{devam_son}'"
        if sutun_kesildi:
            ust += f" · yalnızca ilk {VARSAYILAN_AZAMI_SUTUN} sütun; diğerleri için sutunlar ver"
        if eksik_formul:
            ust += (f" · {eksik_formul} formül hücresinin dosyada kayıtlı değeri yok (dosya Excel'de hesaplanıp "
                    "kaydedilmemiş; değeri hesaplayamam)")
        if not govde:
            return ust + "\nBu aralıktaki satırlar boş."
        return ust + "\nboş satırlar atlandı; sekmeyle ayrılmış\n" + baslik + "\n" + "\n".join(govde)
    finally:
        degerler.close()
        formuller.close()


def _ara(b: AracBaglami, g: dict) -> str:
    aranan = normallestir(str(g.get("metin") or "")).strip()
    if len(aranan) < 2:
        raise AracHatasi("Aranacak metin en az 2 harf olmalı.")
    pol, p = belge_yolu(b, g.get("yol"), UZANTILAR, "mod_excel")
    azami_hucre = int(b.ayarlar().al("mod_excel.azami_taranan_hucre"))
    wb = _ac(p, data_only=True)
    try:
        sayfalar = [_sayfa(wb, g.get("sayfa"))] if g.get("sayfa") else [
            wb[ad] for ad in wb.sheetnames if hasattr(wb[ad], "iter_rows")]
        from openpyxl.utils import get_column_letter
        bulunan, taranan, kesildi = [], 0, False
        for ws in sayfalar:
            for no, satir in enumerate(ws.iter_rows(values_only=True), start=1):
                taranan += len(satir)
                for sutun, v in enumerate(satir, start=1):
                    if v is None:
                        continue
                    metin = _deger(v)
                    if aranan in normallestir(metin):
                        bulunan.append(f"- {ws.title}!{get_column_letter(sutun)}{no}: {kirp(metin, 160)}")
                        if len(bulunan) >= AZAMI_ARAMA_SONUCU:
                            break
                if len(bulunan) >= AZAMI_ARAMA_SONUCU or taranan >= azami_hucre:
                    kesildi = True
                    break
            if kesildi:
                break
        if not bulunan:
            ek = f" (yalnızca ilk {taranan} hücreye bakıldı)" if kesildi else ""
            return f"{pol.gorunen(p)}: '{g.get('metin')}' bulunamadı{ek}."
        ust = f"{pol.gorunen(p)}: {len(bulunan)} hücrede bulundu"
        if kesildi:
            ust += " (sınıra gelindi; daha fazlası olabilir, sayfa vererek daralt)"
        return ust + "\n" + "\n".join(bulunan)
    finally:
        wb.close()


ARACLAR = (
    AracTanimi(
        "excel_sayfalar",
        "Excel (.xlsx/.xlsm) sayfaları ve boyutları.",
        {"type": "object", "properties": {"yol": {"type": "string"}}, "required": ["yol"]},
        _sayfalar, "dosya", "izinler.dosya_oku", gunlukle=True),
    AracTanimi(
        "excel_oku",
        "Excel sayfasını satır/sütun aralığıyla okur.",
        {"type": "object", "properties": {
            "yol": {"type": "string"},
            "sayfa": {"type": "string", "description": "ad ya da sıra"},
            "satirlar": {"type": "string", "description": "'1-50', '200-'"},
            "sutunlar": {"type": "string", "description": "'A-F'"},
            "toplu": TOPLU,
        }, "required": ["yol"]},
        _oku, "dosya", "izinler.dosya_oku", gunlukle=True),
    AracTanimi(
        "excel_ara",
        "Excel hücrelerinde metin arar (adres + değer).",
        {"type": "object", "properties": {
            "yol": {"type": "string"},
            "metin": {"type": "string"},
            "sayfa": {"type": "string"},
        }, "required": ["yol", "metin"]},
        _ara, "dosya", "izinler.dosya_oku", gunlukle=True),
)


# ------------------------------------------------------------------ yazma (v0.24)
# openpyxl'in var olan dosyada koruyamadığı (ya da biçimini bozabildiği) parçalar: zip yolu öneki -> ad.
RISKLI_PARCALAR = {
    "xl/charts/": "grafik", "xl/chartsheets/": "grafik sayfası", "xl/drawings/": "çizim/şekil",
    "xl/media/": "görsel", "xl/embeddings/": "gömülü nesne", "xl/activeX/": "ActiveX denetimi",
    "xl/ctrlProps/": "form denetimi", "xl/slicers/": "dilimleyici", "xl/slicerCaches/": "dilimleyici",
    "xl/timelines/": "zaman çizelgesi", "xl/threadedComments/": "yazışmalı yorum",
}
RISKLI_XML = {b"sparklineGroup": "mini grafik (sparkline)", b"x14:conditionalFormatting": "genişletilmiş koşullu biçim",
              b"x14:dataValidation": "genişletilmiş veri doğrulama"}
_GECERSIZ_SAYFA = re.compile(r"[\[\]:*?/\\]")


def riskli_icerik(p) -> list[str]:
    import zipfile
    bulunan: list[str] = []
    with zipfile.ZipFile(p) as z:
        for ad in z.namelist():
            for onek, ne in RISKLI_PARCALAR.items():
                if ad.startswith(onek) and not ad.endswith((".vml", ".rels")) and ne not in bulunan:
                    bulunan.append(ne)
            if ad.startswith("xl/worksheets/") and ad.endswith(".xml"):
                veri = z.read(ad)
                for imza, ne in RISKLI_XML.items():
                    if imza in veri and ne not in bulunan:
                        bulunan.append(ne)
    return bulunan


def _vba(p) -> bytes | None:
    import zipfile
    with zipfile.ZipFile(p) as z:
        return z.read("xl/vbaProject.bin") if "xl/vbaProject.bin" in z.namelist() else None


def _yazilabilir_ac(b: AracBaglami, g: dict):
    from tavren.araclar import belge_yazma
    try:
        from openpyxl import load_workbook
    except ImportError as e:
        raise AracHatasi("Excel modu kurulu değil (openpyxl yok). Kullanıcı panelde Ayarlar → Modlar'dan kurabilir.") from e
    pol, p = belge_yazma.hedef_coz(b, g.get("yol"), UZANTILAR, "mod_excel", yeni=False)
    riskli = riskli_icerik(p)
    if riskli and g.get("kayip_kabul") is not True:
        raise AracHatasi(f"{pol.gorunen(p)} şunları içeriyor: {', '.join(riskli)}. Bunlar kaydederken kaybolabilir ya "
                         "da bozulabilir (openpyxl koruyamıyor). Yazmadım. Kullanıcı kabul ederse kayip_kabul=true ile "
                         "yeniden dene (önce yedek alınır); ya da yeni bir dosyaya yaz.")
    makro = p.suffix.lower() == ".xlsm"
    try:
        wb = load_workbook(p, keep_vba=makro, keep_links=True, data_only=False)
    except Exception as e:
        raise AracHatasi(f"Excel dosyası açılamadı: {e.__class__.__name__}: {e}") from e
    return pol, p, wb, riskli, _vba(p) if makro else None


def _kaydet(b: AracBaglami, pol, p, wb, vba: bytes | None, yeni: bool) -> str:
    from tavren.araclar import belge_yazma
    from openpyxl import load_workbook
    wb.calculation.fullCalcOnLoad = True  # formüllerin kayıtlı değeri openpyxl'de silinir; Excel açınca hesaplar

    def dogrula(yol):
        load_workbook(yol, read_only=True).close()
        if vba is not None and _vba(yol) != vba:
            raise AracHatasi("Makro (VBA) korunamadı; dosyayı değiştirmedim.")
    yedek = "" if yeni else f" Eski hâli yedeklendi: {belge_yazma.yedekle(b, pol, p)}."
    belge_yazma.kaydet(pol, p, wb.save, dogrula)
    return yedek + (" Makro korundu." if vba is not None else "")


def _hucre_degeri(v, azami_metin: int = 32767):
    if v is None or isinstance(v, (bool, int, float)):
        return v
    if isinstance(v, str):
        if len(v) > azami_metin:
            raise AracHatasi(f"Bir hücre metni Excel sınırını ({azami_metin} karakter) aşıyor.")
        return v
    raise AracHatasi(f"Hücre değeri metin, sayı, mantıksal ya da boş olmalı ({type(v).__name__} verildi).")


def _tablo(degerler, azami_hucre: int) -> list[list]:
    if not isinstance(degerler, list):
        degerler = [[degerler]]
    elif degerler and not any(isinstance(x, list) for x in degerler):
        degerler = [degerler]
    satirlar = [[_hucre_degeri(v) for v in (s if isinstance(s, list) else [s])] for s in degerler]
    if not satirlar or not any(satirlar):
        raise AracHatasi("degerler boş.")
    if sum(len(s) for s in satirlar) > azami_hucre:
        raise AracHatasi(f"Tek seferde en fazla {azami_hucre} hücre yazılır; parçalara böl.")
    return satirlar


def _sayfa_adi_dogrula(ad) -> str:
    ad = str(ad or "").strip()
    if not ad or len(ad) > 31 or _GECERSIZ_SAYFA.search(ad):
        raise AracHatasi("Sayfa adı 1-31 karakter olmalı ve [ ] : * ? / \\ içermemeli.")
    return ad


def _olustur(b: AracBaglami, g: dict) -> str:
    from tavren.araclar import belge_yazma
    try:
        from openpyxl import Workbook
    except ImportError as e:
        raise AracHatasi("Excel modu kurulu değil (openpyxl yok).") from e
    pol, p = belge_yazma.hedef_coz(b, g.get("yol"), (".xlsx",), "mod_excel", yeni=True)
    adlar = [_sayfa_adi_dogrula(a) for a in (g.get("sayfalar") or ["Sayfa1"])]
    if len({a.casefold() for a in adlar}) != len(adlar):
        raise AracHatasi("Sayfa adları farklı olmalı.")
    wb = Workbook()
    wb.active.title = adlar[0]
    for ad in adlar[1:]:
        wb.create_sheet(ad)
    azami = int(b.ayarlar().al("mod_excel.azami_yazma_hucre"))
    if g.get("degerler") is not None:
        for satir in _tablo(g["degerler"], azami):
            wb.active.append(satir)
    _kaydet(b, pol, p, wb, None, yeni=True)
    return f"Oluşturuldu: {pol.gorunen(p)} (sayfalar: {', '.join(adlar)})."


def _yaz(b: AracBaglami, g: dict) -> str:
    islem = g.get("islem") or "hucre"
    if islem not in ("hucre", "satir_ekle", "sayfa_ekle"):
        raise AracHatasi("islem 'hucre', 'satir_ekle' ya da 'sayfa_ekle' olmalı.")
    azami = int(b.ayarlar().al("mod_excel.azami_yazma_hucre"))
    if islem != "sayfa_ekle":
        satirlar = _tablo(g.get("degerler"), azami)  # dosyayı açmadan önce girdiyi denetle
    pol, p, wb, riskli, vba = _yazilabilir_ac(b, g)
    from openpyxl.utils import get_column_letter
    from openpyxl.utils.cell import coordinate_from_string, column_index_from_string
    if islem == "sayfa_ekle":
        ad = _sayfa_adi_dogrula(g.get("sayfa"))
        if ad.casefold() in (s.casefold() for s in wb.sheetnames):
            raise AracHatasi(f"'{ad}' adlı sayfa zaten var.")
        wb.create_sheet(ad)
        ozet = f"Sayfa eklendi: '{ad}'"
        if g.get("degerler") is not None:
            for satir in _tablo(g["degerler"], azami):
                wb[ad].append(satir)
            ozet += " (değerlerle)"
    elif islem == "hucre":
        ws = _sayfa(wb, g.get("sayfa"))
        try:
            harf, satir_no = coordinate_from_string(str(g.get("hucre") or "").strip().upper())
        except Exception as e:  # openpyxl CellCoordinatesException
            raise AracHatasi("hucre 'B2' gibi bir adres olmalı.") from e
        sutun = column_index_from_string(harf)
        for i, satir in enumerate(satirlar):
            for j, v in enumerate(satir):
                ws.cell(row=satir_no + i, column=sutun + j, value=v)
        son = f"{get_column_letter(sutun + max(len(s) for s in satirlar) - 1)}{satir_no + len(satirlar) - 1}"
        ozet = f"Yazıldı: {ws.title}!{harf}{satir_no}:{son} ({sum(len(s) for s in satirlar)} hücre)"
    else:
        ws = _sayfa(wb, g.get("sayfa"))
        bas = ws.max_row + 1 if (ws.max_row > 1 or ws["A1"].value is not None) else 1
        for i, satir in enumerate(satirlar):  # append değil: boş sayfada openpyxl 2. satırdan başlıyor
            for j, v in enumerate(satir):
                ws.cell(row=bas + i, column=1 + j, value=v)
        ozet = f"Satır eklendi: {ws.title} satır {bas}-{bas + len(satirlar) - 1}"
    ek = _kaydet(b, pol, p, wb, vba, yeni=False)
    if riskli:
        ek += f" Uyarı: {', '.join(riskli)} kaybolmuş ya da değişmiş olabilir (kullanıcı kabul etti; yedekten dönülebilir)."
    return (f"{ozet} → {pol.gorunen(p)}.{ek} Formüllerin kayıtlı değerleri dosyada yok; Excel açınca yeniden "
            "hesaplar (excel_oku o zamana kadar 'kayıtlı değer yok' der).")


def _yaz_ozet(g: dict) -> tuple[str, str]:
    import json
    islem = g.get("islem") or "hucre"
    ne = {"hucre": f"hücre yazma ({g.get('sayfa') or 'ilk sayfa'}!{g.get('hucre')})", "satir_ekle": "satır ekleme",
          "sayfa_ekle": f"sayfa ekleme ('{g.get('sayfa')}')"}.get(islem, islem)
    ayrinti = json.dumps(g.get("degerler"), ensure_ascii=False)
    return f"Excel'e {ne}: {g.get('yol')}" + (" · kayıp kabul" if g.get("kayip_kabul") else ""), ayrinti[:1500]


def _olustur_ozet(g: dict) -> tuple[str, str]:
    import json
    return f"Yeni Excel dosyası: {g.get('yol')}", json.dumps(g.get("degerler"), ensure_ascii=False)[:1500]


_DEGERLER = {"type": "array", "description": "satırlar [[\"Ad\", 3, \"=B2*2\"]]; '=' formül", "items": {}}
ARACLAR = ARACLAR + (
    AracTanimi(
        "excel_olustur",
        "Yeni .xlsx oluşturur (varsa yazmaz).",
        {"type": "object", "properties": {
            "yol": {"type": "string"}, "sayfalar": {"type": "array", "items": {"type": "string"}},
            "degerler": _DEGERLER}, "required": ["yol"]},
        _olustur, "dosya", "izinler.dosya_yaz", ozetle=_olustur_ozet, gunlukle=True),
    AracTanimi(
        "excel_yaz",
        "Var olan Excel'e yazar: hucre (aralık, formül), satir_ekle (sona), sayfa_ekle. Önce yedek.",
        {"type": "object", "properties": {
            "yol": {"type": "string"},
            "islem": {"type": "string", "enum": ["hucre", "satir_ekle", "sayfa_ekle"]},
            "sayfa": {"type": "string"}, "hucre": {"type": "string", "description": "sol üst, ör. 'B2'"},
            "degerler": _DEGERLER, "kayip_kabul": {"type": "boolean"}, "toplu": TOPLU}, "required": ["yol"]},
        _yaz, "dosya", "izinler.dosya_yaz", ozetle=_yaz_ozet, gunlukle=True),
)
