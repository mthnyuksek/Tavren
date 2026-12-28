"""İngilizce modu: panel sekmesinde yazarak İngilizce sohbet; her mesaja puan ve hata kaydı.

Arkada tek bir kalıcı `claude` süreci (stream-json) durur. Araçsız, MCP'siz, kullanıcı ayarı ve hafızası
kapalı, boş bir geçici klasörde. "Bitir" ya da uzun süre boş kalınca kapanır.
"""

from __future__ import annotations

import atexit
import json
import os
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

from tavren.araclar.kayit import AracBaglami, AracHatasi, AracTanimi

CEVAP_SN = 90
AZAMI_MESAJ = 2000          # karakter
TOHUM_MESAJI = 10           # süreç yeniden başlarsa aktarılan son mesaj sayısı
VERI_DOSYASI = "veri.json"
TURLER = ("tense", "article", "preposition", "word choice", "word order",
          "spelling", "agreement", "punctuation", "other")
ETIKET = "degerlendirme"

SISTEM = """You are a friendly English conversation partner for a Turkish speaker who is practising written English.
Chat naturally in English: short replies (1-4 sentences), simple but not childish, and usually end with something
that keeps the conversation going. Do not correct mistakes inside the chat reply; the app shows corrections.

Every reply has two parts: first the chat reply, then on a new line exactly one block assessing the user's LAST
message:
<degerlendirme>{"puan": 0-100, "hatalar": [{"tur": "...", "yanlis": "...", "dogru": "...", "aciklama": "...", "goster": true}]}</degerlendirme>

- puan: how correct and natural the message is (100 = a native speaker could have written it). Casual chat style
  such as a missing final full stop is not a real problem.
- hatalar: every mistake in that message, [] if none.
- tur: one of TURLER.
- yanlis: the wrong fragment as written. dogru: the corrected fragment. aciklama: one short sentence in Turkish.
- goster: showing every mistake is annoying. true ONLY if the mistake breaks or changes the meaning, or the same
  kind of mistake also appeared in an EARLIER message of this conversation or in the learner notes below (twice
  within one message is not repeating). Otherwise false.
- The block is valid JSON. Never mention the block or the score in the chat reply.
- If the user writes in Turkish, help them say it in English in your reply.

When a message starts with [SESSION_END], it is from the app, not the user: answer only with a 2-4 sentence summary
of the session IN TURKISH (topics, what went well, what to work on). Plain text, no block.""".replace(
    "TURLER", ", ".join(TURLER))


# ------------------------------------------------------------------ ayrıştırma
def ayristir(metin: str) -> tuple[str, int | None, list[dict]]:
    """Model cevabı -> (sohbet cevabı, puan, hatalar). Blok bozuksa sohbet yine döner (puan None)."""
    metin = str(metin or "")
    m = re.search(rf"<\s*{ETIKET}\s*>", metin, re.IGNORECASE)
    if m:
        cevap, kalan = metin[:m.start()], metin[m.end():]
        son = re.search(rf"<\s*/\s*{ETIKET}\s*>", kalan, re.IGNORECASE)
        if son:
            cevap += kalan[son.end():]
            kalan = kalan[:son.start()]
    else:  # etiket unutulmuş: sondaki {"puan": ...} nesnesi
        n = re.search(r'\{\s*"(?:puan|hatalar)"', metin)
        cevap, kalan = (metin[:n.start()], metin[n.start():]) if n else (metin, "")
    cevap = re.sub(r"```[a-z]*\s*(```)?\s*$", "", cevap.strip()).strip()

    veri = None
    bas = kalan.find("{")
    if bas >= 0:
        try:
            veri, _ = json.JSONDecoder().raw_decode(kalan[bas:])
        except ValueError:
            veri = None
    if not isinstance(veri, dict):
        return cevap, None, []
    return cevap, _puan(veri.get("puan")), _hatalar(veri.get("hatalar"))


def _puan(x) -> int | None:
    if isinstance(x, bool):
        return None
    try:
        return max(0, min(100, round(float(str(x).strip().rstrip("%")))))
    except (ValueError, OverflowError):
        return None


