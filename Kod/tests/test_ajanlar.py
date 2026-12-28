"""Ajanlar modu: dört sağlayıcı (sahte programlarla), iş kodları, sekme ve bozuk Türkçe harf denetimi."""
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from tavren.araclar.kayit import AracHatasi
from tavren.modlar.ajanlar import araclar as aj

SAHTE = Path(__file__).with_name("sahte_opencode.py")
SAHTE_CG = Path(__file__).with_name("sahte_codex_gemini.py")


@pytest.fixture
def ortam(tmp_path, monkeypatch):
    veri, proje = tmp_path / "veri", tmp_path / "proje"
    veri.mkdir(), proje.mkdir()
    monkeypatch.setenv("SAHTE_CAGRI", str(tmp_path / "cagri.json"))
    monkeypatch.setenv("PWD", str(tmp_path))  # kabuktan başlatılmış asistan: opencode bunu klasör sanır
    monkeypatch.setattr(aj.OpenCode, "yol", lambda s: [sys.executable, str(SAHTE)])
    monkeypatch.setattr(aj.Codex, "yol", lambda s: [sys.executable, str(SAHTE_CG), "codex"])
    monkeypatch.setattr(aj.GeminiCli, "yol", lambda s: [sys.executable, str(SAHTE_CG), "gemini"])
    b = SimpleNamespace(veri_klasoru=lambda: veri)

    def baslat(gorev="Yap: ğüş", **g):
        aj._baslat(b, {"ajan": "opencode", "model": "opencode/a-free", "klasor": str(proje), "gorev": gorev, **g})

    def durum(no=1):
        return json.loads(aj._durum(b, {"no": no, "json": True}))

    def bekle(no=1):
        for _ in range(150):
            if (d := durum(no))["durum"] != "calisiyor":
                return d
            time.sleep(0.1)
        raise AssertionError("bitmedi")

    return SimpleNamespace(b=b, proje=proje, baslat=baslat, durum=durum, bekle=bekle,
                           cagri=lambda: json.loads((tmp_path / "cagri.json").read_text(encoding="utf-8")))


def test_is_biter_ve_dogru_cagrilir(ortam):
    ortam.baslat()
    d = ortam.bekle()
    assert (d["durum"], d["sonuc"], d["maliyet"]) == ("bitti", "Bitti, çğış.", pytest.approx(0.03))
    assert d["reddedilen"] == ["read"] and [o["tur"] for o in d["olaylar"]] == ["arac", "arac", "yazi"]
    c = ortam.cagri()
    assert c["gorev"] == "Yap: ğüş" and not any("Yap" in a for a in c["arg"])
    assert c["arg"][:3] == ["run", "--format", "json"] and "--auto" not in c["arg"]
    assert c["arg"][c["arg"].index("--model") + 1] == "opencode/a-free"
    assert c["arg"][c["arg"].index("--dir") + 1] == c["ortam"]["PWD"] == str(ortam.proje)
    assert Path(c["cwd"]) == ortam.proje


@pytest.mark.parametrize("izin, ajan, oto, duzenler", [("plan", "plan", False, False), ("duzenle", "build", False, True),
                                                       ("otomatik", "build", True, None)])
def test_izin_kipleri(ortam, izin, ajan, oto, duzenler):
    ortam.baslat(izin=izin)
    ortam.bekle()
    c = ortam.cagri()
    izinler = json.loads(c["ortam"]["OPENCODE_PERMISSION"])
    assert c["arg"][c["arg"].index("--agent") + 1] == ajan and ("--auto" in c["arg"]) is oto
    assert izinler["read"]["*.env"] == "deny"
    if oto:
        assert izinler["external_directory"] == "deny" and "OPENCODE_DISABLE_PROJECT_CONFIG" not in c["ortam"]
    else:  # sayılmayan her araç (bash, task, MCP) kapalı; son eşleşen kural geçerli olduğundan "*" başta
        assert next(iter(izinler.items())) == ("*", "deny") and "bash" not in izinler
        assert (izinler.get("edit") == "allow") is duzenler
        assert c["ortam"]["OPENCODE_DISABLE_PROJECT_CONFIG"] == "1"


def test_devam_oturumu_ve_modeli_surdurur(ortam):
    ortam.baslat(efor="high")
    ortam.bekle()
    ortam.baslat(devam=1, model="")
    ortam.bekle(2)
    a = ortam.cagri()["arg"]
    assert a[a.index("--session") + 1] == "ses_1" and a[a.index("--model") + 1] == "opencode/a-free"


