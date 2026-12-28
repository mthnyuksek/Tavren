"""Claude aboneliği: kalıcı, görünmez bir `claude` süreci.

Süreç bir kez açılır ve açık kalır; mesajlar stdin'e JSON satırı olarak yazılır, cevap
stdout'tan akar. Claude Code'un kendi araçları, ayarları, CLAUDE.md'si devre dışıdır;
kişilik Asistan'nın sistem promptudur.

Gözetmen davranışı:
- Süreç yoksa / çöktüyse / takıldıysa (zaman aşımı) yeniden başlatılır.
- İstekteki sistem promptu değiştiyse ya da süreç istenen geçmişi bilmiyorsa, süreç taze
  başlatılır ve geçmiş "tohumlanır": döküm yeni sürecin İLK kullanıcı mesajının başına eklenir (v0.17.3).
  Eskiden sistem promptunun sonuna ekleniyordu; Claude Code sistem promptunu tek önbellek bloğu yapar, döküm her
  yeniden başlatmada değiştiği için kişilik + hafıza + yetenekler de her seferinde baştan yazılıyordu. Artık sistem
  promptu (değişmediyse) yeniden başlatmada önbellekten okunur, yalnızca döküm yazılır (Haiku deneyi: ~24k okundu).
  Stream-json girdisi asistan mesajı kabul etmez (yok sayar); döküm bu yüzden metin.
- Bağlam `azami_baglam`ı aşarsa bir sonraki mesajda taze başlatılır.
- Hiç metin üretilmeden çökerse istek bir kez sessizce tekrarlanır.

Araçlar: istekteki Asistan araçları MCP sunucusuyla (`tavren.araclar.mcp_sunucu`, `--mcp-config`) bağlanır;
yerleşik olanlar (web_ara -> WebSearch, web_oku -> WebFetch) Claude Code'un kendi araçlarıdır (`--tools`).
Onay isteyen yerleşik araçlar `--allowedTools`'a konmaz; CLI izin sorusunu `--permission-prompt-tool`
ile Asistan'nın `izin_iste` aracına yollar. Araç kümesi değişirse süreç taze başlar.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import shutil
import sys
import time
from collections import deque
from collections.abc import AsyncIterator
from pathlib import Path
from typing import TYPE_CHECKING, Any

from tavren.cekirdek import platform
from tavren.saglayicilar.kayit import kaydet
from tavren.saglayicilar.temel import (
    Adim,
    AracCagrisi,
    Bitti,
    Kullanim,
    LimitHatasi,
    Mesaj,
    Katalog,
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

_SATIR_SINIRI = 32 * 1024 * 1024  # tek JSON satırı için üst sınır


class _SurecCoktu(SaglayiciHatasi):
    pass


class _SurecTakildi(SaglayiciHatasi):
    """Süreç açık ama tur ilerlemiyor (v0.19.4): ilerleme yok ya da tur üst süresi doldu."""

    def __init__(self, mesaj: str, ilerleme_oldu: bool):
        super().__init__(mesaj)
        self.ilerleme_oldu = ilerleme_oldu  # metin ya da araç çağrısı geldi mi (yeniden denemek güvenli mi)


# Turun ilerlediğini gösteren satır türleri (v0.19.4). `system` (api_retry, status...) ve
# `rate_limit_event` ilerleme sayılmaz: bağlantı askıda kalınca claude yeniden denerken bunları
# yazmaya devam eder ve yalnızca "satır geldi mi" diye bakan bekçi turu sonsuza dek bekletirdi.
_ILERLEME_TURLERI = frozenset({"stream_event", "assistant", "user", "result"})


# Asistan araç adı -> Claude Code yerleşik araç adı
YERLESIK = {"web_ara": "WebSearch", "web_oku": "WebFetch"}

CABALAR = ("low", "medium", "high", "xhigh", "max")

# Claude Code'un kısa adları her zaman o ailenin güncel modelini açar.
MODELLER = (("sonnet", "Sonnet: dengeli (önerilen)"), ("opus", "Opus: en yetenekli, daha yavaş"),
            ("haiku", "Haiku: en hızlı ve ucuz"), ("fable", "Fable: en güçlü (hesabında varsa)"))


@kaydet("claude_cli")
class ClaudeCLI(Saglayici):
    etiket = "Claude aboneliği"
    aciklama = "Claude Pro/Max aboneliğinle, bu bilgisayarda kurulu Claude Code üzerinden. Anahtar gerekmez."
    yetenekler = Yetenekler(akis=True, arac=True, gorsel=False, durumlu=True,
                            yerlesik_araclar=frozenset(YERLESIK))

    def __init__(
        self,
        model: str,
        komut: list[str],
        calisma_klasoru: Path,
        cevap_zaman_asimi: float = 180,
        tur_azami_sure: float = 900,
        azami_baglam: int = 150_000,
        kasa_yolu: Path | None = None,
        python: str = sys.executable,
        caba: str = "",
    ):
        self.model = model
        self.caba = caba if caba in CABALAR else ""  # --effort; boş = modelin varsayılanı
        self.komut = komut
        self.calisma_klasoru = calisma_klasoru
        self.cevap_zaman_asimi = cevap_zaman_asimi
        self.tur_azami_sure = tur_azami_sure
        self.son_yeniden_deneme: dict[str, Any] | None = None  # son api_retry olayı (durum için)
        self.azami_baglam = azami_baglam
        self.kasa_yolu = kasa_yolu  # araçların MCP sunucusu bu kasayı okur
        self.python = python
        self._arac_kumesi: tuple = ((), (), ())  # sürecin başlatıldığı (araçlar, onaylılar, ortam)

        self._surec: asyncio.subprocess.Process | None = None
        self._stderr_gorevi: asyncio.Task | None = None
        self._stderr_son: deque[str] = deque(maxlen=20)
        self._kilit = asyncio.Lock()
        self._sistem: str | None = None   # sürecin başlatıldığı sistem promptu (tohum hariç)
        self._gecmis: list[Mesaj] = []    # sürecin bildiği mesajlar
        self._bekleyen_tohum: list[Mesaj] = []  # yeni sürecin ilk mesajına eklenecek döküm (v0.17.3)
        self._taze_gerek = False
        self.son_limit: dict[str, Any] | None = None
        self.son_kullanim: Kullanim | None = None
        self._onbelleksiz = False
        self._surec_maliyeti = 0.0
        self.gercek_model: str | None = None
        self.yeniden_baslatma_sayisi = 0
        self._dosya_eki = f"{os.getpid()}_{id(self):x}"
        self.ortam_ek: dict[str, str] = {}  # claude sürecine eklenen ortam değişkenleri (API anahtarı bağlantısı)

    @classmethod
    def katalog(cls, ayarlar: "Ayarlar") -> Katalog:
        if shutil.which(ayarlar.al("claude_cli.komut")) is None:
            return Katalog(False, "Claude Code bulunamadı. Kurup bir kez 'claude' yazarak giriş yap.", MODELLER)
        return Katalog(True, "Claude Code kurulu. İlk kullanımdan önce bir kez 'claude' yazıp giriş yapmış olmalısın.",
                       MODELLER)

    @classmethod
    def uyarilar(cls, ayarlar: "Ayarlar", yerler: tuple[str, ...]) -> tuple[str, ...]:
        if not os.environ.get("ANTHROPIC_API_KEY"):
            return ()
        return (f"Claude aboneliği seçili ({', '.join(yerler)}) ama bu bilgisayarda ANTHROPIC_API_KEY tanımlı: Claude "
                "Code abonelik yerine bu anahtarı kullanır ve kullanım API faturana yazılır. Abonelik için değişkeni "
                "kaldırıp Tavren'i yeniden aç.",)

    @classmethod
    def ayarlardan(cls, model: str, ayarlar: "Ayarlar", kasa: "Kasa | None") -> "ClaudeCLI":
        komut_adi = ayarlar.al("claude_cli.komut")
        yol = shutil.which(komut_adi)
        if yol is None:
            raise YapilandirmaHatasi(
                f"Claude Code bulunamadı ({komut_adi!r}). Kur ya da Ayarlar → Modeller'den başka bir bağlantı seç."
            )
        if kasa is not None:
            klasor = kasa.sistem / "claude_cli"
        else:
            import tempfile
            klasor = Path(tempfile.gettempdir()) / "asistan_claude_cli"
        return cls(
            model=model,
            komut=[yol],
            calisma_klasoru=klasor,
            cevap_zaman_asimi=ayarlar.al("claude_cli.cevap_zaman_asimi"),
            tur_azami_sure=ayarlar.al("claude_cli.tur_azami_sure"),
            azami_baglam=ayarlar.al("claude_cli.azami_baglam"),
            kasa_yolu=kasa.kok if kasa is not None else None,
            caba=ayarlar.al("claude_cli.caba").strip().lower(),
        )

    # ------------------------------------------------------------------ yaşam döngüsü
    async def baslat(self, istek: SohbetIstegi | None = None) -> None:
        """Ön ısıtma: süreci beklenen bağlamla şimdiden aç (ilk mesajda bekleme olmasın)."""
        istek = istek or SohbetIstegi("", ())
        async with self._kilit:
            if (not self._canli() or self._sistem != istek.sistem or self._arac_kumesi != self._kume(istek)
                    or not _sonu_esit(self._gecmis, list(istek.mesajlar))):
                await self._surec_baslat(istek.sistem, list(istek.mesajlar), self._kume(istek))

    async def kapat(self) -> None:
        async with self._kilit:
            await self._surec_kapat()
            with contextlib.suppress(OSError):
                (self.calisma_klasoru / f"sistem_promptu_{self._dosya_eki}.md").unlink(missing_ok=True)
                (self.calisma_klasoru / f"mcp_{self._dosya_eki}.json").unlink(missing_ok=True)

    def _canli(self) -> bool:
        return self._surec is not None and self._surec.returncode is None

    def _kume(self, istek: SohbetIstegi) -> tuple:
        """İstekteki araç kümesi; kasa yoksa MCP sunucusu kurulamaz, yalnızca yerleşikler kalır."""
        araclar = tuple(a for a in istek.araclar if self.kasa_yolu is not None or a in YERLESIK)
        onayli = tuple(a for a in istek.onayli_araclar if a in araclar and a in YERLESIK)
        ortam = tuple(istek.arac_ortami) if any(a not in YERLESIK for a in araclar) or onayli else ()
        return araclar, onayli, ortam

    def _arac_argumanlari(self, kume: tuple) -> list[str]:
        araclar, onayli, ortam = kume
        yerlesik = [a for a in araclar if a in YERLESIK]
        mcp = [a for a in araclar if a not in YERLESIK]
        if onayli:
            mcp.append("izin_iste")  # CLI'nın izin sorusu buraya gelir (modele izin verilmez)
        arguman = ["--tools", ",".join(YERLESIK[a] for a in yerlesik), "--strict-mcp-config"]
        if mcp:
            yapilandirma = {"mcpServers": {"asistan": {
                "command": self.python,
                "args": ["-m", "tavren.araclar.mcp_sunucu", "--kasa", str(self.kasa_yolu), "--araclar", ",".join(mcp)],
                "env": dict(ortam),
            }}}
            self.calisma_klasoru.mkdir(parents=True, exist_ok=True)
            dosya = self.calisma_klasoru / f"mcp_{self._dosya_eki}.json"
            dosya.write_text(json.dumps(yapilandirma, ensure_ascii=False), encoding="utf-8")
            arguman += ["--mcp-config", str(dosya)]
        izinli = [f"mcp__asistan__{a}" for a in mcp if a != "izin_iste"] + [YERLESIK[a] for a in yerlesik if a not in onayli]
        if izinli:
            arguman += ["--allowedTools", ",".join(izinli)]
        if onayli:
            arguman += ["--permission-prompt-tool", "mcp__asistan__izin_iste"]
        return arguman

    async def _surec_baslat(self, sistem: str, tohum: list[Mesaj], kume: tuple = ((), (), ()),
                            onbelleksiz: bool = False) -> None:
        """`onbelleksiz`: tek seferlik (bağımsız) iş, ör. hafıza özeti. Önbelleğe yazılan hiç okunmaz ama yazma
        normal girdinin ~2 katı sayılır; Claude Code'un önbelleği kapatılır (ölçüm: maliyet yarıya iner)."""
        await self._surec_kapat()
        self.calisma_klasoru.mkdir(parents=True, exist_ok=True)
        # Örnek başına ayrı dosya: sohbet ve hafıza süreçleri aynı klasörü paylaşır.
        prompt_dosyasi = self.calisma_klasoru / f"sistem_promptu_{self._dosya_eki}.md"
        prompt_dosyasi.write_text(sistem or ".", encoding="utf-8")

        arguman = [
            *self.komut,
            "-p",
            "--input-format", "stream-json",
            "--output-format", "stream-json",
            "--verbose",
            "--include-partial-messages",
            "--model", self.model,
            "--system-prompt-file", str(prompt_dosyasi),
            "--setting-sources", "",       # kullanıcı/proje ayarları, hook'lar yüklenmez
            *self._arac_argumanlari(kume),  # yalnızca izinli yerleşikler + Asistan'nın MCP sunucusu
            "--no-session-persistence",    # arşiv bizde; Claude Code oturum kaydetmesin
            "--disable-slash-commands",
            *(("--effort", self.caba) if self.caba else ()),
        ]
        log.info("Claude süreci başlatılıyor (model=%s, tohum=%d mesaj, araç=%d)", self.model, len(tohum), len(kume[0]))
        try:
            self._surec = await asyncio.create_subprocess_exec(
                *arguman,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=self.calisma_klasoru,  # boş klasör: CLAUDE.md bulunmasın
                limit=_SATIR_SINIRI,
                env={**os.environ, **self.ortam_ek, **({"DISABLE_PROMPT_CACHING": "1"} if onbelleksiz else {})}
                if onbelleksiz or self.ortam_ek else None,
                **platform.pencere_yok(),  # Windows: claude.exe ve MCP sunucusu konsol penceresi açmasın
            )
        except OSError as e:
            raise YapilandirmaHatasi(f"Claude süreci başlatılamadı: {e}") from e
        self._stderr_son.clear()
        self._stderr_gorevi = asyncio.create_task(self._stderr_oku(self._surec))
        self._sistem = sistem
        self._arac_kumesi = kume
        self._onbelleksiz = onbelleksiz
        self._surec_maliyeti = 0.0  # yeni süreç: birikmiş maliyet sıfırdan
        self._gecmis = list(tohum)
        self._bekleyen_tohum = list(tohum)  # ilk kullanıcı mesajıyla birlikte gider
        self._taze_gerek = False
        self.yeniden_baslatma_sayisi += 1

    async def _surec_kapat(self) -> None:
        surec, self._surec = self._surec, None
        if surec is None:
            return
        if surec.returncode is None:
            with contextlib.suppress(Exception):
                surec.stdin.close()
            try:
                await asyncio.wait_for(surec.wait(), timeout=5)
            except asyncio.TimeoutError:
                with contextlib.suppress(ProcessLookupError):
                    surec.kill()
                await surec.wait()
        if self._stderr_gorevi is not None:
            self._stderr_gorevi.cancel()
            self._stderr_gorevi = None

    async def _stderr_oku(self, surec: asyncio.subprocess.Process) -> None:
        with contextlib.suppress(Exception):
            async for satir in surec.stderr:
                metin = satir.decode("utf-8", "replace").rstrip()
                if metin:
                    self._stderr_son.append(metin)
                    log.debug("claude stderr: %s", metin)

    # ------------------------------------------------------------------ sohbet
    async def sohbet(self, istek: SohbetIstegi) -> AsyncIterator[Olay]:
        if not istek.mesajlar or istek.mesajlar[-1].rol != "kullanici":
            raise SaglayiciHatasi("Son mesaj kullanıcı mesajı olmalı.")
        async with self._kilit:
            tamam = False
            try:
                for deneme in (1, 2):
                    metin_uretildi = False
                    try:
                        async for olay in self._tur(istek):
                            if isinstance(olay, (MetinParcasi, AracCagrisi)):
                                metin_uretildi = True  # araç çalıştıysa yeniden denemek onu tekrarlatabilir
                            yield olay
                        tamam = True
                        return
                    except _SurecCoktu:
                        await self._surec_kapat()
                        if metin_uretildi or deneme == 2:
                            raise
                        log.warning("Claude süreci cevap vermeden kapandı, bir kez yeniden deneniyor.")
                    except _SurecTakildi as e:
                        await self._surec_kapat()
                        if e.ilerleme_oldu or metin_uretildi or deneme == 2:
                            raise
                        log.warning("%s Taze süreçle bir kez yeniden deneniyor.", e)
            finally:
                if not tamam:
                    # Tur yarıda kaldı (hata ya da dinleyen vazgeçti): stdout'ta artık satırlar
                    # kalmış olabilir, bir sonraki tura karışmasın diye süreç kapatılır.
                    await self._surec_kapat()

    async def _tur(self, istek: SohbetIstegi) -> AsyncIterator[Olay]:
        onceki = list(istek.mesajlar[:-1])
        yeni = istek.mesajlar[-1]

        # Süreç bu isteği sürdürebilir mi? Sistem aynı ve istenen geçmişin tamamını biliyor olmalı.
        # (Süreç daha eskisini de biliyorsa sorun yok: kayan pencere her turda yeniden başlatmasın.)
        if (
            not self._canli()
            or self._taze_gerek
            or self._sistem != istek.sistem
            or not _sonu_esit(self._gecmis, onceki)
            or (istek.bagimsiz and self._gecmis != onceki)
            or istek.taze
            or self._onbelleksiz != istek.bagimsiz
            or self._arac_kumesi != self._kume(istek)
        ):
            await self._surec_baslat(istek.sistem, onceki, self._kume(istek), onbelleksiz=istek.bagimsiz)

        icerik = _tohumla(self._bekleyen_tohum, yeni.icerik)
        satir = {"type": "user", "message": {"role": "user", "content": icerik}}
        try:
            self._surec.stdin.write((json.dumps(satir) + "\n").encode("utf-8"))
            await self._surec.stdin.drain()
        except (BrokenPipeError, ConnectionResetError) as e:
            raise _SurecCoktu(f"Claude sürecine yazılamadı: {e}") from e
        self._bekleyen_tohum = []  # süreç çökerse yeniden başlatma dökümü yeniden koyar

        parcalar: list[str] = []
        adimlar: list[dict] = []  # her model çağrısı: {"u": usage, "araclar": [...]} (message_start/delta)
        baslangic = son_ilerleme = time.monotonic()
        ilerleme_oldu = False  # metin ya da araç çağrısı geldi mi
        bekleyen: dict[int, list] = {}  # blok sırası -> [araç adı, girdi JSON parçaları]
        calisan: set[str] = set()  # sonucu henüz gelmemiş araç çağrıları
        while True:
            simdi = time.monotonic()
            # Araç çalışırken (uzun komut, onay bekleme) CLI satır yazmaz: yalnızca tur üst süresi işler.
            kalan_ilerleme = float("inf") if calisan else self.cevap_zaman_asimi - (simdi - son_ilerleme)
            kalan_tur = self.tur_azami_sure - (simdi - baslangic)
            try:
                if min(kalan_ilerleme, kalan_tur) <= 0:
                    raise asyncio.TimeoutError
                ham = await asyncio.wait_for(self._surec.stdout.readline(), min(kalan_ilerleme, kalan_tur))
            except asyncio.TimeoutError:
                await self._surec_kapat()
                if kalan_tur <= kalan_ilerleme:
                    mesaj = (f"Claude turu {self.tur_azami_sure:.0f} sn içinde bitmedi; süreç durduruldu "
                             "(claude_cli.tur_azami_sure).")
                else:
                    mesaj = f"Claude {self.cevap_zaman_asimi:.0f} sn cevap vermedi; süreç yeniden başlatılacak."
                    if self.son_yeniden_deneme and self.son_yeniden_deneme.get("_tur_basi") == baslangic:
                        mesaj += f" (Anthropic'e ulaşılamıyordu: {_deneme_ozeti(self.son_yeniden_deneme)})"
                log.warning(mesaj)
                raise _SurecTakildi(mesaj, ilerleme_oldu) from None
            if not ham:
                await asyncio.sleep(0.1)  # stderr görevinin son satırları toplaması için
                ayrinti = " | ".join(self._stderr_son) or "ayrıntı yok"
                raise _SurecCoktu(f"Claude süreci beklenmedik şekilde kapandı ({ayrinti})")
            try:
                o = json.loads(ham)
            except json.JSONDecodeError:
                log.debug("JSON olmayan satır atlandı: %r", ham[:200])
                continue

            tur = o.get("type")
            if tur in _ILERLEME_TURLERI:
                son_ilerleme = time.monotonic()
            if tur == "user":  # araç sonuçları
                icerik_listesi = (o.get("message") or {}).get("content")
                for blok in icerik_listesi if isinstance(icerik_listesi, list) else []:
                    if isinstance(blok, dict) and blok.get("type") == "tool_result":
                        calisan.discard(blok.get("tool_use_id"))
            if tur == "stream_event":
                olay = o.get("event", {})
                if olay.get("type") == "message_start":
                    adimlar.append({"u": dict((olay.get("message") or {}).get("usage") or {}), "araclar": []})
                elif olay.get("type") == "message_delta" and adimlar and olay.get("usage"):
                    adimlar[-1]["u"].update(olay["usage"])  # adımın son sayıları
                elif olay.get("type") == "content_block_start":
                    blok = olay.get("content_block") or {}
                    if blok.get("type") == "tool_use":
                        ad = str(blok.get("name") or "").removeprefix("mcp__asistan__")
                        ilerleme_oldu = True
                        if blok.get("id"):
                            calisan.add(blok["id"])
                        log.info("Araç çağrısı: %s", ad)
                        if adimlar:
                            adimlar[-1]["araclar"].append(ad)
                        bekleyen[olay.get("index", 0)] = [ad, ""]  # girdi parça parça gelir
                    elif blok.get("type") == "text" and parcalar and not parcalar[-1][-1:].isspace():
                        # Araç çağrısından sonra gelen yeni metin bloğu öncekine yapışmasın.
                        parcalar.append("\n\n")
                        yield MetinParcasi("\n\n")
                elif olay.get("type") == "content_block_delta":
                    delta = olay.get("delta", {})
                    if delta.get("type") == "input_json_delta" and olay.get("index", 0) in bekleyen:
                        bekleyen[olay.get("index", 0)][1] += delta.get("partial_json") or ""
                    elif delta.get("type") == "text_delta" and delta.get("text"):
                        ilerleme_oldu = True
                        parcalar.append(delta["text"])
                        yield MetinParcasi(delta["text"])
                elif olay.get("type") == "content_block_stop" and olay.get("index", 0) in bekleyen:
                    ad, girdi = bekleyen.pop(olay.get("index", 0))
                    yield AracCagrisi(ad, _arac_hedefi(girdi))
            elif tur == "system" and o.get("subtype") == "api_retry":
                self.son_yeniden_deneme = {**o, "_tur_basi": baslangic, "_zaman": time.time()}
                log.warning("Claude API'ye ulaşamadı, yeniden deniyor: %s", _deneme_ozeti(o))
            elif tur == "system" and o.get("subtype") == "init":
                self.gercek_model = o.get("model") or self.gercek_model
            elif tur == "rate_limit_event":
                self.son_limit = o.get("rate_limit_info")
            elif tur == "result":
                for ad, girdi in bekleyen.values():  # kapanış olayı gelmeyen çağrı kaybolmasın
                    yield AracCagrisi(ad, _arac_hedefi(girdi))
                metin = "".join(parcalar) or (o.get("result") or "")
                if o.get("is_error"):
                    hata = o.get("result") or o.get("subtype") or "bilinmeyen hata"
                    if (self.son_limit or {}).get("status") == "rejected" or "limit" in str(hata).lower():
                        raise LimitHatasi(f"Claude limiti: {hata}")
                    raise SaglayiciHatasi(f"Claude hata döndürdü: {hata}")
                kullanim = _kullanim(o.get("usage") or {})  # turun toplamı (tüm adımlar)
                adim_listesi = tuple(Adim(_kullanim(a["u"]), tuple(a["araclar"])) for a in adimlar)
                # Bağlam = son model çağrısının gördüğü; toplam, araçlı turda bağlamı olduğundan büyük gösterirdi.
                son = adim_listesi[-1].kullanim if adim_listesi else kullanim
                self.son_kullanim = son
                self._gecmis += [yeni, Mesaj("asistan", metin)]
                if son.baglam > self.azami_baglam:
                    log.info("Bağlam %d token; sonraki mesajda taze süreç.", son.baglam)
                    self._taze_gerek = True
                log.debug("Claude turu %.2f sn", time.monotonic() - baslangic)
                yield Bitti(
                    metin=metin,
                    model=f"{self.ad}:{self.gercek_model or self.model}",
                    kullanim=kullanim,
                    durdurma="uzunluk" if o.get("stop_reason") == "max_tokens" else "bitti",
                    adimlar=adim_listesi,
                    maliyet_usd=self._tur_maliyeti(o.get("total_cost_usd")),
                )
                return

    def _tur_maliyeti(self, toplam: Any) -> float | None:
        """`total_cost_usd` sürecin başından beri birikmiş maliyettir (ölçümle görüldü, v0.10.3): bu turunki farktır."""
        if toplam is None:
            return None
        toplam = float(toplam)
        fark, self._surec_maliyeti = max(0.0, toplam - self._surec_maliyeti), toplam
        return round(fark, 8)

    def durum(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "saglayici": self.ad,
            "model": self.gercek_model or self.model,
            "surec": "açık" if self._canli() else "kapalı",
            "surecteki_mesaj": len(self._gecmis),
            "baslatma_sayisi": self.yeniden_baslatma_sayisi,
        }
        if self.son_kullanim:
            d["baglam_token"] = self.son_kullanim.baglam
        if self.son_yeniden_deneme:
            d["son_api_yeniden_deneme"] = (
                time.strftime("%H:%M:%S", time.localtime(self.son_yeniden_deneme["_zaman"]))
                + " · " + _deneme_ozeti(self.son_yeniden_deneme))
        pencereler = (self.son_limit or {}).get("unifiedWindows") or {}
        for ad, p in pencereler.items():
            if "utilization" in p:
                d[f"limit_{ad}"] = f"%{round(p['utilization'] * 100)}"
        return d


