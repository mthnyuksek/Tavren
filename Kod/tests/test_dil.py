"""Beş dil: ekrandaki her metin çevrilmiş mi, kataloglar tam mı, dil doğru seçiliyor mu."""

import json
import re
import shutil
import subprocess
import tomllib
from functools import cache
from pathlib import Path

import pytest

import sunucu_metinleri
from tavren.kapi import diller, sunucu, yonetim
from js_metinleri import katalog, metinler

ASISTAN = Path(diller.__file__).resolve().parents[2]
STATIK = ASISTAN / "istemciler/panel/statik"
PANEL, KAPI = STATIK / "js/diller", ASISTAN / "kapi/diller"
KODLAR = ("en", "de", "pt", "zh")

# Ekrana çıkmayan ya da bilerek çevrilmeyen Türkçe harfli metinler: (dosya, metnin başı)
ISTISNA = {
    ("sw.js", "zaman aşımı"), ("app.js", "sekme.js 'export default"), ("app.js", "#ayarlar/Arayüz"),
    ("ayarlar.js", "araç"),  # açıklamanın içinde aranan sözcük
}
# Ayarlar kategorilerinin iç adları (adres çubuğunda ve kodda anahtar); ekranda cev() ile görünürler.
KATEGORI = {"Hafıza", "Araçlar", "İzinler", "Görevler", "Uyandırma", "Arayüz", "Erişim"}


def _oku(yol: Path) -> str:
    return yol.read_text(encoding="utf-8").replace("\r\n", "\n")


def _ad(yol: Path) -> str:
    return f"{yol.parent.name}/{yol.name}" if yol.name == "sekme.js" else yol.name


@cache
def _betikler() -> dict[str, list]:
    yollar = [y for y in sorted([*STATIK.rglob("*.js"), *ASISTAN.glob("modlar/*/sekme.js")])
              if PANEL not in y.parents and y.name != "dil.js"]
    return {_ad(y): metinler(_oku(y)) for y in yollar}


def _html_metinleri(kaynak: str) -> set[str]:
    """data-cev="metin title" yazan öğelerin çevrilen yazıları (dil.js sayfayiCevir)."""
    bulunan = set()
    for ozellik, ic in re.findall(r'<\w+([^>]*data-cev="[^"]+"[^>]*)>([^<]*)', kaynak):
        for a in re.search(r'data-cev="([^"]+)"', ozellik)[1].split():
            bulunan.add(ic if a == "metin" else re.search(rf'(?<![\w-]){a}="([^"]*)"', ozellik)[1])
    return bulunan


@cache
def _panel_metinleri() -> frozenset[str]:
    sayfalar = [_html_metinleri(_oku(STATIK / a)) for a in ("index.html",)]
    # dil.js'in kendi metni: araç hatasının öneki
    return frozenset({m.deger for ms in _betikler().values() for m in ms if m.sarili}.union({"Hata: "}, *sayfalar))


@cache
def _yonetim_metinleri() -> frozenset[str]:
    betik = {m.deger for m in metinler(yonetim.BETIK) if m.sarili}
    return frozenset(betik | _html_metinleri(yonetim.SAYFA) | set(re.findall("<title>(.*?)</title>", yonetim.SAYFA)))


KATALOGLAR = {"panel": (PANEL, "", _panel_metinleri), "panel_sunucu": (PANEL, "sunucu_", sunucu_metinleri.tumu),
              "yonetim": (KAPI, "", _yonetim_metinleri), "yonetim_sunucu": (KAPI, "sunucu_", sunucu_metinleri.yonetim_tumu)}


def test_ekrandaki_metinler_ceviriden_geciyor():
    sarilmamis = []
    for ad, ms in {**_betikler(), "yonetim": metinler(yonetim.BETIK)}.items():
        for m in ms:
            if m.sarili or not re.search("[çğıöşüÇĞİÖŞÜ]", m.deger):
                continue
            stil = ad == "ingilizce/sekme.js" and m.deger.startswith("\n.ing-baslik")
            hal_eki = ad == "asistan.js" and len(m.deger) <= 2  # yalnız Türkçede eklenen ekler
            if stil or hal_eki or ad == "ayarlar.js" and m.deger in KATEGORI:
                continue
            if not any(ad == a and m.deger.startswith(bas) for a, bas in ISTISNA):
                sarilmamis.append(f"{ad}:{m.satir} {m.deger[:60]!r}")
    assert not sarilmamis, "cev(\"…\") içine al:\n" + "\n".join(sarilmamis)


