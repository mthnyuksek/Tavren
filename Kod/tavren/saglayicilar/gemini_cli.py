"""Gemini CLI: her cevap için bir `gemini` süreci.

Giriş: Gemini anahtarı (gemini.anahtar_degiskeni) tanımlıysa onunla, değilse CLI'nın kendi girişiyle. Google bireysel
hesapların girişini bu programda kapattı (2026-12-26'da görüldü: IneligibleTierError); onlar için anahtar gerekir.

Kilitler (0.66.0'ın belgeleri ve kaynağı; yerel sahte sunucuya karşı gerçek programla doğrulandı):
- `--policy`: "*" reddedilir, yalnızca Asistan'ın MCP sunucusu açık. Reddedilen araç modelin listesine hiç girmez.
  Program bozuk kural dosyasını yok sayıp araçları AÇIK bırakır: o uyarı görülürse cevap reddedilir.
- Çalışma klasöründeki `.gemini/settings.json` (kullanıcı ayarından önce gelir): MCP sunucusu; skill ve kancalar
  kapalı. Sistem ayar dosyası kullanılmaz (Windows'ta yönetici klasöründe değilse program onu atlıyor). Klasör adı
  ayarın özetidir: program her klasörü ~/.gemini/projects.json'a yazar, her süreçte yenisi açılmasın.
  `--extensions none`, `--allowed-mcp-server-names`: başka eklenti ve sunucu açılmaz.
- `GEMINI_SYSTEM_MD`: programın kodlama ajanı talimatı yerine Asistan'ın sistem promptu.
- Girdideki "@yol" dosya ekleme demektir: her "@" programın kaçışıyla ("\\@") yazılır.
Program konuşma kaydını kendi klasöründe (~/.gemini/tmp) tutar ve varsa kullanıcının ~/.gemini/GEMINI.md'sini ekler;
bunlar kapatılamıyor.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Any

from tavren.saglayicilar.claude_cli import _arac_hedefi
from tavren.saglayicilar.cli_ortak import MCP, CliSaglayici, Tur, dosyaya_yaz, limit_mi, npm_programi
from tavren.saglayicilar.kayit import kaydet
from tavren.saglayicilar.ortak import ortam_anahtari
from tavren.saglayicilar.temel import (
    AracCagrisi,
    Katalog,
    Kullanim,
    LimitHatasi,
    MetinParcasi,
    Olay,
    SaglayiciHatasi,
    SohbetIstegi,
    YapilandirmaHatasi,
    Yetenekler,
)

if TYPE_CHECKING:
    from tavren.cekirdek.ayarlar import Ayarlar
    from tavren.cekirdek.kasa import Kasa

# CLI'nın kendi takma adları sürümle güncellenir; sabit adlar 0.66.0'da tanımlı olanlar.
MODELLER = (("auto", "Otomatik (CLI seçer)"), ("pro", "Pro: en yetenekli"), ("flash", "Flash: hızlı"),
            ("flash-lite", "Flash-Lite: en hızlı ve hafif"), ("gemini-3.8-flash", "gemini-3.8-flash"),
            ("gemini-3.1-pro-preview", "gemini-3.1-pro-preview"), ("gemini-2.5-pro", "gemini-2.5-pro"))
_ONEK = f"mcp_{MCP}_"
_KURAL = f'''[[rule]]
mcpName = "{MCP}"
toolName = "*"
decision = "allow"
priority = 999

[[rule]]
toolName = "*"
decision = "deny"
priority = 998
'''
_ISTEM = "Yukarıdaki son mesaja cevap ver."  # program bunu stdin'in sonuna ekler
_GIRIS_HATALARI = ("FatalAuthenticationError", "UnauthorizedError", "ForbiddenError", "AccountSuspendedError")
# Girişi ya da adresi değiştirebilecek ortam değişkenleri programa geçmez; bunlar kullanıcının CLI kurulumunun parçası.
_KALAN_ORTAM = ("GEMINI_CLI_HOME", "GOOGLE_CLOUD_PROJECT", "GOOGLE_CLOUD_LOCATION")


_ANAHTAR_GEREK = ("Gemini CLI için API anahtarı gerekiyor: Google bireysel hesapların girişini bu programda kapattı. "
                  "aistudio.google.com'dan anahtar al, GEMINI_API_KEY ortam değişkenine yaz ve Tavren'i yeniden aç.")


def _anahtar(ayarlar: "Ayarlar") -> str | None:
    try:
        return ortam_anahtari(ayarlar.al("gemini.anahtar_degiskeni"), "gemini.anahtar_degiskeni", "Gemini")
    except YapilandirmaHatasi:
        return None


def _giris_turu() -> str:
    """CLI'da seçilmiş giriş ("oauth-personal", "gemini-api-key", ...); hiç giriş yapılmadıysa boş."""
    try:
        ayar = json.loads((Path(os.environ.get("GEMINI_CLI_HOME") or Path.home()) / ".gemini" / "settings.json").read_text(encoding="utf-8"))
        return str(ayar["security"]["auth"]["selectedType"] or "")
    except (OSError, ValueError, KeyError, TypeError):
        return ""