def _deneme_ozeti(o: dict[str, Any]) -> str:
    """`system/api_retry` satırının kısa Türkçe özeti (günlük ve hata mesajı için)."""
    parca = [f"deneme {o.get('attempt', '?')}/{o.get('max_retries', '?')}"]
    if o.get("error_status"):
        parca.append(f"HTTP {o['error_status']}")
    if o.get("error"):
        parca.append(str(o["error"])[:120])
    bekleme = (o.get("no_response") or {}).get("waited_ms")
    if bekleme:
        parca.append(f"{bekleme / 1000:.0f} sn cevapsız bağlantı")
    return ", ".join(parca)


def _sonu_esit(gecmis: list[Mesaj], istenen: list[Mesaj]) -> bool:
    if len(istenen) > len(gecmis):
        return False
    return not istenen or gecmis[-len(istenen):] == istenen


TOHUM_BASLIGI = "# Konuşmanın şimdiye kadarki kısmı"
YENI_MESAJ_BASLIGI = "# Yeni mesaj"


def _tohumla(tohum: list[Mesaj], yeni: str) -> str:
    """Taze sürecin ilk kullanıcı mesajı: önceki mesajların dökümü + asıl yeni mesaj (v0.17.3)."""
    if not tohum:
        return yeni
    satirlar = [
        "[Bu not programdan: senin sürecin yeniden başladı. Aşağıdaki döküm kullanıcının yazdığı bir şey değil.]",
        "",
        TOHUM_BASLIGI,
        "Aşağıdakiler kullanıcıyla aranızdaki tek, kesintisiz konuşmanın son mesajlarıdır. "
        "Program kapatılıp açılmış olabilir; yine de bunlar senin gerçekten yaşadığın ve "
        "hatırladığın konuşmalardır. Sorulursa bunlara dayanarak cevap ver ve kaldığın yerden doğal biçimde sürdür.",
        "",
    ]
    for m in tohum:
        kim = "Kullanıcı" if m.rol == "kullanici" else "Sen"
        satirlar.append(f"**{kim}:** {m.icerik}\n")
    satirlar += [YENI_MESAJ_BASLIGI, "Kullanıcının şimdi yazdığı (buna cevap ver):", "", yeni]
    return "\n".join(satirlar)


