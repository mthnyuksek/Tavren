"""Ajanlar modu: dış kodlama ajanlarını (Claude Code, Codex, Gemini CLI, opencode) arka planda çalıştırır, akışını saklar, bitince ya da
hata verince asistanı uyandırır.

Yeni ajan eklemek: `Saglayici` alt sınıfı yaz (ön ek, program, argümanlar, akış satırını ortak olaylara çevirme) ve
SAGLAYICILAR'a ekle. Görev her zaman stdin'den verilir (kabuk tırnaklaması yok).

Her iş: <kasa>/Sistem/Mod_Verisi/ajanlar/isler/<kod>/ {is.json, gorev.txt, akis.jsonl, hata.txt}. Süreç asistandan
bağımsızdır: kasa yeniden başlasa da sürer; bitiş akıştaki sonuç satırından ya da sürecin yok olmasından anlaşılır.

İş kodu = ajanın ön eki + sayı (C52, O20); sayaç ajan başınadır. is.json'da `no` yalnızca sayıdır, kod `ajan` ile `no`dan
türetilir. Ön eksiz dönemin işleri (klasör adı yalnızca sayı) bu yüzden olduğu gibi okunur: 219 + claude = C219.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from tavren.araclar.kayit import TOPLU, AracBaglami, AracHatasi, AracTanimi

IZINLER = ("plan", "duzenle", "otomatik")
EFORLAR = ("low", "medium", "high", "xhigh", "max")
AZAMI_OLAY = 80
AZAMI_LISTE = 100  # sekmede görünen iş
BOSTA = ("bitti", "hata", "durduruldu")
# Sonuç satırından sonra süreç yaşıyorsa ajan arka plan işini bekliyordur; akış bu kadar susarsa yine de bitmiş say.
SESSIZLIK_TAVANI = 15 * 60


class Saglayici:
    ad = ""
    onek = ""  # iş kodunun harfi; ajanlar arasında tek olmalı
    baslik = ""
    renk = ""
    program = ""
    eforlar = EFORLAR
    model_zorunlu = False
    sessizlik_tavani = SESSIZLIK_TAVANI
    bitince_kapat = False

    def ortam(self, is_: dict) -> dict:
        """Sürece eklenecek ortam değişkenleri."""
        return {}

    def model_denetle(self, model: str) -> None:
        """Uygun değilse AracHatasi."""

    def girdi(self, gorev: str) -> str:
        """Programın stdin'ine verilecek metin."""
        return gorev

    def gizlilik(self, model: str) -> str:
        """Onay sorusunda görünecek kısa veri uyarısı (yoksa boş)."""
        return ""

    def uyari(self, hata_metni: str) -> str:
        """Çalışan işin hata çıktısından kullanıcıya gösterilecek kısa uyarı (yoksa boş)."""
        return ""

    def komut(self, is_: dict) -> list[str]:
        raise NotImplementedError

    def olaylar(self, satir: dict) -> list[dict]:
        """Akıştaki bir JSON satırı -> [{tur: yazi|arac|hata|sonuc|oturum|arkaplan|adim|red, ...}]. `sonuc` metni boşsa
        son yazı (başarısızsa son `hata`), maliyeti yoksa `adim` maliyetlerinin toplamı sonuç sayılır. `hata` işi
        bitirmez. `parca` işaretli ardışık yazılar birleşir; aynı `kimlik`li araç bir kez sayılır. Tanınmayan satır: []."""
        raise NotImplementedError


def _npm_programi(ad: str, paket: str, kaliplar: tuple[str, ...]) -> Path:
    """PATH'teki program. Windows'ta npm'in .cmd dosyası cmd.exe'den geçer (argüman kaçışı güvensiz); onun yerine
    paketin içindeki asıl dosya bulunur (`kaliplar`: node_modules altına göre, sırayla denenir)."""
    bulunan = shutil.which(ad)
    if not bulunan:
        raise AracHatasi(f"{ad} kurulu değil ({ad} komutu PATH'te yok). Kurulum: npm install -g {paket}")
    yol = Path(bulunan)
    if sys.platform != "win32" or yol.suffix.lower() == ".exe":
        return yol
    for kalip in kaliplar:
        for aday in sorted((yol.parent / "node_modules").glob(kalip)):
            if aday.is_file():
                return aday
    raise AracHatasi(f"{ad} kurulumu eksik: {yol.name} var, asıl program yok. Yeniden kur: npm install -g {paket}")


def _arac_metni(ad, girdi) -> str:
    g = girdi if isinstance(girdi, dict) else {}
    hedef = next((str(g[a]) for a in ("file_path", "filePath", "command", "pattern", "path", "dir_path",
                                      "url", "query", "description") if g.get(a)), "")
    return f"{ad}: {' '.join(hedef.split())[:160]}"


