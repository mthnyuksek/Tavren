"""Yapılacaklar Listesi modu: kullanıcının ve asistanın işleri için kart ve sütunlu pano.

Veri: <kasa>/Sistem/Mod_Verisi/yapilacaklar/liste.json. Panel ve asistanın MCP süreci aynı dosyayı yazdığı için her
değişiklik `_degistir` içinde yapılır (kilit dosyası + `os.replace`). Kartların sırası listedeki sıradır.

Başlatma: kart metni asistana talimat olarak gider, bu yüzden asistanı yalnızca kullanıcının panelde bastığı düğme
uyandırır. `yapilacaklar_baslat` modele verilmez (grup "ic") ve ayrıca `b.kaynak`ı denetler. Sekme, kullanıcının gördüğü
metnin imzasını gönderir: kart o arada değiştiyse başlamaz. Başlatılmış kartın metnini asistan değiştiremez.

Sohbetten istenen işi asistan `yapilacaklar_duzenle(yapiliyor=true)` ile aynı "basladi" durumuna alır; bu yalnızca bir
işarettir, kimseyi uyandırmaz ve yalnızca asistanın kartında çalışır.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import time
from pathlib import Path

from tavren.araclar.kayit import TOPLU, AracBaglami, AracHatasi, AracTanimi
from tavren.depolama.metin import normallestir

SAHIPLER = {"kullanici": "kullanıcının", "asistan": "asistanın"}
DURUMLAR = {"bekliyor": "bekliyor", "basladi": "başlatıldı", "tamam": "tamamlandı"}
AZAMI = {"baslik": 160, "aciklama": 4000, "not": 600, "kategori": 40}
AZAMI_KART = 2000
AZAMI_KATEGORI = 50
AZAMI_BASLATMA = 10            # tek uyandırmada; talimat `uyandirma.azami_karakter` (2000) içinde kalsın
LISTE_SINIRI = 60              # modele tek seferde dönen kart
KILIT_BEKLEME_SN = 8.0
BAYAT_KILIT_SN = 30.0


# ------------------------------------------------------------------ dosya
def _dosya(b: AracBaglami) -> Path:
    return b.veri_klasoru() / "liste.json"


def _oku(b: AracBaglami) -> dict:
    try:
        veri = json.loads(_dosya(b).read_text(encoding="utf-8"))
        if not (veri["kategoriler"] and isinstance(veri["kartlar"], list) and isinstance(veri["sonraki_id"], int)):
            raise ValueError("beklenen biçimde değil")
        return veri
    except FileNotFoundError:
        return {"sonraki_id": 2, "kategoriler": [{"id": 1, "ad": "Genel"}], "kartlar": []}
    except (ValueError, KeyError, TypeError) as e:
        raise AracHatasi(f"liste.json okunamadı ({e}); üzerine yazmıyorum.") from e


@contextlib.contextmanager
def _kilit(b: AracBaglami):
    yol = b.veri_klasoru() / "liste.kilit"
    son = time.monotonic() + KILIT_BEKLEME_SN
    while True:
        try:
            os.close(os.open(yol, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            break
        except (FileExistsError, PermissionError):  # PermissionError: Windows'ta silinmekte olan kilit
            with contextlib.suppress(OSError):
                if time.time() - yol.stat().st_mtime > BAYAT_KILIT_SN:  # çöken süreçten kalmış
                    yol.unlink()
            if time.monotonic() > son:
                raise AracHatasi("Liste şu an başka bir işlemce yazılıyor; birazdan yeniden dene.") from None
            time.sleep(0.03)
    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            yol.unlink()


@contextlib.contextmanager
def _degistir(b: AracBaglami):
    """Veriyi kilit altında okur, blok hatasız biterse yazar."""
    with _kilit(b):
        veri = _oku(b)
        yield veri
        gecici = _dosya(b).with_suffix(".tmp")
        gecici.write_text(json.dumps(veri, ensure_ascii=False, indent=1), encoding="utf-8")
        for deneme in range(40):  # Windows: dosyayı o an okuyan varsa replace kısa süre reddedilir
            try:
                os.replace(gecici, _dosya(b))
                return
            except PermissionError:
                if deneme == 39:
                    raise
                time.sleep(0.05)


def _surum(b: AracBaglami) -> str:
    try:
        s = _dosya(b).stat()
        return f"{s.st_mtime_ns}-{s.st_size}"
    except OSError:
        return "0"


# ------------------------------------------------------------------ yardımcılar
def _simdi(b: AracBaglami) -> str:
    return b.saat().astimezone().strftime("%Y-%m-%d %H:%M")


def _metin(g: dict, alan: str, bos_olur: bool = True) -> str:
    ham = str(g.get(alan) or "")
    metin = ham.strip() if alan == "aciklama" else " ".join(ham.split())
    if not metin and not bos_olur:
        raise AracHatasi(f"{alan} boş olamaz.")
    if len(metin) > AZAMI[alan]:
        raise AracHatasi(f"{alan} en fazla {AZAMI[alan]} karakter olabilir ({len(metin)} verildi).")
    return metin


def _sahip(deger) -> str:
    if deger not in SAHIPLER:
        raise AracHatasi("sahip 'kullanici' ya da 'asistan' olmalı.")
    return deger


def _kart(veri: dict, no) -> dict:
    try:
        no = int(str(no).lstrip("#"))
    except ValueError:
        raise AracHatasi("id kartın numarası olmalı.") from None
    k = next((k for k in veri["kartlar"] if k["id"] == no), None)
    if k is None:
        raise AracHatasi(f"#{no} numaralı kart yok.")
    return k


def _kategori(veri: dict, deger) -> dict:
    """Sekme kategoriyi numarasıyla, asistan adıyla verir (büyük/küçük ve Türkçe harf farkı önemsiz)."""
    if isinstance(deger, int):
        k = next((k for k in veri["kategoriler"] if k["id"] == deger), None)
    else:
        ad = normallestir(" ".join(str(deger or "").split()))
        k = next((k for k in veri["kategoriler"] if normallestir(k["ad"]) == ad), None)
    if k is None:
        raise AracHatasi(f"'{deger}' kategorisi yok. Var olanlar: " + ", ".join(x["ad"] for x in veri["kategoriler"]))
    return k


def _imza(k: dict) -> str:
    """Asistana talimat olacak metnin özeti: kullanıcının gördüğü ile başlatılan aynı mı?"""
    return hashlib.sha256(json.dumps([k["sahip"], k["baslik"], k["aciklama"]]).encode()).hexdigest()[:16]


def _beklet(k: dict) -> None:
    k.update(durum="bekliyor", baslama="", bitis="")


# ------------------------------------------------------------------ asistanın ve sekmenin araçları
def _listele(b: AracBaglami, g: dict) -> str:
    veri = _oku(b)
    adlar = {k["id"]: k["ad"] for k in veri["kategoriler"]}
    if g.get("id") is not None:
        k = _kart(veri, g["id"])
        satirlar = [f"#{k['id']} {k['baslik']}", f"Sahip: {k['sahip']} · Kategori: {adlar[k['kategori']]} · "
                    f"Durum: {DURUMLAR[k['durum']]} · Ekleyen: {k['ekleyen']}, {k['olusturma']}"]
        satirlar += [f"Not: {k['not']}"] if k["not"] else []
        return "\n".join(satirlar + ["", k["aciklama"] or "(açıklama yok; iş başlıktan ibaret)"])
    tamam = g.get("tamamlananlar") is True
    kartlar = [k for k in veri["kartlar"] if (k["durum"] == "tamam") is tamam]
    if g.get("sahip"):
        kartlar = [k for k in kartlar if k["sahip"] == _sahip(g["sahip"])]
    if g.get("kategori"):
        no = _kategori(veri, g["kategori"])["id"]
        kartlar = [k for k in kartlar if k["kategori"] == no]
    if tamam:
        kartlar.sort(key=lambda k: k["bitis"], reverse=True)
    satirlar = ["Kategoriler: " + ", ".join(adlar.values())]
    for sahip, ad in SAHIPLER.items():
        if bunlar := [k for k in kartlar[:LISTE_SINIRI] if k["sahip"] == sahip]:
            satirlar += ["", f"{ad.capitalize()} işleri ({sahip}):"]
            satirlar += [f"#{k['id']} [{adlar[k['kategori']]}] {k['baslik']} · {DURUMLAR[k['durum']]}"
                         + (f" {k['bitis']}" if tamam else "") + (" · açıklaması var" if k["aciklama"] else "")
                         for k in bunlar]
    if not kartlar:
        satirlar.append("Tamamlanan iş yok." if tamam else "Açık iş yok.")
    if len(kartlar) > LISTE_SINIRI:
        satirlar.append(f"… {len(kartlar) - LISTE_SINIRI} kart daha var; sahip ya da kategori ile daralt.")
    return "\n".join(satirlar)


def _ekle(b: AracBaglami, g: dict) -> str:
    baslik, aciklama, sahip = _metin(g, "baslik", False), _metin(g, "aciklama"), _sahip(g.get("sahip"))
    with _degistir(b) as veri:
        if len(veri["kartlar"]) >= AZAMI_KART:
            raise AracHatasi(f"En fazla {AZAMI_KART} kart olabilir; eski kartlar panelden silinmeli.")
        kat = _kategori(veri, g["kategori"]) if g.get("kategori") else veri["kategoriler"][0]
        no = veri["sonraki_id"]
        veri["sonraki_id"] = no + 1
        veri["kartlar"].append({
            "id": no, "sahip": sahip, "kategori": kat["id"], "baslik": baslik, "aciklama": aciklama,
            "durum": "bekliyor", "not": "", "ekleyen": "kullanici" if b.kaynak == "kullanici" else "asistan",
            "olusturma": _simdi(b), "baslama": "", "bitis": ""})
    return f"#{no} eklendi: {baslik} ({SAHIPLER[sahip]} işi, {kat['ad']})."


def _duzenle(b: AracBaglami, g: dict) -> str:
    with _degistir(b) as veri:
        k = _kart(veri, g.get("id"))
        yeni = {}
        if g.get("baslik") is not None:
            yeni["baslik"] = _metin(g, "baslik", False)
        if g.get("aciklama") is not None:
            yeni["aciklama"] = _metin(g, "aciklama")
        if g.get("sahip") is not None:
            yeni["sahip"] = _sahip(g["sahip"])
        yeni = {a: d for a, d in yeni.items() if d != k[a]}
        if k["durum"] == "basladi" and yeni and ("sahip" in yeni or b.kaynak != "kullanici"):
            raise AracHatasi(f"#{k['id']} başlatılmış: "
                             + ("sahibi değişmez." if b.kaynak == "kullanici" else "metni ve sahibi değişmez.")
                             + " Önce bekliyora alınmalı.")
        if g.get("not") is not None:
            yeni["not"] = _metin(g, "not")
        if g.get("kategori") is not None:
            yeni["kategori"] = _kategori(veri, g["kategori"])["id"]
        k.update(yeni)
        if g.get("yapiliyor") is True:  # yalnızca işaret: uyandırma yok
            if g.get("beklet") is True:
                raise AracHatasi("yapiliyor ve beklet birlikte verilemez.")
            if k["sahip"] != "asistan":
                raise AracHatasi(f"#{k['id']} asistanın işi değil.")
            if k["durum"] == "tamam":
                raise AracHatasi(f"#{k['id']} zaten {DURUMLAR[k['durum']]}.")
            if k["durum"] == "bekliyor":
                k.update(durum="basladi", baslama=_simdi(b), **{"not": yeni.get("not", "")})
        if g.get("beklet") is True and k["durum"] == "basladi":
            _beklet(k)
        kat = _kategori(veri, k["kategori"])["ad"]
    return f"#{k['id']} güncellendi: {k['baslik']} ({SAHIPLER[k['sahip']]} işi, {kat}, {DURUMLAR[k['durum']]})."


def _tamamla(b: AracBaglami, g: dict) -> str:
    with _degistir(b) as veri:
        k = _kart(veri, g.get("id"))
        if g.get("geri_al") is True:
            if k["durum"] == "tamam":
                _beklet(k)
            return f"#{k['id']} {DURUMLAR[k['durum']]}: {k['baslik']}"
        if g.get("not"):
            k["not"] = _metin(g, "not")
        if k["durum"] != "tamam":
            k.update(durum="tamam", bitis=_simdi(b))
    return f"#{k['id']} tamamlandı: {k['baslik']}"


def _kategori_isle(b: AracBaglami, g: dict) -> str:
    islem = g.get("islem")
    if islem not in ("ekle", "adlandir", "sil"):
        raise AracHatasi("islem 'ekle', 'adlandir' ya da 'sil' olmalı.")
    with _degistir(b) as veri:
        liste = veri["kategoriler"]
        kat = None if islem == "ekle" else _kategori(veri, g.get("kategori"))
        if islem == "sil":
            if len(liste) == 1:
                raise AracHatasi("Son kategori silinemez.")
            kalan = [k for k in liste if k is not kat]
            hedef = _kategori(veri, g["hedef"]) if g.get("hedef") else kalan[0]
            if hedef is kat:
                raise AracHatasi("hedef, silinen kategorinin kendisi olamaz.")
            tasinan = [k for k in veri["kartlar"] if k["kategori"] == kat["id"]]
            for k in tasinan:
                k["kategori"] = hedef["id"]
            veri["kategoriler"] = kalan
            return f"'{kat['ad']}' silindi" + (f"; {len(tasinan)} kart '{hedef['ad']}' kategorisine taşındı." if tasinan else ".")
        ad = _metin({"kategori": g.get("ad")}, "kategori")
        if not ad:
            raise AracHatasi("ad boş olamaz.")
        if any(normallestir(k["ad"]) == normallestir(ad) for k in liste if k is not kat):
            raise AracHatasi(f"'{ad}' adında bir kategori zaten var.")
        if kat is not None:
            eski, kat["ad"] = kat["ad"], ad
            return f"'{eski}' artık '{ad}'."
        if len(liste) >= AZAMI_KATEGORI:
            raise AracHatasi(f"En fazla {AZAMI_KATEGORI} kategori olabilir.")
        liste.append({"id": veri["sonraki_id"], "ad": ad})
        veri["sonraki_id"] += 1
    return f"'{ad}' kategorisi eklendi."


# ------------------------------------------------------------------ yalnızca sekmenin araçları (modele verilmez)
def _panel(b: AracBaglami, g: dict) -> str:
    surum = _surum(b)  # okumadan önce: arada yazılırsa sonraki yoklama yeniden okur
    if g.get("surum") == surum:
        return "{}"
    veri = _oku(b)
    return json.dumps({"surum": surum, "kategoriler": veri["kategoriler"],
                       "kartlar": [{**k, "imza": _imza(k)} for k in veri["kartlar"]]}, ensure_ascii=False)


def _tasi(b: AracBaglami, g: dict) -> str:
    """Kartı kategoriye, `once` numaralı kartın önüne (yoksa sona) koyar."""
    with _degistir(b) as veri:
        k = _kart(veri, g.get("id"))
        k["kategori"] = _kategori(veri, g.get("kategori"))["id"]
        if g.get("once") != k["id"]:
            veri["kartlar"].remove(k)
            sira = next((i for i, x in enumerate(veri["kartlar"]) if x["id"] == g.get("once")), len(veri["kartlar"]))
            veri["kartlar"].insert(sira, k)
    return "tamam"


def _kategori_tasi(b: AracBaglami, g: dict) -> str:
    """Sütunu `once` numaralı sütunun önüne (null: sona) koyar. Sütun bu arada silindiyse sıra değişmez."""
    with _degistir(b) as veri:
        kat = _kategori(veri, g.get("kategori"))
        once = g.get("once")
        hedef = None if once is None else _kategori(veri, once)
        if hedef is not kat:
            liste = veri["kategoriler"]
            liste.remove(kat)
            liste.insert(len(liste) if hedef is None else liste.index(hedef), kat)
    return "tamam"


def _sil(b: AracBaglami, g: dict) -> str:
    with _degistir(b) as veri:
        k = _kart(veri, g.get("id"))
        veri["kartlar"].remove(k)
    return f"#{k['id']} silindi."


def _talimat(kartlar: list[dict]) -> str:
    cok = len(kartlar) > 1
    kisa = [k["baslik"] if len(k["baslik"]) <= 70 else k["baslik"][:69] + "…" for k in kartlar]
    return "\n".join([
        f"Kullanıcı Yapılacaklar sekmesinde senin {len(kartlar)} işini başlattı:",
        *(f"- #{k['id']} {ad}" for k, ad in zip(kartlar, kisa)),
        "",
        "Hemen başla. " + ("Her kartın" if cok else "Kartın") + " tam metnini yapilacaklar_listele(id=...) ile oku ve işi yap.",
        "Gerekirse (uzun ya da ağır işse) önce claude_limit ile limite bak."
        + (" İşlerin sırasını kalan limite göre kendin belirle." if cok else ""),
        "Biten işi hemen yapilacaklar_tamamla(id, not=kısa sonuç) ile tamamlandı işaretle. Yapamadığın ya da limite "
        "sığmayan işi tamamlandı işaretleme: yapilacaklar_duzenle(id, beklet=true, not=neden) ile bekliyora al ve söyle.",
        "Ayrıntı: yapilacaklar skill'i.",
    ])


def _baslat(b: AracBaglami, g: dict) -> str:
    if b.kaynak != "kullanici":
        raise AracHatasi("İşi yalnızca kullanıcı, paneldeki düğmeyle başlatabilir.")
    istenen = g.get("kartlar")
    if not isinstance(istenen, list) or not all(isinstance(i, dict) for i in istenen) or not istenen:
        raise AracHatasi("Başlatılacak kart seçilmedi.")
    if len(istenen) > AZAMI_BASLATMA:
        raise AracHatasi(f"Tek seferde en fazla {AZAMI_BASLATMA} iş başlatılabilir.")
    kimlik = os.urandom(8).hex()  # uyandırma olmazsa yalnızca bu basışın başlattıkları geri alınır
    with _degistir(b) as veri:
        kartlar = []
        for i in istenen:  # biri uymuyorsa hiçbiri başlamaz (blok hata verince yazılmaz)
            k = _kart(veri, i.get("id"))
            if k["sahip"] != "asistan":
                raise AracHatasi(f"#{k['id']} asistanın işi değil.")
            if k["durum"] != "bekliyor":
                raise AracHatasi(f"#{k['id']} zaten {DURUMLAR[k['durum']]}.")
            if i.get("imza") != _imza(k):
                raise AracHatasi(f"#{k['id']} siz bakarken değişmiş; yeni metnini görüp yeniden başlatın.")
            k.update(durum="basladi", baslama=_simdi(b), basis=kimlik, **{"not": ""})
            kartlar.append(k)
    try:
        b.uyandir(_talimat(kartlar))
    except Exception:
        with _degistir(b) as veri:
            for k in veri["kartlar"]:
                if k["durum"] == "basladi" and k.get("basis") == kimlik:
                    _beklet(k)
        raise
    return f"{len(kartlar)} iş başlatıldı."


NO = {"type": "integer", "description": "kart numarası"}
SAHIP = {"type": "string", "enum": list(SAHIPLER), "description": "işi kim yapacak"}
KATEGORI = {"type": "string", "description": "kategori adı"}


def _tanim(ad: str, aciklama: str, alanlar: dict, islev, gerekli: tuple = (), grup: str = "mod", gunluk: bool = True):
    sema = {"type": "object", "properties": alanlar}
    if gerekli:
        sema["required"] = list(gerekli)
    return AracTanimi(f"yapilacaklar_{ad}", aciklama, sema, islev, grup, gunlukle=gunluk)


ARACLAR = (
    _tanim("listele", "Yapılacaklar panosundaki açık işler ve kategoriler; id verilirse kartın tam metni.",
           {"id": NO, "sahip": SAHIP, "kategori": KATEGORI, "tamamlananlar": {"type": "boolean"}, "toplu": TOPLU},
           _listele, gunluk=False),
    _tanim("ekle", "Yapılacaklar panosuna iş kartı ekler. Asistanın kartını yalnızca kullanıcı panelden başlatır.",
           {"baslik": {"type": "string"}, "sahip": SAHIP, "kategori": KATEGORI, "aciklama": {"type": "string"},
            "toplu": TOPLU}, _ekle, ("baslik", "sahip")),
    _tanim("duzenle", "Kartı düzenler, başka kategoriye taşır ya da durumunu işaretler; yalnızca değişen alanları ver.",
           {"id": NO, "baslik": {"type": "string"}, "aciklama": {"type": "string"}, "sahip": SAHIP, "kategori": KATEGORI,
            "not": {"type": "string"}, "beklet": {"type": "boolean", "description": "başlatılmış işi bekliyora al"},
            "yapiliyor": {"type": "boolean", "description": "kullanıcının sohbette istediği kendi kartına şimdi başlarken "
                          "panoda 'başlatıldı' göster; sıradaki, henüz başlamadığın işe verme"},
            "toplu": TOPLU}, _duzenle, ("id",)),
    _tanim("tamamla", "Kartı tamamlandı işaretler (geri_al: işareti kaldırır).",
           {"id": NO, "not": {"type": "string", "description": "kısa sonuç"}, "geri_al": {"type": "boolean"},
            "toplu": TOPLU}, _tamamla, ("id",)),
    _tanim("kategori", "Pano kategorisi ekler, adlandırır, siler (silinenin kartları hedefe taşınır).",
           {"islem": {"type": "string", "enum": ["ekle", "adlandir", "sil"]}, "ad": {"type": "string", "description": "yeni ad"},
            "kategori": {"type": "string", "description": "adlandırılacak/silinecek kategori"},
            "hedef": {"type": "string"}}, _kategori_isle, ("islem",)),
    _tanim("panel", "Sekme: tüm pano.", {}, _panel, grup="ic", gunluk=False),
    _tanim("tasi", "Sekme: sürükleyip bırakma.", {}, _tasi, grup="ic", gunluk=False),
    _tanim("kategori_tasi", "Sekme: sütunun yerini değiştirir.", {}, _kategori_tasi, grup="ic", gunluk=False),
    _tanim("sil", "Sekme: kartı siler.", {}, _sil, grup="ic"),
    _tanim("baslat", "Sekme: asistanı uyandırıp seçilen işleri başlatır.", {}, _baslat, grup="ic"),
)
