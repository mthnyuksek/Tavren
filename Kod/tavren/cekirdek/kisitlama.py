"""Kısıtlı mod (misafir/deneme): kasaya konan `kisitlama.toml` dosyası Asistan'nın bazı yetkilerini alır.

Kullanıcı bilgisayarını sunucu yapıp Asistan'yı başkalarına denetirken, panelden ayar değiştirilse bile
geri açılamayacak bir kilit ister. Dosya kasanın kökünde durur (`kasa.toml`'un yanında); Asistan oraya
okuyamaz/yazamaz, komut da kapalı olduğu için silemez. Dosya varsa (boş bile olsa) aşağıdaki her şey
KAPALI sayılır; bir yetkiyi açık bırakmak için dosyada `= true` yazılır:

    komut = false           # bilgisayarda komut (terminal) çalıştırma
    dis_okuma = false       # kasa dışındaki klasörlerden okuma (dosyalar.okuma_klasorleri yok sayılır)
    dis_yazma = false       # Asistan_Alani/ dışına yazma (dosyalar.yazma_klasorleri yok sayılır)
    alan_okuma = true       # kasanın Alan/ klasörünü (İkinci Beyin) okuma — varsayılan açık
    panel_ayarlari = false  # panelden ayar/kişilik/hafıza/şifre değiştirme (bu bilgisayardan değiştirilebilir)
    mod_yaz = false         # asistanın kendine mod yazması (v0.19.3; komut kapalıysa zaten kapalı)

Panelin Modlar bölümü misafire de açıktır (v0.19.3): yerleşik modları ve kasaya elle konmuş modları açıp
kapatabilir, kurabilir, onaylayabilir; asistanın yazdığı modu onaylayamaz, mod silemez.

Denetim iki yerde: `Ayarlar.al` kilitli ayarları zorla (komut "kapali", ek klasörler boş) döndürür ve
`ayarla` reddeder; dosya araçları Alan/ okumayı buradan sorar. Panel kilidi `PanelApi`'de.
"""

from __future__ import annotations

import logging
import tomllib
from dataclasses import dataclass, fields
from pathlib import Path

log = logging.getLogger(__name__)

DOSYA_ADI = "kisitlama.toml"

ORNEK = """# Tavren kısıtlı mod. Bu dosya kasada durduğu sürece aşağıdakiler geçerli.
# Bir yetkiyi geri vermek için false yerine true yaz; kısıtlamayı tamamen kaldırmak için dosyayı sil
# (ya da: asistan kisitla kapat). Değişiklik birkaç saniye içinde geçerli olur, yeniden başlatma gerekmez.

komut = false           # bilgisayarda komut (terminal) çalıştırma
dis_okuma = false       # kasa dışındaki klasörlerden dosya okuma
dis_yazma = false       # Asistan_Alani/ dışına dosya yazma
alan_okuma = true       # kasanın Alan/ klasörünü (İkinci Beyin notları) okuma
panel_ayarlari = false  # panelden ayar, kişilik, hafıza, şifre değiştirme (bu bilgisayardan her zaman olur)
mod_yaz = false         # asistanın kendine yeni mod yazması (elle eklenen ve yerleşik modlar yine kullanılır)
"""


@dataclass(frozen=True)
class Kisitlama:
    etkin: bool = False
    komut: bool = True
    dis_okuma: bool = True
    dis_yazma: bool = True
    alan_okuma: bool = True
    panel_ayarlari: bool = True
    mod_yaz: bool = True

    def kilitli_ayarlar(self) -> dict[str, object]:
        """Kısıtlama yüzünden zorlanan ayar değerleri."""
        d: dict[str, object] = {}
        if not self.komut:
            d["izinler.komut"] = "kapali"
        if not self.komut or not self.mod_yaz:  # mod = bilgisayarda çalışacak kod (v0.12.1)
            d["izinler.mod_yaz"] = "kapali"
        if not self.dis_okuma:
            d["dosyalar.okuma_klasorleri"] = ""
        if not self.dis_yazma:
            d["dosyalar.yazma_klasorleri"] = ""
        return d

    def sozluk(self) -> dict:
        return {f.name: getattr(self, f.name) for f in fields(self)}


_KAPALI = Kisitlama(etkin=True, komut=False, dis_okuma=False, dis_yazma=False, alan_okuma=True, panel_ayarlari=False,
                     mod_yaz=False)
_onbellek: dict[Path, tuple[float, Kisitlama]] = {}


def dosya(kok: Path) -> Path:
    return kok / DOSYA_ADI


