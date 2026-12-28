"""Panel erişimi: şifre + oturumlar. Uzaktan erişimin (telefon, başka ağ) temeli.

Kurallar:
- Şifre belirlenmişse HER istek geçerli bir oturum ister (çerez ya da `Authorization: Bearer`).
- Şifre yoksa yalnızca bu bilgisayardan gelen, vekil (proxy/tünel) başlığı taşımayan istekler
  kabul edilir. Tünel (Cloudflare, Tailscale Funnel...) istekleri yerel görünse de vekil
  başlığı taşır; bu yüzden uzaktan erişim için şifre zorunlu olur.
- Hesapsız kasada (Sistem/kapi.json yok) şifre olsa da yerel olmayan her istek reddedilir (api.py).
- Başlık ve Host'u karşı taraf yazar; başlık eklemeyen aktarıcılar (ör. `tailscale serve --tcp`) bağlantıyı kuran
  süreçten tanınır (`surecler.aktarilan_baglanti`) ve istek yerel sayılmaz.
- Şifre PBKDF2-SHA256 ile saklanır; oturum anahtarının yalnızca özeti (SHA-256) diske yazılır.
- Yanlış şifre denemeleri IP başına sınırlanır.

Dosya: <kasa>/Sistem/erisim.json (kasayla taşınır; sızarsa şifre/oturum ele geçmez).
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import secrets
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

PBKDF2_TUR = 240_000
EN_KISA_SIFRE = 8
DENEME_SINIRI = 5           # bu kadar yanlış denemeden sonra
KILIT_SANIYE = 60           # bu kadar saniye bekletilir
SON_GORULME_ARALIK = 300    # oturumun "son görülme" zamanı en fazla bu sıklıkta diske yazılır
VEKIL_BASLIKLARI = ("x-forwarded-for", "forwarded", "x-real-ip", "cf-connecting-ip", "x-forwarded-host")


class ErisimHatasi(ValueError):
    pass


YEREL_ADLAR = ("localhost", "127.0.0.1", "[::1]", "::1")


def yerel_mi(ip: str, basliklar: dict[str, str]) -> bool:
    """İstek bu bilgisayardan mı ve bir vekil/tünel üzerinden gelmiyor mu?
    Vekil başlığı yoksa bile Host yerel bir ad değilse (ör. tünelin *.ts.net adresi) yerel sayılmaz:
    başlık eklemeyen bir tünel şifresiz paneli internete açamasın."""
    if any(b in basliklar for b in VEKIL_BASLIKLARI):
        return False
    host = basliklar.get("host", "localhost").strip().lower()
    if host.startswith("["):        # [::1]:8765
        ad = host.split("]", 1)[0] + "]"
    elif host.count(":") == 1:      # localhost:8765
        ad = host.split(":", 1)[0]
    else:
        ad = host
    if ad not in YEREL_ADLAR:
        return False
    try:
        return ipaddress.ip_address(ip.split("%")[0]).is_loopback
    except ValueError:
        return False


def _ozet(anahtar: str) -> str:
    return hashlib.sha256(anahtar.encode("utf-8")).hexdigest()


class Erisim:
    def __init__(self, dosya: Path, oturum_gun: int = 30, saat: Callable[[], float] = time.time):
        self.dosya = dosya
        self.oturum_gun = oturum_gun
        self.saat = saat
        self._denemeler: dict[str, list[float]] = {}
        self._veri = self._oku()

    # ------------------------------------------------------------------ dosya
    def _oku(self) -> dict[str, Any]:
        if self.dosya.is_file():
            try:
                return json.loads(self.dosya.read_text(encoding="utf-8"))
            except json.JSONDecodeError as e:
                raise ErisimHatasi(f"{self.dosya} bozuk: {e}") from e
        return {"sifre": None, "oturumlar": {}}

    def _yaz(self) -> None:
        self.dosya.parent.mkdir(parents=True, exist_ok=True)
        gecici = self.dosya.with_suffix(".tmp")
        gecici.write_text(json.dumps(self._veri, ensure_ascii=False, indent=1), encoding="utf-8")
        gecici.replace(self.dosya)

    # ------------------------------------------------------------------ şifre
    @property
    def sifre_var(self) -> bool:
        return bool(self._veri.get("sifre"))

    def sifre_belirle(self, sifre: str) -> None:
        """Yeni şifre; tüm oturumlar kapanır (her cihaz yeniden giriş yapar)."""
        if len(sifre) < EN_KISA_SIFRE:
            raise ErisimHatasi(f"Şifre en az {EN_KISA_SIFRE} karakter olmalı.")
        tuz = secrets.token_bytes(16)
        self._veri["sifre"] = {
            "yontem": "pbkdf2_sha256", "tur": PBKDF2_TUR, "tuz": tuz.hex(),
            "ozet": hashlib.pbkdf2_hmac("sha256", sifre.encode("utf-8"), tuz, PBKDF2_TUR).hex(),
        }
        self._veri["oturumlar"] = {}
        self._yaz()

    def sifre_dogru(self, sifre: str) -> bool:
        s = self._veri.get("sifre")
        if not s:
            return False
        ozet = hashlib.pbkdf2_hmac("sha256", sifre.encode("utf-8"), bytes.fromhex(s["tuz"]), int(s["tur"]))
        return hmac.compare_digest(ozet.hex(), s["ozet"])

    def sifreyi_kaldir(self) -> None:
        self._veri = {"sifre": None, "oturumlar": {}}
        self._yaz()

    # ------------------------------------------------------------------ deneme sınırı
    def kilit_suresi(self, ip: str) -> int:
        """Bu IP için kalan bekleme (saniye); 0 = deneyebilir."""
        simdi = self.saat()
        denemeler = [z for z in self._denemeler.get(ip, []) if simdi - z < KILIT_SANIYE]
        self._denemeler[ip] = denemeler
        if len(denemeler) >= DENEME_SINIRI:
            return int(KILIT_SANIYE - (simdi - denemeler[-DENEME_SINIRI])) + 1
        return 0

    def basarisiz(self, ip: str) -> None:
        self._denemeler.setdefault(ip, []).append(self.saat())

    # ------------------------------------------------------------------ oturumlar
    def oturum_ac(self, cihaz: str = "", biletli: bool = False) -> str:
        anahtar = secrets.token_urlsafe(32)
        simdi = self.saat()
        self._veri["oturumlar"][_ozet(anahtar)] = {"olusturma": simdi, "son": simdi, "cihaz": cihaz[:200]}
        if biletli:
            self._veri["oturumlar"][_ozet(anahtar)]["biletli"] = True
        self._yaz()
        return anahtar

    def biletli_yap(self, anahtar: str) -> None:
        """Bu oturumun tarayıcısı tek kullanımlık biletle de gelmiş (bkz. `biletli_mi`)."""
        kayit = self._veri["oturumlar"].get(_ozet(anahtar))
        if kayit is not None and not kayit.get("biletli"):
            kayit["biletli"] = True
            self._yaz()

    def biletli_mi(self, anahtar: str | None) -> bool:
        """Geçerli ve biletle açılmış oturum mu: kasa klasörüne yazabilen biri açmış (yalnızca şifre yetmez)."""
        return self.oturum_dogrula(anahtar) and bool(self._veri["oturumlar"][_ozet(anahtar)].get("biletli"))

    def oturum_dogrula(self, anahtar: str | None) -> bool:
        if not anahtar:
            return False
        kayit = self._veri["oturumlar"].get(_ozet(anahtar))
        if kayit is None:
            return False
        simdi = self.saat()
        if simdi - kayit["son"] > self.oturum_gun * 86400:
            self.oturum_kapat(anahtar)
            return False
        if simdi - kayit["son"] > SON_GORULME_ARALIK:
            kayit["son"] = simdi
            self._yaz()
        return True

    def oturum_kapat(self, anahtar: str) -> None:
        if self._veri["oturumlar"].pop(_ozet(anahtar), None) is not None:
            self._yaz()

    def oturumlar(self, bu_anahtar: str | None = None) -> list[dict[str, Any]]:
        """Son görülmeye göre yeniden eskiye; `bu`: isteği yapan cihazın oturumu."""
        bu = _ozet(bu_anahtar) if bu_anahtar else None
        liste = [{"kimlik": k[:12], **v, "bu": k == bu} for k, v in self._veri["oturumlar"].items()]
        return sorted(liste, key=lambda o: o["son"], reverse=True)

    def kimlikle_kapat(self, kimlik: str) -> bool:
        """Listede görünen kısa kimlikle (özetin ilk 12 hanesi) tek oturumu kapatır (v0.19.2)."""
        bulunan = [k for k in self._veri["oturumlar"] if k[:12] == kimlik] if len(kimlik) == 12 else []
        if len(bulunan) != 1:
            return False
        del self._veri["oturumlar"][bulunan[0]]
        self._yaz()
        return True

    def digerlerini_kapat(self, bu_anahtar: str | None) -> int:
        """Bu cihaz dışındaki tüm oturumları kapatır (v0.19.2)."""
        bu = _ozet(bu_anahtar) if bu_anahtar else None
        silinecek = [k for k in self._veri["oturumlar"] if k != bu]
        for k in silinecek:
            del self._veri["oturumlar"][k]
        if silinecek:
            self._yaz()
        return len(silinecek)

    def hepsini_kapat(self) -> int:
        adet = len(self._veri["oturumlar"])
        self._veri["oturumlar"] = {}
        self._yaz()
        return adet
