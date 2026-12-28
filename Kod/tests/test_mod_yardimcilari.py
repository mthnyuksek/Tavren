"""v0.20: mod sistemi genişlemesi — sessiz uyandırma, sekmeden dosya yükleme, güvenli Markdown, form yardımcıları."""

import asyncio
import io
import json
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

from test_panel import Panel, Sahte
from test_telegram import BEN, Ortam, Sahte as TgSahte, bekle

from tavren import modlar
from tavren.araclar import islem_gunlugu, kayit
from tavren.araclar.kayit import AracBaglami, AracHatasi, calistir_denetimli
from tavren.araclar.mcp_sunucu import baglam_kur
from tavren.cekirdek import uyandirma
from tavren.cekirdek.ayarlar import Ayarlar
from tavren.cekirdek.kasa import Kasa
from tavren.modlar import yukleme
from tavren.saglayicilar.temel import AracCagrisi, Bitti, MetinParcasi

STATIK = Path(__file__).resolve().parents[1] / "tavren" / "istemciler" / "panel" / "statik"


@pytest.fixture(autouse=True)
def _mod_kasasi_temizle():
    """Testlerde kurulan modlar (dersler, eski) sonraki test dosyalarının mod listesine sızmasın."""
    yield
    modlar.kasa_ayarla(None)


@pytest.fixture
def kasa(tmp_path):
    k = Kasa.olustur(tmp_path / "K")
    a = Ayarlar(k)
    a.ayarla("telegram.yoklama_saniye", 1)
    a.ayarla("telegram.duzenleme_saniye", 0.5)
    a.ayarla("gorevler.etkin", False)
    return k


def kos(f):
    return asyncio.run(f())


class AracliSahte(Sahte):
    """Sessiz işte araç çağırıyormuş gibi davranan sahte model."""

    async def sohbet(self, istek):
        self.istekler.append(istek)
        yield AracCagrisi("odev_degerlendir")
        yield MetinParcasi("Ödev 3: 85/100 kaydedildi.")
        yield Bitti("Ödev 3: 85/100 kaydedildi.", "sahte")


async def _bitmesini_bekle(api, kimlik):
    await bekle(lambda: api._sessiz_isler.get(kimlik, {}).get("durum") in ("bitti", "hata"))
    return api._sessiz_isler[kimlik]


# ------------------------------------------------------------------ 1) sessiz uyandırma
def test_sessiz_uyandirma_sohbeti_kirletmez(kasa):
    async def f():
        async with Panel(kasa, AracliSahte()) as p:
            akis = await p.akis()
            sonuc = await p.api.uyandir("Ödev 3'ü değerlendir ve odev_degerlendir ile kaydet.", False, "mod:dersler",
                                        sessiz=True)
            assert "iş: s1" in sonuc and "sohbete yazılmayacak" in sonuc
            k = await _bitmesini_bekle(p.api, "s1")
            assert k["durum"] == "bitti" and k["araclar"] == ["odev_degerlendir"] and "85/100" in k["sonuc"]
            # sohbet (arşiv) boş: ne talimat ne cevap
            assert p.ork.arsiv.sayi() == 0
            # model talimatı ayrı, taze oturumda ve "sessiz iş" etiketiyle gördü
            istek = p.saglayici.istekler[-1]
            assert istek.taze and len(istek.mesajlar) == 1
            assert "sessiz iş: mod:dersler] Ödev 3'ü değerlendir" in istek.mesajlar[0].icerik
            assert "## Sessiz iş" in istek.sistem
            assert dict(istek.arac_ortami).get("ASISTAN_KANAL") == "sessiz"
            # canlı akışa yalnızca sessiz_is olayları (mesaj/parça/bitti/hatirlatma yok)
            await asyncio.sleep(0.2)
            olaylar = []
            while not akis.empty():
                olaylar.append(await akis.get())
            adlar = {o for o, _ in olaylar if o != "merhaba"}
            assert adlar == {"sessiz_is"}, adlar
            assert [v["durum"] for o, v in olaylar if o == "sessiz_is"] == ["bekliyor", "calisiyor", "bitti"]
            # işlem günlüğü: uyandırma (sessiz) + işin kendisi
            g = islem_gunlugu.liste(p.ork._db, 50)
            uy = [x for x in g if x.arac == "uyandir"]
            assert uy[-1].girdi["sessiz"] is True and uy[-1].girdi["is"] == "s1"
            si = [x for x in g if x.arac == "sessiz_is"]
            assert len(si) == 1 and si[0].durum == "serbest" and si[0].girdi["araclar"] == ["odev_degerlendir"]
            assert "85/100" in si[0].sonuc
            # durum ucu (sekme v.isBekle yoklar)
            d, v = await p.iste("GET", "/api/modlar/dersler/isler")
            assert d == 200 and [x["kimlik"] for x in v["isler"]] == ["s1"]
            d, v = await p.iste("GET", "/api/modlar/baska/isler")
            assert v["isler"] == []
            # sonraki gerçek mesajda tek satırlık iz modele gider (arşive ayrı mesaj yazılmadı)
            d, _ = await p.iste("POST", "/api/mesaj", {"metin": "selam"})
            assert d == 202
            await bekle(lambda: p.ork.arsiv.sayi() == 2)
            kul = p.ork.arsiv.son(2)[0]
            assert kul.icerik == "selam" and len(kul.ek["sessiz_isler"]) == 1
            assert kul.ek["sessiz_isler"][0].startswith("[sessiz iş] mod:dersler")
            son_istek = p.saglayici.istekler[-1].mesajlar[-1].icerik
            assert "[sessiz iş] mod:dersler" in son_istek and "Ödev 3'ü değerlendir" not in son_istek
            # not bir kez gider
            await p.iste("POST", "/api/mesaj", {"metin": "ikinci"})
            await bekle(lambda: p.ork.arsiv.sayi() == 4)
            assert "sessiz_isler" not in (p.ork.arsiv.son(2)[0].ek or {})
    kos(f)