@kaydet("gemini_cli")
class GeminiCLI(CliSaglayici):
    etiket = "Gemini CLI"
    aciklama = ("Bu bilgisayarda kurulu Gemini CLI üzerinden; araçları kullanabilir. Gemini API anahtarı tanımlıysa "
                "onunla, değilse CLI'nın kendi girişiyle çalışır (Google bireysel hesap girişini kapattı).")
    yetenekler = Yetenekler(akis=True, arac=True, gorsel=False, durumlu=False)
    PROGRAM = "Gemini CLI"
    MODEL_KALIBI = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")

    anahtar: str | None = None

    @classmethod
    def ayarlardan(cls, model: str, ayarlar: "Ayarlar", kasa: "Kasa | None") -> "GeminiCLI":
        saglayici = super().ayarlardan(model, ayarlar, kasa)
        saglayici.anahtar = _anahtar(ayarlar)
        return saglayici

    @classmethod
    def program_yolu(cls, ayarlar: "Ayarlar") -> list[str] | None:
        yol = npm_programi(ayarlar.al("gemini_cli.komut"),
                           ("@google/gemini-cli/bundle/gemini.js", "@google/gemini-cli/dist/index.js"))
        if yol is None or yol.suffix != ".js":
            return [str(yol)] if yol else None
        node = shutil.which("node")
        return [node, str(yol)] if node else None

    @classmethod
    def katalog(cls, ayarlar: "Ayarlar") -> Katalog:
        if cls.program_yolu(ayarlar) is None:
            return Katalog(False, "Gemini CLI bulunamadı. Kur: npm install -g @google/gemini-cli, sonra bir kez "
                                  "'gemini' yazıp giriş yap.", MODELLER)
        if _anahtar(ayarlar):
            return Katalog(True, "Gemini CLI kurulu; Gemini API anahtarınla çalışır.", MODELLER)
        giris = _giris_turu()
        if giris in ("", "gemini-api-key", "oauth-personal"):
            return Katalog(False, _ANAHTAR_GEREK, MODELLER)
        return Katalog(True, "Gemini CLI kurulu ve giriş yapılmış.", MODELLER)

    @classmethod
    def uyarilar(cls, ayarlar: "Ayarlar", yerler: tuple[str, ...]) -> tuple[str, ...]:
        return (f"Gizlilik: Gemini CLI seçili ({', '.join(yerler)}). Ücretsiz anahtarla ya da kişisel hesapla "
                "gönderilen içeriği Google ürünlerini geliştirmek için kullanabilir, insan inceleyiciler okuyabilir. "
                "Sohbette hafıza özetin ve son mesajların her mesajda gider. Gemini CLI konuşmaların kopyasını kendi "
                "klasöründe (~/.gemini/tmp) de saklar.",)

    # ------------------------------------------------------------------ komut
    def _hazirla(self, istek: SohbetIstegi) -> tuple[list[str], dict[str, str], Path]:
        kural = self.calisma_klasoru / "kural.toml"
        dosyaya_yaz(kural, _KURAL)
        yapilandirma: dict[str, Any] = {
            "privacy": {"usageStatisticsEnabled": False},
            "general": {"enableAutoUpdate": False, "enableAutoUpdateNotification": False},
            "skills": {"enabled": False},
            "hooksConfig": {"enabled": False},
        }
        if self.anahtar:
            yapilandirma["security"] = {"auth": {"selectedType": "gemini-api-key"}}
        if mcp := self._mcp_komutu(istek):
            yapilandirma["mcpServers"] = {MCP: {
                "command": mcp[0], "args": mcp[1:], "timeout": int(self.tur_azami_sure * 1000),
                # Yalnızca ADLAR yazılır; değeri program kendi ortamından okur (köprü anahtarı dosyada durmaz).
                "env": {ad: f"${{{ad}}}" for ad in sorted({a for a, _ in istek.arac_ortami}
                                                          | {a for a in os.environ if a.startswith("ASISTAN_")})},
            }}
        metin = json.dumps(yapilandirma, ensure_ascii=False, sort_keys=True)
        klasor = self.calisma_klasoru / hashlib.sha256(metin.encode("utf-8")).hexdigest()[:8]
        dosyaya_yaz(klasor / ".gemini" / "settings.json", metin)
        ortam = {a: d for a, d in os.environ.items()
                 if not a.upper().startswith(("GEMINI_", "GOOGLE_")) or a.upper() in _KALAN_ORTAM}
        if self.anahtar:  # yalnızca bu sürecin ortamında; dosyaya ve argümana yazılmaz
            ortam["GEMINI_API_KEY"] = self.anahtar
        ortam |= {**dict(istek.arac_ortami), "GEMINI_SYSTEM_MD": str(self._sistem_dosyasi),
                  # --skip-trust yetmiyor: ayar dosyası bayraklardan önce okunuyor. Klasörü biz yazdık.
                  "GEMINI_CLI_TRUST_WORKSPACE": "true"}
        return ["--prompt", _ISTEM, "--output-format", "stream-json", "--approval-mode", "default", "--policy", str(kural),
                "--extensions", "none", "--allowed-mcp-server-names", MCP, "--skip-trust", "--model", self.model], ortam, klasor

    def _girdi(self, metin: str) -> str:
        # Baştaki sabit cümle: mesaj "/" ile başlarsa program komutu sanmasın.
        return "Konuşma:\n\n" + re.sub(r"(?<!\\)@", r"\\@", metin)

    # ------------------------------------------------------------------ olaylar
    def _cevir(self, satir: dict[str, Any], tur: Tur) -> list[Olay]:
        cesit = satir.get("type")
        if cesit == "init":
            tur.model = str(satir.get("model") or "")[:100]
        elif cesit == "message" and satir.get("role") == "assistant" and (metin := str(satir.get("content") or "")):
            if tur.adim_araclari and tur.metin:  # araçtan sonraki cevap yeni paragraf
                metin = "\n\n" + metin
            tur.adim_araclari.clear()
            tur.metin += metin
            return [MetinParcasi(metin)]
        elif cesit == "tool_use":
            ad = str(satir.get("tool_name") or "")
            tur.adim_araclari.append(ad)
            tur.arac_adlari[str(satir.get("tool_id"))] = ad
            if ad.startswith(_ONEK):
                return [AracCagrisi(ad.removeprefix(_ONEK),
                                    _arac_hedefi(json.dumps(satir.get("parameters") or {}, ensure_ascii=False)))]
        elif cesit == "tool_result":
            ad = tur.arac_adlari.get(str(satir.get("tool_id")), "")
            if satir.get("status") == "success" and not ad.startswith(_ONEK):
                raise SaglayiciHatasi(f"Gemini CLI kapalı olması gereken bir araç kullandı ({ad}); cevap durduruldu.")
        elif cesit == "result":
            tur.kullanim = _kullanim(satir.get("stats") or {})
            if satir.get("status") != "success":
                raise self._sonuc_hatasi(satir.get("error") or {}, tur)
            tur.bitti = True
        return []

    def _sonuc_hatasi(self, hata: dict[str, Any], tur: Tur) -> SaglayiciHatasi:
        ad, metin = str(hata.get("type") or ""), str(hata.get("message") or "")
        if "Quota" in ad:
            return LimitHatasi(f"Gemini CLI kotası doldu. Bekle ya da başka bir model seç. {self._hata(metin)}")
        if ad in _GIRIS_HATALARI:
            return YapilandirmaHatasi("Gemini CLI girişi reddedildi. Terminalde 'gemini' yazıp yeniden giriş yap.")
        if ad == "ModelNotFoundError":
            return YapilandirmaHatasi(f"Gemini CLI'da {self.model} modeli bulunamadı. Ayarlar'dan başka model seç.")
        return self._hata(metin or ad or " | ".join(tur.stderr) or "bilinmeyen hata")

    def _uyari(self, satir: str) -> SaglayiciHatasi | None:
        if "Please set an Auth method" in satir or "Opening authentication page" in satir:
            return YapilandirmaHatasi("Gemini CLI'da giriş yapılmamış. Terminalde bir kez 'gemini' yazıp giriş yap.")
        if "IneligibleTierError" in satir or "no longer supported for Gemini Code Assist" in satir:
            return YapilandirmaHatasi(_ANAHTAR_GEREK)
        if "olicy file error in kural" in satir or "Skipping" in satir and "settings" in satir:
            return YapilandirmaHatasi("Gemini CLI güvenlik kurallarını yükleyemedi, cevap verilmedi. Gemini CLI sürümü "
                                      f"değişmiş olabilir. ({satir[:150]})")
        # Sınırda program uzun süre kendisi yeniden dener; ilk iki deneme geçici yoğunluk sayılır.
        if (m := re.search(r"Attempt (\d+) failed", satir)) and int(m[1]) >= 3 and limit_mi(satir):
            return LimitHatasi("Gemini CLI kotası doldu ya da servis yoğun. Bekle ya da başka bir model seç.")
        return None


def _kullanim(d: dict[str, Any]) -> Kullanim:
    """`input_tokens` önbellekten okunanı da içerir."""
    def sayi(ad: str) -> int:
        return d[ad] if type(d.get(ad)) is int and d[ad] > 0 else 0

    okuma = sayi("cached")
    return Kullanim(girdi=max(0, sayi("input_tokens") - okuma), cikti=sayi("output_tokens"), onbellek_okuma=okuma)