def _arac_hedefi(girdi_json: str) -> str:
    """Araç girdisinden "neyi?" sorusunun kısa cevabı (dosya yolu, skill adı, arama metni...)."""
    try:
        g = json.loads(girdi_json or "{}")
    except json.JSONDecodeError:
        return ""
    if not isinstance(g, dict):
        return ""
    toplu = g.get("toplu")
    if isinstance(toplu, list) and toplu:
        return f"{len(toplu)} işlem"
    parcalar = []
    for anahtar in ("yol", "ad", "metin", "query", "url", "ders", "konu", "bolum", "sayfalar", "baslangic", "sayfa", "komut", "arac"):
        deger = g.get(anahtar)
        if isinstance(deger, (str, int)) and str(deger).strip():
            tek = " ".join(str(deger).split())
            if anahtar in ("baslangic", "sayfa", "sayfalar", "bolum"):
                tek = f"{anahtar} {tek}"
            parcalar.append(tek if len(tek) <= 60 else "…" + tek[-59:] if anahtar in ("yol", "url") else tek[:59] + "…")
        if len(parcalar) == 2:
            break
    if not parcalar and "ad" not in g:
        return ""
    return " · ".join(parcalar)


def _kullanim(u: dict[str, Any]) -> Kullanim:
    return Kullanim(
        girdi=int(u.get("input_tokens") or 0),
        cikti=int(u.get("output_tokens") or 0),
        onbellek_okuma=int(u.get("cache_read_input_tokens") or 0),
        onbellek_yazma=int(u.get("cache_creation_input_tokens") or 0),
        dusunme=int((u.get("output_tokens_details") or {}).get("thinking_tokens") or 0),
    )