def test_sessiz_uyandirma_telegram_ve_sinir(kasa):
    async def f():
        async with Ortam(kasa, TgSahte(("Değerlendirdim.",))) as o:
            await o.api.uyandir("birinci", False, "mod:dersler", sessiz=True)
            await _bitmesini_bekle(o.api, "s1")
            await asyncio.sleep(0.3)
            assert o.tg.gonderilen(BEN) == []           # sessiz: Telegram'a hiçbir şey
            assert o.ork.arsiv.sayi() == 0
            # açıkça istenirse yalnızca sonuç gider
            await o.api.uyandir("ikinci", True, "mod:dersler", sessiz=True)
            await _bitmesini_bekle(o.api, "s2")
            await bekle(lambda: o.tg.gonderilen(BEN) == ["Değerlendirdim."])
            # dakikada 2 sınırı sessiz olanlar için de geçerli
            with pytest.raises(uyandirma.SinirAsildi):
                await o.api.uyandir("üçüncü", False, "mod:dersler", sessiz=True)
    kos(f)


def test_sessiz_is_hatasi_sohbeti_etkilemez(kasa):
    class Bozuk(Sahte):
        async def sohbet(self, istek):
            from tavren.saglayicilar.temel import SaglayiciHatasi
            self.istekler.append(istek)
            raise SaglayiciHatasi("limit")
            yield  # pragma: no cover

    async def f():
        async with Panel(kasa, Bozuk()) as p:
            await p.api.uyandir("x", False, "mod:dersler", sessiz=True)
            k = await _bitmesini_bekle(p.api, "s1")
            assert k["durum"] == "hata" and "limit" in k["hata"]
            assert p.ork.arsiv.sayi() == 0
            assert [x.durum for x in islem_gunlugu.liste(p.ork._db, 20) if x.arac == "sessiz_is"] == ["hata"]
    kos(f)


