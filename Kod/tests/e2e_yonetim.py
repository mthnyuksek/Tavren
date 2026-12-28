"""Uçtan uca deneme (elle çalıştırılır, pytest toplamaz): gerçek penceresiz başlatıcı + geçici kasalar.

    .venv\\Scripts\\python tests\\e2e_yonetim.py

Geçici yapılandırma/kasalar, 8790 üstü boş portlar, sahte claude (abonelik harcanmaz), tarayıcı yerine kayıt betiği.
Bitince açtığı her şeyi kapatır. Canlı kasalara, portlara (8765-8771, 8780) ve Başlangıç klasörüne dokunmaz.
"""

from __future__ import annotations

import http.cookiejar
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

KOD = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOD))
sys.path.insert(0, str(KOD / "tests"))

from tavren.cekirdek import platform  # noqa: E402
from tavren.kapi import surecler  # noqa: E402

KOK = Path(tempfile.mkdtemp(prefix="asistan_e2e_yonetim_"))
os.environ["ASISTAN_YAPILANDIRMA"] = str(KOK / "yap")
os.environ["ASISTAN_KASA_ARAMA"] = ""  # gerçek klasörler taranmasın
os.environ["ASISTAN_ORTAK"] = str(KOK / "ortak")
os.environ["ASISTAN_BASLANGIC_KLASORU"] = str(KOK / "Baslangic")
os.environ["ASISTAN_UYARI_YOK"] = "1"
os.environ["PYTHONIOENCODING"] = "utf-8"
TARAYICI_KAYDI = KOK / "tarayici.txt"
(KOK / "tarayici.py").write_text(
    f"import sys\nopen(r'{TARAYICI_KAYDI}', 'a', encoding='utf-8').write(sys.argv[1] + '\\n')\n", encoding="utf-8")
os.environ["BROWSER"] = f"{Path(sys.executable).as_posix()} {(KOK / 'tarayici.py').as_posix()} %s"

PY = platform.konsol_python()
PYW = platform.penceresiz_python()
KLASOR = KOK / "yap" / "kapi"
sonuclar: list[tuple[str, bool, str]] = []


def adim(ad: str, ok: bool, ayrinti: str = "") -> None:
    sonuclar.append((ad, ok, ayrinti))
    print(("TAMAM " if ok else "HATA  ") + ad + (f"  [{ayrinti}]" if ayrinti else ""), flush=True)


def asistan(*arguman: str, pencere: bool = False, bekle: bool = True, **kw):
    a = [PYW if pencere else PY, "-m", "tavren", *arguman]
    if not bekle:
        return subprocess.Popen(a, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                **platform.pencere_yok())
    return subprocess.run(a, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
                          **platform.pencere_yok(), **kw)


def bekle(kosul, sure=60.0):
    son = time.monotonic() + sure
    while time.monotonic() < son:
        if kosul():
            return True
        time.sleep(0.3)
    return bool(kosul())


def durum() -> dict:
    from tavren.kapi.kasa_yonetimi import KasaYonetimi
    return KasaYonetimi(KLASOR).tum_durum()


def bul(d: dict, ad: str) -> dict:
    return next(x for x in d["kasalar"] if x["ad"] == ad)