@pytest.mark.parametrize("ad", ["index.html", "yonetim"])
def test_sayfalarda_isaretsiz_metin_yok(ad):
    kaynak = yonetim.SAYFA if ad == "yonetim" else _oku(STATIK / ad)
    kaynak = re.sub(r"(?s)<(script|style|title)\b.*?</\1>|<!--.*?-->", "", kaynak)
    # asistanın adı: sayfa açılınca kişinin verdiği adla değişir
    cevrilen, eksik = _html_metinleri(kaynak) | {"Asistan", "Tavren"}, []
    for metin in re.findall(r">([^<>]*[A-Za-zÇĞİÖŞÜçğıöşü]{2}[^<>]*)<", kaynak):
        if metin not in cevrilen and "{{" not in metin:
            eksik.append(metin.strip())
    for metin in re.findall(r'(?:title|placeholder|aria-label|alt)="([^"]*[çğıöşüÇĞİÖŞÜ][^"]*)"', kaynak):
        if metin not in cevrilen:
            eksik.append(metin)
    assert not eksik, f"data-cev yok: {eksik}"


@pytest.mark.parametrize("kod", KODLAR)
@pytest.mark.parametrize("tur", KATALOGLAR)
def test_katalog_tam(tur, kod):
    klasor, on, beklenen = KATALOGLAR[tur]
    kayitlar, gereken = katalog(_oku(klasor / f"{on}{kod}.js")), set(beklenen())
    assert not gereken - set(kayitlar), f"{on}{kod}.js eksik"
    assert not set(kayitlar) - gereken, f"{on}{kod}.js kullanılmayan"
    if on:
        assert all(len(c) == 1 for c in kayitlar.values()), "sunucu metninde {bir, cok} yok (dil.js sunucudan)"
    bozuk = []
    for metin, ceviriler in kayitlar.items():
        yer = sorted(set(re.findall(r"\{\d+\}", metin)))
        for c in ceviriler:
            if sorted(set(re.findall(r"\{\d+\}", c))) != yer or c.count("\n") != metin.count("\n") or not c.strip():
                bozuk.append(f"{metin!r} → {c!r}")
    assert not bozuk, "yer tutucu ya da satır sonu uymuyor:\n" + "\n".join(bozuk)


# Kodda parça parça kurulan cümleler: bütün hâlleri kaynakta aranamaz, yalnız sözcükleri aranır.
BIRLESIK = ("{0} {1} denemede", '{0} "{1}" skill', "Dosyaya ", "Excel'e ",
            "'{0}' silindi", "Durduruldu (", "Zaten kapalıydı", "Beklenmedik biçimde")


def test_sunucu_metinleri_kaynakta_duruyor():
    """Elle yazılmış listedeki metin hâlâ kodda: silinen ya da değişen fark edilsin."""
    kaynak = re.sub(r'"\s*\n\s*(?:\+ )?\(?f?"|\\', "", sunucu_metinleri.kaynak_metni().replace("\r\n", "\n"))
    kayip = []
    for metin in sunucu_metinleri.SABIT + sunucu_metinleri.YONETIM_SABIT:
        parcalar = [p.strip() for p in re.split(r"\{\d+\}", metin)]
        aranan = [max(parcalar, key=len)]
        if metin.startswith(BIRLESIK):
            aranan = [s for p in parcalar for s in re.split(r"[\s'\"().;:,—]+", p) if len(s) > 3]
        kayip += [f"{metin!r}: {a}" for a in aranan if a not in kaynak and a.replace(" ", "_") not in kaynak]
    assert not kayip, "\n".join(kayip)


def test_kapi_giris_sayfasi():
    kaynak = _oku(Path(sunucu.__file__))
    kullanilan = {m.replace('"\n                 "', "") for m in re.findall(r'cev\(dil, "([^"]+)"', kaynak)}
    assert kullanilan <= set(diller.METINLER) and len(diller.METINLER) - len(kullanilan) == 1  # biri değişkenden gelir
    for metin, ceviriler in diller.METINLER.items():
        assert len(ceviriler) == len(diller.SIRA) and all(ceviriler)
        assert all(c.count("{0}") == metin.count("{0}") for c in ceviriler)
    secim = {"": "tr", "tr-TR,tr;q=0.9": "tr", "de-AT,de;q=0.9,en;q=0.8": "de", "pt-BR": "pt", "zh-Hant-TW": "zh",
             "en-US": "en", "fr-FR,de;q=0.5": "en", "<script>": "en"}
    assert {b: diller.sec(b) for b in secim} == secim
    sayfa = sunucu.giris_sayfasi(diller.cev("de", "Çok fazla yanlış deneme. {0} sn sonra tekrar dene.", 7), "", 429, "de")
    assert '<html lang="de">'.encode() in sayfa and "in 7 s".encode() in sayfa and "Benutzername".encode() in sayfa
    assert "Kullanıcı adı".encode() in sunucu.giris_sayfasi()


def test_kataloglar_pakete_giriyor():
    paket = tomllib.loads((ASISTAN.parent / "pyproject.toml").read_text(encoding="utf-8"))
    veri = paket["tool"]["setuptools"]["package-data"]["tavren"]
    assert "istemciler/panel/statik/js/diller/*" in veri and "kapi/diller/*" in veri
    exe = (ASISTAN.parent / "paketleme/exe_derle.py").read_text(encoding="utf-8")  # yönetim paneli exe'den de açılır
    for yol in (yonetim.DILLER, yonetim.DIL_JS):
        assert yol.exists() and f'"{yol.relative_to(ASISTAN.parent).as_posix()}"' in exe


