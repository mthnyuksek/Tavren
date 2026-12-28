"""Codex: her cevap için yeni bir `codex exec --json` süreci.

`codex_cli:<model>` = ChatGPT aboneliği (`codex login`), `codex_api:<model>` = OpenAI API anahtarı.

Codex bir kodlama ajanıdır; burada yalnızca sohbet modeli olarak kullanılır:
- Komut çalıştırma kapalı (shell_tool, unified_exec), kum havuzu salt okunur, onay sorusu yok, kullanıcının Codex ayarı,
  kuralları, eklentileri yüklenmez. Modele yalnızca Asistan'ın MCP araçları (izin ve onay araçta denetlenir) ve iki web
  izni de açıksa Codex'in web araması kalır.
- `code_mode_host` kapatılmaz: güncel modeller MCP araçlarını ancak onunla çağırabiliyor (kendisinin dosya ve ağ erişimi
  yok; 0.166.0 ile denendi).
- Sistem promptu `model_instructions_file` ile Codex'in kendi talimatının yerine geçer; geçmiş her turda metin olarak
  gider (oturum saklanmaz). Cevap kelime kelime değil, parça parça gelir.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import shutil
import sys
import tempfile
import time
import urllib.request
from collections import deque
from collections.abc import AsyncIterator
from pathlib import Path
from typing import TYPE_CHECKING, Any

from tavren.cekirdek import platform
from tavren.saglayicilar.claude_cli import _arac_hedefi
from tavren.saglayicilar.kayit import kaydet
from tavren.saglayicilar.ortak import anahtar_durumu, ortam_anahtari
from tavren.saglayicilar.temel import (
    AracCagrisi,
    Bitti,
    Katalog,
    Kullanim,
    LimitHatasi,
    Mesaj,
    MetinParcasi,
    Olay,
    Saglayici,
    SaglayiciHatasi,
    SohbetIstegi,
    YapilandirmaHatasi,
    Yetenekler,
)

if TYPE_CHECKING:
    from tavren.cekirdek.ayarlar import Ayarlar
    from tavren.cekirdek.kasa import Kasa

log = logging.getLogger(__name__)

_SATIR_SINIRI = 32 * 1024 * 1024
_WEB = frozenset({"web_ara", "web_oku"})
_CABALAR = {"low": "low", "medium": "medium", "high": "high", "xhigh": "xhigh", "max": "xhigh"}
# Güvenlik için şart olanlar `--disable` ile: Codex adını değiştirirse sessizce açık kalmasın, hata versin.
_KAPALI_ARACLAR = ("shell_tool", "unified_exec")
_KAPALI_EKLER = ("apps", "plugins", "remote_plugin", "browser_use", "computer_use", "in_app_browser",
                 "image_generation", "view_image", "multi_agent", "multi_agent_v2", "hooks", "memories", "goals",
                 "sleep_tool", "tool_suggest", "skill_search", "workspace_dependencies")
_ANAHTAR_ORTAMI = "OPENAI_ANAHTARI_ASISTAN"  # codex_api: anahtar yalnızca codex sürecine, bu adla
_API_ADRESI = "https://api.openai.com/v1"
_YEDEK_MODELLER = (("gpt-6-luna", "GPT-6-Luna"), ("gpt-5.6-luna", "GPT-5.6-Luna"))


def codex_yolu(komut: str) -> str | None:
    """Asıl çalıştırılabilir. Windows'ta npm'in `codex.cmd` kabuğu argümanları bozar: paketin içindeki exe kullanılır."""
    bulunan = shutil.which(komut)
    if bulunan is None:
        return None
    yol = Path(bulunan)
    if sys.platform != "win32" or yol.suffix.lower() == ".exe":
        return str(yol)
    ic = "@openai/codex-win32-*/vendor/*/bin/codex.exe"
    for kalip in (f"@openai/codex/node_modules/{ic}", ic):
        for aday in sorted((yol.parent / "node_modules").glob(kalip)):
            if aday.is_file():
                return str(aday)
    return None


def _codex_klasoru() -> Path:
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")


def _onbellek_modelleri(yalniz_api: bool = False) -> tuple[tuple[str, str], ...]:
    """Codex'in kendi model önbelleği (hesabın gördüğü liste); yoksa bilinen birkaç ad."""
    try:
        ham = json.loads((_codex_klasoru() / "models_cache.json").read_text(encoding="utf-8"))
        modeller = sorted((m for m in ham["models"] if m.get("visibility") == "list"
                           and (not yalniz_api or m.get("supported_in_api"))), key=lambda m: m.get("priority", 99))
        sonuc = tuple((str(m["slug"]), str(m.get("display_name") or m["slug"])) for m in modeller)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        sonuc = ()
    return sonuc or _YEDEK_MODELLER