@pytest.mark.parametrize("gorev, metin", [("HATA", "model yok"), ("UZUN", "yarım"), ("YARIM", "sonuç vermeden")])
def test_basarisiz_is_hata_sayilir(ortam, gorev, metin):
    ortam.baslat(gorev)
    d = ortam.bekle()
    assert d["durum"] == "hata" and metin in d["sonuc"]


def test_sinir_dolunca_uyari_gorunur_ve_durdurulur(ortam):
    ortam.baslat("SINIR")
    for _ in range(100):
        if (d := ortam.durum())["uyari"]:
            break
        time.sleep(0.1)
    assert d["durum"] == "calisiyor" and "dolu" in d["uyari"]
    assert "UYARI" in aj._durum(ortam.b, {"no": 1})
    aj._durdur(ortam.b, {"no": 1})
    assert ortam.durum()["durum"] == "durduruldu" and not ortam.durum()["uyari"]


def test_bitince_kapanmayan_surec_kapatilir(ortam, monkeypatch):
    monkeypatch.setattr(aj.OpenCode, "sessizlik_tavani", 1)
    ortam.baslat("ASILI")
    assert ortam.bekle()["durum"] == "bitti"
    i = aj._bul(ortam.b, 1)[1]
    for _ in range(50):
        if not aj._calisiyor(i["pid"], i["baslama"]):
            return
        time.sleep(0.1)
    raise AssertionError("süreç yaşıyor")


def test_model_zorunlu_ucretsizler_listelenir(ortam):
    with pytest.raises(AracHatasi) as e:
        ortam.baslat(model="")
    assert "opencode/a-free, opencode/b-free" in str(e.value) and "ucretli" not in str(e.value)
    for kotu in ("a-free", "opencode/x&calc", "--auto"):
        with pytest.raises(AracHatasi):
            ortam.baslat(model=kotu)


def test_cmd_yerine_paketteki_exe(tmp_path, monkeypatch):
    monkeypatch.setattr(aj.sys, "platform", "win32")
    monkeypatch.setattr(aj.shutil, "which", lambda _: str(tmp_path / "opencode.CMD"))
    with pytest.raises(AracHatasi):
        aj.OpenCode().yol()
    exe = tmp_path / "node_modules" / "opencode-ai" / "bin" / "opencode.exe"
    exe.parent.mkdir(parents=True)
    exe.touch()
    assert aj.OpenCode().yol() == [str(exe)]
    monkeypatch.setattr(aj.shutil, "which", lambda _: None)
    with pytest.raises(AracHatasi, match="npm install"):
        aj.OpenCode().yol()


def test_arac_semasinda_ve_onayda_gorunur():
    arac = next(a for a in aj.ARACLAR if a.ad == "ajan_baslat")
    assert arac.sema["properties"]["ajan"]["enum"] == ["claude", "codex", "gemini", "opencode"]
    baslik, _ = aj._onay_ozeti({"ajan": "opencode", "model": "opencode/a-free", "klasor": "x", "gorev": "y"})
    assert "ücretsiz" in baslik
    assert "ücretsiz" not in aj._onay_ozeti({"klasor": "x", "gorev": "y"})[0]


# --- iş kodu (ön ek + sayı)
def _is_yaz(b, klasor_adi, **alanlar):
    k = b.veri_klasoru() / "isler" / klasor_adi
    k.mkdir(parents=True)
    veri = {"baslik": "eski", "klasor": "x", "izin": "plan", "gorev": "g", "durum": "bitti", "sonuc": "tamam",
            "basladi": "2026-12-01T10:00:00", "bildirildi": True, **alanlar}
    (k / "is.json").write_text(json.dumps(veri), encoding="utf-8")
    return k / "is.json"


def test_onekler_tek():
    assert {s.ad: s.onek for s in aj.SAGLAYICILAR.values()} == {"claude": "C", "codex": "X", "gemini": "G", "opencode": "O"}
    assert aj.ONEKLER == {"C": "claude", "X": "codex", "G": "gemini", "O": "opencode"}