def _hatalar(liste) -> list[dict]:
    sonuc = []
    for h in liste if isinstance(liste, list) else []:
        if not isinstance(h, dict):
            continue
        yanlis, dogru, aciklama = (str(h.get(a) or "").strip()[:300] for a in ("yanlis", "dogru", "aciklama"))
        if not (yanlis or dogru):
            continue
        tur = " ".join(str(h.get("tur") or "").lower().replace("_", " ").replace("-", " ").split())
        sonuc.append({"tur": tur if tur in TURLER else "other", "yanlis": yanlis, "dogru": dogru,
                      "aciklama": aciklama, "goster": h.get("goster") is True})
    return sonuc


# ------------------------------------------------------------------ kayıt ve istatistik
def _oku(klasor: Path) -> dict:
    yol = klasor / VERI_DOSYASI
    try:
        veri = json.loads(yol.read_text(encoding="utf-8"))
        if isinstance(veri, dict) and isinstance(veri.get("oturumlar"), list):
            return veri
    except FileNotFoundError:
        return {"oturumlar": []}
    except ValueError:
        pass
    # Bozuk dosyanın üstüne yazılmasın: kenara alınır.
    os.replace(yol, klasor / f"veri_bozuk_{int(time.time())}.json")
    return {"oturumlar": []}