def yukle(kok: Path | None) -> Kisitlama:
    """Kasa kökündeki kısıtlamayı okur (değişiklik zamanına göre önbellekli). Dosya yoksa kısıtlama yok.
    Bozuk dosya en sıkı kısıtlama sayılır (güvenli taraf)."""
    if kok is None:
        return Kisitlama()
    yol = dosya(kok)
    try:
        mtime = yol.stat().st_mtime
    except OSError:
        _onbellek.pop(yol, None)
        return Kisitlama()
    if (o := _onbellek.get(yol)) and o[0] == mtime:
        return o[1]
    try:
        ham = tomllib.loads(yol.read_text(encoding="utf-8"))
        degerler = {f.name: bool(ham.get(f.name, getattr(_KAPALI, f.name)))
                    for f in fields(Kisitlama) if f.name != "etkin"}
        k = Kisitlama(etkin=True, **degerler)
    except (OSError, tomllib.TOMLDecodeError, TypeError) as e:
        log.warning("%s okunamadı (%s); en sıkı kısıtlama uygulanıyor", yol, e)
        k = _KAPALI
    _onbellek[yol] = (mtime, k)
    return k


# Her seçeneğin kısa açıklaması (yönetim paneli ve yazılan dosyadaki yorumlar buradan; v0.21).
ACIKLAMALAR: dict[str, str] = {
    "komut": "Bilgisayarda komut çalıştırma",
    "dis_okuma": "Kasa dışındaki klasörlerden dosya okuma",
    "dis_yazma": "Asistanın kendi klasörü dışına dosya yazma",
    "alan_okuma": "Kasadaki kişisel notları (Alan) okuma",
    "panel_ayarlari": "Ayar, hafıza, skill ve şifre değiştirme, kasayı sıfırlama",
    "mod_yaz": "Asistanın kendine yeni mod yazması",
}


def secenekler() -> list[str]:
    """Kodun desteklediği tüm kısıtlama seçenekleri (dosyadaki anahtarlar), sırasıyla."""
    return [f.name for f in fields(Kisitlama) if f.name != "etkin"]


def varsayilan_kisitli() -> dict[str, bool]:
    """Dosya var ama anahtar yazılmamışsa geçerli değerler (boş dosya = bunlar)."""
    return {ad: getattr(_KAPALI, ad) for ad in secenekler()}


def metin_uret(degerler: dict[str, bool]) -> str:
    """Verilen değerlerle kisitlama.toml içeriği (bilinmeyen anahtar reddedilir, eksik olan varsayılan)."""
    bilinmeyen = set(degerler) - set(secenekler())
    if bilinmeyen:
        raise ValueError(f"Bilinmeyen kısıtlama seçeneği: {', '.join(sorted(bilinmeyen))}")
    satirlar = ["# Tavren kısıtlı mod. Bu dosya kasada durduğu sürece aşağıdakiler geçerli.",
                "# true = izin var, false = kapalı. Dosyayı silmek kısıtlamayı kaldırır (asistan kisitla kapat).", ""]
    for ad in secenekler():
        deger = bool(degerler.get(ad, getattr(_KAPALI, ad)))
        satirlar.append(f"{ad} = {'true' if deger else 'false'}  # {ACIKLAMALAR.get(ad, '')}")
    return "\n".join(satirlar) + "\n"


def yedekle(kok: Path, saat=None) -> Path | None:
    """kisitlama.toml varsa `Sistem/Yedekler/kisitlama/` altına zaman damgalı kopyasını alır."""
    import shutil
    from datetime import datetime
    yol = dosya(kok)
    if not yol.is_file():
        return None
    hedef_klasor = kok / "Sistem" / "Yedekler" / "kisitlama"
    hedef_klasor.mkdir(parents=True, exist_ok=True)
    damga = (saat or datetime.now)().strftime("%Y%m%d_%H%M%S_%f")
    hedef = hedef_klasor / f"kisitlama_{damga}.toml"
    shutil.copy2(yol, hedef)
    return hedef


def yaz(kok: Path, degerler: dict[str, bool] | None) -> Path | None:
    """Kısıtlamayı yazar (None = kısıtlı modu kapat, dosya silinir). Önce mevcut dosyanın yedeği alınır;
    yedek alınamazsa hiçbir şey değişmez. Dönen: alınan yedeğin yolu (dosya yoksa None)."""
    if not (kok / "kasa.toml").is_file():
        raise ValueError(f"Burada kasa yok: {kok}")
    yedek = yedekle(kok)
    yol = dosya(kok)
    if degerler is None:
        yol.unlink(missing_ok=True)
    else:
        metin = metin_uret(degerler)
        gecici = yol.with_suffix(".tmp")
        gecici.write_text(metin, encoding="utf-8")
        gecici.replace(yol)
    _onbellek.pop(yol, None)
    return yedek


def olustur(kok: Path) -> Path:
    yol = dosya(kok)
    if not yol.exists():
        yol.write_text(ORNEK, encoding="utf-8")
    return yol


def kaldir(kok: Path) -> bool:
    yol = dosya(kok)
    if yol.exists():
        yol.unlink()
        return True
    return False