def test_baglam_sessiz_kopru_ve_uyandirici(kasa):
    b = AracBaglami(kasa=kasa, arama=None, mod="dersler")
    giden = []
    b.kopru = lambda istek: giden.append(istek) or {"tamam": True, "neden": "Sessiz iş kuyruğa alındı (iş: s4)"}
    assert "iş: s4" in b.uyandir("değerlendir", sessiz=True)
    assert giden[-1] == {"tur": "uyandir", "metin": "değerlendir", "telegram": False, "kaynak": "mod:dersler",
                         "sessiz": True}
    b.uyandir("normal")
    assert "sessiz" not in giden[-1]                    # eski biçim aynen
    cagri = []
    b.uyandirici = lambda m, t, k, **kw: cagri.append((m, t, k, kw)) or "tamam"
    b.uyandir("a", sessiz=True)
    b.uyandir("b")
    assert cagri == [("a", False, "mod:dersler", {"sessiz": True}), ("b", False, "mod:dersler", {})]

    async def f():
        async with Panel(kasa) as p:
            c = await p.api._uyandir_koprusu({"metin": "selam", "kaynak": "mod:dersler", "sessiz": True})
            assert c["tamam"] and "iş: s1" in c["neden"]
            await _bitmesini_bekle(p.api, "s1")
            assert p.ork.arsiv.sayi() == 0
    kos(f)


# ------------------------------------------------------------------ 2) dosya yükleme
SEKME = "export default { ac(kok, v) { kok.append(v.el('p', {}, 'x')); } };"
KOD = '''from tavren.araclar.kayit import AracTanimi


def _oku(b, g):
    return b.yuklenen_oku(g["yol"])


ARACLAR = (AracTanimi("odev_oku", "Yüklenen dosyayı okur.", {"type": "object", "properties": {"yol": {"type": "string"}}},
                      _oku, "mod"),)
'''


def _mod_kur(kasa, p, ad="dersler"):
    b = baglam_kur(kasa)
    try:
        metin, hata = calistir_denetimli(kayit.bul("mod_yaz"), b, {"ad": ad, "baslik": "Dersler", "aciklama": "d",
                                                                  "kod": KOD, "sekme_js": SEKME})
        assert not hata, metin
    finally:
        b.arama.db.close()
    m = modlar.bul(ad)
    modlar.onayla(m, modlar.kod(m)["ozet"], "2026-11-23T10:00:00")
    modlar.ayarla(p.ork.ayarlar, ad, True)


def _yukle(p, mod, ad, veri, klasor=None, tur="application/octet-stream", uzantilar=None):
    from urllib.parse import urlencode
    q = {"ad": ad, **({"klasor": klasor} if klasor else {}), **({"uzantilar": uzantilar} if uzantilar else {})}
    return p.iste("POST", f"/api/modlar/{mod}/yukle?{urlencode(q)}", basliklar={"Content-Type": tur}, ham_govde=veri)