def _toml(deger: Any) -> str:
    return json.dumps(deger, ensure_ascii=False)  # metin, sayı ve metin listesi için TOML ile aynı yazım


@kaydet("codex_cli")
class CodexCLI(Saglayici):
    etiket = "Codex aboneliği (ChatGPT)"
    aciklama = "ChatGPT aboneliğinle, bu bilgisayarda kurulu Codex üzerinden. Anahtar gerekmez."
    yetenekler = Yetenekler(akis=False, arac=True, gorsel=False, durumlu=False, yerlesik_araclar=_WEB)

    def __init__(self, model: str, komut: list[str], calisma_klasoru: Path, kasa_yolu: Path | None = None,
                 caba: str = "low", tur_azami_sure: float = 900, anahtar: str | None = None,
                 python: str = sys.executable):
        self.model = model
        self.komut = komut
        self.calisma_klasoru = calisma_klasoru
        self.kasa_yolu = kasa_yolu
        self.caba = caba
        self.tur_azami_sure = tur_azami_sure
        self.anahtar = anahtar
        self.python = python
        self.son_kullanim: Kullanim | None = None
        self._kilit = asyncio.Lock()
        self._surec: asyncio.subprocess.Process | None = None
        self._dosya = calisma_klasoru / f"sistem_promptu_{os.getpid()}_{id(self):x}.md"

    @classmethod
    def ayarlardan(cls, model: str, ayarlar: "Ayarlar", kasa: "Kasa | None") -> "CodexCLI":
        yol = codex_yolu(ayarlar.al("codex_cli.komut"))
        if yol is None:
            raise YapilandirmaHatasi("Codex bulunamadı. Kur: npm install -g @openai/codex (ayar: codex_cli.komut)")
        klasor = kasa.sistem / "codex_cli" if kasa is not None else Path(tempfile.gettempdir()) / "asistan_codex_cli"
        return cls(model, [yol], klasor, kasa.kok if kasa is not None else None,
                   caba=ayarlar.al("codex_cli.caba"), tur_azami_sure=ayarlar.al("codex_cli.tur_azami_sure"))

    @classmethod
    def katalog(cls, ayarlar: "Ayarlar") -> Katalog:
        modeller = _onbellek_modelleri()
        if codex_yolu(ayarlar.al("codex_cli.komut")) is None:
            return Katalog(False, "Codex bulunamadı. Kur: npm install -g @openai/codex, sonra 'codex login'.", modeller)
        if not (_codex_klasoru() / "auth.json").is_file():
            return Katalog(False, "Codex'e giriş yapılmamış. Terminalde 'codex login' yaz.", modeller)
        return Katalog(True, "Codex kurulu ve giriş yapılmış.", modeller)

    # ------------------------------------------------------------------ komut
    def _ortam(self, istek: SohbetIstegi) -> dict[str, str]:
        ortam = {a: d for a, d in os.environ.items() if a.upper() not in ("CODEX_API_KEY", "OPENAI_API_KEY")}
        ortam.update(dict(istek.arac_ortami))
        if self.anahtar:
            ortam[_ANAHTAR_ORTAMI] = self.anahtar
        return ortam

    def _mcp_araclari(self, istek: SohbetIstegi) -> list[str]:
        return [a for a in istek.araclar if a not in _WEB] if self.kasa_yolu is not None else []

    def _sistem(self, istek: SohbetIstegi) -> str:
        """Güncel modeller araçları yalnızca `exec` içinden görür; söylenmezse ara sıra "o araç bende yok" diyor."""
        sistem = istek.sistem or "."
        if mcp := self._mcp_araclari(istek):
            sistem += ("\n\n## Araçların\nŞu araçlar bu oturumda VAR: " + ", ".join(mcp) + ".\n"
                       "Doğrudan listende görünmüyorsa `exec` aracının içinde `await tools.mcp__asistan__<ad>({...})` "
                       "diye çağrılır (parametreler için ALL_TOOLS'a bak). Bu listedeki bir araç için \"yok\" deme, "
                       "çağır; onay gerekiyorsa aracın kendisi kullanıcıya sorar.")
        return sistem

    def _argumanlar(self, istek: SohbetIstegi, ortam: dict[str, str]) -> list[str]:
        mcp = self._mcp_araclari(istek)
        # Codex'in web araması sayfa da açar ve soru soramaz: yalnızca iki izin de "serbest" ise.
        web = _WEB <= set(istek.araclar) and not _WEB & set(istek.onayli_araclar)
        ayarlar = {
            "approval_policy": "never",
            "web_search": "live" if web else "disabled",
            "model_instructions_file": str(self._dosya),
            "project_doc_max_bytes": 0,
            "skills.include_instructions": False,
        }
        if caba := _CABALAR.get(self.caba):
            ayarlar["model_reasoning_effort"] = caba
        if self.anahtar:
            ayarlar |= {
                "model_provider": "asistan_openai",
                "model_providers.asistan_openai.name": "OpenAI API",
                "model_providers.asistan_openai.base_url": _API_ADRESI,
                "model_providers.asistan_openai.env_key": _ANAHTAR_ORTAMI,
                "model_providers.asistan_openai.wire_api": "responses",
            }
        if mcp:
            ayarlar |= {
                "mcp_servers.asistan.command": self.python,
                "mcp_servers.asistan.args": ["-m", "tavren.araclar.mcp_sunucu", "--kasa", str(self.kasa_yolu),
                                             "--araclar", ",".join(mcp)],
                # Yalnızca ADLAR (değerler komut satırında görünmesin); claude gibi ortamın tamamı, anahtar hariç.
                "mcp_servers.asistan.env_vars": sorted(a for a in ortam if a != _ANAHTAR_ORTAMI),
                "mcp_servers.asistan.default_tools_approval_mode": "approve",  # onayı aracın kendisi sorar
                "mcp_servers.asistan.required": True,
                "mcp_servers.asistan.startup_timeout_sec": 60,
                "mcp_servers.asistan.tool_timeout_sec": int(self.tur_azami_sure),
            }
        arguman = [*self.komut, "exec", "--json", "--ephemeral", "--skip-git-repo-check", "--ignore-user-config",
                   "--ignore-rules", "--sandbox", "read-only", "--model", self.model,
                   "--cd", str(self.calisma_klasoru)]
        for ozellik in _KAPALI_ARACLAR:
            arguman += ["--disable", ozellik]
        for ozellik in _KAPALI_EKLER:
            arguman += ["-c", f"features.{ozellik}=false"]
        for ad, deger in ayarlar.items():
            arguman += ["-c", f"{ad}={_toml(deger)}"]
        return [*arguman, "-"]  # mesaj stdin'den

    # ------------------------------------------------------------------ sohbet
    async def sohbet(self, istek: SohbetIstegi) -> AsyncIterator[Olay]:
        if not istek.mesajlar or istek.mesajlar[-1].rol != "kullanici":
            raise SaglayiciHatasi("Son mesaj kullanıcı mesajı olmalı.")
        async with self._kilit:
            self.calisma_klasoru.mkdir(parents=True, exist_ok=True)
            self._dosya.write_text(self._sistem(istek), encoding="utf-8")
            ortam = self._ortam(istek)
            try:
                surec = self._surec = await asyncio.create_subprocess_exec(
                    *self._argumanlar(istek, ortam), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE, cwd=self.calisma_klasoru, env=ortam, limit=_SATIR_SINIRI,
                    **platform.agac_icin())
            except OSError as e:
                raise YapilandirmaHatasi(f"Codex süreci başlatılamadı: {e}") from e
            son_stderr: deque[str] = deque(maxlen=12)
            stderr_gorevi = asyncio.create_task(_stderr_oku(surec, son_stderr))
            try:
                with contextlib.suppress(BrokenPipeError, ConnectionResetError):
                    surec.stdin.write(_dokum(list(istek.mesajlar)).encode("utf-8"))
                    await surec.stdin.drain()
                    surec.stdin.close()
                async for olay in self._olaylar(surec, son_stderr):
                    yield olay
            finally:
                platform.agaci_sonlandir(surec)
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(surec.wait(), 10)
                stderr_gorevi.cancel()
                self._surec = None

    async def _olaylar(self, surec: asyncio.subprocess.Process, son_stderr: deque[str]) -> AsyncIterator[Olay]:
        parcalar: list[str] = []
        hata = ""
        bitis = time.monotonic() + self.tur_azami_sure
        while True:
            try:
                ham = await asyncio.wait_for(surec.stdout.readline(), max(0.01, bitis - time.monotonic()))
            except asyncio.TimeoutError:
                raise SaglayiciHatasi(f"Codex turu {self.tur_azami_sure:.0f} sn içinde bitmedi; süreç durduruldu "
                                      "(codex_cli.tur_azami_sure).") from None
            if not ham:
                await asyncio.sleep(0.1)  # stderr'in son satırları toplansın
                raise self._hata(hata or " | ".join(son_stderr) or "süreç cevap vermeden kapandı")
            try:
                o = json.loads(ham)
            except json.JSONDecodeError:
                continue
            tur, oge = o.get("type"), o.get("item") or {}
            if tur == "item.started" and oge.get("type") == "mcp_tool_call":
                girdi = json.dumps(oge.get("arguments") or {}, ensure_ascii=False)
                yield AracCagrisi(str(oge.get("tool")), _arac_hedefi(girdi))
            elif tur == "item.completed" and oge.get("type") == "web_search":
                yield AracCagrisi("web_ara", str(oge.get("query") or "")[:60])
            elif tur == "item.completed" and oge.get("type") == "agent_message" and (metin := str(oge.get("text") or "")):
                if parcalar:
                    parcalar.append("\n\n")
                    yield MetinParcasi("\n\n")
                parcalar.append(metin)
                yield MetinParcasi(metin)
            elif tur == "error":  # "Reconnecting..." gibi geçiciler de böyle gelir; turu turn.failed bitirir
                hata = str(o.get("message") or "")
                log.warning("Codex: %s", hata[:300])
            elif tur == "turn.failed":
                raise self._hata(str((o.get("error") or {}).get("message") or hata or "bilinmeyen hata"))
            elif tur == "turn.completed":
                self.son_kullanim = kullanim = _kullanim(o.get("usage") or {})
                yield Bitti("".join(parcalar), f"{self.ad}:{self.model}", kullanim)
                return

    def _hata(self, metin: str) -> SaglayiciHatasi:
        kucuk = metin.lower()
        if any(s in kucuk for s in ("usage limit", "rate limit", "429", "insufficient_quota", "quota")):
            return LimitHatasi(f"Codex limiti: {metin[:500]}")
        if any(s in kucuk for s in ("401", "unauthorized", "not logged in")):
            nasil = "API anahtarını denetle" if self.anahtar else "terminalde 'codex login' yap"
            return YapilandirmaHatasi(f"Codex girişi reddedildi ({nasil}): {metin[:300]}")
        return SaglayiciHatasi(f"Codex hata döndürdü: {metin[:500]}")

    async def kapat(self) -> None:
        if self._surec is not None:
            platform.agaci_sonlandir(self._surec)
        with contextlib.suppress(OSError):
            self._dosya.unlink(missing_ok=True)

    def durum(self) -> dict[str, Any]:
        d: dict[str, Any] = {"saglayici": self.ad, "model": self.model}
        if self.son_kullanim:
            d["baglam_token"] = self.son_kullanim.baglam
        return d