class ClaudeCode(Saglayici):
    ad = "claude"
    onek = "C"
    baslik = "Claude Code"
    renk = "#d97757"
    program = "claude"
    KIP = {"plan": "plan", "duzenle": "acceptEdits", "otomatik": "auto"}

    def komut(self, is_):
        yol = shutil.which(self.program) or str(Path.home() / ".local" / "bin" / "claude.exe")
        if not Path(yol).is_file():
            raise AracHatasi("claude kurulu değil (claude komutu PATH'te yok).")
        k = [yol, "-p", "--output-format", "stream-json", "--verbose", "--permission-mode", self.KIP[is_["izin"]]]
        if is_.get("model"):
            k += ["--model", is_["model"]]
        if is_.get("efor"):
            k += ["--effort", is_["efor"]]
        if is_.get("oturum_devam"):
            k += ["--resume", is_["oturum_devam"]]
        return k

    def olaylar(self, s):
        tur = s.get("type")
        if tur == "system" and s.get("subtype") == "init":
            return [{"tur": "oturum", "oturum": s.get("session_id"), "model": s.get("model")}]
        if tur == "system" and s.get("subtype") == "background_tasks_changed":
            return [{"tur": "arkaplan", "sayi": len(s.get("tasks") or [])}]
        if tur == "assistant":
            sonuc = []
            for p in (s.get("message") or {}).get("content") or []:
                if p.get("type") == "text" and p.get("text", "").strip():
                    sonuc.append({"tur": "yazi", "metin": p["text"].strip()})
                elif p.get("type") == "tool_use":
                    sonuc.append({"tur": "arac", "metin": _arac_metni(p.get("name"), p.get("input"))})
            return sonuc
        if tur == "result":
            reddedilen = [str(r.get("tool_name")) for r in s.get("permission_denials") or []]
            return [{"tur": "sonuc", "hata": bool(s.get("is_error")) or s.get("subtype") != "success",
                     "metin": str(s.get("result") or s.get("subtype") or ""), "maliyet": s.get("total_cost_usd"),
                     "oturum": s.get("session_id"), "reddedilen": reddedilen}]
        return []


def _ucretsiz(model: str) -> bool:
    return model.endswith(("-free", ":free"))


class OpenCode(Saglayici):
    """`opencode run` (1.19.6 ile denendi). Claude Code'dan farkları:
    - Kendi risk denetimi yok ve varsayılanı komut çalıştırmak: plan/duzenle kipinde yalnızca sayılan araçlar açılır.
      Projedeki opencode.json bu izinleri gevşetebildiği için o iki kipte okunmaz.
    - Çalışma klasörünü süreçten değil PWD değişkeninden alır: --dir ve PWD açıkça verilir.
    - Sonuç satırı yok: araç çağrısıyla bitmeyen son adım sonuçtur.
    - Model boşken kendisi seçer (ücretli olabilir): model zorunlu."""
    ad = "opencode"
    onek = "O"
    baslik = "opencode"
    renk = "#a855f7"
    program = "opencode"
    model_zorunlu = True
    sessizlik_tavani = 60  # arka plan işi yok; süreç bazen iş bitince kapanmıyor
    bitince_kapat = True
    MODEL = re.compile(r"[a-z0-9][a-z0-9._-]*/[A-Za-z0-9@][A-Za-z0-9._:/@-]*")
    OKUMA = {"*": "allow", "*.env": "deny", "*.env.*": "deny", "*.env.example": "allow"}
    PLAN = {"*": "deny", "read": OKUMA, "glob": "allow", "grep": "allow", "list": "allow", "webfetch": "allow",
            "todowrite": "allow"}
    IZIN = {"plan": PLAN, "duzenle": {**PLAN, "edit": "allow"},
            "otomatik": {"read": OKUMA, "external_directory": "deny"}}
    RED = ("rejected permission", "specified a rule which prevents", "unavailable tool")

    def yol(self) -> list[str]:
        return [str(_npm_programi(self.program, "opencode-ai", (
            "opencode-ai/bin/opencode.exe", "opencode-ai/node_modules/opencode-windows-*/bin/opencode.exe")))]

    def gizlilik(self, model):
        return "ücretsiz: gönderilenler saklanabilir" if _ucretsiz(model) else ""

    def _ucretsizler(self) -> list[str]:
        try:
            r = subprocess.run([*self.yol(), "models", "opencode"], capture_output=True, timeout=30, env=_ortam(),
                               stdin=subprocess.DEVNULL, creationflags=0x08000000 if sys.platform == "win32" else 0)
        except (OSError, subprocess.TimeoutExpired):
            return []
        return [m for m in r.stdout.decode("utf-8", "replace").split() if self.MODEL.fullmatch(m) and _ucretsiz(m)]

    def model_denetle(self, model):
        if not model:
            liste = ", ".join(self._ucretsizler()) or "liste alınamadı, `opencode models opencode` ile bakılabilir"
            raise AracHatasi(f"opencode için model zorunlu (sağlayıcı/model). Şu anki ücretsizler: {liste}")
        if not self.MODEL.fullmatch(model):
            raise AracHatasi("opencode modeli sağlayıcı/model biçiminde olmalı.")

    def ortam(self, is_):
        ek = {"PWD": is_["klasor"], "OPENCODE_PERMISSION": json.dumps(self.IZIN[is_["izin"]]),
              "OPENCODE_DISABLE_AUTOUPDATE": "1"}
        if is_["izin"] != "otomatik":
            ek["OPENCODE_DISABLE_PROJECT_CONFIG"] = "1"
        return ek

    def komut(self, is_):
        # --title: oturum adı için ayrıca model çağrılmasın. Günlük: model hataları hata.txt'ye düşsün (bkz. uyari).
        k = [*self.yol(), "run", "--format", "json", "--title", f"Ajan {_kod(is_)}", "--dir", is_["klasor"],
             "--print-logs", "--log-level", "ERROR", "--model", is_["model"],
             "--agent", "plan" if is_["izin"] == "plan" else "build"]
        if is_["izin"] == "otomatik":
            k.append("--auto")
        if is_.get("efor"):
            k += ["--variant", is_["efor"]]
        if is_.get("oturum_devam"):
            k += ["--session", is_["oturum_devam"]]
        return k

    def olaylar(self, s):
        tur, p = s.get("type"), s.get("part") or {}
        if tur == "step_start":
            return [{"tur": "oturum", "oturum": s.get("sessionID")}]
        if tur == "text" and str(p.get("text") or "").strip():
            return [{"tur": "yazi", "metin": p["text"].strip()}]
        if tur == "tool_use":
            durum = p.get("state") or {}
            sonuc = [{"tur": "arac", "metin": _arac_metni(p.get("tool"), durum.get("input"))}]
            if durum.get("status") == "error" and any(r in str(durum.get("error")) for r in self.RED):
                sonuc.append({"tur": "red", "metin": str(p.get("tool"))})
            return sonuc
        if tur == "step_finish":
            adim = {"tur": "adim", "maliyet": p.get("cost") or 0}
            neden = p.get("reason")
            if neden == "tool-calls":
                return [adim]
            hata = neden in ("length", "error", "content-filter")
            return [adim, {"tur": "sonuc", "hata": hata, "metin": f"Cevap yarım kaldı ({neden})." if hata else ""}]
        if tur == "error":
            h = s.get("error") or {}
            metin = str((h.get("data") or {}).get("message") or h.get("name") or "bilinmeyen hata")
            if h.get("name") == "UnknownError":
                metin += " (Model adı yanlış ya da artık sunulmuyor olabilir.)"
            return [{"tur": "sonuc", "hata": True, "metin": f"opencode hatası: {metin}"}]
        return []

    def uyari(self, hata_metni):
        # Sınır (429) ve sunucu hatalarında opencode akışa bir şey yazmadan süresiz yeniden dener.
        bulunan = re.findall(r'message="stream error".*?error\.error="([^"]*)"', hata_metni)
        return f"Model hata veriyor, opencode yeniden deniyor: {bulunan[-1][:200]}" if bulunan else ""