def test_eski_sayisal_isler_kod_alir_ve_dosyalari_degismez(ortam):
    yollar = [_is_yaz(ortam.b, "219", no=219, ajan="claude"), _is_yaz(ortam.b, "20", no=20, ajan="opencode")]
    once = [y.read_bytes() for y in yollar]
    liste = json.loads(aj._durum(ortam.b, {"json": True}))
    assert {(i["no"], i["ajan"]) for i in liste} == {("C219", "claude"), ("O20", "opencode")}
    for yazim in ("C219", "c219", "#C219", "219", 219):
        assert ortam.durum(yazim)["no"] == "C219"
    assert [y.read_bytes() for y in yollar] == once


def test_sayac_ajan_basina(ortam):
    _is_yaz(ortam.b, "219", no=219, ajan="claude")
    _is_yaz(ortam.b, "20", no=20, ajan="opencode")
    assert aj._yeni_klasor(ortam.b, "claude")[0] == 220
    assert aj._yeni_klasor(ortam.b, "claude")[0] == 221  # is.json'u henüz yazılmamış klasör de numarasını tutar
    ortam.baslat()
    d = ortam.bekle("O21")
    assert d["no"] == "O21" and (ortam.b.veri_klasoru() / "isler" / "O21" / "is.json").is_file()


def test_belirsiz_ve_gecersiz_numara(ortam):
    _is_yaz(ortam.b, "5", no=5, ajan="claude")
    _is_yaz(ortam.b, "O5", no=5, ajan="opencode")
    with pytest.raises(AracHatasi, match="C5, O5"):
        ortam.durum(5)
    assert ortam.durum("O5")["ajan"] == "opencode"
    for kotu in ("Z5", "abc", "C", "5C"):
        with pytest.raises(AracHatasi, match="ör. C52"):
            ortam.durum(kotu)
    with pytest.raises(AracHatasi, match="C6 numaralı"):
        ortam.durum("c6")


def test_bozuk_is_kaydi_listeyi_dusurmez(ortam):
    _is_yaz(ortam.b, "C1", no=1, ajan="claude")
    _is_yaz(ortam.b, "Q1", no=1, ajan="baska")
    (ortam.b.veri_klasoru() / "isler" / "C2").mkdir()
    assert [i["no"] for i in json.loads(aj._durum(ortam.b, {"json": True}))] == ["C1"]


def test_uyandirma_kodu_yazar(ortam):
    _is_yaz(ortam.b, "C52", no=52, ajan="claude", bildirildi=False)
    mesajlar = []
    ortam.b.uyandir = lambda metin, telegram: mesajlar.append(metin)
    aj.ARKA_PLAN(ortam.b)
    aj.ARKA_PLAN(ortam.b)
    assert len(mesajlar) == 1 and "Ajan işi C52 (claude" in mesajlar[0] and 'ajan_durum(no="C52")' in mesajlar[0]


def test_devam_ajani_kodundan_alir(ortam):
    ortam.baslat()
    ortam.bekle()
    ortam.baslat(ajan=None, devam="O1", model="")
    assert ortam.bekle("O2")["ajan"] == "opencode"
    with pytest.raises(AracHatasi, match="sürdürülemez"):
        ortam.baslat(ajan="claude", devam="O1")


def test_bilinmeyen_ajan(ortam):
    with pytest.raises(AracHatasi, match="Bilinmeyen ajan: cursor.*claude.*opencode"):
        ortam.baslat(ajan="cursor")


# --- Codex ve Gemini CLI
def test_codex_akisi(ortam):
    ortam.baslat(ajan="codex", model="")
    d = ortam.bekle("X1")
    assert (d["durum"], d["sonuc"], d["maliyet"], d["reddedilen"]) == ("bitti", "Bitti, çğış.", None, ["komut"])
    assert [(o["tur"], o["metin"]) for o in d["olaylar"]] == [
        ("arac", "komut: git status"), ("arac", "komut: rm x"), ("arac", "dosya: a.py, b.py"),
        ("hata", "Reconnecting... 1/5"), ("yazi", "Bitti, çğış.")]
    c = ortam.cagri()
    assert c["gorev"] == "Yap: ğüş" and Path(c["cwd"]) == ortam.proje
    assert "HATA: Reconnecting" in aj._durum(ortam.b, {"no": "X1"})