@kaydet("codex_api")
class CodexAPI(CodexCLI):
    etiket = "Codex API (OpenAI anahtarı)"
    aciklama = ("OpenAI API anahtarıyla, kullandıkça ödenir. Codex kurulu olmalı; anahtar bilgisayarda "
                "OPENAI_API_KEY ortam değişkeninde durur.")
    AYAR = "codex_api.anahtar_degiskeni"

    @classmethod
    def ayarlardan(cls, model: str, ayarlar: "Ayarlar", kasa: "Kasa | None") -> "CodexAPI":
        anahtar = ortam_anahtari(ayarlar.al(cls.AYAR), cls.AYAR, "OpenAI API")
        saglayici = super().ayarlardan(model, ayarlar, kasa)
        saglayici.anahtar = anahtar
        return saglayici

    @classmethod
    def katalog(cls, ayarlar: "Ayarlar") -> Katalog:
        yedek = _onbellek_modelleri(yalniz_api=True)
        if codex_yolu(ayarlar.al("codex_cli.komut")) is None:
            return Katalog(False, "Codex bulunamadı. Kur: npm install -g @openai/codex", yedek)
        degisken = ayarlar.al(cls.AYAR)
        if neden := anahtar_durumu(degisken, cls.AYAR, "OpenAI API"):
            return Katalog(False, neden, yedek)
        istek = urllib.request.Request(f"{_API_ADRESI}/models", headers={
            "Authorization": f"Bearer {ortam_anahtari(degisken, cls.AYAR, 'OpenAI API')}"})
        try:
            with urllib.request.urlopen(istek, timeout=6) as yanit:
                adlar = [str(m["id"]) for m in json.load(yanit)["data"]]
        except (OSError, ValueError, KeyError, TypeError):
            return Katalog(False, "Anahtar tanımlı ama OpenAI'dan model listesi alınamadı (anahtar ya da bağlantı).",
                           yedek)
        disarida = ("audio", "realtime", "image", "transcribe", "tts", "search", "instruct", "embedding")
        uygun = sorted((a for a in adlar if a.startswith("gpt-") and not any(x in a for x in disarida)), reverse=True)
        return Katalog(True, "Anahtar tanımlı. Kullanım API faturana yazılır.", tuple((a, a) for a in uygun) or yedek)