MODEL_ADI = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]*")


def _model_adi_denetle(model: str) -> None:
    if model and not MODEL_ADI.fullmatch(model):
        raise AracHatasi("Geçersiz model adı.")


class Codex(Saglayici):
    """`codex exec --json` (0.166.0'ın --help çıktısına göre). Claude Code'dan farkları:
    - İzin kipi yok, sandbox var: duzenle'de komut da çalışır, ama yalnızca klasöre yazabilir ve soru soramaz.
      otomatik: sandbox dışına çıkma isteklerini Codex'in kendi denetimi (--approve-for-me) değerlendirir.
    - `exec resume` --sandbox almaz: bayraklar resume'dan önce, sandbox ayrıca -c ile verilir.
    - Maliyet yazmaz."""
    ad = "codex"
    onek = "X"
    baslik = "Codex"
    renk = "#10a37f"
    program = "codex"
    sessizlik_tavani = 60
    bitince_kapat = True
    SANDBOX = {"plan": "read-only", "duzenle": "workspace-write"}

    def yol(self) -> list[str]:
        ic = "@openai/codex-win32-*/vendor/*/bin/codex.exe"
        return [str(_npm_programi(self.program, "@openai/codex", (f"@openai/codex/node_modules/{ic}", ic)))]

    def gizlilik(self, model):
        return "içerik OpenAI'a gider, hesap ayarına göre eğitimde kullanılabilir"

    def model_denetle(self, model):
        _model_adi_denetle(model)

    def komut(self, is_):
        k = [*self.yol(), "exec", "--json", "--skip-git-repo-check", "--cd", is_["klasor"]]
        sandbox = self.SANDBOX.get(is_["izin"])
        k += ["--sandbox", sandbox] if sandbox else ["--approve-for-me"]
        if is_.get("model"):
            k += ["--model", is_["model"]]
        if is_.get("efor"):
            k += ["-c", f'model_reasoning_effort="{is_["efor"]}"']
        if is_.get("oturum_devam"):
            k += ["resume", "-c", f'sandbox_mode="{sandbox or "workspace-write"}"', is_["oturum_devam"]]
        return [*k, "-"]  # görev stdin'den

    def olaylar(self, s):
        tur = s.get("type")
        if tur == "thread.started":
            return [{"tur": "oturum", "oturum": s.get("thread_id")}]
        if tur in ("item.started", "item.completed"):
            return self._oge(s.get("item") or {}, tur == "item.completed")
        if tur == "turn.completed":
            return [{"tur": "sonuc", "hata": False, "metin": ""}]
        if tur == "turn.failed":
            return [{"tur": "sonuc", "hata": True, "metin": str((s.get("error") or {}).get("message") or "")}]
        if tur == "error":  # "Reconnecting..." gibi geçiciler de böyle gelir; işi turn.failed bitirir
            return [{"tur": "hata", "metin": str(s.get("message") or "bilinmeyen hata")}]
        return []

    @staticmethod
    def _oge(o: dict, bitti: bool) -> list[dict]:
        tur, metin = o.get("type"), str(o.get("text") or "").strip()
        if tur == "agent_message":
            return [{"tur": "yazi", "metin": metin}] if bitti and metin else []
        if tur == "error":
            return [{"tur": "hata", "metin": str(o.get("message") or "bilinmeyen hata")}] if bitti else []
        if tur == "command_execution":
            ad, girdi = "komut", {"command": o.get("command")}
        elif tur == "file_change":
            ad, girdi = "dosya", {"path": ", ".join(str(d.get("path")) for d in o.get("changes") or [])}
        elif tur == "mcp_tool_call":
            ad, girdi = f"{o.get('server')}.{o.get('tool')}", o.get("arguments")
        elif tur == "web_search":
            if not bitti:
                return []  # arama metni bitince belli olur
            ad, girdi = "web_search", {"query": o.get("query")}
        elif tur == "collab_tool_call":
            ad, girdi = str(o.get("tool")), {"description": o.get("prompt")}
        else:
            return []
        sonuc = [{"tur": "arac", "metin": _arac_metni(ad, girdi), "kimlik": o.get("id")}]
        if bitti and o.get("status") == "declined":
            sonuc.append({"tur": "red", "metin": ad})
        return sonuc