def test_gemini_akisi(ortam):
    ortam.baslat("/sil @a.txt", ajan="gemini", model="")
    d = ortam.bekle("G1")
    assert (d["durum"], d["sonuc"], d["reddedilen"]) == ("bitti", "Bitti, çğış.", ["run_shell_command"])
    yazilar = [o["metin"] for o in d["olaylar"] if o["tur"] == "yazi"]
    assert yazilar == ["Önce bakıyorum.", "Bitti, çğış."]  # parçalar birleşir
    # "/" komut, "@yol" dosya ekleme sayılmasın
    assert ortam.cagri()["gorev"].startswith("Görev") and r"/sil \@a.txt" in ortam.cagri()["gorev"]
    assert d["gorev"] == "/sil @a.txt"


@pytest.mark.parametrize("ajan, kod, gorev, metin", [
    ("codex", "X1", "HATA", "usage limit"), ("codex", "X1", "COK", "stream disconnected"),
    ("gemini", "G1", "HATA", "kota doldu"), ("gemini", "G1", "GIRIS", "Auth method")])
def test_codex_gemini_hatalari(ortam, ajan, kod, gorev, metin):
    ortam.baslat(gorev, ajan=ajan, model="")
    d = ortam.bekle(kod)
    assert d["durum"] == "hata" and metin in d["sonuc"]


def test_codex_durdurulur(ortam):
    ortam.baslat("BEKLE", ajan="codex", model="")
    assert ortam.durum("X1")["durum"] == "calisiyor"
    assert "X1 durduruldu" in aj._durdur(ortam.b, {"no": "x1"})
    assert ortam.durum("X1")["durum"] == "durduruldu"


def _is(**g):
    return {"no": 1, "klasor": "K", "izin": "duzenle", "model": "", "efor": "", "oturum_devam": None, **g}


def test_codex_bayraklari(ortam):
    c = aj.Codex()
    yol = len(c.yol())
    ortak = ["exec", "--json", "--skip-git-repo-check", "--cd", "K"]
    assert c.komut(_is(izin="plan"))[yol:] == [*ortak, "--sandbox", "read-only", "-"]
    assert c.komut(_is())[yol:] == [*ortak, "--sandbox", "workspace-write", "-"]
    assert c.komut(_is(izin="otomatik", model="m-1", efor="high"))[yol:] == [
        *ortak, "--approve-for-me", "--model", "m-1", "-c", 'model_reasoning_effort="high"', "-"]
    # `exec resume` --sandbox almaz: bayraklar ondan önce, salt okunur kip -c ile bir daha
    assert c.komut(_is(izin="plan", oturum_devam="t-1"))[yol:] == [
        *ortak, "--sandbox", "read-only", "resume", "-c", 'sandbox_mode="read-only"', "t-1", "-"]


@pytest.mark.parametrize("izin, kip", [("plan", "plan"), ("duzenle", "auto_edit"), ("otomatik", "yolo")])
def test_gemini_bayraklari(ortam, izin, kip):
    g = aj.GeminiCli()
    assert g.komut(_is(izin=izin, model="m", oturum_devam="g-1"))[len(g.yol()):] == [
        "--output-format", "stream-json", "--approval-mode", kip, "--skip-trust", "--model", "m", "--resume", "g-1"]


@pytest.mark.parametrize("ajan, kod, oturum", [("codex", "X1", "t-1"), ("gemini", "G1", "g-1")])
def test_codex_gemini_devam(ortam, ajan, kod, oturum):
    ortam.baslat(ajan=ajan, model="")
    ortam.bekle(kod)
    ortam.baslat(ajan=None, model="", devam=kod)
    ortam.bekle(f"{kod[0]}2")
    assert oturum in ortam.cagri()["arg"]


def test_gemini_eforu_ve_kotu_model_adi_reddedilir(ortam):
    with pytest.raises(AracHatasi, match="gemini efor"):
        ortam.baslat(ajan="gemini", model="", efor="high")
    for ajan in ("codex", "gemini"):
        with pytest.raises(AracHatasi, match="model"):
            ortam.baslat(ajan=ajan, model="x&calc")


@pytest.mark.parametrize("ajan, paket", [("claude", ""), ("codex", "@openai/codex"), ("gemini", "@google/gemini-cli"),
                                         ("opencode", "opencode-ai")])
def test_kurulu_olmayan_cli(tmp_path, monkeypatch, ajan, paket):
    """Anlaşılır hata, çökme yok, yarım iş klasörü kalmaz."""
    monkeypatch.setattr(aj.shutil, "which", lambda _: None)
    monkeypatch.setattr(aj.Path, "home", lambda: tmp_path)
    b = SimpleNamespace(veri_klasoru=lambda: tmp_path)
    with pytest.raises(AracHatasi, match=f"{ajan} kurulu değil") as e:
        aj._baslat(b, {"ajan": ajan, "gorev": "x", "klasor": str(tmp_path), "model": "a/b"})
    assert paket in str(e.value)
    assert list((tmp_path / "isler").iterdir()) == []


