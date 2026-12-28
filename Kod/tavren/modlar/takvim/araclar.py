"""Takvim modu (v0.17): görevler/işler, tekrar, tamamlama, hatırlatma eşitleme, .ics.

Veri modun klasöründe (`mod_takvim.klasor`, varsayılan `Asistan_Alani/Takvim_Mod/`; yol `Politika.coz` ile çözülür,
yazılabilir klasör olmalı): `gorevler.json` (tüm görevler), `silinen.json` (silinenlerin yedeği), `takvim.ics`
(dışa aktarma). Panel sekmesi (sekme.js) ve asistan aynı araçları kullanır; yazma `gorevler.json.kilit` kilidiyle
ve geçici dosya + `os.replace` ile atomiktir (iki süreç aynı anda yazsa da dosya bozulmaz, değişiklik kaybolmaz).

Hatırlatma ayrı bir zamanlayıcı değildir: her görevin bir sonraki (atlanmamış, tamamlanmamış) tekrarı için
`gorevler` tablosuna tek seferlik `hatirlatma` kaydı konur (kaynak = "takvim:<id>:<tarih>"). Panel
zamanlayıcısı onu zamanı gelince sohbete + telefona (Web Push) + ayara göre Telegram'a iletir. Eşitleme her
yazmada ve panel zamanlayıcısının her turunda (`ZAMANLAYICI`, en geç dakikada bir) yapılır: görev değişince,
silinince, atlanınca, tamamlanınca eski kayıt iptal edilir, yenisi kurulur; yetim hatırlatma kalmaz.
"""

from __future__ import annotations

import calendar
import contextlib
import json
import os
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from tavren.araclar.dosya_araclari import Politika
from tavren.araclar.kayit import TOPLU, AracBaglami, AracHatasi, AracTanimi
from tavren.cekirdek.gorevler import GUN_KISALTMALARI, GorevHatasi, Gorevler, tekrar_coz
from tavren.depolama.metin import normallestir

VERI_DOSYASI = "gorevler.json"
SILINEN_DOSYASI = "silinen.json"
ICS_DOSYASI = "takvim.ics"
KATEGORILER = ("ders", "kodlama", "ekransiz", "kisisel", "diger")
ONCELIKLER = ("dusuk", "normal", "yuksek")
KAYNAK_ONEKI = "takvim:"
AZAMI_ARALIK_GUN = 400
KILIT_BEKLEME_SN = 8.0
BAYAT_KILIT_SN = 30.0
_GUNLER = ("Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar")
_AYLAR = ("Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık")
_KATEGORI_ADI = {"ders": "ders", "kodlama": "kodlama", "ekransiz": "ekransız", "kisisel": "kişisel", "diger": "diğer"}
_ONCELIK_ADI = {"dusuk": "düşük", "normal": "normal", "yuksek": "yüksek"}
_ICS_GUN = dict(zip(GUN_KISALTMALARI, ("MO", "TU", "WE", "TH", "FR", "SA", "SU")))


# ============================================================== klasör, kilit, okuma/yazma
def _ayar(b: AracBaglami, ad: str) -> Any:
    return b.ayarlar().al(f"mod_takvim.{ad}")


def klasor(b: AracBaglami) -> Path:
    """Modun veri klasörü (ayardan, Politika ile: kasa dışına/Sistem'e çıkamaz, yazılabilir olmalı)."""
    k = Politika(b).coz(str(_ayar(b, "klasor") or "Asistan_Alani/Takvim_Mod"), yazma=True)
    k.mkdir(parents=True, exist_ok=True)
    return k