def _dokum(mesajlar: list[Mesaj]) -> str:
    """Kayıtsız süreç: önceki mesajlar + yeni mesaj tek metin olarak gider."""
    onceki, yeni = mesajlar[:-1], mesajlar[-1].icerik
    if not onceki:
        return yeni
    satirlar = ["[Bu not programdan: aşağıdaki döküm kullanıcıyla aranızdaki kesintisiz konuşmanın son mesajlarıdır; "
                "senin hatırladığın konuşmadır.]", "", "# Konuşmanın şimdiye kadarki kısmı", ""]
    for m in onceki:
        satirlar.append(f"**{'Kullanıcı' if m.rol == 'kullanici' else 'Sen'}:** {m.icerik}\n")
    return "\n".join([*satirlar, "# Yeni mesaj", "Kullanıcının şimdi yazdığı (buna cevap ver):", "", yeni])


def _kullanim(u: dict[str, Any]) -> Kullanim:
    okuma, yazma = int(u.get("cached_input_tokens") or 0), int(u.get("cache_write_input_tokens") or 0)
    return Kullanim(girdi=max(0, int(u.get("input_tokens") or 0) - okuma - yazma),
                    cikti=int(u.get("output_tokens") or 0), onbellek_okuma=okuma, onbellek_yazma=yazma,
                    dusunme=int(u.get("reasoning_output_tokens") or 0))


async def _stderr_oku(surec: asyncio.subprocess.Process, son: deque[str]) -> None:
    with contextlib.suppress(Exception):
        async for satir in surec.stderr:
            if metin := satir.decode("utf-8", "replace").strip():
                son.append(metin)
                log.debug("codex stderr: %s", metin)