def test_npm_paketindeki_asil_program_bulunur(tmp_path, monkeypatch):
    monkeypatch.setattr(aj.sys, "platform", "win32")
    monkeypatch.setattr(aj.shutil, "which", lambda ad: str(tmp_path / ("node.exe" if ad == "node" else f"{ad}.CMD")))
    for s in (aj.Codex(), aj.GeminiCli()):
        with pytest.raises(AracHatasi, match="kurulumu eksik"):
            s.yol()
    nm = tmp_path / "node_modules"
    codex = nm / "@openai/codex/node_modules/@openai/codex-win32-x64/vendor/x86_64-pc-windows-msvc/bin/codex.exe"
    gemini = nm / "@google/gemini-cli/bundle/gemini.js"
    for y in (codex, gemini):
        y.parent.mkdir(parents=True)
        y.touch()
    assert aj.Codex().yol() == [str(codex)]
    assert aj.GeminiCli().yol() == [str(tmp_path / "node.exe"), str(gemini)]


def test_onayda_veri_uyarisi():
    def baslik(**g):
        return aj._onay_ozeti({"klasor": "x", "gorev": "y", **g})[0]
    assert "eğitimde" in baslik(ajan="gemini") and "OpenAI" in baslik(ajan="codex")
    assert "Ajan başlat (gemini" in baslik(devam="G15") and "eğitimde" in baslik(devam="G15")
    assert "önceki işin ajanı" in baslik(devam=15) and baslik().startswith("Ajan başlat (claude, izin: duzenle)")
    assert "cursor" in baslik(ajan="cursor")


def test_calisan_is_liste_sinirina_takilmaz(ortam, monkeypatch):
    monkeypatch.setattr(aj, "AZAMI_LISTE", 2)
    ortam.baslat("BEKLE", ajan="codex", model="")
    for n in range(1, 4):
        _is_yaz(ortam.b, f"C{n}", no=n, ajan="claude", basladi=f"2099-01-0{n}T00:00:00")
    liste = json.loads(aj._durum(ortam.b, {"json": True}))
    assert [i["no"] for i in liste] == ["C3", "C2", "X1"]
    assert liste[2]["ajan_adi"] == "Codex" and re.fullmatch("#[0-9a-f]{6}", liste[2]["renk"])
    aj._durdur(ortam.b, {"no": "X1"})


SEKME_BETIK = r"""
const kok = { c: [], replaceChildren(...c) { this.c = c; } };
const metin = (d) => typeof d === "string" ? d : (d.c || []).map(metin).join("|");
const bul = (d, kosul) => typeof d === "string" ? [] : [...(kosul(d) ? [d] : []), ...(d.c || []).flatMap((x) => bul(x, kosul))];
const el = (e, oz = {}, ...c) => ({ e, oz, c: c.flat().filter((x) => x !== null && x !== undefined && x !== false).map((x) => typeof x === "object" ? x : String(x)),
  replaceChildren(...y) { this.c = y; } });
let isler = JSON.parse(process.argv[2]);
const v = { el, markdown: (m) => el("md", {}, m), asistanAdi: () => "Asistan", bildir() {},
  arac: async (ad, g) => JSON.stringify(g.no ? { ...isler.find((i) => i.no === g.no), gorev: "g", olaylar: [{ tur: "arac", metin: "komut: ls" }],
    adim: 1, uyari: "", reddedilen: [], sonuc: "son" } : isler) };
globalThis.setInterval = () => 0; globalThis.document = { hidden: false };
const bekle = () => new Promise((r) => setTimeout(r, 20));
const sekme = (await import(process.argv[1])).default;
const dugme = (ad) => bul(kok, (d) => d.oz?.role === "tab" && metin(d).startsWith(ad))[0];
const gorunen = () => ({ sekmeler: bul(kok, (d) => d.oz?.role === "tab").map(metin), etkin: metin(bul(kok, (d) => d.oz?.sinif === "etkin")[0]),
  kartlar: bul(kok, (d) => d.oz?.sinif?.includes("aj-is")).map(metin), soluk: bul(kok, (d) => d.oz?.sinif === "soluk").map(metin),
  renkler: bul(kok, (d) => d.oz?.sinif === "aj-kim").map((d) => d.oz.style), durdur: bul(kok, (d) => metin(d) === "Durdur").length });
const cikti = [];
await sekme.ac(kok, v); cikti.push(gorunen());
dugme("Eski").oz.onclick(); await bekle(); cikti.push(gorunen());
isler = isler.map((i) => ({ ...i, durum: "bitti" }));
dugme("Çalışanlar").oz.onclick(); await bekle(); cikti.push(gorunen());
sekme.kapat();
console.log(JSON.stringify(cikti));
"""


