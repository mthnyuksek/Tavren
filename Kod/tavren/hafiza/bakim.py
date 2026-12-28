"""Hafıza bakımı (v0.18): olgu listesini hafıza modeliyle (Haiku) gözden geçirir.

Akış: `oner()` modelden JSON öneri alır, kod kurallarıyla doğrular ve `hafiza_bakim` tablosuna 'onizleme' olarak
yazar (veritabanında olgulara dokunmaz). `uygula()` önce veritabanının tam yedeğini alır, sonra tek işlemde:
- birleştirme: yeni olgu eklenir, kaynaklar 'birlesti' olur (birlesen_id = yeni olgu; metinleri aynen kalır),
- arşiv: olgu 'arsiv' olur (sebebiyle),
- kalıcılık kaldırma: yalnızca kullanıcının seçtikleri,
- önem puanları.
Eski hâller `uygulanan` alanına yazılır; `geri_al()` bunları geri koyar (tam yedekten dönmez: arada gelen mesajlar
kaybolmasın). Hiçbir olgu silinmez; geri alınan birleşik olgu da 'arsiv' olur.

Kurallar (modelin çıktısı bunlara uymazsa ilgili madde atılır):
- kalıcı olgu eskidiği için arşivlenmez; yalnızca daha yeni bir aktif olguyla çelişiyorsa ("yerine") arşivlenir,
- her olgu en fazla bir değişikliğe girer, birleşme grubu en az iki aktif olgu,
- birleşik olgu: kaynaklardan biri kalıcıysa kalıcı, zamanı en yeni kaynağınki, kaynak mesajları birleşimi.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from tavren.cekirdek.ayarlar import Ayarlar
from tavren.hafiza.arsiv import Saat, tahmini_token, zaman_metni
from tavren.hafiza.olgular import TURLER, Olgu, Olgular

log = logging.getLogger(__name__)

AZAMI_METIN = 500
Cagirici = Callable[[str, str, str], Awaitable[tuple[str, str]]]  # (sistem, metin, iş adı) -> (cevap, model)


class BakimHatasi(ValueError):
    pass


@dataclass(frozen=True)
class BakimKaydi:
    id: int
    zaman: str
    model: str | None
    durum: str
    oneri: dict
    uygulanan: dict | None
    yedek: str | None
    uygulama: str | None
    geri_alma: str | None
    otomatik: bool

    @classmethod
    def satirdan(cls, s) -> "BakimKaydi":
        return cls(s[0], s[1], s[2], s[3], json.loads(s[4]), json.loads(s[5]) if s[5] else None, s[6], s[7], s[8],
                   bool(s[9]))

    def ozet(self) -> str:
        u = self.uygulanan or self.oneri
        parcalar = [f"{len(u.get('birlestir', []))} birleştirme", f"{len(u.get('arsivle', []))} arşiv"]
        if u.get("kalicilik_kaldir"):
            parcalar.append(f"{len(u['kalicilik_kaldir'])} kalıcılık önerisi"
                            if self.uygulanan is None else f"{len(u['kalicilik_kaldir'])} kalıcılık kaldırma")
        return ", ".join(parcalar)


_SUTUNLAR = "id, zaman, model, durum, oneri, uygulanan, yedek, uygulama, geri_alma, otomatik"


def _tarih(iso: str) -> str:
    return datetime.fromisoformat(iso).astimezone().strftime("%Y-%m-%d")


def dogrula(veri: dict, aktifler: dict[int, Olgu]) -> dict:
    """Modelin önerisini kurallara göre süzer; kullanılan biçim `hafiza_bakim.oneri`dir."""
    kullanilan: set[int] = set()
    birlestir = []
    for g in veri.get("birlestir") or []:
        if not isinstance(g, dict):
            continue
        kaynaklar = []
        for i in g.get("kaynaklar") or []:
            if isinstance(i, int) and i in aktifler and i not in kullanilan and i not in kaynaklar:
                kaynaklar.append(i)
        metin = " ".join(str(g.get("metin") or "").split())
        if len(kaynaklar) < 2 or not metin or len(metin) > AZAMI_METIN:
            continue
        kaynaklar.sort()
        olgular = [aktifler[i] for i in kaynaklar]
        if len(metin) > sum(len(o.metin) for o in olgular) + 20:
            continue  # birleşik metin kaynaklardan uzun: model bilgi eklemiş olabilir
        tur = str(g.get("tur") or "")
        if tur not in TURLER:
            tur = max(olgular, key=lambda o: o.id).tur
        kullanilan.update(kaynaklar)
        birlestir.append({"kaynaklar": kaynaklar, "metin": metin, "tur": tur,
                          "kalici": any(o.kalici for o in olgular),
                          "eski": [{"id": o.id, "metin": o.metin, "zaman": o.zaman, "kalici": o.kalici}
                                   for o in olgular]})
    arsivle = []
    for a in veri.get("arsivle") or []:
        if not isinstance(a, dict):
            continue
        i, yerine = a.get("id"), a.get("yerine")
        if not isinstance(i, int) or i not in aktifler or i in kullanilan:
            continue
        o = aktifler[i]
        yerine_gecerli = isinstance(yerine, int) and yerine != i and yerine in aktifler and (
            aktifler[yerine].zaman, yerine) > (o.zaman, i)
        if o.kalici and not yerine_gecerli:
            continue  # kalıcı olgu yalnızca daha yeni bir olguyla çelişince arşivlenir
        kullanilan.add(i)
        arsivle.append({"id": i, "metin": o.metin, "zaman": o.zaman, "kalici": o.kalici,
                        "sebep": " ".join(str(a.get("sebep") or "").split())[:200] or "eskidi",
                        "yerine": yerine if yerine_gecerli else None})
    # "yerine" gösterilen olgu da arşive gidiyorsa çelişkide kalan kalmaz: kalıcı olan arşivlenmez, geçicinin notu düşer.
    arsivdekiler = {a["id"] for a in arsivle}
    for a in list(arsivle):
        if a["yerine"] in arsivdekiler:
            if a["kalici"]:
                arsivle.remove(a)
                kullanilan.discard(a["id"])
            else:
                a["yerine"] = None
    kalicilik = []
    for k in veri.get("kalicilik_kaldir") or []:
        if not isinstance(k, dict):
            continue
        i = k.get("id")
        if isinstance(i, int) and i in aktifler and aktifler[i].kalici and i not in kullanilan:
            kullanilan.add(i)
            kalicilik.append({"id": i, "metin": aktifler[i].metin,
                              "sebep": " ".join(str(k.get("sebep") or "").split())[:200]})
    onem = {}
    for anahtar, deger in (veri.get("onem") or {}).items() if isinstance(veri.get("onem"), dict) else ():
        try:
            i, p = int(anahtar), int(deger)
        except (TypeError, ValueError):
            continue
        if i in aktifler and 1 <= p <= 5:
            onem[str(i)] = p
    return {"birlestir": birlestir, "arsivle": arsivle, "kalicilik_kaldir": kalicilik, "onem": onem}


class Bakim:
    def __init__(self, db: sqlite3.Connection, olgular: Olgular, ayarlar: Ayarlar, yedek_klasoru: Path,
                 veritabani_yolu: Path, saat: Saat, cagir: Cagirici, kisiler: Callable[[], dict[str, str]]):
        self.db = db
        self.olgular = olgular
        self.ayarlar = ayarlar
        self.yedek_klasoru = yedek_klasoru
        self.veritabani_yolu = veritabani_yolu
        self.saat = saat
        self._cagir = cagir
        self._kisiler = kisiler

    # ------------------------------------------------------------------ kayıtlar
    def al(self, bakim_id: int) -> BakimKaydi | None:
        s = self.db.execute(f"SELECT {_SUTUNLAR} FROM hafiza_bakim WHERE id = ?", (bakim_id,)).fetchone()
        return BakimKaydi.satirdan(s) if s else None

    def liste(self, adet: int = 20) -> list[BakimKaydi]:
        return [BakimKaydi.satirdan(s) for s in self.db.execute(
            f"SELECT {_SUTUNLAR} FROM hafiza_bakim ORDER BY id DESC LIMIT ?", (adet,))]

    def son_uygulama(self) -> datetime | None:
        s = self.db.execute("SELECT max(uygulama) FROM hafiza_bakim WHERE durum IN ('uygulandi', 'geri_alindi')"
                            ).fetchone()[0]
        return datetime.fromisoformat(s) if s else None

    def otomatik_gerekli(self) -> bool:
        """Otomatik bakım açıksa: son uygulamadan beri `bakim_aralik_gun` geçtiyse ya da aktif olgular bütçenin 1,5
        katını aştıysa (ve son uygulamadan beri en az bir gün geçtiyse)."""
        if not self.ayarlar.al("hafiza.bakim_otomatik"):
            return False
        aktif = self.olgular.aktifler()
        if len(aktif) < 2:
            return False
        son = self.son_uygulama()
        if son is None:
            return True
        gecen = (self.saat() - son).total_seconds() / 86_400
        toplam = sum(tahmini_token(o.metin) + 2 for o in aktif)
        return gecen >= self.ayarlar.al("hafiza.bakim_aralik_gun") or (
            gecen >= 1 and toplam > 1.5 * self.ayarlar.al("hafiza.olgu_token_butcesi"))

    # ------------------------------------------------------------------ öneri
    def _girdi(self, aktifler: list[Olgu]) -> str:
        satirlar = ["# Olgular (eskiden yeniye)"]
        for o in sorted(aktifler, key=lambda o: o.id):
            satirlar.append(f"[{o.id}] {_tarih(o.zaman)} {o.tur}{' K' if o.kalici else ''} {o.metin}")
        return "\n".join(satirlar)

    async def oner(self, otomatik: bool = False) -> BakimKaydi:
        """Modelden öneri alır, doğrular, 'onizleme' olarak kaydeder. Olgulara dokunmaz."""
        from tavren.hafiza.sikistirma import _doldur, _sablon, json_ayikla
        aktifler = self.olgular.aktifler()
        if len(aktifler) < 2:
            raise BakimHatasi("Bakım için en az iki aktif olgu gerekli.")
        sistem = _doldur(_sablon("hafiza_bakim.md"), **self._kisiler(), bugun=self.saat().astimezone().strftime("%Y-%m-%d"))
        cevap, model = await self._cagir(sistem, self._girdi(aktifler), "bakim")
        try:
            veri = json_ayikla(cevap)
        except ValueError as e:
            raise BakimHatasi(f"Hafıza modeli geçerli JSON döndürmedi ({e}).") from e
        oneri = dogrula(veri, {o.id: o for o in aktifler})
        # Önceki bekleyen önizlemeler artık geçersiz (olgular değişmiş olabilir).
        self.db.execute("UPDATE hafiza_bakim SET durum = 'vazgecildi' WHERE durum = 'onizleme'")
        imlec = self.db.execute(
            "INSERT INTO hafiza_bakim (zaman, model, oneri, otomatik) VALUES (?, ?, ?, ?)",
            (zaman_metni(self.saat()), model, json.dumps(oneri, ensure_ascii=False), int(otomatik)))
        self.db.commit()
        log.info("Hafıza bakımı önerisi #%d: %s", imlec.lastrowid, self.al(imlec.lastrowid).ozet())
        return self.al(imlec.lastrowid)

    def vazgec(self, bakim_id: int) -> bool:
        imlec = self.db.execute("UPDATE hafiza_bakim SET durum = 'vazgecildi' WHERE id = ? AND durum = 'onizleme'",
                                (bakim_id,))
        self.db.commit()
        return imlec.rowcount > 0

    # ------------------------------------------------------------------ yedek
    def yedekle(self) -> Path:
        klasor = self.yedek_klasoru / "hafiza"
        klasor.mkdir(parents=True, exist_ok=True)
        an = self.saat().astimezone()
        hedef = klasor / f"asistan_{an:%Y-%m-%d_%H%M%S}.db"
        n = 1
        while hedef.exists():
            hedef = klasor / f"asistan_{an:%Y-%m-%d_%H%M%S}_{n}.db"
            n += 1
        with sqlite3.connect(hedef) as yedek:
            self.db.backup(yedek)
        yedek.close()
        eskiler = sorted(klasor.glob("asistan_*.db"))
        for f in eskiler[: max(0, len(eskiler) - self.ayarlar.al("hafiza.bakim_yedek_sayisi"))]:
            try:
                f.unlink()
            except OSError as e:
                log.warning("Eski hafıza yedeği silinemedi (%s): %s", f, e)
        return hedef

    # ------------------------------------------------------------------ uygula / geri al
    def uygula(self, bakim_id: int, kalicilik: list[int] | tuple[int, ...] = (),
               birlestirme_haric: list[int] | tuple[int, ...] = (), arsiv_haric: list[int] | tuple[int, ...] = ()
               ) -> BakimKaydi:
        """Önizlemeyi uygular. `kalicilik`: kalıcılığı kaldırılacak olgular (yalnızca öneride olanlar).
        `birlestirme_haric` (grup sırası, 0'dan) ve `arsiv_haric` (olgu no) kullanıcının çıkardığı maddeler.
        Öneriden sonra değişmiş (artık aktif olmayan) olgulara dokunan maddeler atlanır."""
        k = self.al(bakim_id)
        if k is None:
            raise BakimHatasi(f"Bakım kaydı yok: {bakim_id}")
        if k.durum != "onizleme":
            raise BakimHatasi(f"Bakım #{bakim_id} uygulanamaz (durum: {k.durum}).")
        yedek = self.yedekle()
        try:
            yedek_metni = str(yedek.relative_to(self.yedek_klasoru.parent.parent))
        except ValueError:
            yedek_metni = str(yedek)
        simdi = zaman_metni(self.saat())
        aktif = {o.id: o for o in self.olgular.aktifler()}
        u: dict = {"birlestir": [], "arsivle": [], "kalicilik_kaldir": [], "onem": {}, "atlanan": 0}
        db = self.db
        try:
            for sira, g in enumerate(k.oneri["birlestir"]):
                if sira in birlestirme_haric:
                    continue
                kaynaklar = g["kaynaklar"]
                if not all(i in aktif for i in kaynaklar):
                    u["atlanan"] += 1
                    continue
                olgular = [aktif[i] for i in kaynaklar]
                en_yeni = max(olgular, key=lambda o: (o.zaman, o.id))
                kaynak_mesajlar = sorted({m for o in olgular for m in o.kaynak})
                onemler = [p for p in ([o.onem for o in olgular] + [k.oneri["onem"].get(str(i)) for i in kaynaklar])
                           if p]
                yeni = db.execute(
                    "INSERT INTO olgular (zaman, tur, metin, kalici, bolum_id, kaynak, onem, kullanim) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (en_yeni.zaman, g["tur"], g["metin"], int(g["kalici"]), en_yeni.bolum_id,
                     json.dumps(kaynak_mesajlar), max(onemler) if onemler else None,
                     sum(o.kullanim for o in olgular))).lastrowid
                db.execute(f"UPDATE olgular SET durum = 'birlesti', birlesen_id = ? WHERE id IN "
                           f"({','.join('?' * len(kaynaklar))})", (yeni, *kaynaklar))
                for i in kaynaklar:
                    aktif.pop(i)
                u["birlestir"].append({"yeni": yeni, "kaynaklar": kaynaklar, "metin": g["metin"],
                                       "eski": g["eski"], "kalici": g["kalici"]})
            for a in k.oneri["arsivle"]:
                if a["id"] in arsiv_haric:
                    continue
                if a["id"] not in aktif:
                    u["atlanan"] += 1
                    continue
                db.execute("UPDATE olgular SET durum = 'arsiv', arsiv_sebebi = ? WHERE id = ?",
                           (a["sebep"], a["id"]))
                aktif.pop(a["id"])
                u["arsivle"].append({kk: a[kk] for kk in ("id", "metin", "sebep", "yerine")})
            onerilen = {x["id"]: x for x in k.oneri["kalicilik_kaldir"]}
            for i in kalicilik:
                if i in onerilen and i in aktif and aktif[i].kalici:
                    db.execute("UPDATE olgular SET kalici = 0 WHERE id = ?", (i,))
                    u["kalicilik_kaldir"].append({"id": i, "metin": onerilen[i]["metin"]})
            for anahtar, puan in k.oneri["onem"].items():
                i = int(anahtar)
                if i in aktif:
                    u["onem"][anahtar] = aktif[i].onem  # eski değer (geri alma için)
                    db.execute("UPDATE olgular SET onem = ? WHERE id = ?", (puan, i))
            db.execute("UPDATE hafiza_bakim SET durum = 'uygulandi', uygulanan = ?, yedek = ?, uygulama = ? "
                       "WHERE id = ?", (json.dumps(u, ensure_ascii=False), yedek_metni, simdi, bakim_id))
            db.commit()
        except Exception:
            db.rollback()
            raise
        log.info("Hafıza bakımı #%d uygulandı (yedek: %s).", bakim_id, yedek)
        return self.al(bakim_id)

    def geri_al(self, bakim_id: int) -> dict:
        """Uygulanan bakımı geri alır. Sonradan elle değişmiş olgular atlanır, sayısı döner."""
        k = self.al(bakim_id)
        if k is None:
            raise BakimHatasi(f"Bakım kaydı yok: {bakim_id}")
        if k.durum != "uygulandi" or not k.uygulanan:
            raise BakimHatasi(f"Bakım #{bakim_id} geri alınamaz (durum: {k.durum}).")
        u, db, atlanan, geri = k.uygulanan, self.db, 0, 0
        try:
            for g in u["birlestir"]:
                yeni = self.olgular.al(g["yeni"])
                if yeni is not None and yeni.durum == "aktif":
                    db.execute("UPDATE olgular SET durum = 'arsiv', arsiv_sebebi = ? WHERE id = ?",
                               (f"bakım #{bakim_id} geri alındı", g["yeni"]))
                for i in g["kaynaklar"]:
                    c = db.execute("UPDATE olgular SET durum = 'aktif', birlesen_id = NULL "
                                   "WHERE id = ? AND durum = 'birlesti' AND birlesen_id = ?", (i, g["yeni"])).rowcount
                    geri, atlanan = geri + c, atlanan + (1 - c)
            for a in u["arsivle"]:
                c = db.execute("UPDATE olgular SET durum = 'aktif', arsiv_sebebi = NULL WHERE id = ? AND durum = 'arsiv'",
                               (a["id"],)).rowcount
                geri, atlanan = geri + c, atlanan + (1 - c)
            for x in u["kalicilik_kaldir"]:
                db.execute("UPDATE olgular SET kalici = 1 WHERE id = ?", (x["id"],))
                geri += 1
            for anahtar, eski in u["onem"].items():
                db.execute("UPDATE olgular SET onem = ? WHERE id = ?", (eski, int(anahtar)))
            db.execute("UPDATE hafiza_bakim SET durum = 'geri_alindi', geri_alma = ? WHERE id = ?",
                       (zaman_metni(self.saat()), bakim_id))
            db.commit()
        except Exception:
            db.rollback()
            raise
        return {"geri": geri, "atlanan": atlanan}

    # ------------------------------------------------------------------ metin (CLI)
    def metni(self, k: BakimKaydi) -> str:
        durum = {"onizleme": "önizleme", "uygulandi": "uygulandı", "geri_alindi": "geri alındı",
                 "vazgecildi": "vazgeçildi"}[k.durum]
        v = k.uygulanan if k.durum in ("uygulandi", "geri_alindi") and k.uygulanan else k.oneri
        satirlar = [f"Bakım #{k.id} · {durum} · {k.ozet()}" + (f" · yedek: {k.yedek}" if k.yedek else "")]
        for sira, g in enumerate(v["birlestir"]):
            satirlar.append(f"\n[B{sira}] Birleştir → " + (f"#{g['yeni']} " if "yeni" in g else "")
                            + ("(kalıcı) " if g["kalici"] else "") + g["metin"])
            for e in g["eski"]:
                satirlar.append(f"    - #{e['id']} {_tarih(e['zaman'])}{' K' if e['kalici'] else ''}: {e['metin']}")
        if v["arsivle"]:
            satirlar.append("\nArşive:")
            for a in v["arsivle"]:
                yerine = f", yerine #{a['yerine']}" if a.get("yerine") else ""
                satirlar.append(f"    - #{a['id']} ({a['sebep']}{yerine}): {a['metin']}")
        if v["kalicilik_kaldir"]:
            satirlar.append("\nKalıcılığı kaldır" + (" (öneri; --kalicilik ile seç)" if k.durum == "onizleme" else "")
                            + ":")
            for x in v["kalicilik_kaldir"]:
                satirlar.append(f"    - #{x['id']}" + (f" ({x['sebep']})" if x.get("sebep") else "") + f": {x['metin']}")
        if v.get("atlanan"):
            satirlar.append(f"\n(Öneriden sonra değişen {v['atlanan']} madde atlandı.)")
        return "\n".join(satirlar)