def test_sekmeden_dosya_yukleme(kasa):
    async def f():
        async with Panel(kasa) as p:
            d, _ = await _yukle(p, "dersler", "a.cpp", b"int main(){}")
            assert d == 404                                       # mod yok/kapalı
            _mod_kur(kasa, p)
            veri_k = kasa.sistem / "Mod_Verisi" / "dersler"
            d, v = await _yukle(p, "dersler", "cozum.cpp", b"int main() { return 0; }\n", klasor="odev3")
            assert d == 201 and v["yol"] == "yuklemeler/odev3/cozum.cpp" and v["boyut"] == 25
            assert (veri_k / "yuklemeler" / "odev3" / "cozum.cpp").read_bytes().startswith(b"int main")
            # aynı ad: üzerine yazılmaz, zaman damgası eklenir
            d, v2 = await _yukle(p, "dersler", "cozum.cpp", b"ikinci", klasor="odev3")
            assert d == 201 and v2["yol"] != v["yol"] and v2["ad"].startswith("cozum_") and v2["ad"].endswith(".cpp")
            assert (veri_k / "yuklemeler" / "odev3" / "cozum.cpp").read_bytes().startswith(b"int main")
            # path traversal: ad ve klasör
            for kotu in ("../cozum.cpp", "..\\cozum.cpp", "a/b.cpp", "..", ".gizli.cpp"):
                d, v = await _yukle(p, "dersler", kotu, b"x")
                assert d == 400, kotu
            for kotu in ("../takvim", "a/../../b", "x y", "a/b/c/d"):
                d, _ = await _yukle(p, "dersler", "a.cpp", b"x", klasor=kotu)
                assert d == 400, kotu
            assert not (kasa.sistem / "Mod_Verisi" / "takvim").exists() and not list(kasa.alan.rglob("*.cpp"))
            # boyut: 5 MB üstü reddedilir (HTTP katmanında), tam 5 MB kabul
            async def reddedildi(ad, boyut):
                try:  # sunucu gövdeyi okumadan 413 verip kapatır; istemci yazarken bağlantı kopabilir (Windows)
                    d, _ = await _yukle(p, "dersler", ad, b"x" * boyut)
                    assert d == 413
                except (ConnectionError, OSError):
                    pass
                assert not list((veri_k / "yuklemeler").rglob(ad))
            await reddedildi("buyuk.txt", 5 * 1024 * 1024 + 1)
            d, _ = await _yukle(p, "dersler", "tam.txt", b"x" * (5 * 1024 * 1024))
            assert d == 201
            p.ork.ayarlar.ayarla("modlar.yukleme_mb", 1)
            await reddedildi("orta.txt", 1024 * 1024 + 10)
            # sınırın altı ama modun kendi [yukleme] azami_mb'sinden büyük: işleyici reddeder
            with pytest.raises(yukleme.YuklemeHatasi, match="büyük"):
                yukleme.kaydet(veri_k, "k.txt", b"x" * 11, 10, yukleme.VARSAYILAN_UZANTILAR)
            # uzantı: çalıştırılabilir hep reddedilir; sekme listeyi daraltabilir
            d, v = await _yukle(p, "dersler", "virus.exe", b"MZ")
            assert d == 415
            d, v = await _yukle(p, "dersler", "not.md", b"# x", uzantilar=".cpp,.h")
            assert d == 415 and ".cpp" in v["hata"]
            d, _ = await _yukle(p, "dersler", "a.h", b"#pragma once", uzantilar=".cpp,.h")
            assert d == 201
            # JSON gövde değil ham gövde ister
            d, _ = await _yukle(p, "dersler", "a.txt", b"{}", tur="application/json")
            assert d == 415
            # modun aracı yüklenen dosyayı okur (sekmeden)
            d, v = await p.iste("POST", "/api/modlar/dersler/arac/odev_oku", {"girdi": {"yol": "yuklemeler/odev3/cozum.cpp"}})
            assert d == 200 and not v["hata"] and "int main()" in v["sonuc"]
            d, v = await p.iste("POST", "/api/modlar/dersler/arac/odev_oku", {"girdi": {"yol": "../../telegram.json"}})
            assert v["hata"]
    kos(f)