@contextlib.contextmanager
def kilit(k: Path, bekleme: float = KILIT_BEKLEME_SN):
    """Süreçler arası kilit: `gorevler.json.kilit` dosyası O_EXCL ile oluşturulur. Çöken süreçten kalan (bayat)
    kilit `BAYAT_KILIT_SN` sonra kaldırılır."""
    yol = k / (VERI_DOSYASI + ".kilit")
    son = time.monotonic() + bekleme
    while True:
        try:
            fd = os.open(yol, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            break
        except FileExistsError:
            with contextlib.suppress(OSError):
                if time.time() - yol.stat().st_mtime > BAYAT_KILIT_SN:
                    yol.unlink()
                    continue
            if time.monotonic() > son:
                raise AracHatasi("Takvim şu an başka bir işlem tarafından yazılıyor; birazdan yeniden dene.") from None
            time.sleep(0.05)
    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            yol.unlink()


def _atomik_yaz(yol: Path, metin: str) -> None:
    gecici = yol.with_name(f".{yol.name}.{os.getpid()}.tmp")
    gecici.write_text(metin, encoding="utf-8")
    for deneme in range(40):  # Windows: okuyan biri dosyayı o an açık tutuyorsa replace kısa süre reddedilir
        try:
            os.replace(gecici, yol)
            return
        except PermissionError:
            if deneme == 39:
                gecici.unlink(missing_ok=True)
                raise
            time.sleep(0.05)


def _bos() -> dict:
    return {"surum": 1, "sonraki_id": 1, "gorevler": []}


def oku(k: Path) -> dict:
    yol = k / VERI_DOSYASI
    if not yol.is_file():
        return _bos()
    try:
        veri = json.loads(yol.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise AracHatasi(f"{VERI_DOSYASI} okunamadı ({e}). Dosya elle bozulduysa düzeltilmeli; üzerine yazmıyorum.") from e
    if not isinstance(veri, dict) or not isinstance(veri.get("gorevler"), list):
        raise AracHatasi(f"{VERI_DOSYASI} beklenen biçimde değil; üzerine yazmıyorum.")
    en_buyuk = max((int(g.get("id", 0)) for g in veri["gorevler"]), default=0)
    veri["sonraki_id"] = max(int(veri.get("sonraki_id") or 1), en_buyuk + 1)  # elle düzenlemede numara çakışmasın
    return veri


def yaz(k: Path, veri: dict) -> None:
    _atomik_yaz(k / VERI_DOSYASI, json.dumps(veri, ensure_ascii=False, indent=1))


def surum(k: Path) -> str:
    """Panelin "değişti mi" yoklaması için: veri dosyasının değişme zamanı + boyutu."""
    with contextlib.suppress(OSError):
        st = (k / VERI_DOSYASI).stat()
        return f"{st.st_mtime_ns}-{st.st_size}"
    return "0"


# ============================================================== zaman ve doğrulama
def _yerel_simdi(b_saat) -> datetime:
    return b_saat().astimezone().replace(tzinfo=None, microsecond=0)


def _tarih(metin: Any, alan: str = "tarih") -> date:
    try:
        return date.fromisoformat(str(metin).strip()[:10])
    except (ValueError, TypeError):
        raise AracHatasi(f"'{alan}' YYYY-AA-GG biçiminde olmalı (ör. 2026-11-22). Verilen: {metin!r}") from None


def _saat(metin: Any) -> str | None:
    s = str(metin if metin is not None else "").strip()
    if s in ("", "tum_gun", "tüm gün", "tumgun"):
        return None
    try:
        return datetime.strptime(s.replace(".", ":"), "%H:%M").strftime("%H:%M")
    except ValueError:
        raise AracHatasi(f"'saat' SS:DD biçiminde olmalı (ör. 15:30) ya da boş (tüm gün). Verilen: {metin!r}") from None


def _tamsayi_ya_da_yok(deger: Any, alan: str, en_az: int, en_cok: int) -> int | None:
    if deger is None or (isinstance(deger, str) and normallestir(deger).strip() in ("", "yok", "none", "null")):
        return None
    try:
        n = int(float(deger))
    except (TypeError, ValueError):
        raise AracHatasi(f"'{alan}' sayı olmalı. Verilen: {deger!r}") from None
    if n < en_az or n > en_cok:
        raise AracHatasi(f"'{alan}' {en_az}–{en_cok} arasında olmalı.")
    return n


def _secim(deger: Any, secenekler: tuple[str, ...], alan: str, varsayilan: str) -> str:
    s = normallestir(str(deger or "")).strip()
    if not s:
        return varsayilan
    if s not in secenekler:
        raise AracHatasi(f"'{alan}' şunlardan biri olmalı: {', '.join(secenekler)}. Verilen: {deger!r}")
    return s


def _tekrar(deger: Any, ilk: date) -> str:
    try:
        t = tekrar_coz(str(deger or ""))
    except GorevHatasi as e:
        raise AracHatasi(str(e)) from e
    if t.startswith("aralik:"):
        raise AracHatasi("Takvimde tekrar: (boş) / gunluk / haftaici / haftalik / haftalik:pzt,car / aylik.")
    if t == "haftalik":
        t = "haftalik:" + GUN_KISALTMALARI[ilk.weekday()]
    return t


def tum_gun_saati(b: AracBaglami) -> tuple[int, int]:
    try:
        an = datetime.strptime(str(_ayar(b, "tum_gun_saati")).strip(), "%H:%M")
        return an.hour, an.minute
    except ValueError:
        return 9, 0


# ============================================================== tekrarlar
def tekrarlar(g: dict, bas: date, bit: date) -> list[date]:
    """Görevin [bas, bit] aralığına düşen günleri (tekrarsızsa yalnızca kendi günü)."""
    ilk = date.fromisoformat(g["tarih"])
    t = g.get("tekrar") or ""
    if not t:
        return [ilk] if bas <= ilk <= bit else []
    if g.get("tekrar_bitis"):
        bit = min(bit, date.fromisoformat(g["tekrar_bitis"]))
    bas = max(bas, ilk)
    if bas > bit:
        return []
    if t == "aylik":
        sonuc, yil, ay = [], bas.year, bas.month
        while True:
            gun = date(yil, ay, min(ilk.day, calendar.monthrange(yil, ay)[1]))
            if gun > bit:
                return sonuc
            if gun >= bas:
                sonuc.append(gun)
            yil, ay = (yil + 1, 1) if ay == 12 else (yil, ay + 1)
    if t == "gunluk":
        gunler = set(range(7))
    elif t == "haftaici":
        gunler = {0, 1, 2, 3, 4}
    else:
        gunler = {GUN_KISALTMALARI.index(x) for x in t.split(":", 1)[1].split(",")}
    return [bas + timedelta(days=i) for i in range((bit - bas).days + 1) if (bas + timedelta(days=i)).weekday() in gunler]


def tekrar_mi(g: dict, gun: date) -> bool:
    return gun in tekrarlar(g, gun, gun)


def durum(g: dict, gun: date) -> str:
    return (g.get("durumlar") or {}).get(gun.isoformat(), {}).get("durum", "bekliyor")


def baslangic(g: dict, gun: date, tum_gun: tuple[int, int]) -> datetime:
    if g.get("saat"):
        s, d = map(int, g["saat"].split(":"))
        return datetime(gun.year, gun.month, gun.day, s, d)
    return datetime(gun.year, gun.month, gun.day, *tum_gun)


def _bitis(g: dict, gun: date) -> datetime:
    if g.get("saat"):
        s, d = map(int, g["saat"].split(":"))
        return datetime(gun.year, gun.month, gun.day, s, d) + timedelta(minutes=g.get("sure_dk") or 0)
    return datetime(gun.year, gun.month, gun.day) + timedelta(days=1)


def ornekler(veri: dict, bas: date, bit: date, simdi: datetime) -> list[dict]:
    """Aralıktaki tüm tekrarlar, gün + saat sırasıyla (panel ve listeleme için)."""
    sonuc = []
    for g in veri["gorevler"]:
        for gun in tekrarlar(g, bas, bit):
            d = durum(g, gun)
            ayrinti = (g.get("durumlar") or {}).get(gun.isoformat(), {})
            sonuc.append({
                "id": g["id"], "tarih": gun.isoformat(), "saat": g.get("saat"), "baslik": g["baslik"],
                "sure_dk": g.get("sure_dk"), "not": g.get("not", ""), "kategori": g.get("kategori", "diger"),
                "oncelik": g.get("oncelik", "normal"), "hatirlatma_dk": g.get("hatirlatma_dk"),
                "tekrar": g.get("tekrar", ""), "durum": d, "yapilan_dk": ayrinti.get("sure_dk"),
                "durum_kim": ayrinti.get("kim"), "gecikti": d == "bekliyor" and _bitis(g, gun) < simdi,
                "olusturan": g.get("olusturan"), "degistiren": g.get("degistiren"),
            })
    sonuc.sort(key=lambda o: (o["tarih"], o["saat"] is not None, o["saat"] or "", o["id"]))
    return sonuc


def _gun_metni(gun: date, bugun: date | None = None) -> str:
    on = ""
    if bugun is not None:
        on = {0: "bugün, ", 1: "yarın, ", -1: "dün, "}.get((gun - bugun).days, "")
    return f"{on}{gun.day} {_AYLAR[gun.month - 1]} {_GUNLER[gun.weekday()]}"


def _satir(o: dict) -> str:
    zaman = o["saat"] or "tüm gün"
    if o["saat"] and o["sure_dk"]:
        zaman += f" ({o['sure_dk']} dk)"
    ekler = [_KATEGORI_ADI.get(o["kategori"], o["kategori"])]
    if o["oncelik"] != "normal":
        ekler.append(f"öncelik {_ONCELIK_ADI.get(o['oncelik'])}")
    if o["tekrar"]:
        from tavren.cekirdek.gorevler import tekrar_metni
        ekler.append(tekrar_metni(o["tekrar"]))
    if o["hatirlatma_dk"] is not None:
        ekler.append(f"{o['hatirlatma_dk']} dk önce hatırlat" if o["saat"] else "hatırlatmalı")
    hal = {"tamamlandi": " ✓ yapıldı" + (f" ({o['yapilan_dk']} dk)" if o["yapilan_dk"] else ""),
           "atlandi": " ↷ bu sefer atlandı"}.get(o["durum"], " ⚠ geçti, yapılmadı" if o["gecikti"] else "")
    kim = " [asistan ekledi]" if o["olusturan"] == "asistan" else ""
    metin = f"- #{o['id']} {zaman} · {o['baslik']} [{', '.join(ekler)}]{hal}{kim}"
    return metin + (f"\n    not: {o['not'][:200]}" if o["not"] else "")


def liste_metni(veri: dict, bas: date, bit: date, simdi: datetime) -> str:
    os_ = ornekler(veri, bas, bit, simdi)
    if not os_:
        return f"{_gun_metni(bas)} – {_gun_metni(bit)} arasında takvimde bir şey yok."
    satirlar, son = [], None
    for o in os_:
        if o["tarih"] != son:
            son = o["tarih"]
            satirlar.append(f"\n{_gun_metni(date.fromisoformat(son), simdi.date())}:")
        satirlar.append(_satir(o))
    return "\n".join(satirlar).strip()


# ============================================================== hatırlatma eşitleme
def _hatirlatma_metni(g: dict, gun: date, an: datetime, bas: datetime) -> str:
    if g.get("saat"):
        if an.date() == gun:
            fark = int((bas - an).total_seconds() // 60)
            kalan = "şimdi başlıyor" if fark <= 0 else (f"{fark // 60} saat {fark % 60} dakika kaldı".replace(" 0 dakika", "")
                                                        if fark >= 60 else f"{fark} dakika kaldı")
            metin = f"📅 {g['baslik']} — saat {g['saat']}, {kalan}."
        else:
            metin = f"📅 {g['baslik']} — {_gun_metni(gun, an.date())} saat {g['saat']}."
        son = " Hazırsan başlayabilirsin." if an.date() == gun and bas - an <= timedelta(minutes=5) else " Hazırlığını yapabilirsin."
    else:
        metin = f"📅 {'Bugün' if an.date() == gun else _gun_metni(gun, an.date()).capitalize()} için takviminde: {g['baslik']}."
        son = " Unutma."
    if g.get("not"):
        metin += f" Notun: {g['not'].splitlines()[0][:120].rstrip()}"
        return metin
    return metin + son


def _beklenen(g: dict, gun: date, tum_gun: tuple[int, int]) -> tuple[datetime, str] | None:
    """Bu tekrar için kurulması gereken hatırlatma: (yerel zaman, metin); gerekmiyorsa None."""
    dk = g.get("hatirlatma_dk")
    if dk is None or durum(g, gun) != "bekliyor" or not tekrar_mi(g, gun):
        return None
    bas = baslangic(g, gun, tum_gun)
    an = bas - timedelta(minutes=dk) if g.get("saat") else bas
    return an, _hatirlatma_metni(g, gun, an, bas)


def _siradaki_gun(g: dict, simdi: datetime, tum_gun: tuple[int, int]) -> date | None:
    """Başlangıcı henüz gelmemiş, atlanmamış/tamamlanmamış ilk tekrar."""
    for gun in tekrarlar(g, simdi.date() - timedelta(days=1), simdi.date() + timedelta(days=AZAMI_ARALIK_GUN)):
        if durum(g, gun) == "bekliyor" and baslangic(g, gun, tum_gun) > simdi:
            return gun
    return None


def esitle(b: AracBaglami, db, veri: dict, simdi_utc: datetime) -> dict[str, int]:
    """`gorevler` tablosundaki takvim hatırlatmalarını takvime uydurur. Kilit altında çağrılmalı."""
    simdi = simdi_utc.astimezone().replace(tzinfo=None)
    tum_gun = tum_gun_saati(b)
    telegram = bool(_ayar(b, "telegram"))
    gorevler = Gorevler(db)
    tablo = {g["id"]: g for g in veri["gorevler"]}
    siradaki = {g["id"]: _siradaki_gun(g, simdi, tum_gun) for g in veri["gorevler"] if g.get("hatirlatma_dk") is not None}
    tutulan: set[str] = set()
    sayac = {"iptal": 0, "kurulan": 0}
    for kayit in gorevler.bekleyenler():
        if not kayit.kaynak.startswith(KAYNAK_ONEKI):
            continue
        try:
            _, no, gun_s = kayit.kaynak.split(":", 2)
            g, gun = tablo.get(int(no)), date.fromisoformat(gun_s)
        except ValueError:
            g = gun = None
        beklenen = _beklenen(g, gun, tum_gun) if g is not None else None
        # Yalnızca sıradaki tekrarın hatırlatması durur; başlangıcı geçmiş ama henüz iletilmemiş olan da (panel
        # kapalıydı) bırakılır, zamanlayıcı geç de olsa iletir. İleriki bir tekrara ait kalmış kayıt iptal edilir.
        if beklenen is not None and gun != siradaki.get(g["id"]) and baslangic(g, gun, tum_gun) > simdi:
            beklenen = None
        from tavren.cekirdek.gorevler import utc_iso
        if (beklenen is not None and kayit.kaynak not in tutulan and kayit.tur == "hatirlatma"
                and kayit.ilk_zaman == utc_iso(beklenen[0]) and kayit.metin == beklenen[1]
                and kayit.telegram == telegram):
            tutulan.add(kayit.kaynak)
            continue
        if gorevler.iptal(kayit.id):
            sayac["iptal"] += 1
    for g in veri["gorevler"]:
        if (gun := siradaki.get(g["id"])) is None:
            continue
        anahtar = f"{KAYNAK_ONEKI}{g['id']}:{gun.isoformat()}"
        beklenen = _beklenen(g, gun, tum_gun)
        if anahtar in tutulan or beklenen is None or beklenen[0] < simdi - timedelta(seconds=50):
            continue  # zaten kurulu ya da hatırlatma anı geçti (görev yeni eklendi/değişti)
        from tavren.cekirdek.gorevler import utc_iso
        if db.execute("SELECT 1 FROM gorevler WHERE kaynak = ? AND ilk_zaman = ? AND durum = 'bitti'",
                      (anahtar, utc_iso(beklenen[0]))).fetchone():
            continue  # bu an icin hatirlatma zaten gitti; ikinci kez kurma
        try:
            gorevler.ekle("hatirlatma", beklenen[1], beklenen[0], simdi_utc, "", anahtar, telegram)
            sayac["kurulan"] += 1
        except GorevHatasi:
            pass
    return sayac


def hatirlatmalar(db) -> dict[int, str]:
    """Görev no -> bir sonraki kurulu hatırlatmanın UTC zamanı (panelde 🔔 göstermek için)."""
    sonuc: dict[int, str] = {}
    for kayit in Gorevler(db).bekleyenler():
        if kayit.kaynak.startswith(KAYNAK_ONEKI):
            with contextlib.suppress(ValueError):
                sonuc.setdefault(int(kayit.kaynak.split(":")[1]), kayit.zaman)
    return sonuc


_son_esitleme: dict[str, tuple[str, float]] = {}


def ZAMANLAYICI(kasa, db, simdi_utc: datetime) -> None:  # noqa: N802 - mod sözleşmesindeki ad
    """Panel zamanlayıcısının her turunda: veri değiştiyse ya da son eşitlemeden 60 sn geçtiyse eşitle.
    (Tekrarlayan görevin bir sonraki hatırlatması, öncekisi gidince burada kurulur.)"""
    b = AracBaglami(kasa=kasa, arama=None)  # type: ignore[arg-type]  # Politika aramaya bakmaz
    k = klasor(b)
    anahtar, imza = str(k), surum(k)
    onceki = _son_esitleme.get(anahtar)
    if onceki and onceki[0] == imza and time.monotonic() - onceki[1] < 60:
        return
    try:
        with kilit(k, bekleme=2.0):
            esitle(b, db, oku(k), simdi_utc)
    except AracHatasi:
        return  # biri yazıyor ya da dosya bozuk: bir sonraki turda yeniden denenir
    _son_esitleme[anahtar] = (imza, time.monotonic())


# ============================================================== araçlar
def _kim(b: AracBaglami) -> str:
    return "kullanici" if b.kaynak == "kullanici" else "asistan"


def _json_mu(g: dict) -> bool:
    return str(g.get("bicim") or "").lower() == "json"


def _bul(veri: dict, kimlik: Any) -> dict:
    try:
        no = int(kimlik)
    except (TypeError, ValueError):
        raise AracHatasi("'id' bir görev numarası olmalı (takvim_listele ile bak).") from None
    for g in veri["gorevler"]:
        if g["id"] == no:
            return g
    raise AracHatasi(f"#{no} numaralı görev yok (silinmiş olabilir; takvim_listele ile bak).")


def _alanlari_uygula(b: AracBaglami, g: dict, girdi: dict, yeni: bool) -> None:
    """Girdideki alanları doğrulayıp göreve yazar (düzenlemede yalnızca verilen alanlar)."""
    var = (lambda a: a in girdi) if not yeni else (lambda a: True)
    if var("baslik"):
        baslik = " ".join(str(girdi.get("baslik") or "").split())[:200]
        if not baslik:
            raise AracHatasi("'baslik' boş olamaz.")
        g["baslik"] = baslik
    if var("tarih"):
        if not girdi.get("tarih"):
            raise AracHatasi("'tarih' gerekli (YYYY-AA-GG).")
        g["tarih"] = _tarih(girdi["tarih"]).isoformat()
    if var("saat"):
        g["saat"] = _saat(girdi.get("saat"))
    if var("sure_dk"):
        g["sure_dk"] = _tamsayi_ya_da_yok(girdi.get("sure_dk"), "sure_dk", 1, 1440)
    if var("not"):
        g["not"] = str(girdi.get("not") or "").strip()[:2000]
    if var("kategori"):
        g["kategori"] = _secim(girdi.get("kategori"), KATEGORILER, "kategori", "diger")
    if var("oncelik"):
        g["oncelik"] = _secim(girdi.get("oncelik"), ONCELIKLER, "oncelik", "normal")
    if yeni and "hatirlatma_dk" not in girdi:
        v = _ayar(b, "varsayilan_hatirlatma_dk")
        g["hatirlatma_dk"] = v if g.get("saat") and v >= 0 else None
    elif "hatirlatma_dk" in girdi:
        g["hatirlatma_dk"] = _tamsayi_ya_da_yok(girdi.get("hatirlatma_dk"), "hatirlatma_dk", -1, 10080)
        if g["hatirlatma_dk"] == -1:
            g["hatirlatma_dk"] = None
    if var("tekrar") or "tarih" in girdi:
        g["tekrar"] = _tekrar(girdi.get("tekrar") if var("tekrar") else g.get("tekrar"), date.fromisoformat(g["tarih"]))
    if var("tekrar_bitis"):
        g["tekrar_bitis"] = _tarih(girdi["tekrar_bitis"], "tekrar_bitis").isoformat() if girdi.get("tekrar_bitis") else None
    if g.get("tekrar_bitis") and g["tekrar_bitis"] < g["tarih"]:
        raise AracHatasi("'tekrar_bitis' görevin ilk tarihinden önce olamaz.")
    if not g.get("tekrar"):
        g["tekrar_bitis"] = None
    else:  # ilk gün kurala uymuyorsa (ör. hafta içi + cumartesi) ilk uygun güne kaydır
        ilk = date.fromisoformat(g["tarih"])
        ilk_tekrar = next(iter(tekrarlar({**g, "tekrar_bitis": None}, ilk, ilk + timedelta(days=7))), ilk)
        g["tarih"] = ilk_tekrar.isoformat()


def _cakismalar(b: AracBaglami, veri: dict, g: dict, gun: date) -> list[str]:
    """Aynı gün süreleri kesişen saatli görevler."""
    if not g.get("saat"):
        return []
    varsayilan = _ayar(b, "varsayilan_sure_dk")
    def aralik(x: dict) -> tuple[datetime, datetime]:
        bas = baslangic(x, gun, (0, 0))
        return bas, bas + timedelta(minutes=x.get("sure_dk") or varsayilan)
    b1, s1 = aralik(g)
    sonuc = []
    for x in veri["gorevler"]:
        if x["id"] == g["id"] or not x.get("saat") or not tekrar_mi(x, gun) or durum(x, gun) != "bekliyor":
            continue
        b2, s2 = aralik(x)
        if b1 < s2 and b2 < s1:
            sonuc.append(f"#{x['id']} {x['saat']} {x['baslik']}")
    return sonuc


def _degistir(b: AracBaglami, islem) -> tuple[Any, dict, Path]:
    """Kilit altında oku → islem(veri) → yaz → hatırlatmaları eşitle."""
    k = klasor(b)
    with kilit(k):
        veri = oku(k)
        sonuc = islem(veri)
        yaz(k, veri)
        if b.arama is not None:
            esitle(b, b.arama.db, veri, b.saat())
    return sonuc, veri, k


def _cevap(g: dict, metin: str, **ek) -> str:
    return json.dumps({"mesaj": metin, **ek}, ensure_ascii=False) if _json_mu(g) else metin


def _hatirlatma_notu(b: AracBaglami, gorev: dict) -> str:
    if gorev.get("hatirlatma_dk") is None or b.arama is None:
        return ""
    zaman = hatirlatmalar(b.arama.db).get(gorev["id"])
    if not zaman:
        return "\nHatırlatma: sıradaki tekrar için hatırlatma anı geçmiş, kurulmadı."
    from tavren.cekirdek.gorevler import insan_zamani
    return f"\nHatırlatma {insan_zamani(zaman)} için kuruldu."


def _listele(b: AracBaglami, g: dict) -> str:
    simdi = _yerel_simdi(b.saat)
    bas = _tarih(g["baslangic"], "baslangic") if g.get("baslangic") else simdi.date()
    bit = _tarih(g["bitis"], "bitis") if g.get("bitis") else bas + timedelta(days=6)
    if bit < bas:
        raise AracHatasi("'bitis' 'baslangic'tan önce olamaz.")
    if (bit - bas).days > AZAMI_ARALIK_GUN:
        raise AracHatasi(f"En fazla {AZAMI_ARALIK_GUN} günlük aralık listelenir.")
    k = klasor(b)
    if _json_mu(g):
        s = surum(k)
        if g.get("surum") and str(g["surum"]) == s:
            return json.dumps({"degismedi": True, "surum": s})
        veri = oku(k)
        a = b.ayarlar()
        return json.dumps({
            "surum": s, "bugun": simdi.date().isoformat(), "simdi": simdi.isoformat(timespec="minutes"),
            "ornekler": ornekler(veri, bas, bit, simdi), "gorevler": veri["gorevler"],
            "hatirlatmalar": hatirlatmalar(b.arama.db) if b.arama is not None else {},
            "ayarlar": {x: a.al(f"mod_takvim.{x}") for x in ("varsayilan_hatirlatma_dk", "haftanin_ilk_gunu",
                                                              "ders_blogu_dk", "varsayilan_sure_dk", "tum_gun_saati")},
        }, ensure_ascii=False)
    return liste_metni(oku(k), bas, bit, simdi)


def _bugun(b: AracBaglami, g: dict) -> str:
    simdi = _yerel_simdi(b.saat)
    veri = oku(klasor(b))
    os_ = ornekler(veri, simdi.date(), simdi.date(), simdi)
    if not os_:
        return f"Bugün ({_gun_metni(simdi.date())}) takvimde bir şey yok."
    yapilan = sum(o["durum"] == "tamamlandi" for o in os_)
    ust = f"Bugün ({_gun_metni(simdi.date())}) takvimde {len(os_)} iş var, {yapilan} tanesi yapıldı:"
    return ust + "\n" + "\n".join(_satir(o) for o in os_)


def _ekle(b: AracBaglami, g: dict) -> str:
    kim, an = _kim(b), b.saat().isoformat(timespec="seconds")

    def islem(veri: dict) -> tuple[dict, list[str]]:
        gorev = {"id": veri["sonraki_id"], "durumlar": {}, "olusturan": kim, "olusturma": an,
                 "degistiren": kim, "degistirme": an}
        _alanlari_uygula(b, gorev, g, yeni=True)
        veri["sonraki_id"] += 1
        cakisma = _cakismalar(b, veri, gorev, date.fromisoformat(gorev["tarih"]))
        veri["gorevler"].append(gorev)
        return gorev, cakisma

    (gorev, cakisma), veri, _ = _degistir(b, islem)
    simdi = _yerel_simdi(b.saat)
    o = ornekler(veri, date.fromisoformat(gorev["tarih"]), date.fromisoformat(gorev["tarih"]), simdi)
    metin = "Eklendi: " + _satir(next(x for x in o if x["id"] == gorev["id"])).lstrip("- ")
    if cakisma:
        metin += "\nDikkat, aynı saatlerle çakışıyor: " + "; ".join(cakisma)
    metin += _hatirlatma_notu(b, gorev)
    return _cevap(g, metin, id=gorev["id"], cakisma=cakisma)


def _duzenle(b: AracBaglami, g: dict) -> str:
    kim, an = _kim(b), b.saat().isoformat(timespec="seconds")
    ozel = {"id", "bicim", "atla_tarih", "geri_al_tarih"}

    def islem(veri: dict) -> tuple[dict, list[str], list[str]]:
        gorev = _bul(veri, g.get("id"))
        yapilan = []
        if any(a not in ozel for a in g):
            _alanlari_uygula(b, gorev, g, yeni=False)
            yapilan.append("bilgiler güncellendi")
        if g.get("atla_tarih"):
            gun = _tarih(g["atla_tarih"], "atla_tarih")
            if not tekrar_mi(gorev, gun):
                raise AracHatasi(f"#{gorev['id']} {gun} günü yok (tekrar günü değil).")
            gorev.setdefault("durumlar", {})[gun.isoformat()] = {"durum": "atlandi", "zaman": an, "kim": kim}
            yapilan.append(f"{_gun_metni(gun)} tekrarı atlandı")
        if g.get("geri_al_tarih"):
            gun = _tarih(g["geri_al_tarih"], "geri_al_tarih")
            if (gorev.get("durumlar") or {}).pop(gun.isoformat(), None) is not None:
                yapilan.append(f"{_gun_metni(gun)} yeniden bekliyor")
        if not yapilan:
            raise AracHatasi("Değiştirilecek bir alan verilmedi.")
        gorev["degistiren"], gorev["degistirme"] = kim, an
        cakisma = _cakismalar(b, veri, gorev, date.fromisoformat(gorev["tarih"])) if "saat" in g or "tarih" in g else []
        return gorev, yapilan, cakisma

    (gorev, yapilan, cakisma), _, _ = _degistir(b, islem)
    metin = f"#{gorev['id']} {gorev['baslik']}: " + ", ".join(yapilan) + "."
    if cakisma:
        metin += "\nDikkat, aynı saatlerle çakışıyor: " + "; ".join(cakisma)
    metin += _hatirlatma_notu(b, gorev)
    return _cevap(g, metin, id=gorev["id"], cakisma=cakisma)


def _sil(b: AracBaglami, g: dict) -> str:
    kim, an = _kim(b), b.saat().isoformat(timespec="seconds")

    def islem(veri: dict) -> dict:
        gorev = _bul(veri, g.get("id"))
        k = klasor(b)
        yol = k / SILINEN_DOSYASI
        try:
            silinen = json.loads(yol.read_text(encoding="utf-8")) if yol.is_file() else []
            if not isinstance(silinen, list):
                raise ValueError("liste değil")
        except (OSError, ValueError) as e:
            raise AracHatasi(f"{SILINEN_DOSYASI} okunamadı ({e}); yedeklenemeyen görevi silmiyorum.") from e
        silinen.append({"silinme": an, "silen": kim, "gorev": gorev})
        _atomik_yaz(yol, json.dumps(silinen, ensure_ascii=False, indent=1))  # önce yedek, sonra silme
        veri["gorevler"].remove(gorev)
        return gorev

    gorev, _, k = _degistir(b, islem)
    tekrar = " (tüm tekrarlarıyla)" if gorev.get("tekrar") else ""
    return _cevap(g, f"Silindi: #{gorev['id']} {gorev['baslik']}{tekrar}. Yedeği {Politika(b).gorunen(k / SILINEN_DOSYASI)} "
                     "dosyasında; hatırlatması da iptal edildi.", id=gorev["id"])


def _tamamla(b: AracBaglami, g: dict) -> str:
    kim, an = _kim(b), b.saat().isoformat(timespec="seconds")
    simdi = _yerel_simdi(b.saat)

    def islem(veri: dict) -> tuple[dict, date, bool]:
        gorev = _bul(veri, g.get("id"))
        if g.get("tarih"):
            gun = _tarih(g["tarih"])
        else:
            gun = simdi.date() if gorev.get("tekrar") else date.fromisoformat(gorev["tarih"])
        if not tekrar_mi(gorev, gun):
            raise AracHatasi(f"#{gorev['id']} {gun} günü yok (tekrar günü değil). 'tarih' ver.")
        durumlar = gorev.setdefault("durumlar", {})
        if str(g.get("geri_al") or "").lower() in ("true", "1", "evet") or g.get("geri_al") is True:
            durumlar.pop(gun.isoformat(), None)
            return gorev, gun, False
        sure = _tamsayi_ya_da_yok(g.get("sure_dk"), "sure_dk", 0, 1440)
        durumlar[gun.isoformat()] = {"durum": "tamamlandi", "sure_dk": sure, "zaman": an, "kim": kim}
        gorev["degistiren"], gorev["degistirme"] = kim, an
        return gorev, gun, True

    (gorev, gun, yapildi), _, _ = _degistir(b, islem)
    if not yapildi:
        return _cevap(g, f"#{gorev['id']} {gorev['baslik']} ({_gun_metni(gun)}) yeniden yapılmadı olarak işaretlendi.")
    sure = f", {g.get('sure_dk')} dk çalışıldı" if g.get("sure_dk") not in (None, "") else ""
    return _cevap(g, f"Yapıldı: #{gorev['id']} {gorev['baslik']} ({_gun_metni(gun)}{sure}).", id=gorev["id"])


# ---------------------------------------------------------------- .ics
def _ics_kacis(metin: str) -> str:
    return str(metin).replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r", "").replace("\n", "\\n")


def _katla(satir: str) -> list[str]:
    """RFC 5545: satırlar 75 baytta katlanır (devam satırı boşlukla başlar)."""
    parcalar, simdiki = [], ""
    for c in satir:
        if len((simdiki + c).encode("utf-8")) > (75 if not parcalar else 74):
            parcalar.append(simdiki)
            simdiki = c
        else:
            simdiki += c
    parcalar.append(simdiki)
    return [parcalar[0]] + [" " + p for p in parcalar[1:]]


def ics_uret(veri: dict, simdi: datetime, tum_gun: tuple[int, int], kasa_kimligi: str) -> str:
    damga = simdi.strftime("%Y%m%dT%H%M%S")
    satirlar = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Krayen Asistan//Takvim//TR", "CALSCALE:GREGORIAN",
                "X-WR-CALNAME:Takvim"]
    sinir = (simdi - timedelta(days=60)).date().isoformat()
    for g in veri["gorevler"]:
        if not g.get("tekrar") and g["tarih"] < sinir:
            continue
        ilk = date.fromisoformat(g["tarih"])
        ev = ["BEGIN:VEVENT", f"UID:takvim-{g['id']}-{kasa_kimligi[:8]}@krayen", f"DTSTAMP:{damga}",
              f"SUMMARY:{_ics_kacis(g['baslik'])}", f"CATEGORIES:{_KATEGORI_ADI.get(g.get('kategori'), 'diğer')}",
              f"PRIORITY:{ {'yuksek': 1, 'normal': 5, 'dusuk': 9}.get(g.get('oncelik'), 5) }"]
        if g.get("not"):
            ev.append(f"DESCRIPTION:{_ics_kacis(g['not'])}")
        if g.get("saat"):
            bas = baslangic(g, ilk, tum_gun)
            ev += [f"DTSTART:{bas:%Y%m%dT%H%M%S}", f"DURATION:PT{g.get('sure_dk') or 30}M"]
        else:
            ev += [f"DTSTART;VALUE=DATE:{ilk:%Y%m%d}", f"DTEND;VALUE=DATE:{ilk + timedelta(days=1):%Y%m%d}"]
        t = g.get("tekrar") or ""
        if t:
            kural = {"gunluk": "FREQ=DAILY", "haftaici": "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR",
                     "aylik": f"FREQ=MONTHLY;BYMONTHDAY={ilk.day}" if ilk.day <= 28 else "FREQ=MONTHLY;BYMONTHDAY=-1"}.get(t)
            if kural is None:
                kural = "FREQ=WEEKLY;BYDAY=" + ",".join(_ICS_GUN[x] for x in t.split(":", 1)[1].split(","))
            if g.get("tekrar_bitis"):
                kural += f";UNTIL={date.fromisoformat(g['tekrar_bitis']):%Y%m%d}T235959"
            ev.append("RRULE:" + kural)
            atlanan = sorted(gun for gun, d in (g.get("durumlar") or {}).items() if d.get("durum") == "atlandi")
            for gun_s in atlanan:
                gun = date.fromisoformat(gun_s)
                ev.append(f"EXDATE:{baslangic(g, gun, tum_gun):%Y%m%dT%H%M%S}" if g.get("saat") else f"EXDATE;VALUE=DATE:{gun:%Y%m%d}")
        if g.get("hatirlatma_dk") is not None:
            tetik = f"-PT{g['hatirlatma_dk']}M" if g.get("saat") else f"PT{tum_gun[0]}H{tum_gun[1]}M"
            ev += ["BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{_ics_kacis(g['baslik'])}", f"TRIGGER:{tetik}", "END:VALARM"]
        ev.append("END:VEVENT")
        satirlar += ev
    satirlar.append("END:VCALENDAR")
    return "\r\n".join(p for s in satirlar for p in _katla(s)) + "\r\n"


def _ics(b: AracBaglami, g: dict) -> str:
    k = klasor(b)
    simdi = _yerel_simdi(b.saat)
    icerik = ics_uret(oku(k), simdi, tum_gun_saati(b), b.kasa.kimlik)
    _atomik_yaz(k / ICS_DOSYASI, icerik)
    yol = Politika(b).gorunen(k / ICS_DOSYASI)
    metin = (f"Takvim {yol} dosyasına aktarıldı (tekrarlar, atlananlar ve hatırlatmalar dahil). Telefona eklemek için "
             "panelde Takvim → ⋯ → .ics indir; dosya açılınca telefonun takvimi içe aktarır.")
    return json.dumps({"mesaj": metin, "dosya": yol, "icerik": icerik}, ensure_ascii=False) if _json_mu(g) else metin


# ---------------------------------------------------------------- araç tanımları
_ALANLAR = {
    "baslik": {"type": "string"},
    "tarih": {"type": "string", "description": "YYYY-AA-GG; tekrarlıysa ilk gün"},
    "saat": {"type": "string", "description": "SS:DD; boş = tüm gün"},
    "sure_dk": {"type": "integer"},
    "not": {"type": "string"},
    "kategori": {"type": "string", "enum": list(KATEGORILER)},
    "oncelik": {"type": "string", "enum": list(ONCELIKLER), "description": "varsayılan normal"},
    "hatirlatma_dk": {"type": ["integer", "null"], "description": "kaç dk önce (0 = tam saatinde); null = yok; verilmezse ayardaki varsayılan"},
    "tekrar": {"type": "string", "description": "boş = bir kez; gunluk, haftaici, haftalik, haftalik:pzt,car, aylik"},
    "tekrar_bitis": {"type": "string", "description": "YYYY-AA-GG"},
}
_IZIN = "izinler.gorev"

ARACLAR = (
    AracTanimi(
        "takvim_listele",
        "Takvimi gün gün listeler (tekrarlar açılmış, durumlar işaretli, #numaralarla). Eklemeden önce o güne bakmak ve düzenlenecek görevin numarası için.",
        {"type": "object", "properties": {
            "baslangic": {"type": "string", "description": "YYYY-AA-GG, varsayılan bugün"},
            "bitis": {"type": "string", "description": "YYYY-AA-GG, varsayılan +6 gün"},
        }},
        _listele, "gorev"),
    AracTanimi(
        "takvim_bugun",
        "Bugünün takvimi (saat sırasıyla). Sabah özeti / günlük planda da çağır.",
        {"type": "object", "properties": {}},
        _bugun, "gorev"),
    AracTanimi(
        "takvim_ekle",
        "Takvime görev/randevu ekler; hatırlatmasını kendisi kurar (ayrıca gorev_kur ÇAĞIRMA). Çakışmayı söyler. Tarih/saat belirsizse sor.",
        {"type": "object", "properties": {**_ALANLAR, "toplu": TOPLU}, "required": ["baslik", "tarih"]},
        _ekle, "gorev", izin_ayari=_IZIN, gunlukle=True),
    AracTanimi(
        "takvim_duzenle",
        "Görevi numarasıyla değiştirir; yalnızca verilen alanlar değişir (saat '' = tüm gün, hatirlatma_dk null = yok). Tekrarlının tek gününü atla_tarih ile atla, geri_al_tarih ile geri al.",
        {"type": "object", "properties": {
            "id": {"type": "integer", "description": "takvim_listele'deki #"}, **_ALANLAR,
            "atla_tarih": {"type": "string", "description": "YYYY-AA-GG"},
            "geri_al_tarih": {"type": "string", "description": "YYYY-AA-GG"},
            "toplu": TOPLU,
        }, "required": ["id"]},
        _duzenle, "gorev", izin_ayari=_IZIN, gunlukle=True),
    AracTanimi(
        "takvim_sil",
        "Görevi numarasıyla siler (tekrarlıysa hepsi; tek gün için takvim_duzenle atla_tarih). Önce kullanıcıya sor.",
        {"type": "object", "properties": {"id": {"type": "integer"}}, "required": ["id"]},
        _sil, "gorev", izin_ayari=_IZIN, gunlukle=True),
    AracTanimi(
        "takvim_tamamla",
        "Görevi o gün için yapıldı işaretler (sure_dk = çalışılan dakika); geri_al=true kaldırır.",
        {"type": "object", "properties": {
            "id": {"type": "integer"},
            "tarih": {"type": "string", "description": "YYYY-AA-GG; varsayılan bugün / görevin günü"},
            "sure_dk": {"type": "integer"},
            "geri_al": {"type": "boolean"},
            "toplu": TOPLU,
        }, "required": ["id"]},
        _tamamla, "gorev", izin_ayari=_IZIN, gunlukle=True),
    AracTanimi(
        "takvim_ics",
        "Takvimi .ics dosyasına aktarır (telefon takvimi için).",
        {"type": "object", "properties": {}},
        _ics, "gorev"),
)