class GeminiCli(Saglayici):
    """`gemini --output-format stream-json` (0.66.0'ın --help çıktısı ve paketteki kodu). Claude Code'dan farkları:
    - Efor bayrağı yok; efor verilirse hata.
    - Güvenilmeyen klasörde izin kipi sessizce "default"a düşer ya da program açılmaz: --skip-trust şart. Bu, projedeki
      .gemini ayarlarının da okunması demektir.
    - otomatik = yolo: hiçbir denetim yok, her komutu çalıştırır.
    - Görevdeki "@yol" dosya ekleme, baştaki "/" komut sayılır: girdi() ikisini de etkisizleştirir."""
    ad = "gemini"
    onek = "G"
    baslik = "Gemini CLI"
    renk = "#4285f4"
    program = "gemini"
    eforlar = ()
    sessizlik_tavani = 60
    bitince_kapat = True
    KIP = {"plan": "plan", "duzenle": "auto_edit", "otomatik": "yolo"}

    def yol(self) -> list[str]:
        betik = _npm_programi(self.program, "@google/gemini-cli", (
            "@google/gemini-cli/bundle/gemini.js", "@google/gemini-cli/dist/index.js"))
        if betik.suffix != ".js":
            return [str(betik)]
        node = shutil.which("node")
        if not node:
            raise AracHatasi("node kurulu değil; gemini onunla çalışır.")
        return [node, str(betik)]

    def gizlilik(self, model):
        return "ücretsiz anahtarda içerik eğitimde kullanılabilir"

    def model_denetle(self, model):
        _model_adi_denetle(model)

    def girdi(self, gorev):
        kacisli = re.sub(r"(?<!\\)@", r"\\@", gorev)
        not_ = r" (metindeki \@, @ demektir)" if kacisli != gorev else ""
        return f"Görev{not_}:\n{kacisli}"

    def komut(self, is_):
        k = [*self.yol(), "--output-format", "stream-json", "--approval-mode", self.KIP[is_["izin"]], "--skip-trust"]
        if is_.get("model"):
            k += ["--model", is_["model"]]
        if is_.get("oturum_devam"):
            k += ["--resume", is_["oturum_devam"]]
        return k

    def olaylar(self, s):
        tur = s.get("type")
        if tur == "init":
            return [{"tur": "oturum", "oturum": s.get("session_id"), "model": s.get("model")}]
        if tur == "message" and s.get("role") == "assistant" and s.get("content"):
            return [{"tur": "yazi", "metin": str(s["content"]), "parca": bool(s.get("delta"))}]
        if tur == "tool_use":
            return [{"tur": "arac", "metin": _arac_metni(s.get("tool_name"), s.get("parameters")),
                     "kimlik": s.get("tool_id")}]
        if tur == "tool_result" and s.get("status") == "error":
            h = s.get("error") or {}
            if "policy" in str(h.get("type")).lower() or "denied by policy" in str(h.get("message")).lower():
                return [{"tur": "red", "kimlik": s.get("tool_id"), "metin": ""}]
        if tur == "error":
            return [{"tur": "hata", "metin": str(s.get("message") or "bilinmeyen hata")}]
        if tur == "result":
            return [{"tur": "sonuc", "hata": s.get("status") != "success",
                     "metin": str((s.get("error") or {}).get("message") or "")}]
        return []

    def uyari(self, hata_metni):
        bulunan = re.findall(r"Attempt \d+ failed[^\n]*", hata_metni)
        return f"Model hata veriyor, gemini yeniden deniyor: {bulunan[-1][:200]}" if bulunan else ""


SAGLAYICILAR = {s.ad: s for s in (ClaudeCode(), Codex(), GeminiCli(), OpenCode())}
ONEKLER = {s.onek: s.ad for s in SAGLAYICILAR.values()}


# --- iş kodu
def _kod(is_: dict) -> str:
    return f"{SAGLAYICILAR[is_['ajan']].onek}{is_['no']}"


def _kod_coz(deger) -> tuple[str | None, int]:
    """"C52", "#c52", 52 ya da "52" -> (ajan ya da None, sayı)."""
    m = re.fullmatch(r"#?([A-Za-z]?)([0-9]+)", str(deger).strip())
    if not m or (m[1] and m[1].upper() not in ONEKLER):
        onekler = ", ".join(f"{o}={a}" for o, a in ONEKLER.items())
        raise AracHatasi(f"Geçersiz iş numarası: {deger}. Biçim: harf + sayı, ör. C52 ({onekler}).")
    return ONEKLER.get(m[1].upper()), int(m[2])


# --- depolama
def _kok(b: AracBaglami) -> Path:
    k = b.veri_klasoru() / "isler"
    k.mkdir(exist_ok=True)
    return k


