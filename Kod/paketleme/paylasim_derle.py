"""Başkasına verilebilecek paketi hazırlar → Uygulamalar/Tavren_Paylasim_<tarih>/ (klasör + zip).

Kullanım:  python Kod/paketleme/paylasim_derle.py [hedef_klasor] [--yenile] [--exe]

- `--exe`: ince başlatıcı Tavren.exe'yi derleyip (launcher_build.py, içi ayrıca denetlenir) pakete koyar.

- Uygulama kodu yalnızca **git'in izlediği** dosyalardan alınır (yedek, önbellek, yerel dosya giremez).
- Kasaya özel yerleşik modlar (OZEL_MODLAR) pakete girmez.
- Paket yazılmadan önce taranır: veri/anahtar dosyası, anahtar/token kalıbı ya da bu bilgisayarın kullanıcısına ait
  ad, e-posta, klasör yolu bulunursa paket üretilmez. Kişisel kalıplar çalışma anında okunur, burada yazılı değildir.
- Var olan klasöre dokunmaz. `--yenile` yalnızca bu betiğin ürettiği paketi (Tavren/, Tavren.zip, icerik.txt;
  eski adlı Asistan/ ve Asistan.zip dahil) yeniden üretir; klasörde başka bir şey varsa durur.
"""

import getpass
import re
import shutil
import subprocess
import sys
import zipfile
from datetime import date
from pathlib import Path

KOD = Path(__file__).resolve().parents[1]
PROJE = KOD.parent
SABLON = KOD / "paketleme" / "paylasim"
sys.path.insert(0, str(KOD))

from tavren.modlar import OZEL_MODLAR  # noqa: E402

YASAK_AD = re.compile(r"(\.(db|sqlite3?|db-wal|db-shm|log|env|pyc|pem|key|zip)$)|(^\.env)|yedek_|__pycache__|"
                      r"(^|/)(kisitlama\.toml|ozel_modlar\.txt|erisim\.json|hesaplar\.json|kapi\.json|kasa\.toml|"
                      r"ayarlar\.toml|onay\.json|uyandirma\.json)$", re.IGNORECASE)
GIZLI = {
    "Anthropic/OpenAI anahtarı": r"sk-[A-Za-z0-9_\-]{20,}",
    "Google anahtarı": r"AIza[0-9A-Za-z_\-]{30,}",
    "Groq anahtarı": r"gsk_[A-Za-z0-9]{20,}",
    "Telegram token'ı": r"\b\d{8,10}:[A-Za-z0-9_\-]{35}\b",
    "özel anahtar": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    "gerçek tailnet adresi": r"\btail[0-9a-f]{5,}\.ts\.net",
}


def _git(*a: str) -> str:
    return subprocess.run(["git", "-C", str(PROJE), *a], capture_output=True, text=True, encoding="utf-8",
                          check=True).stdout


def _kisisel_kaliplar() -> dict[str, str]:
    degerler = {getpass.getuser(), Path.home().name}
    for anahtar in ("user.name", "user.email"):
        try:
            degerler.add(_git("config", anahtar).strip())
        except subprocess.CalledProcessError:
            pass
    degerler |= {d.split()[0] for d in degerler if d.strip()}  # yalnızca ad
    return {f"kişisel: {d}": rf"(?<!\w){re.escape(d)}(?!\w)" for d in degerler if len(d) >= 4}