def test_sekme_calisanlar_ve_eskiler(tmp_path):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node yok")
    isler = [{"no": no, "ajan_adi": ad, "renk": renk, "baslik": f"iş {no}", "durum": durum, "klasor": "k", "izin": "plan",
              "model": "", "basladi": "2026-12-20T10:00:00", "maliyet": None}
             for no, ad, renk, durum in (("X1", "Codex", "#10a37f", "calisiyor"), ("C52", "Claude Code", "#d97757", "bitti"),
                                         ("G15", "Gemini CLI", "#4285f4", "hata"), ("O20", "opencode", "#a855f7", "durduruldu"))]
    # tarayıcıdaki /js/dil.js adresi Node'da yok: kopyada dosyanın kendisine çevrilir
    dil = Path(aj.__file__).parents[2] / "istemciler/panel/statik/js/dil.js"
    sekme = tmp_path / "sekme.mjs"
    kaynak = Path(aj.__file__).with_name("sekme.js").read_text(encoding="utf-8")
    sekme.write_text(kaynak.replace('"/js/dil.js"', json.dumps(dil.as_uri())), encoding="utf-8")
    r = subprocess.run([node, "--input-type=module", "-e", SEKME_BETIK, sekme.as_uri(),
                        json.dumps(isler)], capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert r.returncode == 0, r.stderr
    calisan, eski, bos = json.loads(r.stdout)
    assert calisan["sekmeler"] == ["Çalışanlar (1)", "Eski görevler"] and calisan["etkin"] == "Çalışanlar (1)"
    assert len(calisan["kartlar"]) == 1 and calisan["durdur"] >= 1 and "--aj-renk:#10a37f" in calisan["renkler"]
    assert all(p in calisan["kartlar"][0] for p in ("X1 · Codex", "iş X1", "Çalışıyor"))
    assert [k.split(" ")[0] for k in eski["kartlar"]] == ["C52", "G15", "O20"] and eski["durdur"] == 0
    assert [d in k for d, k in zip(("Bitti", "Hata", "Durduruldu"), eski["kartlar"])] == [True] * 3
    assert bos["sekmeler"][0] == "Çalışanlar" and not bos["kartlar"]
    assert any("Şu anda çalışan ajan yok" in s for s in bos["soluk"])


def test_claude_arka_plan_uyarisi_turkce(tmp_path):
    satirlar = [{"type": "system", "subtype": "background_tasks_changed", "tasks": [1]},
                {"type": "result", "subtype": "success", "result": "tamam", "total_cost_usd": 0.5}]
    (tmp_path / "akis.jsonl").write_text("\n".join(map(json.dumps, satirlar)), encoding="utf-8")
    is_ = {"ajan": "claude", "durum": "calisiyor", "pid": 0, "baslama": 1}
    aj._tazele(tmp_path, is_)
    assert is_["maliyet"] == 0.5
    assert is_["sonuc"].endswith("1 arka plan işi bitmeden oturum kapandı ya da sustu; iş yarım kalmış olabilir.")


def test_mod_dosyalarinda_bozuk_turkce_harf_yok():
    """PowerShell 5.1 borusu Türkçe harfleri '?' yapar (2 Aralık 2026'da oldu); UTF-8, BOM'suz ve sağlam olmalı."""
    bozuk = re.compile(r"[a-zçğıöşü]\?+[a-zçğıöşü]|\ufffd")
    for y in Path(aj.__file__).parents[1].rglob("*"):
        if y.suffix in (".py", ".js", ".md", ".toml") and "__pycache__" not in y.parts:
            ham = y.read_bytes()
            assert not ham.startswith(b"\xef\xbb\xbf"), y
            for no, satir in enumerate(ham.decode("utf-8").splitlines(), 1):
                if "://" not in satir:
                    assert not bozuk.search(satir), f"{y}:{no}: {satir.strip()}"