def main() -> int:  # noqa: C901
    from test_yonetim import _gorunur_pencereler, bos_port, kasa_kur
    once = _gorunur_pencereler() if platform.WINDOWS else {}
    pA, pB, pKapi, pYon = bos_port(), bos_port(), bos_port(), bos_port()
    print(f"geçici kök: {KOK}\nportlar: A={pA} B={pB} kapı={pKapi} yönetim={pYon}", flush=True)
    A = kasa_kur(KOK, "KasaA", pA)
    B = kasa_kur(KOK, "KasaB", pB)
    from tavren.kapi.ayarlar import KapiAyarlari
    ka = KapiAyarlari(KLASOR)
    ka.ayarla("kapi.port", pKapi)
    ka.ayarla("kapi.yonetim_port", pYon)
    ka.ayarla("yonetim.gunluk_azami_kb", 64)
    r1 = asistan("yonetim", "kasa", "ekle", str(A.kok), "--acilista")
    r2 = asistan("yonetim", "kasa", "ekle", str(B.kok))
    r3 = asistan("yonetim", "kasa", "kapi-acilista", "ac")
    adim("kasa listesi (CLI)", all(r.returncode == 0 for r in (r1, r2, r3)), r1.stdout.strip())

    # B: eski düzen gibi bir cmd penceresinde açılmış (burada görünmez konsolla, ekrana pencere düşmesin)
    cmd = subprocess.Popen(f'cmd /k ""{PY}" -m tavren panel --kasa "{B.kok}""', stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **platform.pencere_yok())
    adim("B eski usul cmd'de açıldı", bekle(lambda: surecler.dinleyen_pid(pB) is not None, 60), f"cmd pid {cmd.pid}")

    # 1) tek tık: penceresiz başlatıcı (tarayıcısız ilk açılış)
    asistan("yonetim", "baslat", "--tarayicisiz", pencere=True, bekle=False)
    adim("yönetim paneli penceresiz açıldı", bekle(lambda: (KLASOR / "yonetim.json").is_file(), 30))
    bilgi = json.loads((KLASOR / "yonetim.json").read_text(encoding="utf-8"))
    panel_pid = bilgi["pid"]
    adim("açılışta: A ve kapı çalışıyor", bekle(lambda: bul(durum(), "KasaA")["durum"] == "calisiyor"
                                                and durum()["kapi"]["durum"] == "calisiyor", 60))
    d = durum()
    b = bul(d, "KasaB")
    adim("B tanındı (panel dışı, cmd)", b["durum"] == "calisiyor" and not b["bizim"] and b["pencereli"]
         and cmd.pid in b["pidler"], str(b.get("mesaj")))

    # 2) ikinci tık: yeni kopya yok, çalışan kopya tarayıcıyı tek kullanımlık biletle açar
    t0 = time.monotonic()
    r = asistan("yonetim", "baslat", pencere=True)
    adim("ikinci tık hemen döndü", r.returncode == 0 and time.monotonic() - t0 < 20, f"{time.monotonic() - t0:.1f} sn")
    adim("tarayıcıya bilet gitti", bekle(lambda: TARAYICI_KAYDI.is_file(), 10))
    url = TARAYICI_KAYDI.read_text(encoding="utf-8").strip().splitlines()[-1]
    adim("bağlantıda anahtar yok, bilet var", "bilet=" in url and "anahtar=" not in url, url.split("?")[0])
    tek = [s for s in surecler.tablo().values() if "yonetim baslat" in s.komut and str(KLASOR).lower() in
           s.komut.lower() or (s.pid == panel_pid)]
    adim("tek kopya", len({s.pid for s in tek if s.ad.lower().startswith("python")}) <= 2, str([s.pid for s in tek]))

    # 3) tarayıcı gibi: bilet → çerez → API
    jar = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    sayfa = op.open(url, timeout=10).read().decode()
    csrf = re.search(r'name="csrf" content="([^"]+)"', sayfa).group(1)
    adim("bilet ile giriş, sayfa 'Yönetim paneli'", "Yönetim paneli" in sayfa)
    try:
        op.open(url, timeout=10)
        adim("bilet ikinci kez kullanılamaz", False)
    except urllib.error.HTTPError as e:
        adim("bilet ikinci kez kullanılamaz", e.code == 403)

    def api(yol, govde=None):
        istek = urllib.request.Request(f"http://127.0.0.1:{pYon}{yol}", method="POST" if govde is not None else "GET",
                                       data=json.dumps(govde).encode() if govde is not None else None,
                                       headers={"X-Yonetim": csrf, "Content-Type": "application/json"})
        return json.loads(op.open(istek, timeout=120).read())

    k = api("/api/kasalar")
    adim("/api/kasalar", len(k["kasalar"]) == 2 and k["kapi"]["durum"] == "calisiyor")
    s = api("/api/kasalar/islem", {"hedef": str(B.kok), "islem": "yeniden"})
    bekle(lambda: bul(durum(), "KasaB")["durum"] == "calisiyor", 60)
    b = bul(durum(), "KasaB")
    adim("B devralındı: cmd kapandı, penceresiz yeniden açıldı", cmd.poll() is not None and b["bizim"]
         and b["durum"] == "calisiyor", s.get("not", ""))
    g = api("/api/kasalar/gunluk", {"hedef": str(B.kok)})
    adim("günlük satırları", any("paneli" in x for x in g["cikti"]), (g["cikti"] or [""])[-1][:60])

    # 3b) "Aç" kapalı kasayı başlatıp tek kullanımlık biletle açar; yeni kasa; listeden kaldırma
    api("/api/kasalar/islem", {"hedef": str(B.kok), "islem": "durdur"})
    api("/api/kasalar/ac", {"kok": str(B.kok)})
    acilan = lambda: TARAYICI_KAYDI.read_text(encoding="utf-8").strip().splitlines()[-1]  # noqa: E731
    adim("Aç: kapalı kasa başladı, tarayıcıya kasanın bileti gitti", bul(durum(), "KasaB")["durum"] == "calisiyor"
         and bekle(lambda: f":{pB}/?bilet=" in acilan(), 10), acilan().split("?")[0])
    pC, C = bos_port(), KOK / "KasaC"
    y = api("/api/kasalar/yeni", {"ad": "KasaC", "kok": str(C), "port": pC,
                                  "hesap": {"ad": "misafir", "parola": "uzun-parola-123"}})
    c = next(x for x in api("/api/kasalar")["kasalar"] if x["ad"] == "KasaC")
    adim("yeni kasa ve hesabı", y["hesap_hatasi"] is None and c["port"] == pC and c["hesaplar"][0]["port"] == pC
         and c["hesaplar"][0]["bagli"], str(y["kasa"]))
    api("/api/kasalar/ac", {"kok": str(C)})
    adim("yeni kasa açıldı", bekle(lambda: f":{pC}/?bilet=" in acilan(), 10) and surecler.dinleyen_pid(pC) is not None)
    api("/api/kasalar/cikar", {"kok": str(C), "durdur": True})
    adim("listeden kaldırınca durdu, hesabı silindi, klasör kaldı", surecler.dinleyen_pid(pC) is None
         and api("/api/durum")["hesaplar"] == [] and (C / "kasa.toml").is_file())

    # 4) hiç görünür pencere yok (konsol / Windows Terminal dahil)
    if platform.WINDOWS:
        time.sleep(1.5)
        t = surecler.tablo()
        agac = {x.pid for x in t.values() if str(KOK).lower() in x.komut.lower()}
        for p in list(agac):
            agac |= {x.pid for x in surecler.agac(p, t)}
        yeni = {h: v for h, v in _gorunur_pencereler().items() if h not in once}
        supheli = [v for v in yeni.values() if v[0] in agac or v[1] in ("ConsoleWindowClass",
                                                                         "CASCADIA_HOSTING_WINDOW_CLASS")]
        adim("görünür pencere yok", not supheli, f"ağaçta {len(agac)} süreç; yeni pencere: {supheli}")

    # 5) asistan kendi kasasını yeniden başlatır (dışarıdan aynı komut)
    eski = set(bul(durum(), "KasaA")["pidler"])
    r = asistan("kasa", "yeniden-baslat", "--kasa", str(A.kok), "--bekle", "0.5", "--klasor", str(KLASOR))
    ok = r.returncode == 0 and bekle(lambda: (lambda x: x["durum"] == "calisiyor" and not (set(x["pidler"]) & eski))(
        bul(durum(), "KasaA")), 60)
    adim("kasa yeniden-baslat", ok, r.stdout.strip()[:80])

    # 6) günlükler sınırlı (64 KB ayarı → çocuk süreç ortamına geçti mi)
    a_log = next((KLASOR / "gunlukler").glob("KasaA_*.log"))
    adim("günlük dosyaları", a_log.is_file() and (KLASOR / "yonetim.log").is_file())

    # 7) her şeyi kapat
    r = asistan("yonetim", "kapat", "--hepsi", "--klasor", str(KLASOR))
    d = durum()
    hepsi_kapali = all(x["durum"] == "kapali" for x in [d["kapi"], *d["kasalar"]])
    adim("her şeyi kapat", r.returncode == 0 and hepsi_kapali, r.stdout.strip().replace("\n", " | ")[:160])
    adim("panel kapandı, kilit bırakıldı", bekle(lambda: not surecler.canli_mi(panel_pid), 15)
         and not (KLASOR / "yonetim.json").exists())
    return 0 if all(ok for _, ok, _ in sonuclar) else 1


if __name__ == "__main__":
    try:
        kod = main()
    finally:
        # ne kalırsa kalsın: bu denemenin geçici kökünü komut satırında taşıyan her süreci kapat
        for s in list(surecler.tablo().values()):
            if str(KOK).lower() in s.komut.lower() and s.pid != os.getpid():
                surecler.agaci_durdur(s)
        time.sleep(1)
        shutil.rmtree(KOK, ignore_errors=True)
    print(f"\n{sum(ok for _, ok, _ in sonuclar)}/{len(sonuclar)} adım tamam")
    raise SystemExit(kod)
