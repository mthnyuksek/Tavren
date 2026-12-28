"""opencode: birçok sağlayıcı ve ücretsiz modeller tek program üzerinden, her cevap için bir `opencode run`.

Model `opencode:<sağlayıcı>/<model>` biçimindedir. Kilitler (1.19.6 ile, yerel sahte sunucuya karşı doğrulandı):
- `OPENCODE_CONFIG_CONTENT`: kendi ajanımız ("asistan"): talimatı Asistan'ın sistem promptu, izinleri "*" ret + yalnızca
  Asistan'ın MCP araçları. Reddedilen araç modelin listesine girmez. Kullanıcının opencode ayarına dokunulmaz.
- Proje ayarı, CLAUDE.md, dış skill ve güncelleme kapalı. `PWD` verilir: program klasörünü süreçten değil ondan alır.
- Limitte program sessizce yeniden dener ve yalnızca günlüğüne yazar: `--print-logs` satırları izlenir, beklenmez.
Program her oturumu kendi veritabanına yazar ve varsa kullanıcının genel AGENTS.md'sini ekler; bunlar kapatılamıyor.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import threading
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import TYPE_CHECKING, Any

from tavren.cekirdek import platform
from tavren.saglayicilar.claude_cli import _arac_hedefi
from tavren.saglayicilar.cli_ortak import MCP, CliSaglayici, Tur, limit_mi, npm_programi
from tavren.saglayicilar.kayit import kaydet
from tavren.saglayicilar.temel import (
    Adim,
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

_ONEK = f"{MCP}_"
_KALIP = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}/[A-Za-z0-9@][A-Za-z0-9._:/@-]{0,149}")
_LISTE_OMRU = 600  # sn; `opencode models` birkaç saniye sürer
_KILIT = {"OPENCODE_DISABLE_PROJECT_CONFIG": "1", "OPENCODE_DISABLE_CLAUDE_CODE": "1",
          "OPENCODE_DISABLE_EXTERNAL_SKILLS": "1", "OPENCODE_DISABLE_AUTOUPDATE": "1"}
_liste_kilidi = threading.Lock()
_liste: dict[tuple, tuple[float, tuple[str, ...]]] = {}


def ucretsiz(model: str) -> bool:
    return model.endswith(("-free", ":free"))


def _modeller(komut: list[str]) -> tuple[str, ...]:
    """`opencode models`: girişi yapılmış sağlayıcıların ve opencode'un modelleri. Ücretsizler önde."""
    with _liste_kilidi:
        an, son = _liste.get(tuple(komut), (0.0, ()))
        if son and time.monotonic() - an < _LISTE_OMRU:
            return son
        try:
            r = subprocess.run([*komut, "models"], capture_output=True, timeout=30, stdin=subprocess.DEVNULL,
                               env={**os.environ, **_KILIT}, **platform.pencere_yok())
        except (OSError, subprocess.TimeoutExpired):
            return ()
        bulunan = [m for m in r.stdout.decode("utf-8", "replace").split() if _KALIP.fullmatch(m)]
        sonuc = tuple(sorted(dict.fromkeys(bulunan), key=lambda m: not ucretsiz(m)))
        if sonuc:
            _liste[tuple(komut)] = (time.monotonic(), sonuc)
        return sonuc