def _yaz(klasor: Path, veri: dict) -> None:
    gecici = klasor / (VERI_DOSYASI + ".tmp")
    gecici.write_text(json.dumps(veri, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(gecici, klasor / VERI_DOSYASI)


def _acik_oturum(veri: dict) -> dict | None:
    s = veri["oturumlar"][-1] if veri["oturumlar"] else None
    return s if s and not s.get("bitti") else None


def _ortalama(mesajlar: list[dict]) -> int | None:
    puanlar = [m["puan"] for m in mesajlar if m.get("puan") is not None]
    return round(sum(puanlar) / len(puanlar)) if puanlar else None


def istatistik(veri: dict) -> dict:
    turler: dict[str, dict] = {}
    puanlar, tumu = [], []
    for s in veri["oturumlar"]:
        tumu += s["mesajlar"]
        if (o := _ortalama(s["mesajlar"])) is not None:
            puanlar.append({"tarih": s["basladi"], "ortalama": o, "mesaj": len(s["mesajlar"])})
        for m in s["mesajlar"]:
            for h in m["hatalar"]:
                t = turler.setdefault(h["tur"], {"tur": h["tur"], "sayi": 0})
                t["sayi"] += 1
                t["son_ornek"] = {a: h[a] for a in ("yanlis", "dogru", "aciklama")}
    return {"turler": sorted(turler.values(), key=lambda t: -t["sayi"]), "puanlar": puanlar[-20:],
            "genel_ortalama": _ortalama(tumu), "mesaj": len(tumu)}


def sistem_talimati(veri: dict) -> str:
    """Temel talimat + hafıza: en sık hata türleri ve son oturum özeti."""
    notlar = []
    sik = istatistik(veri)["turler"][:3]
    if sik:
        notlar.append("Most frequent mistakes so far: " + "; ".join(
            f"{t['tur']} ({t['sayi']}x, e.g. \"{t['son_ornek']['yanlis']}\" -> \"{t['son_ornek']['dogru']}\")"
            for t in sik))
    ozet = next((s["ozet"] for s in reversed(veri["oturumlar"]) if s.get("bitti") and s.get("ozet")), "")
    if ozet:
        notlar.append("Summary of the last session (Turkish): " + ozet)
    if not notlar:
        return SISTEM
    return (SISTEM + "\n\n# Learner notes\n" + "\n".join(notlar)
            + "\nSteer the conversation naturally so the user gets to practise these points; do not lecture.")


def _kod_ozeti(oturum: dict) -> str:
    """Model çağırmadan özet (boşta kapanma, süreç yoksa)."""
    mesajlar = oturum["mesajlar"]
    say: dict[str, int] = {}
    for m in mesajlar:
        for h in m["hatalar"]:
            say[h["tur"]] = say.get(h["tur"], 0) + 1
    metin = f"{len(mesajlar)} mesaj yazıldı."
    if (o := _ortalama(mesajlar)) is not None:
        metin += f" Ortalama puan %{o}."
    if say:
        metin += " En sık hatalar: " + ", ".join(f"{t} ({n})" for t, n in sorted(say.items(), key=lambda x: -x[1])[:3]) + "."
    return metin


# ------------------------------------------------------------------ claude süreci
def _komut(b: AracBaglami) -> list[str]:
    try:
        ad = b.ayarlar().al("claude_cli.komut")
    except Exception:  # ayar okunamazsa varsayılan komut
        ad = "claude"
    yol = shutil.which(ad)
    if yol is None:
        raise AracHatasi(f"Claude Code bulunamadı ({ad!r}).")
    return [yol]


class SurecHatasi(Exception):
    def __init__(self, mesaj: str, coktu: bool = False):
        super().__init__(mesaj)
        self.coktu = coktu  # süreç kapandı: taze süreçle bir kez denenebilir


class Surec:
    def __init__(self, komut: list[str], sistem: str, model: str, caba: str):
        self.kok = Path(tempfile.mkdtemp(prefix="asistan_ingilizce_"))
        bos = self.kok / "bos"  # çalışma klasörü boş kalır; talimat dosyası dışında durur
        bos.mkdir()
        talimat = self.kok / "talimat.md"
        talimat.write_text(sistem, encoding="utf-8")
        arguman = [
            *komut, "-p",
            "--input-format", "stream-json",
            "--output-format", "stream-json",
            "--verbose",
            "--model", model,
            "--effort", caba,
            "--system-prompt-file", str(talimat),
            "--tools", "",               # yerleşik araç yok
            "--strict-mcp-config",       # MCP yok (yapılandırma verilmiyor)
            "--setting-sources", "",     # kullanıcı/proje ayarı ve hook yok
            "--safe-mode",               # CLAUDE.md, skill, eklenti yok
            "--disable-slash-commands",
            "--no-session-persistence",
        ]
        ortam = {**os.environ, "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1", "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1"}
        try:
            self.p = subprocess.Popen(arguman, cwd=bos, env=ortam, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, encoding="utf-8", errors="replace",
                                      creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as e:
            shutil.rmtree(self.kok, ignore_errors=True)
            raise SurecHatasi(f"Claude süreci başlatılamadı: {e}") from e
        self.satirlar: queue.Queue = queue.Queue()
        self.hata_son: deque = deque(maxlen=5)
        self.hata_okuyucu = threading.Thread(target=self._hata_oku, daemon=True)
        self.hata_okuyucu.start()
        self.okuyucu = threading.Thread(target=self._oku, daemon=True)
        self.okuyucu.start()

    def _oku(self) -> None:
        try:
            for satir in self.p.stdout:
                self.satirlar.put(satir)
        except (OSError, ValueError):
            pass
        self.satirlar.put(None)

    def _hata_oku(self) -> None:
        try:
            for satir in self.p.stderr:
                if satir.strip():
                    self.hata_son.append(satir.strip()[:300])
        except (OSError, ValueError):
            pass

    def canli(self) -> bool:
        return self.p.poll() is None

    def sor(self, metin: str) -> str:
        satir = {"type": "user", "message": {"role": "user", "content": metin}}
        try:
            self.p.stdin.write(json.dumps(satir) + "\n")
            self.p.stdin.flush()
        except (OSError, ValueError) as e:
            raise SurecHatasi(f"Claude sürecine yazılamadı: {e}", coktu=True) from e
        son = time.monotonic() + CEVAP_SN
        while True:
            try:
                ham = self.satirlar.get(timeout=max(0.01, son - time.monotonic()))
            except queue.Empty:
                raise SurecHatasi(f"Claude {CEVAP_SN} sn içinde cevap vermedi.") from None
            if ham is None:
                self.hata_okuyucu.join(1)
                ayrinti = " | ".join(self.hata_son) or "ayrıntı yok"
                raise SurecHatasi(f"Claude süreci kapandı ({ayrinti})", coktu=True)
            try:
                o = json.loads(ham)
            except ValueError:
                continue
            if isinstance(o, dict) and o.get("type") == "result":
                if o.get("is_error"):
                    raise SurecHatasi(f"Claude hata döndürdü: {o.get('result') or o.get('subtype')}")
                return str(o.get("result") or "")

    def kapat(self) -> None:
        try:
            self.p.stdin.close()
        except (OSError, ValueError):
            pass
        try:
            self.p.wait(5)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait()
        for okuyucu, boru in ((self.okuyucu, self.p.stdout), (self.hata_okuyucu, self.p.stderr)):
            okuyucu.join(2)
            if not okuyucu.is_alive():  # okuma sürerken kapatmak takılabilir
                boru.close()
        shutil.rmtree(self.kok, ignore_errors=True)


class Motor:
    """Veri klasörü başına bir tane: süreç, kilit, boşta sayacı."""

    def __init__(self):
        self.kilit = threading.RLock()
        self.surec: Surec | None = None
        self.sayac: threading.Timer | None = None

    def kapat(self) -> None:
        if self.sayac is not None:
            self.sayac.cancel()
            self.sayac = None
        surec, self.surec = self.surec, None
        if surec is not None:
            surec.kapat()


_motorlar: dict[str, Motor] = {}
_motorlar_kilidi = threading.Lock()


def _motor(klasor: Path) -> Motor:
    with _motorlar_kilidi:
        return _motorlar.setdefault(str(klasor), Motor())


@atexit.register
def _hepsini_kapat() -> None:
    for motor in list(_motorlar.values()):
        motor.kapat()


# ------------------------------------------------------------------ oturum
def _simdi(b) -> datetime:
    saat = getattr(b, "saat", None)
    return saat() if saat else datetime.now(timezone.utc)


def _bosta_sn(b: AracBaglami) -> int:
    """Bu kadar mesaj gelmezse oturum biter, süreç kapanır."""
    return int(b.ayarlar().al("mod_ingilizce.bosta_dk")) * 60


def _bayat(oturum: dict, simdi: datetime, bosta_sn: int) -> bool:
    try:
        return (simdi - datetime.fromisoformat(oturum["son"])).total_seconds() >= bosta_sn
    except (KeyError, ValueError, TypeError):
        return True


def _bitir(motor: Motor, veri: dict, oturum: dict, ozet: str, simdi: datetime) -> None:
    oturum["ozet"] = ozet
    oturum["bitti"] = simdi.isoformat(timespec="seconds")
    motor.kapat()


def _bayatsa_bitir(motor: Motor, klasor: Path, veri: dict, simdi: datetime, bosta_sn: int) -> None:
    s = _acik_oturum(veri)
    if s and _bayat(s, simdi, bosta_sn):
        _bitir(motor, veri, s, _kod_ozeti(s), simdi)
        _yaz(klasor, veri)


def _sayac_kur(motor: Motor, klasor: Path, bosta_sn: int) -> None:
    if motor.sayac is not None:
        motor.sayac.cancel()

    def doldu():
        with motor.kilit:
            if motor.sayac is not sayac:  # bu arada yeni mesaj geldi
                return
            veri = _oku(klasor)
            if s := _acik_oturum(veri):
                _bitir(motor, veri, s, _kod_ozeti(s), datetime.now(timezone.utc))
                _yaz(klasor, veri)
            motor.kapat()

    sayac = motor.sayac = threading.Timer(bosta_sn, doldu)
    sayac.daemon = True
    sayac.start()


def _dokum(mesajlar: list[dict], yeni: str) -> str:
    satirlar = ["[App note: the chat process restarted. Recent conversation, for context only:]"]
    for m in mesajlar[-TOHUM_MESAJI:]:
        satirlar += [f"User: {m['metin']}", f"You: {m['cevap']}"]
    return "\n".join(satirlar + ["[The user's new message, reply to this:]", yeni])


def _sor(b: AracBaglami, motor: Motor, veri: dict, oturum: dict, metin: str) -> str:
    for deneme in (1, 2):
        try:
            icerik = metin
            if motor.surec is None or not motor.surec.canli():
                motor.kapat()
                ayarlar = b.ayarlar()
                motor.surec = Surec(_komut(b), sistem_talimati(veri), ayarlar.al("mod_ingilizce.model"),
                                    ayarlar.al("mod_ingilizce.caba"))
                if oturum["mesajlar"]:
                    icerik = _dokum(oturum["mesajlar"], metin)
            return motor.surec.sor(icerik)
        except SurecHatasi as e:
            motor.kapat()
            if not e.coktu or deneme == 2:
                raise AracHatasi(str(e)) from e
    raise AssertionError("ulaşılmaz")


def _json(x) -> str:
    return json.dumps(x, ensure_ascii=False)


# ------------------------------------------------------------------ araçlar
def _gonder(b: AracBaglami, g: dict) -> str:
    metin = str(g.get("metin") or "").strip()
    if not metin:
        raise AracHatasi("Boş mesaj.")
    if len(metin) > AZAMI_MESAJ:
        raise AracHatasi(f"Mesaj en fazla {AZAMI_MESAJ} karakter olabilir.")
    klasor = b.veri_klasoru()
    motor = _motor(klasor)
    with motor.kilit:
        veri = _oku(klasor)
        _bayatsa_bitir(motor, klasor, veri, _simdi(b), _bosta_sn(b))
        oturum = _acik_oturum(veri)
        if oturum is None:
            motor.kapat()  # yeni oturum, güncel hafızayla taze süreç
            zaman = _simdi(b).isoformat(timespec="seconds")
            oturum = {"id": uuid.uuid4().hex[:12], "basladi": zaman, "son": zaman, "bitti": None, "ozet": "",
                      "mesajlar": []}
            yeni_oturum = True
        else:
            yeni_oturum = False
        cevap, puan, hatalar = ayristir(_sor(b, motor, veri, oturum, metin))
        zaman = _simdi(b).isoformat(timespec="seconds")
        kayit = {"zaman": zaman, "metin": metin, "cevap": cevap or "(Cevap okunamadı.)", "puan": puan,
                 "hatalar": hatalar}
        oturum["mesajlar"].append(kayit)
        oturum["son"] = zaman
        if yeni_oturum:
            veri["oturumlar"].append(oturum)
        _yaz(klasor, veri)
        _sayac_kur(motor, klasor, _bosta_sn(b))
    return _json(kayit)


def _bitir_araci(b: AracBaglami, g: dict) -> str:
    klasor = b.veri_klasoru()
    motor = _motor(klasor)
    with motor.kilit:
        veri = _oku(klasor)
        oturum = _acik_oturum(veri)
        if oturum is None:
            motor.kapat()
            return _json({"ozet": "", "mesaj": 0, "ortalama": None})
        ozet = ""
        if motor.surec is not None and motor.surec.canli():
            try:
                ozet = ayristir(motor.surec.sor("[SESSION_END] Summarise this session in Turkish."))[0]
            except SurecHatasi:
                ozet = ""
        ozet = ozet[:1500] or _kod_ozeti(oturum)
        _bitir(motor, veri, oturum, ozet, _simdi(b))
        _yaz(klasor, veri)
    return _json({"ozet": ozet, "mesaj": len(oturum["mesajlar"]), "ortalama": _ortalama(oturum["mesajlar"])})


def _durum(b: AracBaglami, g: dict) -> str:
    klasor = b.veri_klasoru()
    motor = _motor(klasor)
    if motor.kilit.acquire(blocking=False):  # cevap beklenirken sekme açılırsa takılmasın
        try:
            veri = _oku(klasor)
            _bayatsa_bitir(motor, klasor, veri, _simdi(b), _bosta_sn(b))
        finally:
            motor.kilit.release()
    else:
        veri = _oku(klasor)
    s = _acik_oturum(veri)
    son = next((o["ozet"] for o in reversed(veri["oturumlar"]) if o.get("bitti")), "")
    return _json({"acik": s is not None, "mesajlar": s["mesajlar"] if s else [], "son_ozet": son})


def _istatistik_araci(b: AracBaglami, g: dict) -> str:
    return _json(istatistik(_oku(b.veri_klasoru())))


_BOS = {"type": "object", "properties": {}}

ARACLAR = (
    AracTanimi("ing_gonder", "İngilizce pratik sohbetine kullanıcının mesajını gönderir (İngilizce sekmesi).",
               {"type": "object", "properties": {"metin": {"type": "string"}}, "required": ["metin"]},
               _gonder, "mod", gunlukle=True),
    AracTanimi("ing_durum", "Açık İngilizce oturumunun mesajları ve son özet.", _BOS, _durum, "mod", gunlukle=True),
    AracTanimi("ing_bitir", "İngilizce oturumunu bitirir, kısa özet döner.", _BOS, _bitir_araci, "mod", gunlukle=True),
    AracTanimi("ing_istatistik", "İngilizce hata türleri, son örnekler ve puan gidişi.", _BOS, _istatistik_araci,
               "mod", gunlukle=True),
)