def test_yuklenen_dosya_okuma(kasa):
    b = AracBaglami(kasa=kasa, arama=None, mod="dersler")
    vk = b.veri_klasoru()
    tum = yukleme.VARSAYILAN_UZANTILAR
    yukleme.kaydet(vk, "cozum.cpp", "// Türkçe açıklama\nint x;\n".encode(), 10_000, tum)
    yukleme.kaydet(vk, "resim.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 50, 10_000, tum)
    yukleme.kaydet(vk, "veri.txt", b"\x00\x01\x02ikili", 10_000, tum)
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w") as z:
        z.writestr("odev/main.cpp", "int main() { return 1; }")
        z.writestr("odev/notlar.md", "# Notlar")
        z.writestr("odev/derlenmis.o", b"\x7fELF\x00\x00")
    yukleme.kaydet(vk, "teslim.zip", tampon.getvalue(), 100_000, tum)
    assert "Türkçe açıklama" in b.yuklenen_oku("yuklemeler/cozum.cpp")
    assert "Türkçe açıklama" in b.yuklenen_oku("cozum.cpp")       # yuklemeler/ öneki isteğe bağlı
    assert "okunamaz" in b.yuklenen_oku("veri.txt")
    assert "okunamaz" in b.yuklenen_oku("resim.png") and "yuklenen_gorsel" in b.yuklenen_oku("resim.png")
    z = b.yuklenen_oku("teslim.zip")
    assert "int main() { return 1; }" in z and "# Notlar" in z and "derlenmis.o" in z and "okunmadı" in z
    g = b.yuklenen_gorsel("resim.png")
    assert g.gorseller[0][0] == "image/png"
    with pytest.raises(AracHatasi):
        b.yuklenen_gorsel("cozum.cpp")
    for kotu in ("../../telegram.json", "yuklemeler/../../x", "yok.txt", ""):
        with pytest.raises(AracHatasi):
            b.yuklenen_oku(kotu)
    assert [x["yol"] for x in b.yuklenenler()] == ["yuklemeler/cozum.cpp", "yuklemeler/resim.png",
                                                    "yuklemeler/teslim.zip", "yuklemeler/veri.txt"]
    # kısaltma
    yukleme.kaydet(vk, "uzun.txt", b"a" * 5000, 10_000, tum)
    assert "kısaltıldı" in b.yuklenen_oku("uzun.txt", azami_karakter=100)


def test_yukleme_kurallari_ve_mod_toml(tmp_path):
    assert yukleme.ad_dogrula('a<b>:c.cpp') == "a_b__c.cpp"
    assert yukleme.ad_dogrula("CON.txt") == "_CON.txt"
    for kotu in ("", "../a", "a/b", "a\\b", "x\x00.txt", ".env"):
        with pytest.raises(yukleme.YuklemeHatasi):
            yukleme.ad_dogrula(kotu)
    assert yukleme.izinli_uzantilar(None, None) == tuple(u for u in yukleme.VARSAYILAN_UZANTILAR)
    assert yukleme.izinli_uzantilar((".cpp", ".exe"), None) == (".cpp",)
    assert yukleme.izinli_uzantilar((".cpp", ".h"), "h") == (".h",)
    # mod.toml [yukleme]
    k = tmp_path / "dersler"
    k.mkdir()
    (k / "mod.toml").write_text('ad = "dersler"\n[yukleme]\nuzantilar = [".cpp", "H"]\nazami_mb = 2\n', "utf-8")
    m = modlar.tanim_oku(k, "asistan")
    assert m.yukleme_uzantilari == (".cpp", ".h") and m.yukleme_mb == 2
    (k / "mod.toml").write_text('ad = "dersler"\n[yukleme]\nuzantilar = ["../x"]\n', "utf-8")
    with pytest.raises(modlar.ModHatasi):
        modlar.tanim_oku(k, "asistan")
    (k / "mod.toml").write_text('ad = "dersler"\n', "utf-8")
    assert modlar.tanim_oku(k, "asistan").yukleme_uzantilari is None


# ------------------------------------------------------------------ 3) Markdown (node ile)
NODE = shutil.which("node")
MD_BETIK = r"""
const md = await import(process.argv[1]);
// küçük sahte DOM: agactanDom'un ürettiğini HTML'e döker
const kac = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const belge = {
  createTextNode: (t) => ({ html: () => kac(t) }),
  createElement: (e) => { const d = { e, oz: {}, c: [], setAttribute(a, v) { this.oz[a] = v; },
    appendChild(x) { this.c.push(x); },
    html() { return `<${e}${Object.entries(this.oz).map(([a, v]) => ` ${a}="${kac(v)}"`).join("")}>` + this.c.map((x) => x.html()).join("") + `</${e}>`; } };
    return d; },
};
const girdi = JSON.parse(process.argv[2]);
const cikti = girdi.map((m) => md.agactanDom(md.mdAgac(m), belge).html());
console.log(JSON.stringify(cikti));
"""


def _md(*metinler):
    if NODE is None:
        pytest.skip("node yok")
    yol = (STATIK / "js" / "markdown.js").as_uri()
    r = subprocess.run([NODE, "--input-type=module", "-e", MD_BETIK, yol, json.dumps(metinler)],
                       capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_markdown_guvenli():
    script, js, img, karisik = _md(
        "Merhaba <script>alert(1)</script> **kalın**",
        "[tıkla](javascript:alert(1)) ve [veri](data:text/html,<b>x</b>) ve [iyi](https://ornek.com/a?b=1)",
        '<img src=x onerror="alert(1)"> <a href="javascript:x">a</a>',
        "[x](JavaScript:alert(1)) [y]( javascript:alert(1)) <iframe src=//kotu>",
    )
    assert "<script" not in script and "&lt;script&gt;alert(1)&lt;/script&gt;" in script
    assert "<strong>kalın</strong>" in script
    assert js.count("<a ") == 1 and 'href="https://ornek.com/a?b=1"' in js
    assert 'target="_blank"' in js and 'rel="noopener noreferrer"' in js
    assert "href=\"javascript" not in js and "href=\"data:" not in js and "tıkla" in js
    assert "<img" not in img and "&lt;img" in img and "<a " not in img
    assert "<a " not in karisik and "<iframe" not in karisik


def test_markdown_bicimler():
    (cikti,) = _md("# Başlık\n\n- bir **kalın**\n- iki *eğik*\n  - iç\n\n1. a\n2. b\n\n"
                   "Satır içi `kod <b>` ve ~~eski~~\n\n```cpp\nint main() { return a<b; }\n```\n\n"
                   "| ad | puan |\n|---|--:|\n| Ali | 90 |\n\n> alıntı\n\n---\nhttps://ornek.com/yol\n\n| a | b |\n|-|:-:|\n| 1 | 2 |")
    for parca in ("<h1>Başlık</h1>", "<ul><li>bir <strong>kalın</strong></li><li>iki <em>eğik</em><ul><li>iç</li></ul></li></ul>",
                  "<ol><li>a</li><li>b</li></ol>", "<code>kod &lt;b&gt;</code>", "<del>eski</del>",
                  '<pre><code data-dil="cpp">int main() { return a&lt;b; }</code></pre>',
                  '<div class="md-tablo"><table><thead><tr><th>ad</th><th class="md-right">puan</th></tr></thead>',
                  "<td>Ali</td>", "<th class=\"md-center\">b</th>", "<blockquote><p>alıntı</p></blockquote>", "<hr>",
                  '<a href="https://ornek.com/yol" target="_blank" rel="noopener noreferrer">https://ornek.com/yol</a>'):
        assert parca in cikti, parca
    assert cikti.startswith('<div class="md">')


def test_markdown_ve_yardimcilar_paketle_geliyor():
    js = (STATIK / "js" / "markdown.js").read_text("utf-8")
    assert ".innerHTML" not in js and "insertAdjacentHTML" not in js
    y =(STATIK / "js" / "sekme_yardimcilari.js").read_text("utf-8")
    assert ".innerHTML" not in y
    app = (STATIK / "js" / "app.js").read_text("utf-8")
    assert "markdown: mdEleman" in app and "sekmeYardimcilari(t.mod)" in app
    css = (STATIK / "stil.css").read_text("utf-8")
    assert ".md pre" in css and "overflow-x: auto" in css and ".metin-kutusu" in css
    # harici CDN yok
    for dosya in (js, y):
        assert "cdn" not in dosya.lower() and "import(" not in dosya.replace("await import", "")


# ------------------------------------------------------------------ rehber
def test_rehber_yeni_yardimcilari_anlatir(kasa):
    b = baglam_kur(kasa)
    try:
        rehber, _ = calistir_denetimli(kayit.bul("mod_oku"), b, {})
    finally:
        b.arama.db.close()
    for parca in ("sessiz=True", "v.markdown(", "v.yukle(", "v.isBekle(", "v.bekle(", "v.metinKutusu(",
                  "v.dosyaSecici(", "v.taslak", "b.yuklenen_oku(", "b.yuklenen_gorsel(", "[yukleme]", "modlar.yukleme_mb"):
        assert parca in rehber, parca


def test_eski_sekme_ve_arac_aynen_calisir(kasa):
    """Yeni yardımcılar eklenince eski mod sekmesi ve aracı (sekme.js + v.arac) değişmeden çalışır."""
    async def f():
        async with Panel(kasa) as p:
            _mod_kur(kasa, p, "eski")
            d, v = await p.iste("GET", "/api/modlar/eski/sekme.js")
            assert d == 200 and v.decode() == SEKME
            d, v = await p.iste("GET", "/api/arayuz")
            assert [s["mod"] for s in v["mod_sekmeleri"]] == ["eski"]
            for dosya in ("/js/markdown.js", "/js/sekme_yardimcilari.js", "/js/app.js"):
                d, _ = await p.iste("GET", dosya)
                assert d == 200, dosya
    kos(f)