@kaydet("opencode")
class OpenCode(CliSaglayici):
    etiket = "opencode (çok sağlayıcılı)"
    aciklama = ("Bu bilgisayarda kurulu opencode üzerinden: ücretsiz modeller ya da opencode'da giriş yaptığın "
                "sağlayıcılar. Araçları kullanabilir.")
    yetenekler = Yetenekler(akis=False, arac=True, gorsel=False, durumlu=False)
    PROGRAM = "opencode"
    MODEL_KALIBI = _KALIP

    @classmethod
    def program_yolu(cls, ayarlar: "Ayarlar") -> list[str] | None:
        yol = npm_programi(ayarlar.al("opencode.komut"), (
            "opencode-ai/bin/opencode.exe", "opencode-ai/node_modules/opencode-windows-*/bin/opencode.exe"))
        return [str(yol)] if yol else None

    @classmethod
    def katalog(cls, ayarlar: "Ayarlar") -> Katalog:
        komut = cls.program_yolu(ayarlar)
        if komut is None:
            return Katalog(False, "opencode bulunamadı. Kur: npm install -g opencode-ai")
        if not (adlar := _modeller(komut)):
            return Katalog(False, "opencode kurulu ama model listesi alınamadı. Terminalde 'opencode models' dene.")
        return Katalog(True, "opencode kurulu. Ücretsiz olmayan modeller için opencode'da o sağlayıcıya giriş gerekir "
                             "('opencode auth login') ve ücret yazabilir.",
                       tuple((m, f"{m} (ücretsiz)" if ucretsiz(m) else m) for m in adlar))

    @classmethod
    def uyarilar(cls, ayarlar: "Ayarlar", yerler: tuple[str, ...]) -> tuple[str, ...]:
        sonuc = [f"opencode seçili ({', '.join(yerler)}): konuşmaların kopyasını kendi veritabanında da saklar."]
        if any(ucretsiz(str(ayarlar.al(y))) for y in yerler):
            sonuc.append("Gizlilik: ücretsiz opencode modellerinde sağlayıcı gönderilen içeriği saklayabilir ve modelini "
                         "geliştirmek için kullanabilir. Sohbette hafıza özetin ve son mesajların her mesajda gider.")
        return tuple(sonuc)

    async def sohbet(self, istek: SohbetIstegi) -> AsyncIterator[Olay]:
        """Aynı anda açılan iki opencode (ör. sohbet + hafıza) kendi veritabanında çakışıp hemen kapanabiliyor."""
        for deneme in range(3):
            basladi = False
            try:
                async for olay in super().sohbet(istek):
                    basladi = True
                    yield olay
                return
            except SaglayiciHatasi as e:
                if basladi or deneme == 2 or "database is locked" not in str(e):
                    raise
            await asyncio.sleep(1 + deneme)

    # ------------------------------------------------------------------ komut
    def _hazirla(self, istek: SohbetIstegi) -> tuple[list[str], dict[str, str], Path]:
        izin = {"*": "deny"}
        yapilandirma: dict[str, Any] = {"share": "disabled", "autoupdate": False}
        if mcp := self._mcp_komutu(istek):
            izin[f"{_ONEK}*"] = "allow"
            yapilandirma["mcp"] = {MCP: {"type": "local", "command": mcp, "enabled": True,
                                         "timeout": int(self.tur_azami_sure * 1000)}}
        yapilandirma["agent"] = {"asistan": {"mode": "primary", "permission": izin,
                                             "prompt": f"{{file:{self._sistem_dosyasi.as_posix()}}}"}}
        ortam = {a: d for a, d in os.environ.items() if not a.upper().startswith("OPENCODE_") and a.upper() != "OLDPWD"}
        ortam |= {**dict(istek.arac_ortami), **_KILIT, "PWD": str(self.calisma_klasoru),
                  "OPENCODE_PERMISSION": json.dumps(izin),
                  "OPENCODE_CONFIG_CONTENT": json.dumps(yapilandirma, ensure_ascii=False)}
        # --title: oturum adı için ayrıca model çağrılmasın.
        return ["run", "--format", "json", "--agent", "asistan", "--title", "Asistan", "--print-logs", "--log-level",
                "ERROR", "--model", self.model], ortam, self.calisma_klasoru

    # ------------------------------------------------------------------ olaylar
    def _cevir(self, satir: dict[str, Any], tur: Tur) -> list[Olay]:
        cesit, p = satir.get("type"), satir.get("part") or {}
        if cesit == "text" and (metin := str(p.get("text") or "")).strip():
            metin = f"\n\n{metin}" if tur.metin else metin
            tur.metin += metin
            return [MetinParcasi(metin)]
        if cesit == "tool_use":
            ad, durum = str(p.get("tool") or ""), p.get("state") or {}
            if ad.startswith(_ONEK):
                ad = ad.removeprefix(_ONEK)
                tur.adim_araclari.append(ad)
                return [AracCagrisi(ad, _arac_hedefi(json.dumps(durum.get("input") or {}, ensure_ascii=False)))]
            if ad != "invalid" and durum.get("status") == "completed":  # "invalid": model olmayan araç uydurdu
                raise SaglayiciHatasi(f"opencode kapalı olması gereken bir araç kullandı ({ad}); cevap durduruldu.")
        elif cesit == "step_finish":
            adim = _kullanim(p.get("tokens") or {})
            tur.adimlar.append(Adim(adim, tuple(tur.adim_araclari)))
            tur.adim_araclari.clear()
            tur.kullanim = Kullanim(*(getattr(tur.kullanim, a) + getattr(adim, a) for a in (
                "girdi", "cikti", "onbellek_okuma", "onbellek_yazma", "dusunme")))
            if isinstance(p.get("cost"), (int, float)):
                tur.maliyet = (tur.maliyet or 0.0) + p["cost"]
            if (neden := p.get("reason")) not in ("tool-calls", "unknown"):
                tur.bitti = True  # program bazen iş bitince kapanmıyor: beklenmez
                tur.durdurma = {"stop": "bitti", "length": "uzunluk"}.get(neden, "diger")
        elif cesit == "error":
            raise self._olay_hatasi(satir.get("error") or {})
        return []

    def _olay_hatasi(self, hata: dict[str, Any]) -> SaglayiciHatasi:
        veri = hata.get("data") or {}
        ad, metin, kod = str(hata.get("name") or ""), str(veri.get("message") or ""), veri.get("statusCode")
        if kod in (402, 429) or limit_mi(metin) and kod != 401:
            return LimitHatasi(f"opencode: {self.model} limiti ya da bakiyesi doldu. Bekle ya da başka bir model seç.")
        if kod in (401, 403) or "Auth" in ad:
            return YapilandirmaHatasi(f"opencode: {self.model} için giriş yok ya da reddedildi. Terminalde "
                                      "'opencode auth login' yap ya da ücretsiz bir model seç.")
        if kod == 404 or "NotFound" in ad or "not found" in metin.lower():
            return YapilandirmaHatasi(f"opencode: {self.model} modeli bulunamadı. Ayarlar'dan başka model seç.")
        return self._hata(metin or ad or "bilinmeyen hata")

    def _uyari(self, satir: str) -> SaglayiciHatasi | None:
        if 'message="stream error"' in satir and " small=true" not in satir and any(
                limit_mi(m) for m in re.findall(r' error(?:\.[\w.]+)?=("(?:[^"\\]|\\.)*"|\S+)', satir)):
            return LimitHatasi(f"opencode: {self.model} limiti doldu. Bekle ya da başka bir model seç.")
        return None


def _kullanim(d: dict[str, Any]) -> Kullanim:
    def sayi(x: object) -> int:
        return x if type(x) is int and x > 0 else 0

    onbellek = d.get("cache") or {}
    dusunme = sayi(d.get("reasoning"))
    return Kullanim(sayi(d.get("input")), sayi(d.get("output")) + dusunme, sayi(onbellek.get("read")),
                    sayi(onbellek.get("write")), dusunme)