# --- dil.js, Node'da: tarayıcı yerine küçük bir taklit
BETIK = """
const [adres, dil, secilen] = process.argv.slice(1);
const kutu = new Map(secilen ? [["asistan-dil", secilen]] : []);
globalThis.localStorage = { getItem: (k) => kutu.get(k) ?? null, setItem: (k, v) => kutu.set(k, v), removeItem: (k) => kutu.delete(k) };
globalThis.document = { documentElement: {} };
Object.defineProperty(globalThis, "navigator", { value: { language: dil, languages: [dil] }, configurable: true });
let onbellek = null;
globalThis.caches = { delete: async () => { onbellek = null; }, open: async () => ({ put: async (_, c) => { onbellek = await c.json(); } }) };
const d = await import(adres);
await d.bildirimSozluguSakla();
const s = d.sunucudan;
console.log(JSON.stringify({ dil: d.dil, etiket: document.documentElement.lang, yerel: d.YEREL, kaydet: d.cev("Kaydet"),
  bilinmeyen: d.cev`Böyle bir metin yok ${5}`, bir: d.cev`${1} dk önce`, sunucu: s("Onay bekliyor"),
  kalip: s('Ada "x" skill\\'ini sildi.'), ic: s("Hata: Bilinmeyen ayar: yok.boyle"), kisi: s("Benim kendi yazım"),
  onbellek: onbellek && onbellek.metinler["Onay bekliyor"], kaliplar: onbellek?.kaliplar.length ?? 0 }));
"""


def _node(dil: str, secilen: str = "") -> dict:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node yok")
    r = subprocess.run([node, "--input-type=module", "-e", BETIK, (STATIK / "js/dil.js").as_uri(), dil, secilen],
                       capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_dil_secimi_ve_ceviri():
    tr = _node("tr-TR")
    assert (tr["dil"], tr["kaydet"], tr["sunucu"], tr["onbellek"]) == ("tr", "Kaydet", "Onay bekliyor", None)
    de = _node("de-AT")
    assert (de["dil"], de["etiket"], de["yerel"], de["kaydet"]) == ("de", "de", "de-AT", "Speichern")
    assert de["sunucu"] == de["onbellek"] == "Wartet auf Freigabe" and de["kaliplar"] > 100
    assert de["kalip"] == "Ada hat den Skill „x“ gelöscht."
    assert "Bilinmeyen" not in de["ic"] and "yok.boyle" in de["ic"]
    assert de["bilinmeyen"] == "Böyle bir metin yok 5" and de["kisi"] == "Benim kendi yazım"
    assert _node("fr-FR")["dil"] == "en"  # beşinden biri değilse İngilizce
    assert _node("de-DE", "zh")["dil"] == "zh" and _node("tr", "pt")["yerel"] == "pt-BR"  # seçim cihazdan önce gelir
    assert _node("tr", "uydurma")["dil"] == "tr"


PUSH = """
import fs from "node:fs";
const [sw, adres] = process.argv.slice(1);
let kayit = null; const dinleyen = {}, cikti = [];
const onbellek = { put: async (_, c) => { kayit = c; } };
globalThis.localStorage = { getItem: () => "en" };
globalThis.caches = { open: async () => onbellek, delete: async () => { kayit = null; }, match: async () => kayit?.clone() };
globalThis.self = { addEventListener: (ad, f) => { dinleyen[ad] = f; }, clients: { matchAll: async () => [] },
  registration: { showNotification: async (baslik, s) => { cikti.push([baslik, s.body]); } }, location: { origin: "x" } };
(0, eval)(fs.readFileSync(sw, "utf8"));
const gonder = async (v) => { let is; dinleyen.push({ data: { json: () => v }, waitUntil: (s) => { is = s; } }); await is; };
const onay = { tur: "onay", baslik: "Onay bekliyor", govde: "Dosyaya yazma: a.md (5 karakter)" };
await gonder(onay);  // sözlük yokken Türkçe
await (await import(adres)).bildirimSozluguSakla();
await gonder(onay);
await gonder({ tur: "cevap", baslik: "Ada", govde: "Onay bekliyor" });
await gonder({ tur: "hatirlatma", baslik: "⏰ Hatırlatma", govde: "Onay bekliyor" });
console.log(JSON.stringify(cikti));
"""


def test_bildirim_basligi_cevrilir_kisinin_yazisi_cevrilmez():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node yok")
    r = subprocess.run([node, "--input-type=module", "-e", PUSH, str(STATIK / "sw.js"), (STATIK / "js/dil.js").as_uri()],
                       capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert r.returncode == 0, r.stderr
    turkce, onay, cevap, hatirlatma = json.loads(r.stdout)
    assert turkce == ["Onay bekliyor", "Dosyaya yazma: a.md (5 karakter)"]
    assert onay[0] == "Waiting for approval" and "a.md" in onay[1] and "Dosyaya" not in onay[1]
    assert cevap == ["Ada", "Onay bekliyor"] and hatirlatma == ["⏰ Reminder", "Onay bekliyor"]