def dosyalar() -> dict[str, bytes]:
    """Pakete girecek {göreli yol: içerik}."""
    if _git("status", "--porcelain", "--", "LICENSE", "Kod/tavren", "Kod/asistan.py", "Kod/pyproject.toml",
            "Kod/paketleme").strip():
        raise SystemExit("Kod'da commit edilmemiş değişiklik var; önce commit at.")
    sonuc = {}
    for yol in _git("ls-files", "-z", "Kod/tavren").split("\0"):
        if not yol:
            continue
        goreli = yol.removeprefix("Kod/")
        if any(goreli.startswith(f"tavren/modlar/{m}/") for m in OZEL_MODLAR):
            continue
        sonuc[goreli] = (KOD / goreli).read_bytes()
    sonuc["asistan.py"] = (KOD / "asistan.py").read_bytes()  # eski paket adı: modlar onu import eder
    sonuc["pyproject.toml"] = (KOD / "pyproject.toml").read_bytes()
    sonuc["LICENSE"] = (PROJE / "LICENSE").read_bytes()
    sonuc["README.md"] = (SABLON / "README.md").read_bytes()
    sonuc["requirements.txt"] = (SABLON / "requirements.txt").read_bytes()
    sonuc["ModOlusturma.md"] = (SABLON / "ModOlusturma.md").read_bytes()
    for bat in sorted(SABLON.rglob("*.bat")):  # cmd LF satır sonlu dosyayı yanlış okuyabilir
        sonuc[bat.relative_to(SABLON).as_posix()] = bat.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    return sonuc


def denetle(icerik: dict[str, bytes]) -> list[str]:
    sorunlar = [f"yasak dosya: {y}" for y in icerik if YASAK_AD.search(y)]
    gizli = {ad: re.compile(k) for ad, k in GIZLI.items()}
    kisisel = {ad: re.compile(k) for ad, k in _kisisel_kaliplar().items()}
    for yol, veri in icerik.items():
        metin = veri.decode("utf-8", errors="ignore")
        # LICENSE telif sahibinin adını bilerek taşır: orada yalnızca anahtar aranır.
        kaliplar = gizli if yol == "LICENSE" else gizli | kisisel
        sorunlar += [f"{ad} → {yol}" for ad, k in kaliplar.items() if k.search(metin)]
    return sorunlar


def main() -> None:
    argumanlar = [a for a in sys.argv[1:] if a not in ("--yenile", "--exe")]
    yenile = "--yenile" in sys.argv
    hedef = Path(argumanlar[0]) if argumanlar else PROJE.parent / f"Tavren_Paylasim_{date.today():%Y-%m-%d}"
    uretilen = {"Tavren", "Tavren.zip", "Asistan", "Asistan.zip", "icerik.txt"}
    if hedef.exists() and not (yenile and {p.name for p in hedef.iterdir()} <= uretilen):
        raise SystemExit(f"Zaten var, üzerine yazılmaz: {hedef}")
    icerik = dosyalar()
    if sorunlar := denetle(icerik):
        raise SystemExit("Paket ÜRETİLMEDİ:\n  " + "\n  ".join(sorunlar))
    if "--exe" in sys.argv:  # derlenmiş dosya: metin taraması yerine launcher_build.verify denetler
        from launcher_build import build
        icerik["Tavren.exe"] = build().read_bytes()
    klasor = hedef / "Tavren"
    for eski in (klasor, hedef / "Asistan"):  # --yenile: eski dosya (ve eski adlı paket) kalmasın
        if eski.exists():
            shutil.rmtree(eski)
    (hedef / "Asistan.zip").unlink(missing_ok=True)
    for yol, veri in icerik.items():
        (klasor / yol).parent.mkdir(parents=True, exist_ok=True)
        (klasor / yol).write_bytes(veri)
    zip_yolu = hedef / "Tavren.zip"
    with zipfile.ZipFile(zip_yolu, "w", zipfile.ZIP_DEFLATED) as z:
        for yol in sorted(icerik):
            z.writestr(f"Tavren/{yol}", icerik[yol])
    (hedef / "icerik.txt").write_text("\n".join(f"{len(icerik[y]):>8}  {y}" for y in sorted(icerik)) + "\n",
                                      encoding="utf-8")
    print(f"Hazır: {zip_yolu}\n{len(icerik)} dosya, {zip_yolu.stat().st_size // 1024} KB; liste: {hedef / 'icerik.txt'}")


if __name__ == "__main__":
    main()