def _kaydet(klasor: Path, is_: dict) -> None:
    gecici = klasor / "is.json.tmp"
    gecici.write_text(json.dumps(is_, ensure_ascii=False), encoding="utf-8")
    os.replace(gecici, klasor / "is.json")


def _isler(b: AracBaglami) -> list[tuple[Path, dict]]:
    """Okunabilen işler, eskiden yeniye."""
    sonuc = []
    for k in _kok(b).iterdir():
        try:
            i = json.loads((k / "is.json").read_text(encoding="utf-8"))
            i["no"] = int(i["no"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if i.get("ajan") in SAGLAYICILAR:
            sonuc.append((k, i))
    return sorted(sonuc, key=lambda x: (x[1].get("basladi") or "", x[1]["no"]))


def _bul(b: AracBaglami, no) -> tuple[Path, dict]:
    ajan, sayi = _kod_coz(no)
    uyan = [(k, i) for k, i in _isler(b) if i["no"] == sayi and ajan in (None, i["ajan"])]
    if not uyan:
        raise AracHatasi(f"{str(no).strip().lstrip('#').upper()} numaralı ajan işi yok.")
    if len(uyan) > 1:
        raise AracHatasi(f"{sayi} birden fazla işin numarası: {', '.join(_kod(i) for _, i in uyan)}. Harfiyle yaz.")
    return uyan[0]


def _yeni_klasor(b: AracBaglami, ajan: str) -> tuple[int, Path]:
    """Ajanın sıradaki numarası ve o işin klasörü."""
    onek, isler = SAGLAYICILAR[ajan].onek, _isler(b)
    okunan = {k.name for k, _ in isler}
    dolu = [i["no"] for _, i in isler if i["ajan"] == ajan]
    for k in _kok(b).iterdir():  # is.json'u okunamayan iş de numarasını tutar; ön eksizse ajanı bilinmez
        if k.name not in okunan and (m := re.fullmatch(rf"{onek}?([0-9]+)", k.name)):
            dolu.append(int(m[1]))
    no = max(dolu, default=0)
    while True:
        no += 1
        klasor = _kok(b) / f"{onek}{no}"
        try:
            klasor.mkdir()
            return no, klasor
        except FileExistsError:  # aynı anda başlayan başka iş aldı
            continue


# --- süreç
def _calisiyor(pid: int, baslama: int | None) -> bool:
    """pid yaşıyor mu. Windows'ta sürecin başlama zamanı da karşılaştırılır (pid yeniden kullanılabilir)."""
    if sys.platform != "win32":
        try:
            if os.waitpid(pid, os.WNOHANG)[0] == pid:
                return False
        except OSError:
            pass
        try:
            os.kill(pid, 0)
        except OSError:
            return False
        return True
    simdiki = _baslama_zamani(pid)
    return simdiki is not None and (baslama is None or simdiki == baslama)


def _baslama_zamani(pid: int) -> int | None:
    """Windows: yaşayan sürecin oluşturulma zamanı; süreç yoksa/bitmişse None."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = wintypes.HANDLE
    k.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    k.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    k.GetProcessTimes.argtypes = (wintypes.HANDLE,) + (ctypes.POINTER(wintypes.FILETIME),) * 4
    k.CloseHandle.argtypes = (wintypes.HANDLE,)
    h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return None
    try:
        kod = wintypes.DWORD()
        if not k.GetExitCodeProcess(h, ctypes.byref(kod)) or kod.value != 259:  # STILL_ACTIVE
            return None
        z = [wintypes.FILETIME() for _ in range(4)]
        if not k.GetProcessTimes(h, *(ctypes.byref(x) for x in z)):
            return None
        return (z[0].dwHighDateTime << 32) | z[0].dwLowDateTime
    finally:
        k.CloseHandle(h)


def _ortam() -> dict:
    """Asistanın kendi Claude oturumuna ait değişkenler alt ajana geçmesin (giriş bilgisi değişkenleri kalır)."""
    at = ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_SSE_PORT", "CLAUDE_CODE_SESSION_ID", "CLAUDE_EFFORT",
          "CLAUDE_CODE_EXECPATH", "CLAUDE_AGENT_SDK_VERSION", "DISABLE_PROMPT_CACHING")
    return {a: d for a, d in os.environ.items() if a.upper() not in at}


def _surec_ac(komut: list[str], klasor: str, is_klasoru: Path, ortam: dict | None = None) -> int:
    with open(is_klasoru / "gorev.txt", "rb") as girdi, open(is_klasoru / "akis.jsonl", "wb") as cikti, \
            open(is_klasoru / "hata.txt", "wb") as hata:
        ortak = dict(stdin=girdi, stdout=cikti, stderr=hata, cwd=klasor, env={**_ortam(), **(ortam or {})})
        if sys.platform != "win32":
            return subprocess.Popen(komut, start_new_session=True, **ortak).pid
        bayrak = 0x08000000 | 0x00000200  # penceresiz + ayrı süreç grubu
        try:  # asistanın iş nesnesinden ayrıl: kasa yeniden başlasa da ajan sürsün
            return subprocess.Popen(komut, creationflags=bayrak | 0x01000000, **ortak).pid
        except OSError:
            return subprocess.Popen(komut, creationflags=bayrak, **ortak).pid


# --- akış
def _akis(klasor: Path, saglayici: Saglayici) -> list[dict]:
    olaylar = []
    try:
        with open(klasor / "akis.jsonl", encoding="utf-8", errors="replace") as f:
            for satir in f:
                try:
                    veri = json.loads(satir)
                except ValueError:
                    continue  # henüz tamamlanmamış son satır
                if not isinstance(veri, dict):
                    continue
                try:
                    olaylar += saglayici.olaylar(veri)
                except (AttributeError, KeyError, TypeError, ValueError):
                    continue  # CLI'nin yeni sürümünde biçimi değişmiş satır
    except OSError:
        pass
    return _birlestir(olaylar)


def _birlestir(olaylar: list[dict]) -> list[dict]:
    """Parça parça gelen yazıyı tek olay yapar, aynı aracın başlama ve bitme satırını bire indirir."""
    sonuc, araclar = [], {}
    for o in olaylar:
        kimlik = str(o.get("kimlik") or "")
        if o["tur"] == "arac" and kimlik:
            if kimlik in araclar:
                continue
            araclar[kimlik] = o["metin"].split(":")[0]
        if o["tur"] == "red" and not o["metin"]:
            o = {**o, "metin": araclar.get(kimlik, "bilinmeyen araç")}
        if o["tur"] == "yazi" and o.get("parca") and sonuc and sonuc[-1].get("parca"):
            sonuc[-1] = {**sonuc[-1], "metin": sonuc[-1]["metin"] + o["metin"]}
            continue
        sonuc.append(o)
    return [o for o in sonuc if o["tur"] != "yazi" or o["metin"].strip()]


def _sessizlik(klasor: Path) -> float:
    try:
        return time.time() - (klasor / "akis.jsonl").stat().st_mtime
    except OSError:
        return float("inf")


def _uyari(klasor: Path, is_: dict) -> str:
    if is_["durum"] != "calisiyor":
        return ""
    try:
        son = (klasor / "hata.txt").stat().st_mtime
        if son < (klasor / "akis.jsonl").stat().st_mtime:
            return ""  # hatadan sonra ilerleme var
        metin = (klasor / "hata.txt").read_text(encoding="utf-8", errors="replace")[-20_000:]
    except OSError:
        return ""
    return SAGLAYICILAR[is_["ajan"]].uyari(metin)


def _oldur(is_: dict) -> None:
    if sys.platform == "win32":
        r = subprocess.run(["taskkill", "/PID", str(is_["pid"]), "/T", "/F"], capture_output=True, timeout=30,
                           creationflags=0x08000000)
        if r.returncode and _calisiyor(is_["pid"], is_.get("baslama")):
            raise AracHatasi("Süreç durdurulamadı.")
    else:
        import signal
        os.killpg(is_["pid"], signal.SIGTERM)


def _tazele(klasor: Path, is_: dict) -> list[dict]:
    """Akışa ve sürece bakıp işin durumunu günceller; olayları döndürür."""
    saglayici = SAGLAYICILAR[is_["ajan"]]
    # Önce süreç, sonra akış: süreç arada biterse sonuç satırı kaçıp 'hata' sanılmasın.
    yasiyor = is_["durum"] == "calisiyor" and _calisiyor(is_["pid"], is_.get("baslama"))
    olaylar = _akis(klasor, saglayici)
    for o in olaylar:
        if o.get("oturum") and isinstance(o["oturum"], str):
            is_["oturum"] = o["oturum"]
    if is_["durum"] != "calisiyor":
        return olaylar
    sonuc = next((o for o in reversed(olaylar) if o["tur"] == "sonuc"), None)
    if sonuc and yasiyor and _sessizlik(klasor) < saglayici.sessizlik_tavani:
        return olaylar  # ara sonuç: süreç kapanınca son sonuç satırı geçerli
    if sonuc:
        if yasiyor and saglayici.bitince_kapat:
            try:
                _oldur(is_)
            except (AracHatasi, OSError, subprocess.TimeoutExpired):
                pass  # iş yine de bitti
        son = {o["tur"]: o["metin"] for o in olaylar if o["tur"] in ("yazi", "hata")}
        metin = sonuc["metin"] or (sonuc["hata"] and son.get("hata")) or son.get("yazi", "").strip()
        if sonuc["hata"] and not metin:
            metin = "Ajan hata verdi, nedenini yazmadı."
        maliyet = sonuc.get("maliyet")
        if maliyet is None:
            maliyet = sum(o["maliyet"] for o in olaylar if o["tur"] == "adim") or None
        red = sonuc.get("reddedilen") or list(dict.fromkeys(o["metin"] for o in olaylar if o["tur"] == "red"))
        is_.update(durum="hata" if sonuc["hata"] else "bitti", sonuc=metin, maliyet=maliyet, reddedilen=red)
        acik = next((o["sayi"] for o in reversed(olaylar) if o["tur"] == "arkaplan"), 0)
        if acik:
            is_["sonuc"] += f"\n\nUYARI: {acik} arka plan işi bitmeden oturum kapandı ya da sustu; iş yarım kalmış olabilir."
    elif not yasiyor:
        try:
            neden = (klasor / "hata.txt").read_text(encoding="utf-8", errors="replace").strip()[-1500:]
        except OSError:
            neden = ""
        neden = neden or next((o["metin"] for o in reversed(olaylar) if o["tur"] == "hata"), "")
        is_.update(durum="hata", sonuc=neden or "Süreç sonuç vermeden kapandı.")
    else:
        return olaylar
    is_["bitis"] = datetime.now().isoformat(timespec="seconds")
    _kaydet(klasor, is_)
    return olaylar


# --- araçlar
def _baslat(b: AracBaglami, g: dict) -> str:
    gorev = str(g.get("gorev") or "").strip()
    if not gorev:
        raise AracHatasi("gorev boş olamaz.")
    onceki = None
    if g.get("devam") not in (None, "", 0):
        k, onceki = _bul(b, g["devam"])
    ajan = str(g.get("ajan") or (onceki or {}).get("ajan") or "claude")
    if ajan not in SAGLAYICILAR:
        raise AracHatasi(f"Bilinmeyen ajan: {ajan}. Kullanılabilenler: {', '.join(SAGLAYICILAR)}")
    izin = str(g.get("izin") or "duzenle")
    if izin not in IZINLER:
        raise AracHatasi(f"izin: {', '.join(IZINLER)}")
    efor = str(g.get("efor") or "")
    if efor and efor not in EFORLAR:
        raise AracHatasi(f"efor: {', '.join(EFORLAR)}")
    if efor and efor not in SAGLAYICILAR[ajan].eforlar:
        raise AracHatasi(f"{ajan} efor seçimini desteklemiyor; efor vermeden başlat.")
    model = str(g.get("model") or "").strip()
    if model.startswith("-"):
        raise AracHatasi("Geçersiz model adı.")
    if onceki:
        if onceki["ajan"] != ajan:
            raise AracHatasi(f"{_kod(onceki)} {onceki['ajan']} işi; {ajan} ile sürdürülemez.")
        _tazele(k, onceki)
        if onceki["durum"] == "calisiyor":
            raise AracHatasi(f"İş {_kod(onceki)} hâlâ çalışıyor.")
        if not onceki.get("oturum"):
            raise AracHatasi("Bu işin sürdürülecek oturumu yok.")
    if SAGLAYICILAR[ajan].model_zorunlu and onceki and not model:
        model = onceki.get("model") or ""
    SAGLAYICILAR[ajan].model_denetle(model)
    klasor = str(g.get("klasor") or (onceki or {}).get("klasor") or "")
    if not klasor or not Path(klasor).is_absolute() or not Path(klasor).is_dir():
        raise AracHatasi("klasor: var olan bir klasörün tam yolu olmalı.")
    if onceki and Path(klasor) != Path(onceki["klasor"]):
        raise AracHatasi("Devam eden iş aynı klasörde sürmeli.")
    for _, i in _isler(b):
        if i["durum"] == "calisiyor" and Path(i["klasor"]) == Path(klasor):
            raise AracHatasi(f"Bu klasörde iş {_kod(i)} çalışıyor; bitmesini bekle ya da durdur.")
    no, is_klasoru = _yeni_klasor(b, ajan)
    is_ = {"no": no, "ajan": ajan, "klasor": klasor, "izin": izin, "model": model, "efor": efor,
           "gorev": gorev, "oturum_devam": (onceki or {}).get("oturum"), "durum": "calisiyor",
           "baslik": str(g.get("baslik") or gorev.splitlines()[0])[:80],
           "basladi": datetime.now().isoformat(timespec="seconds"), "bildirildi": False}
    (is_klasoru / "gorev.txt").write_text(SAGLAYICILAR[ajan].girdi(gorev), encoding="utf-8")
    try:
        is_["pid"] = _surec_ac(SAGLAYICILAR[ajan].komut(is_), klasor, is_klasoru, SAGLAYICILAR[ajan].ortam(is_))
    except (OSError, AracHatasi) as e:
        shutil.rmtree(is_klasoru, ignore_errors=True)
        raise AracHatasi(f"Ajan başlatılamadı: {e}") from e
    is_["baslama"] = _baslama_zamani(is_["pid"])
    _kaydet(is_klasoru, is_)
    return (f"Ajan işi {_kod(is_)} başladı ({ajan}, izin: {izin}). Bitince ya da hata verince uyandırılacaksın; "
            "o zamana kadar yoklama. Kullanıcı 'Ajanlar' sekmesinden izleyebilir.")


def _ozet(i: dict) -> dict:
    s = SAGLAYICILAR[i["ajan"]]
    return {"no": _kod(i), "ajan_adi": s.baslik, "renk": s.renk, **{a: i.get(a) for a in ("ajan", "baslik", "klasor", "izin", "model", "efor", "durum",
                                                    "basladi", "bitis", "maliyet")}}


def _durum(b: AracBaglami, g: dict) -> str:
    js = bool(g.get("json"))
    if g.get("no") in (None, "", 0):
        isler = _isler(b)[::-1]
        for k, i in isler:
            if i["durum"] == "calisiyor":  # bitmişin akışını yeniden okumaya gerek yok
                _tazele(k, i)
        sinir = AZAMI_LISTE if js else 20  # çalışanlar sınıra takılmaz
        liste = [_ozet(i) for n, (_, i) in enumerate(isler) if n < sinir or i["durum"] == "calisiyor"]
        if js:
            return json.dumps(liste, ensure_ascii=False)
        return "\n".join(f"{i['no']} [{i['durum']}] {i['ajan']}: {i['baslik']} ({i['basladi']})"
                         for i in liste) or "Hiç ajan işi yok."
    k, i = _bul(b, g["no"])
    olaylar = [o for o in _tazele(k, i) if o["tur"] in ("yazi", "arac", "hata")]
    if js:
        return json.dumps({**_ozet(i), "gorev": i["gorev"], "sonuc": i.get("sonuc"),
                           "uyari": _uyari(k, i), "reddedilen": i.get("reddedilen") or [], "adim": len(olaylar),
                           "olaylar": olaylar[-AZAMI_OLAY:]}, ensure_ascii=False)
    adet = max(1, min(int(g.get("son") or 8), AZAMI_OLAY))
    satirlar = [f"{_kod(i)} [{i['durum']}] {i['ajan']}: {i['baslik']}", f"klasör: {i['klasor']} · izin: {i['izin']}",
                f"{len(olaylar)} adım; son {min(adet, len(olaylar))}:"]
    satirlar += [f"- {'HATA: ' if o['tur'] == 'hata' else ''}{o['metin'].strip()[:300]}" for o in olaylar[-adet:]]
    if uyari := _uyari(k, i):
        satirlar.append(f"UYARI: {uyari}")
    if i["durum"] != "calisiyor":
        satirlar.append(f"SONUÇ:\n{str(i.get('sonuc') or '')[:4000]}")
        if i.get("reddedilen"):
            satirlar.append(f"İzin verilmediği için yapılamayan araçlar: {', '.join(i['reddedilen'])}")
    return "\n".join(satirlar)


def _durdur(b: AracBaglami, g: dict) -> str:
    k, i = _bul(b, g.get("no") or 0)
    _tazele(k, i)
    if i["durum"] != "calisiyor":
        return f"İş {_kod(i)} zaten çalışmıyor ({i['durum']})."
    _oldur(i)
    # Kullanıcı sekmeden durdurduysa ya da asistan kendisi durdurduysa ayrıca uyandırmaya gerek yok.
    i.update(durum="durduruldu", sonuc="Durduruldu.", bildirildi=True,
             bitis=datetime.now().isoformat(timespec="seconds"))
    _kaydet(k, i)
    return f"İş {_kod(i)} durduruldu."


ARKA_PLAN_SANIYE = 60


def ARKA_PLAN(b: AracBaglami) -> None:
    for k, i in _isler(b):
        if i.get("bildirildi"):
            continue
        _tazele(k, i)
        if i["durum"] == "calisiyor":
            continue
        ne = "bitti" if i["durum"] == "bitti" else "HATA verdi"
        try:
            b.uyandir(f"Ajan işi {_kod(i)} ({i['ajan']}: {i['baslik']}) {ne}. ajan_durum(no=\"{_kod(i)}\") ile "
                      "sonucu oku, doğrulanması gerekeni belirt ve kullanıcıya kısaca haber ver. Kendiliğinden yeni iş "
                      "başlatma.", telegram=True)
        except AracHatasi:
            return  # dakikalık sınır: sonraki turda
        i["bildirildi"] = True
        _kaydet(k, i)


def _onay_ozeti(g: dict) -> tuple[str, str]:
    ajan, model = str(g.get("ajan") or ""), str(g.get("model") or "")
    if not ajan:  # verilmediyse devam edilen işin ajanı (_baslat ile aynı)
        ajan = "claude"
        if g.get("devam") not in (None, "", 0):
            try:
                ajan = _kod_coz(g["devam"])[0] or "önceki işin ajanı"
            except AracHatasi:
                pass  # çağrı zaten hata verecek
    uyari = SAGLAYICILAR[ajan].gizlilik(model) if ajan in SAGLAYICILAR else ""
    return (f"Ajan başlat ({ajan}{f', model: {model}' if model else ''}{f' [{uyari}]' if uyari else ''}, "
            f"izin: {g.get('izin') or 'duzenle'}): {g.get('klasor') or 'iş ' + str(g.get('devam'))}",
            str(g.get("gorev") or "")[:2000])


NO = {"type": ["string", "integer"], "description": "iş numarası, ör. C52"}
ARACLAR = (
    AracTanimi(
        "ajan_baslat",
        "Arka planda kodlama ajanı (Claude Code, Codex, Gemini CLI, opencode) başlatır; bitince seni uyandırır. Önce ajanlar skill'ini oku.",
        {"type": "object", "properties": {
            "gorev": {"type": "string", "description": "ajana tam talimat"},
            "klasor": {"type": "string", "description": "çalışacağı klasörün tam yolu"},
            "baslik": {"type": "string"},
            "izin": {"type": "string", "enum": list(IZINLER), "description": "varsayılan duzenle"},
            "ajan": {"type": "string", "enum": list(SAGLAYICILAR)},
            "model": {"type": "string", "description": "opencode'da zorunlu: sağlayıcı/model"},
            "efor": {"type": "string", "enum": list(EFORLAR), "description": "gemini'de yok"},
            "devam": {**NO, "description": "bu işin oturumunu sürdür, ör. C52"},
            "toplu": TOPLU},
         "required": ["gorev"]},
        _baslat, "mod", "izinler.komut", ozetle=_onay_ozeti, gunlukle=True),
    AracTanimi(
        "ajan_durum",
        "Ajan işlerini listeler; no verilirse son adımları ve sonucu gösterir. json sekme içindir.",
        {"type": "object", "properties": {"no": NO, "son": {"type": "integer"},
                                          "json": {"type": "boolean"}, "toplu": TOPLU}},
        _durum, "mod"),
    AracTanimi(
        "ajan_durdur", "Çalışan ajan işini durdurur.",
        {"type": "object", "properties": {"no": NO}, "required": ["no"]},
        _durdur, "mod", gunlukle=True),
)
