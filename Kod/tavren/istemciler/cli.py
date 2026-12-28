"""Komut satırı: `asistan <komut>`."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import sys
from pathlib import Path

from tavren.cekirdek import kisilik, yapilandirma
from tavren.cekirdek.ayarlar import SEMA, Ayarlar, AyarHatasi
from tavren.cekirdek.kasa import Kasa, KasaHatasi
from tavren.depolama import veritabani


class CliHatasi(Exception):
    """Kullanıcıya 'Hata: ...' diye gösterilecek komut hatası."""


def _kasa_bul(yol: str | None) -> Kasa:
    if yol:
        return Kasa.ac(yol)
    etkin = yapilandirma.etkin_kasa()
    if etkin is None:
        raise KasaHatasi("Etkin kasa yok. Önce: asistan kasa olustur <yol>  ya da  asistan kasa sec <yol>")
    return Kasa.ac(etkin)


def _kasa_olustur(a: argparse.Namespace) -> None:
    kasa = Kasa.olustur(a.yol, a.ad)
    if a.port:
        Ayarlar(kasa).ayarla("panel.port", a.port)
    print(f"Kasa oluşturuldu: {kasa.ad}  ->  {kasa.kok}")
    if a.sec or yapilandirma.etkin_kasa() is None:
        yapilandirma.etkin_kasayi_ayarla(kasa.kok)
        print("Etkin kasa olarak ayarlandı.")


def _kasa_sec(a: argparse.Namespace) -> None:
    kasa = Kasa.ac(a.yol)
    yapilandirma.etkin_kasayi_ayarla(kasa.kok)
    print(f"Etkin kasa: {kasa.ad}  ->  {kasa.kok}")


def _kasa_sifirla(a: argparse.Namespace) -> None:
    """Önce yedek, sonra bağlantı ayarları dışında her şeyi siler (bkz. cekirdek/sifirlama.py)."""
    from tavren.cekirdek import sifirlama
    kasa = _kasa_bul(a.yol)
    if not a.evet:
        raise SystemExit(f"Bu, {kasa.kok} kasasındaki sohbeti, hafızayı, görevleri, Alan/ ve Asistan_Alani/ "
                         "içeriğini, kişiliği ve ayarları (panel/Telegram/bildirim hariç) siler; önce yedek alınır.\n"
                         "Panel bu kasayla açıksa önce kapat ya da panelden (Ayarlar → Kasa) sıfırla.\n"
                         "Eminsen: asistan kasa sifirla --evet")
    try:
        sonuc = sifirlama.sifirla(kasa)
    except sifirlama.SifirlamaHatasi as e:
        raise SystemExit(str(e)) from e
    print(f"Kasa sıfırlandı. Yedek: {sonuc['yedek']}")
    for h in sonuc["hatalar"]:
        print(f"  silinemedi: {h}")


def _kasa_bilgi(a: argparse.Namespace) -> None:
    kasa = _kasa_bul(a.yol)
    db = veritabani.ac(kasa.veritabani_yolu)
    try:
        mesaj = db.execute("SELECT COUNT(*) FROM mesajlar").fetchone()[0]
        sema = veritabani.surum(db)
    finally:
        db.close()
    print(f"Ad:          {kasa.ad}")
    print(f"Konum:       {kasa.kok}")
    print(f"Kimlik:      {kasa.kimlik}")
    print(f"Oluşturulma: {kasa.olusturulma}")
    print(f"Kasa sürümü: {kasa.surum}   Şema sürümü: {sema}")
    print(f"Mesaj:       {mesaj}")


def _kisilik_goster(a: argparse.Namespace) -> None:
    kasa = _kasa_bul(a.kasa) if (a.kasa or yapilandirma.etkin_kasa()) else None
    sys.stdout.write(kisilik.sistem_promptu(kasa))


# ------------------------------------------------------------------ ayarlar
def _ayarlari_ac(a: argparse.Namespace) -> Ayarlar:
    from tavren import modlar
    kasa = _kasa_bul(a.kasa)
    modlar.kasa_ayarla(kasa.kok)  # kasaya eklenen modların ayarları da görünsün
    return Ayarlar(kasa)


def _ayar_listele(a: argparse.Namespace) -> None:
    ayarlar = _ayarlari_ac(a)
    degisen = ayarlar.degisenler()
    sekme = None
    for ayar in list(SEMA.values()):
        if a.sekme and ayar.sekme != a.sekme:
            continue
        if ayar.sekme != sekme:
            sekme = ayar.sekme
            print(f"\n[{sekme}]")
        isaret = "*" if ayar.anahtar in degisen else " "
        print(f" {isaret} {ayar.anahtar} = {ayarlar.al(ayar.anahtar)!r}")
        print(f"      {ayar.aciklama}")
    print("\n(* = varsayılandan farklı)")


def _ayar_ayarla(a: argparse.Namespace) -> None:
    ayarlar = _ayarlari_ac(a)
    if a.anahtar not in SEMA:
        raise AyarHatasi(f"Bilinmeyen ayar: {a.anahtar}")
    ayarlar.ayarla(a.anahtar, SEMA[a.anahtar].metinden(a.deger))
    print(f"{a.anahtar} = {ayarlar.al(a.anahtar)!r}")
    if a.anahtar.startswith("gemini.") or ":" in str(ayarlar.al(a.anahtar)):
        _model_uyarilari(ayarlar)


def _model_uyarilari(ayarlar: Ayarlar) -> None:
    """Seçili modellerin uyarıları (ör. ücretsiz Gemini anahtarı) terminale."""
    from tavren.saglayicilar import kayit
    for u in kayit.uyarilar(ayarlar):
        print(f"UYARI: {u}")


def _ayar_sifirla(a: argparse.Namespace) -> None:
    ayarlar = _ayarlari_ac(a)
    if not (a.anahtar or a.sekme or a.hepsi):
        raise AyarHatasi("Ne sıfırlanacak? <anahtar>, --sekme <ad> ya da --hepsi")
    silinen = ayarlar.sifirla(a.anahtar, a.sekme)
    print("Varsayılana döndü: " + (", ".join(silinen) if silinen else "(zaten varsayılandı)"))


# ------------------------------------------------------------------ hafıza
def _hafiza_ac(a: argparse.Namespace):
    from tavren.cekirdek.orkestrator import Orkestrator
    return Orkestrator(_kasa_bul(a.kasa))


def _hafiza_olgular(a: argparse.Namespace) -> None:
    from tavren.hafiza.baglam import tarih_metni
    ork = _hafiza_ac(a)
    try:
        olgular = ork.olgular.aktifler(yalniz_kalici=a.yalniz_profil)
        if not olgular:
            print("(henüz olgu yok)")
        for o in olgular:
            isaret = "P" if o.kalici else " "
            print(f"[{o.id:>4}] {isaret} {o.tur:<6} {o.metin}   ({tarih_metni(o.zaman, saatli=False)})")
        if olgular:
            print("\n(P = profil/kalıcı. Silmek için: asistan hafiza sil <numara>)")
    finally:
        asyncio.run(ork.kapat())


def _hafiza_bolumler(a: argparse.Namespace) -> None:
    from tavren.hafiza.baglam import aralik_metni
    ork = _hafiza_ac(a)
    try:
        ork.bolumler.yetis(ork.saat())
        for b in ork.bolumler.liste(a.adet):
            print(f"[{b.id:>4}] {b.durum:<9} {aralik_metni(b)}")
            if b.ozet and a.ozetli:
                print("       " + b.ozet.strip().replace("\n", "\n       "))
        uzun = ork.bolumler.uzun_ozet()
        if uzun and a.ozetli:
            print("\nUzun vadeli özet:\n" + uzun.icerik)
    finally:
        asyncio.run(ork.kapat())


def _hafiza_sil(a: argparse.Namespace) -> None:
    ork = _hafiza_ac(a)
    try:
        o = ork.olgular.al(a.numara)
        if o is None or not ork.olgular.durum_degistir(a.numara, "silindi"):
            print(f"Aktif olgu bulunamadı: {a.numara}")
            return
        print(f"Silindi: {o.metin}")
    finally:
        asyncio.run(ork.kapat())


def _hafiza_isle(a: argparse.Namespace) -> None:
    from tavren.saglayicilar.temel import SaglayiciHatasi

    async def calis() -> int:
        ork = _hafiza_ac(a)
        try:
            return await ork.isleri_simdi_yap()
        finally:
            await ork.kapat()

    print("Bekleyen bölümler özetleniyor (hafıza modeliyle)...")
    try:
        print(f"Tamam: {asyncio.run(calis())} iş yapıldı.")
    except SaglayiciHatasi as e:
        print(f"Hata: {e}", file=sys.stderr)


def _hafiza_arama(a: argparse.Namespace, islem) -> None:
    from tavren.hafiza.arama import AramaHatasi
    ork = _hafiza_ac(a)
    try:
        print(islem(ork.arama))
    except AramaHatasi as e:
        print(f"Hata: {e}", file=sys.stderr)
    finally:
        asyncio.run(ork.kapat())


def _hafiza_ara(a: argparse.Namespace) -> None:
    _hafiza_arama(a, lambda ar: ar.ara_metni(etiket=a.etiket, metin=a.metin, baslangic=a.bas,
                                             bitis=a.bit, adet=a.adet))


def _hafiza_oku(a: argparse.Namespace) -> None:
    _hafiza_arama(a, lambda ar: ar.oku_metni(a.bolum, a.sayfa))


def _hafiza_etiketler(a: argparse.Namespace) -> None:
    _hafiza_arama(a, lambda ar: ar.etiketler_metni(a.tur))


def _sayi_listesi(metin: str | None) -> list[int]:
    return [int(x) for x in (metin or "").replace(" ", "").split(",") if x]


def _hafiza_bakim(a: argparse.Namespace) -> None:
    """v0.18: hafıza bakımı. Argümansız: yeni öneri (önizleme; olgulara dokunmaz)."""
    from tavren.hafiza.arama import yerel_zaman
    from tavren.hafiza.bakim import BakimHatasi
    from tavren.saglayicilar.temel import SaglayiciHatasi

    async def calis() -> str:
        ork = _hafiza_ac(a)
        try:
            b = ork.bakim
            if a.liste:
                kayitlar = b.liste(a.adet)
                return "\n".join(f"#{k.id} {yerel_zaman(k.zaman)[:16]} {k.durum:<11} {k.ozet()}" for k in kayitlar) or "(henüz bakım yok)"
            if a.goster is not None:
                k = b.al(a.goster)
                return b.metni(k) if k else f"Bakım kaydı yok: {a.goster}"
            if a.uygula is not None:
                k = b.uygula(a.uygula, _sayi_listesi(a.kalicilik), _sayi_listesi(a.haric_birlestir),
                             _sayi_listesi(a.haric_arsiv))
                return b.metni(k) + f"\n\nUygulandı. Geri almak için: asistan hafiza bakim --geri-al {k.id}"
            if a.geri_al is not None:
                s = b.geri_al(a.geri_al)
                return f"Geri alındı: {s['geri']} değişiklik" + (f", {s['atlanan']} madde sonradan değiştiği için atlandı"
                                                                if s["atlanan"] else "") + "."
            k = await ork.bakim_oner()
            return (b.metni(k) + f"\n\nBu bir önizleme; hiçbir olgu değişmedi. Uygulamak için: asistan hafiza bakim "
                    f"--uygula {k.id} [--kalicilik 3,5] [--haric-birlestir 0] [--haric-arsiv 12]")
        finally:
            await ork.kapat()

    try:
        print(asyncio.run(calis()))
    except (BakimHatasi, SaglayiciHatasi) as e:
        print(f"Hata: {e}", file=sys.stderr)


def _hafiza_olcum(a: argparse.Namespace) -> None:
    """Prompta giren olgu/özet sayısı ve tahmini token (v0.18)."""
    ork = _hafiza_ac(a)
    try:
        d = ork.hafiza_durumu()
        o, z = d["olgu"], d["ozet"]
        print(f"Olgular : {o['giren']}/{o['aktif']} aktif prompta giriyor · ~{o['token']} / {o['butce']} token "
              f"· arşivde {o['arsiv']}")
        print(f"Özetler : {z['giren']}/{z['ozetli']} bölüm özeti · ~{z['token']} / {z['butce']} token "
              f"· promptta olmayan {z['disarida']} bölüm")
        if d["uzun_ozet_token"]:
            print(f"Uzun özet: ~{d['uzun_ozet_token']} token")
        print(f"Hafıza bölümü toplam: ~{d['toplam_token']} token")
    finally:
        asyncio.run(ork.kapat())


def _hafiza_baglam(a: argparse.Namespace) -> None:
    ork = _hafiza_ac(a)
    try:
        sys.stdout.write(ork.sistem(ork.araclar(ork.sohbet_saglayicisi()) if a.araclarla else ()))
    finally:
        asyncio.run(ork.kapat())


# ------------------------------------------------------------------ panel
def _gunluk_kur(kasa: Kasa, ayrinti: bool) -> None:
    from tavren.kapi.gunluk import dosya_isleyici
    try:
        azami = int(Ayarlar(kasa).al("panel.gunluk_azami_kb")) * 1024
    except AyarHatasi:
        azami = 2048 * 1024
    logging.basicConfig(
        level=logging.DEBUG if ayrinti else logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[dosya_isleyici(kasa.loglar / "asistan.log", azami, 2)]
        + ([logging.StreamHandler()] if ayrinti and sys.stderr is not None else []),
    )


def _panel(a: argparse.Namespace) -> None:
    import os
    from tavren.istemciler.panel.sunucu import PanelHatasi, calistir
    kasa = _kasa_bul(a.kasa)
    # Kasanın alt süreçleri (claude → komut) hangi kasada çalıştıklarını bilsin: asistan kasa yeniden-baslat
    os.environ["ASISTAN_KASA"] = str(kasa.kok)
    yapilandirma.kasa_hatirla(kasa.kok)
    _gunluk_kur(kasa, a.ayrinti)
    _model_uyarilari(Ayarlar(kasa))
    try:
        asyncio.run(calistir(kasa, a.adres, a.port))
    except PanelHatasi as e:
        print(f"Hata: {e}", file=sys.stderr)
    except KeyboardInterrupt:
        print("\nPanel kapatıldı.")


def _kapi_klasoru(a: argparse.Namespace):
    from pathlib import Path
    from tavren.kapi.ayarlar import varsayilan_klasor
    return Path(a.klasor).expanduser().resolve() if getattr(a, "klasor", None) else varsayilan_klasor()


def _kapi_gunluk(klasor, ayrinti: bool, ad: str = "kapi.log") -> None:
    from tavren.kapi.ayarlar import KapiAyarlari
    from tavren.kapi.gunluk import dosya_isleyici
    klasor.mkdir(parents=True, exist_ok=True)
    try:
        ka = KapiAyarlari(klasor)
        azami, yedek = int(ka.al("yonetim.gunluk_azami_kb")) * 1024, int(ka.al("yonetim.gunluk_yedek"))
    except AyarHatasi:
        azami, yedek = 2048 * 1024, 2
    logging.basicConfig(
        level=logging.DEBUG if ayrinti else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[dosya_isleyici(klasor / ad, azami, yedek)]
        + ([logging.StreamHandler()] if ayrinti and sys.stderr is not None else []),
    )


def _kapi(a: argparse.Namespace) -> None:
    """asistan kapi: tek kapı (tek port, kullanıcı adı + parola → kendi kasasının paneli)."""
    from tavren.kapi.sunucu import calistir
    klasor = _kapi_klasoru(a)
    _kapi_gunluk(klasor, a.ayrinti)
    try:
        asyncio.run(calistir(klasor, a.adres, a.port))
    except OSError as e:
        print(f"Hata: kapı açılamadı ({e}). Port kullanımda olabilir: kapi.port", file=sys.stderr)
    except KeyboardInterrupt:
        print("\nKapı kapatıldı.")


def _kapi_yonetim(a: argparse.Namespace) -> None:
    """Eski ad (v0.21): `asistan kapi yonetim` → yönetim paneli, konsolda (kasaları kendiliğinden başlatmaz)."""
    a.acilistakileri_baslatma = True
    _yonetim_baslat(a)


def _yonetim_baslat(a: argparse.Namespace) -> None:
    """asistan yonetim [baslat]: yönetim paneli tek kopya. Zaten çalışıyorsa ikinci kopya açılmaz, çalışan kopya
    tarayıcıda yeniden açılır. Penceresiz başlatıcı (pythonw / asistan-yonetim.exe) da bunu çağırır."""
    from tavren.kapi import baslatici
    from tavren.kapi.yonetim import calistir
    klasor = _kapi_klasoru(a)
    kilit = baslatici.TekKopya(klasor)
    if not kilit.al():
        bilgi = baslatici.calisan_kopya(klasor)
        if bilgi is None:
            baslatici.uyari("Yönetim paneli başka bir kopyada açılıyor ya da kilit dosyası kullanımda; biraz sonra "
                            "yeniden dene.")
            raise CliHatasi("yönetim paneli kilidi alınamadı")
        if getattr(a, "tarayicisiz", False):
            print(f"Yönetim paneli zaten çalışıyor (port {bilgi['port']}).")
            return
        try:
            baslatici.denetim_istegi(bilgi, "ac", zaman_asimi=15)
            print(f"Yönetim paneli zaten çalışıyor (port {bilgi['port']}); tarayıcıda yeniden açıldı.")
        except (OSError, ValueError) as e:
            baslatici.uyari(f"Yönetim paneli çalışıyor ama cevap vermiyor ({e}).")
            raise CliHatasi("çalışan yönetim paneline ulaşılamadı") from e
        return
    _kapi_gunluk(klasor, a.ayrinti, "yonetim.log")
    try:
        asyncio.run(calistir(klasor, a.port, tarayici=not a.tarayicisiz, kilit=kilit,
                             acilistakiler=not getattr(a, "acilistakileri_baslatma", False)))
    except OSError as e:
        logging.getLogger(__name__).error("Yönetim paneli açılamadı: %s", e)
        baslatici.uyari(f"Yönetim paneli açılamadı ({e}). Port kullanımda olabilir: kapi.yonetim_port")
        raise CliHatasi(f"yönetim paneli açılamadı ({e})") from e
    except KeyboardInterrupt:
        print("\nYönetim paneli kapatıldı.")
    finally:
        kilit.birak()


def _yonetim_kapat(a: argparse.Namespace) -> None:
    from tavren.kapi import baslatici
    from tavren.kapi.kasa_yonetimi import KasaYonetimi
    klasor = _kapi_klasoru(a)
    bilgi = baslatici.calisan_kopya(klasor)
    if bilgi is not None:
        import time
        v = baslatici.denetim_istegi(bilgi, "kapat", {"hepsi": a.hepsi}, zaman_asimi=180)
        for s in v.get("durdurulan", []):
            print(f"{s['ad']}: {s['not']}")
        son = time.monotonic() + 10  # panel cevaptan hemen sonra kapanır; kilidi bırakmasını bekle
        while time.monotonic() < son and baslatici.calisan_kopya(klasor) is not None:
            time.sleep(0.2)
        print("Yönetim paneli kapatıldı." + ("" if a.hepsi else " Kasalar ve kapı çalışmaya devam ediyor."))
        return
    if not a.hepsi:
        print("Yönetim paneli zaten kapalı.")
        return
    for s in KasaYonetimi(klasor).hepsini_durdur():
        print(f"{s.get('ad', s.get('anahtar'))}: {s.get('not', s.get('mesaj', ''))}")


def _yonetim_durum(a: argparse.Namespace) -> None:
    from tavren.kapi import baslatici
    from tavren.kapi.kasa_yonetimi import KasaYonetimi
    klasor = _kapi_klasoru(a)
    bilgi = baslatici.calisan_kopya(klasor)
    print(f"Yönetim paneli: {'çalışıyor, port ' + str(bilgi['port']) if bilgi else 'kapalı'}")
    d = KasaYonetimi(klasor).tum_durum()
    for x in [d["kapi"], *d["kasalar"]]:
        pid = ",".join(map(str, x.get("pidler") or [])) or "-"
        print(f"  {x['ad']:<14} :{x.get('port')!s:<6} {x['durum']:<10} açılışta={'evet' if x.get('acilista') else 'hayır':<5}"
              f" pid {pid}  {x.get('mesaj', '')}")
    for b in d["listede_olmayan_calisanlar"]:
        print(f"  (listede değil, çalışıyor) {b['kok']}")
    print(f"Oturum açılışında başlatma: {'açık' if baslatici.baslangic_durumu()['acik'] else 'kapalı'}")


def _yonetim_islem(a: argparse.Namespace) -> None:
    """asistan yonetim baslat-kasa|durdur|yeniden-baslat <kök|kapi|--hepsi> (panelsiz, penceresiz)."""
    from tavren.kapi.hesaplar import HesapHatasi
    from tavren.kapi.kasa_yonetimi import KAPI_ANAHTARI, KasaYonetimi, YonetimHatasi
    klasor = _kapi_klasoru(a)
    _kapi_gunluk(klasor, False, "yonetim.log")
    y = KasaYonetimi(klasor)
    hedefler = list(a.hedef or [])
    if a.hepsi:
        d = y.tum_durum()
        secim = [x for x in [*d["kasalar"], d["kapi"]]
                 if a.islem == "durdur" or x.get("acilista") or x["durum"] in ("calisiyor", "basliyor")]
        hedefler = [KAPI_ANAHTARI if x["anahtar"] == KAPI_ANAHTARI else x["kok"] for x in secim]
        if not hedefler:
            print("Listede başlatılacak kasa yok. Önce: asistan yonetim kasa ekle <kök> --acilista (ya da yönetim paneli)")
            return
    if not hedefler:
        raise CliHatasi("Hedef ver (kasa klasörü ya da 'kapi') ya da --hepsi.")
    fn = {"baslat": y.baslat, "durdur": y.durdur, "yeniden": y.yeniden_baslat}[a.islem]
    hata = False
    for hd in hedefler:
        try:
            s = fn(y.hedef(hd))
            print(f"{s['ad']}: {s.get('not', '')} ({s['durum']})")
        except (YonetimHatasi, HesapHatasi, OSError) as e:
            hata = True
            print(f"{hd}: Hata: {e}", file=sys.stderr)
    if hata:
        raise CliHatasi("bazı işlemler yapılamadı")


def _yonetim_kasa(a: argparse.Namespace) -> None:
    from tavren.kapi.hesaplar import HesapHatasi, kasa_anahtari
    from tavren.kapi.kasa_yonetimi import KasaYonetimi, YonetimHatasi, kasa_kokleri_bul
    from tavren.kapi import surecler
    y = KasaYonetimi(_kapi_klasoru(a))
    try:
        if a.islem == "liste":
            v = y.liste()
            print(f"kapı: açılışta={'evet' if v['kapi']['acilista'] else 'hayır'}")
            for k in v["kasalar"]:
                print(f"{k['kok']}  port {k.get('port') or '(kasanın ayarı)'}  açılışta={'evet' if k.get('acilista') else 'hayır'}")
            if not v["kasalar"]:
                print("(listede kasa yok)")
        elif a.islem == "ekle":
            k = y.kasa_ekle(a.kok, a.port, a.acilista)
            print(f"Eklendi: {k['kok']}")
        elif a.islem == "cikar":
            y.kasa_cikar(a.kok)
            print("Listeden çıkarıldı (kasa durdurulmadı).")
        elif a.islem == "bul":
            listede = {kasa_anahtari(k["kok"]) for k in y.liste()["kasalar"]}
            bulunan = {a_: k for a_, k in kasa_kokleri_bul(surecler.tablo()).items() if a_ not in listede}
            if not bulunan:
                print("Listede olmayan çalışan kasa yok.")
            for kok in bulunan.values():
                if a.ekle:
                    y.kasa_ekle(kok, None, True)
                    print(f"Eklendi (açılışta çalıştır): {kok}")
                else:
                    print(f"Çalışıyor, listede değil: {kok}   (eklemek için: --ekle)")
        elif a.islem == "kapi-acilista":
            y.kapi_acilista(a.durum == "ac")
            print(f"Kapı açılışta: {'evet' if a.durum == 'ac' else 'hayır'}")
    except (YonetimHatasi, HesapHatasi) as e:
        raise CliHatasi(str(e)) from e


def _yonetim_baslangic(a: argparse.Namespace) -> None:
    from tavren.kapi import baslatici
    if a.islem == "ac":
        d = baslatici.baslangic_ac(_kapi_klasoru(a))
    elif a.islem == "kapat":
        d = baslatici.baslangic_kapat()
    else:
        d = baslatici.baslangic_durumu()
    print(f"Oturum açılışında başlatma: {'AÇIK' if d['acik'] else 'kapalı'}  ({d['dosya']})")


def _yonetim_yardimci(a: argparse.Namespace) -> None:
    """Gizli: `asistan kasa yeniden-baslat`ın ayrık yardımcısı."""
    from tavren.kapi.kasa_yonetimi import yeniden_baslat_yardimcisi
    klasor = _kapi_klasoru(a)
    _kapi_gunluk(klasor, False, "yonetim.log")
    if yeniden_baslat_yardimcisi(klasor, a.kasa, a.bekle, a.ust_pid) != 0:
        raise CliHatasi("yeniden başlatılamadı")


def _yonetim_gecis(a: argparse.Namespace) -> None:
    """Gizli: sohbet panelinden kasa değiştirmenin yardımcısı; sonucu tek satır JSON yazar."""
    import json
    from tavren.kapi.gecis import yardimci
    klasor = _kapi_klasoru(a)
    _kapi_gunluk(klasor, False, "yonetim.log")
    print(json.dumps(yardimci(klasor, a.kasa)))


def _kasa_yeniden_baslat(a: argparse.Namespace) -> None:
    """asistan kasa yeniden-baslat: kasayı (kendi kasası dahil) penceresiz yeniden başlatır. Ayrık bir yardımcı
    süreç bu komut bittikten sonra eski süreç ağacını durdurur ve yenisini açar; yardımcı eski ağaçla birlikte ölmez."""
    import os
    from tavren.cekirdek import platform as pf
    from tavren.kapi import gunluk, surecler
    from tavren.kapi.ayarlar import KapiAyarlari
    from tavren.kapi.hesaplar import HesapHatasi, kasa_bilgisi
    yol = a.kasa or os.environ.get("ASISTAN_KASA") or yapilandirma.etkin_kasa()
    if not yol:
        raise CliHatasi("Kasa bulunamadı: --kasa <yol> ver.")
    try:
        kb = kasa_bilgisi(yol)
    except HesapHatasi as e:
        raise CliHatasi(str(e)) from e
    klasor = _kapi_klasoru(a)
    bekle = a.bekle if a.bekle is not None else float(KapiAyarlari(klasor).al("yonetim.yeniden_baslat_bekleme"))
    arguman = [pf.konsol_python(), "-m", "tavren", "yonetim", "_yardimci", "--kasa", kb["kok"],
               "--bekle", str(bekle), "--ust-pid", str(os.getpid()), "--klasor", str(klasor)]
    ortam = {k: v for k, v in os.environ.items() if not k.startswith("ASISTAN_CIKTI_")}
    (klasor / "gunlukler").mkdir(parents=True, exist_ok=True)
    cikti = gunluk.ham_gunluk_ac(klasor / "gunlukler" / "yeniden_baslat.log")
    try:
        p = surecler.ayrik_baslat(arguman, cikti, ortam, cwd=klasor)
    finally:
        cikti.close()
    print(f"{kb['ad']} {bekle:g} sn sonra penceresiz yeniden başlatılacak (yardımcı pid {p.pid}). Bu sırada panel "
          f"kısa bir süre cevap vermez. Günlük: {klasor / 'gunlukler' / 'yeniden_baslat.log'}")


def _kapi_parola_sor(gizli_girdi=None) -> str | None:
    import getpass
    gizli_girdi = gizli_girdi or getpass.getpass
    parola = gizli_girdi("Parola: ")
    if parola != gizli_girdi("Tekrar: "):
        print("Parolalar aynı değil.", file=sys.stderr)
        return None
    return parola


def _kapi_hesap(a: argparse.Namespace) -> None:
    from tavren.kapi.ayarlar import KapiAyarlari
    from tavren.kapi.hesaplar import Hesaplar, HesapHatasi
    from tavren.kapi.kasa_yonetimi import KasaYonetimi
    klasor = _kapi_klasoru(a)
    h = Hesaplar(klasor, KapiAyarlari(klasor))
    try:
        if a.islem == "liste":
            hesaplar = h.liste()
            if not hesaplar:
                print("(hesap yok)")
            for x in hesaplar:
                ag = "yalnızca bu bilgisayar + Tailscale" if x["yalniz_ozel_ag"] else "her yerden"
                durum = "" if x["etkin"] else "  [KAPALI]"
                print(f"{x['ad']:<16} {x['kasa']}  port {x['port']}  ({ag}){durum}")
            return
        if a.islem == "ekle":
            if not a.kasa:
                print("Hata: --kasa gerekli.", file=sys.stderr)
                return
            parola = _kapi_parola_sor()
            if parola is None:
                return
            port = a.port or KasaYonetimi(klasor).kasa_hedefi(a.kasa).port  # listede kasaya verilen port
            kayit = h.ekle(a.ad, parola, a.kasa, a.sahip, port)
            print(f"{a.ad.lower()} eklendi → {kayit['kasa']} (port {kayit['port']}).")
        elif a.islem == "parola":
            parola = _kapi_parola_sor()
            if parola is None:
                return
            h.parola_belirle(a.ad, parola)
            print("Parola değişti; açık oturumlar kapandı.")
        elif a.islem == "sil":
            h.sil(a.ad)
            print(f"{a.ad} silindi (kasaya dokunulmadı).")
        elif a.islem in ("kapat", "ac"):
            h.guncelle(a.ad, etkin=a.islem == "ac")
            print(f"{a.ad} {'açıldı' if a.islem == 'ac' else 'kapatıldı (oturumları kapandı)'}.")
    except HesapHatasi as e:
        print(f"Hata: {e}", file=sys.stderr)


def _panel_ac(a: argparse.Namespace) -> None:
    """Çalışan paneli bu bilgisayarın tarayıcısında tek kullanımlık giriş biletiyle açar."""
    import webbrowser
    from tavren.istemciler.panel import bilet
    from tavren.kapi import surecler
    kasa = _kasa_bul(a.kasa)
    port = a.port or Ayarlar(kasa).al("panel.port")
    if surecler.dinleyen_pid(port) is None:
        raise CliHatasi(f"Panel {port} portunda çalışmıyor. Önce: asistan panel")
    adres = bilet.adres(kasa.sistem, port)
    print(f"{adres}\n(tek kullanımlık, {bilet.OMUR_SANIYE:.0f} sn geçerli)")
    webbrowser.open(adres)


def _panel_sifre(a: argparse.Namespace) -> None:
    import getpass
    from tavren.istemciler.panel.erisim import ErisimHatasi
    from tavren.istemciler.panel.sunucu import erisim_ac
    erisim = erisim_ac(_kasa_bul(a.kasa))
    if a.kaldir:
        erisim.sifreyi_kaldir()
        print("Şifre kaldırıldı; panel artık yalnızca bu bilgisayardan açılır.")
        return
    sifre = getpass.getpass("Yeni panel şifresi: ")
    if sifre != getpass.getpass("Tekrar: "):
        print("Şifreler aynı değil.", file=sys.stderr)
        return
    try:
        erisim.sifre_belirle(sifre)
    except ErisimHatasi as e:
        print(f"Hata: {e}", file=sys.stderr)
        return
    print("Şifre belirlendi. Açık tüm oturumlar kapandı; cihazlar yeniden giriş yapacak.")


def _panel_oturumlar(a: argparse.Namespace) -> None:
    from datetime import datetime
    from tavren.istemciler.panel.sunucu import erisim_ac
    erisim = erisim_ac(_kasa_bul(a.kasa))
    if a.kapat:
        print(f"{erisim.hepsini_kapat()} oturum kapatıldı.")
        return
    oturumlar = erisim.oturumlar()
    if not oturumlar:
        print("(açık oturum yok)")
    for o in oturumlar:
        son = datetime.fromtimestamp(o["son"]).strftime("%Y-%m-%d %H:%M")
        print(f"{o['kimlik']}  son: {son}  {o['cihaz'][:70]}")


# ------------------------------------------------------------------ telegram
def _telegram_baglan(a: argparse.Namespace, girdi=input, gizli_girdi=None) -> None:
    import getpass
    from tavren.istemciler.telegram.bot import eslestir
    from tavren.istemciler.telegram.istemci import BotApi, TelegramHatasi
    from tavren.istemciler.telegram.kayit import kayit_ac
    gizli_girdi = gizli_girdi or getpass.getpass
    kasa = _kasa_bul(a.kasa)
    kayit = kayit_ac(kasa)
    adres = Ayarlar(kasa).al("telegram.api_adresi")
    print("Telegram'da @BotFather'a /newbot yaz, botuna ad ver; sana bir token verir (123456:ABC-...).")
    soru = "Bot token" + (f" (boş = mevcut @{kayit.bot_adi})" if kayit.token else "") + ": "
    token = gizli_girdi(soru).strip() or kayit.token
    if not token:
        print("Token girilmedi.")
        return
    api = BotApi(token, adres)

    async def calis():
        ben = await api.cagir("getMe")
        await api.cagir("deleteWebhook")  # webhook varsa getUpdates çalışmaz
        print(f"Bot: @{ben['username']}. Şimdi telefonda Telegram'da @{ben['username']} botunu aç ve "
              f"/start yaz ({a.sure} sn bekliyorum)...")
        return ben, await eslestir(api, a.sure)

    try:
        ben, kisi = asyncio.run(calis())
    except TelegramHatasi as e:
        if e.kod == 401:
            print("Hata: token geçersiz.", file=sys.stderr)
        elif e.kod == 409:
            print("Hata: bu botu şu an başka bir yer dinliyor. Tavren paneli açıksa kapatıp tekrar dene.", file=sys.stderr)
        else:
            print(f"Hata: {e}", file=sys.stderr)
        return
    if kisi is None:
        print("Süre doldu, kimse yazmadı. Tekrar dene: asistan telegram baglan")
        return
    kimlik, ad = kisi
    if girdi(f"{ad} (kimlik {kimlik}) Asistan'ya yazabilsin mi? [e/h] ").strip().lower() not in ("e", "evet"):
        print("Vazgeçildi; hiçbir şey kaydedilmedi.")
        return
    kayit.token_yaz(token, ben["username"])
    kayit.izinli_ekle(kimlik, ad)
    with contextlib.suppress(TelegramHatasi):
        asyncio.run(api.cagir("sendMessage", chat_id=kimlik,
                              text="Bağlandık. Tavren paneli açıkken (asistan panel) buradan yazdıklarına cevap veririm."))
    print(f"Tamam. @{ben['username']} bağlandı; izinli: {', '.join(kayit.izinliler.values())}.")
    print("Telegram, panel açıkken çalışır: asistan panel (açıksa kapatıp yeniden aç).")


def _telegram_durum(a: argparse.Namespace) -> None:
    from tavren.istemciler.telegram.kayit import kayit_ac
    kasa = _kasa_bul(a.kasa)
    kayit = kayit_ac(kasa)
    if not kayit.token:
        print("Telegram bağlı değil. Bağlamak için: asistan telegram baglan")
        return
    print(f"Bot: @{kayit.bot_adi}")
    print(f"Etkin: {'evet' if Ayarlar(kasa).al('telegram.etkin') else 'hayır (ayar telegram.etkin)'}")
    for k, v in kayit.izinliler.items():
        print(f"  izinli: {v}  (kimlik {k})")
    if not kayit.izinliler:
        print("  izinli kimse yok: asistan telegram baglan")


def _telegram_kaldir(a: argparse.Namespace) -> None:
    from tavren.istemciler.telegram.kayit import kayit_ac
    kayit = kayit_ac(_kasa_bul(a.kasa))
    if a.kimlik is not None:
        print("Çıkarıldı." if kayit.izinli_cikar(a.kimlik) else "Bu kimlik izinliler arasında yok.")
        return
    kayit.kaldir()
    print("Telegram bağlantısı kaldırıldı (token ve izinliler silindi). Botu tamamen kapatmak için "
          "@BotFather'da /revoke ya da /deletebot.")


# ------------------------------------------------------------------ uyandırma (v0.19)
def _uyandirma_token(a: argparse.Namespace) -> None:
    from datetime import datetime, timezone

    from tavren.cekirdek import uyandirma
    kasa = _kasa_bul(a.kasa)
    if uyandirma.token_var(kasa.sistem) and not a.yenile:
        print("Zaten bir uyandırma token'ı var (yalnızca özeti saklanıyor, gösterilemez). Yenisi için: "
              "asistan uyandirma token --yenile (eskisi geçersiz olur).")
        return
    token = uyandirma.token_olustur(kasa.sistem, datetime.now(timezone.utc).isoformat(timespec="seconds"))
    port = Ayarlar(kasa).al("panel.port")
    print("Uyandırma token'ı (bir kez gösterilir; scriptine kaydet):\n")
    print("  " + token + "\n")
    print("Kullanım (panel açıkken, yalnızca bu bilgisayardan ya da Tailscale ağından):")
    print(f"  curl -X POST http://127.0.0.1:{port}/api/uyandir -H \"X-Asistan-Token: <token>\" "
          "-H \"Content-Type: application/json\" -d '{\"metin\": \"...\", \"telegram\": true, \"kaynak\": \"script_adi\"}'")


def _uyandirma_durum(a: argparse.Namespace) -> None:
    from tavren.cekirdek import uyandirma
    kasa = _kasa_bul(a.kasa)
    ay = Ayarlar(kasa)
    b = uyandirma.token_bilgisi(kasa.sistem)
    print(f"Uyandırma: {'açık' if ay.al('uyandirma.etkin') else 'kapalı (ayar uyandirma.etkin)'}; "
          f"sınır: kaynak başına dakikada {ay.al('uyandirma.dakikada_en_fazla')}, toplam {ay.al('uyandirma.dakikada_toplam')}")
    print(f"Mod arka plan işlevleri: {'açık' if ay.al('uyandirma.arka_plan') else 'kapalı (ayar uyandirma.arka_plan)'}")
    print(f"Token: {'var (' + str(b['olusturma']) + ')' if b['token_var'] else 'yok (asistan uyandirma token)'}")


def _uyandirma_kaldir(a: argparse.Namespace) -> None:
    from tavren.cekirdek import uyandirma
    print("Token silindi." if uyandirma.token_kaldir(_kasa_bul(a.kasa).sistem) else "Token zaten yok.")


# ------------------------------------------------------------------ ses (v0.8)
def _ses_durum(a: argparse.Namespace) -> None:
    from tavren.ses import duyma, konusma
    kasa = _kasa_bul(a.kasa)
    ay = Ayarlar(kasa)
    d, k = duyma.bilgi(ay), konusma.bilgi(kasa, ay)
    print(f"Duyma (ses -> yazı): {'hazır' if d['hazir'] else 'yok: ' + d['neden']}  "
          f"[{d['motor']}, model {d['model']}, {d['cihaz']}]")
    print(f"Konuşma (yazı -> ses): {'hazır' if k['hazir'] else 'yok: ' + k['neden']}  "
          f"[{k['motor']}, ses {k['ses'] or '-'}]")
    if k["sesler"]:
        print("Kullanılabilir sesler: " + ", ".join(k["sesler"]))
    print(f"Ortak ses klasörü (tüm kasalar): {konusma.ortak_sesler_klasoru()}")


def _ses_paylas(a: argparse.Namespace) -> None:
    """Kasadaki bir sesi ortak klasöre kopyalar: bu bilgisayardaki misafir kasaları da o sesle konuşur."""
    from tavren.ses import konusma
    kasa = _kasa_bul(a.kasa)
    ad = a.ad or (konusma.secili_ses(kasa, Ayarlar(kasa)) or Path("")).stem
    if not ad:
        raise SystemExit("Kasada paylaşılacak ses yok.")
    try:
        print(f"Paylaşıldı: {konusma.paylas(kasa, ad)}")
    except konusma.KonusmaHatasi as e:
        raise SystemExit(str(e)) from e


def _ses_kur(a: argparse.Namespace) -> None:
    """Hazır bir Piper sesi indirir ve Whisper modelini önceden indirip yükler (ilk mesaj beklemesin)."""
    from tavren.ses import duyma, hazir_sesler, konusma
    kasa = _kasa_bul(a.kasa)
    ay = Ayarlar(kasa)
    if a.ses:
        print(f"Ses indiriliyor: {a.ses} ...")
        print(f"  -> {hazir_sesler.indir(kasa.sesler, a.ses)}")
    elif not konusma.sesler(kasa):
        print(f"Kasada ses yok; hazır ses indiriliyor: {hazir_sesler.VARSAYILAN} ...")
        print(f"  -> {hazir_sesler.indir(kasa.sesler)}")
    if (neden := duyma.eksik(ay)) is None:
        print(f"Whisper modeli hazırlanıyor ({ay.al('ses.duyma_modeli')}); ilk seferde indirilir, sürebilir ...")
        duyma.duyucu(kasa, ay)
    else:
        print(f"Duyma atlandı: {neden}")
    _ses_durum(a)


# ------------------------------------------------------------------ modlar (v0.12)
def _mod_liste(a: argparse.Namespace) -> None:
    from tavren import modlar
    kasa = _kasa_bul(a.kasa)
    modlar.kasa_ayarla(kasa.kok)
    for m in modlar.durum(Ayarlar(kasa)):
        hal = ("açık" if m["acik"] else "kapalı") + ("" if m["kurulu"] else " · kurulum gerekli: " + ", ".join(m["eksik"]))
        if not m["onayli"]:
            hal += f" · ONAY BEKLİYOR (incele: asistan mod goster {m['ad']})"
        print(f"{m['ad']:<12} {m['baslik']} (v{m['surum']}, {m['kaynak']}) — {hal}")
        print(f"{'':<12} {m['aciklama']}")


def _mod_bul(ad: str, kasa_yolu: str | None = None):
    from tavren import modlar
    modlar.kasa_ayarla(_kasa_bul(kasa_yolu).kok)
    if (m := modlar.bul(ad)) is None:
        raise SystemExit(f"Böyle bir mod yok: {ad} (liste: asistan mod liste)")
    return m


def _mod_kur(a: argparse.Namespace) -> None:
    from tavren import modlar
    m = _mod_bul(a.ad, a.kasa)
    print(f"{m.baslik}: bağımlılıklar kuruluyor ({', '.join(b.paket for b in m.bagimliliklar) or 'yok'}) ...")
    try:
        print(modlar.kur(m, Ayarlar(_kasa_bul(a.kasa)).al("modlar.kurulum_zaman_asimi")))
    except modlar.ModHatasi as e:
        raise SystemExit(str(e)) from e
    kasa = _kasa_bul(a.kasa)
    if not modlar.acik_mi(Ayarlar(kasa), m.ad):
        modlar.ayarla(Ayarlar(kasa), m.ad, True)
    print(f"Hazır. {m.baslik} açık; çalışan panel varsa bir sonraki mesajda geçerli.")


def _mod_goster(a: argparse.Namespace) -> None:
    from tavren import modlar
    m = _mod_bul(a.ad, a.kasa)
    k = modlar.kod(m)
    print(f"# {m.baslik} ({m.ad}, {m.kaynak}, {'onaylı' if m.onayli else 'ONAY BEKLİYOR'})\n# özet: {k['ozet']}\n")
    print("--- mod.toml ---\n" + k["mod_toml"] + "\n--- araclar.py ---\n" + k["araclar_py"])


def _mod_onayla(a: argparse.Namespace) -> None:
    from datetime import datetime
    from tavren import modlar
    m = _mod_bul(a.ad, a.kasa)
    try:
        modlar.onayla(m, a.ozet, datetime.now().astimezone().isoformat(timespec="seconds"))
    except modlar.ModHatasi as e:
        raise SystemExit(str(e)) from e
    print(f"{m.baslik} onaylandı." + ("" if m.kurulu else f" Bağımlılık için: asistan mod kur {m.ad}"))


def _mod_sil(a: argparse.Namespace) -> None:
    from datetime import datetime
    from tavren import modlar
    m = _mod_bul(a.ad, a.kasa)
    kasa = _kasa_bul(a.kasa)
    try:
        yer = modlar.sil(m, kasa.yedekler / "modlar", datetime.now().astimezone().isoformat(timespec="seconds"))
    except modlar.ModHatasi as e:
        raise SystemExit(str(e)) from e
    print(f"{m.baslik} kaldırıldı (yedek: {yer}).")


def _mod_ac_kapat(a: argparse.Namespace) -> None:
    from tavren import modlar
    m = _mod_bul(a.ad, a.kasa)
    kasa = _kasa_bul(a.kasa)
    modlar.ayarla(Ayarlar(kasa), m.ad, a.alt == "ac")
    print(f"{m.baslik} {'açıldı' if a.alt == 'ac' else 'kapatıldı'}."
          + ("" if a.alt != "ac" or m.kurulu else f" Bağımlılık eksik: asistan mod kur {m.ad}"))


def _ses_dene(a: argparse.Namespace) -> None:
    """Metni seslendirip dosyaya yazar; --geri ile yeniden yazıya çevirip ne anlaşıldığını gösterir."""
    from pathlib import Path

    from tavren.ses import duyma, konusma
    kasa = _kasa_bul(a.kasa)
    ay = Ayarlar(kasa)
    try:
        veri, sure = konusma.seslendir(kasa, ay, a.metin)
    except konusma.KonusmaHatasi as e:
        raise CliHatasi(str(e)) from e
    hedef = Path(a.cikti)
    hedef.write_bytes(veri)
    print(f"{hedef} ({sure:.1f} sn)")
    if a.geri:
        try:
            print("Geri çeviri: " + duyma.yaziya_cevir(kasa, ay, veri))
        except duyma.DuymaHatasi as e:
            raise CliHatasi(str(e)) from e


def _ses_yazi(a: argparse.Namespace) -> None:
    from pathlib import Path

    from tavren.ses import duyma
    kasa = _kasa_bul(a.kasa)
    try:
        print(duyma.yaziya_cevir(kasa, Ayarlar(kasa), Path(a.dosya).read_bytes()) or "(anlaşılır konuşma yok)")
    except (OSError, duyma.DuymaHatasi) as e:
        raise CliHatasi(str(e)) from e


def _disa_aktar(a: argparse.Namespace) -> None:
    from tavren.cekirdek.orkestrator import Orkestrator
    ork = Orkestrator(_kasa_bul(a.kasa))
    try:
        s = ork.disa_aktar(a.hedef)
        print(f"Dışa aktarıldı: {s.gun} gün, {s.bolum} bölüm, {s.mesaj} mesaj -> {s.klasor}")
    finally:
        asyncio.run(ork.kapat())


def _islemler(a: argparse.Namespace) -> None:
    from tavren.araclar import islem_gunlugu
    from tavren.hafiza.arama import yerel_zaman
    db = veritabani.ac(_kasa_bul(a.kasa).veritabani_yolu)
    try:
        liste = islem_gunlugu.liste(db, a.adet)
    finally:
        db.close()
    if not liste:
        print("(henüz işlem yok)")
    for i in reversed(liste):
        girdi = ", ".join(f"{k}={str(v)[:60]!r}" for k, v in i.girdi.items())
        print(f"[{yerel_zaman(i.zaman)}] {i.durum:<10} {i.arac}({girdi})")


def _tunel(a: argparse.Namespace) -> None:
    """asistan tunel ac|kapat|durum: Tailscale Funnel ile panele sabit internet adresi."""
    from tavren.istemciler.panel.sunucu import erisim_ac
    from tavren.istemciler.panel.tunel import Tunel, TunelHatasi
    from tavren.kapi import arka_uc
    kasa = _kasa_bul(a.kasa)
    ayarlar = Ayarlar(kasa)
    port, https = ayarlar.al("panel.port"), ayarlar.al("panel.tunel_portu")
    t = Tunel()
    try:
        if a.alt == "ac":
            if not arka_uc.bagli_mi(kasa.sistem):
                raise CliHatasi("Bu kasanın hesabı yok; hesapsız kasa dışarı açılmaz. Önce: asistan kapi hesap ekle "
                                "(ya da yönetim panelinde kasanın sayfası)")
            if not erisim_ac(kasa).sifre_var:
                raise CliHatasi("Panel internete açılacak ama şifre yok. Önce: asistan panel sifre")
            d = t.ac(port, https)
            print(f"Tünel açık: {d.adres}\n(Panel açık olmalı: asistan panel. Girişte panel şifresi sorulur.)")
            return
        if a.alt == "kapat":
            t.kapat(https)
            print("Tünel kapatıldı; panel artık yalnızca bu bilgisayardan.")
            return
        d = t.durum(https)
    except TunelHatasi as e:
        raise CliHatasi(str(e)) from e
    if not d.kurulu:
        print("Tailscale kurulu değil: https://tailscale.com/download (kurup giriş yap, sonra: asistan tunel ac)")
        return
    print(f"Tailscale: {'bağlı' if d.giris else d.durum}")
    if d.adres:
        print(f"Adres: {d.adres}")
    if d.acik:
        print(f"Tünel AÇIK -> {d.hedef or '?'}")
        if d.hedef and not d.hedef.rstrip("/").endswith(f":{port}"):
            print(f"Uyarı: tünel {d.hedef} adresine gidiyor ama panel portu {port}. Yeniden aç: asistan tunel ac")
    else:
        print("Tünel kapalı (açmak için: asistan tunel ac)")


def _kisitla(a: argparse.Namespace) -> None:
    """asistan kisitla ac|kapat|durum: misafir/deneme için kasadaki kisitlama.toml."""
    from tavren.cekirdek import kisitlama
    kasa = _kasa_bul(a.kasa)
    if a.alt == "ac":
        yol = kisitlama.olustur(kasa.kok)
        print(f"Kısıtlı mod açık: {yol}\nYetkileri dosyadan tek tek açıp kapatabilirsin; değişiklik birkaç saniyede geçerli olur.")
    elif a.alt == "kapat":
        print("Kısıtlı mod kapatıldı." if kisitlama.kaldir(kasa.kok) else "Kısıtlı mod zaten kapalı.")
    k = kisitlama.yukle(kasa.kok)
    if not k.etkin:
        if a.alt == "durum":
            print("Kısıtlı mod kapalı (kasada kisitlama.toml yok).")
        return
    adlar = {"komut": "komut çalıştırma", "dis_okuma": "kasa dışından okuma", "dis_yazma": "Asistan_Alani dışına yazma",
             "alan_okuma": "Alan/ okuma", "panel_ayarlari": "panelden ayar değiştirme (uzaktan)"}
    for ad, aciklama in adlar.items():
        print(f"  {aciklama:<38} {'açık' if getattr(k, ad) else 'KAPALI'}")


def _gorev(a: argparse.Namespace) -> None:
    """asistan gorev liste|ekle|iptal (Asistan bunları sohbette de kurar)."""
    from tavren.cekirdek.gorevler import GorevHatasi, Gorevler, ozet_satiri, zaman_coz
    from tavren.hafiza.arsiv import simdi_utc
    db = veritabani.ac(_kasa_bul(a.kasa).veritabani_yolu)
    try:
        g = Gorevler(db)
        if a.alt == "liste":
            bekleyen = g.bekleyenler()
            print("\n".join(ozet_satiri(x) for x in bekleyen) if bekleyen else "(bekleyen görev yok)")
            if a.gecmis:
                print("\nGeçmiş:")
                for x in g.gecmis(a.gecmis):
                    print(f"  [{x.durum}] {ozet_satiri(x)}" + (f"  (hata: {x.son_hata})" if x.son_hata else ""))
        elif a.alt == "ekle":
            try:
                yeni = g.ekle(a.tur, a.metin, zaman_coz(a.zaman), simdi_utc(), a.tekrar or "", "cli",
                                not a.telegramsiz)
            except GorevHatasi as e:
                raise CliHatasi(str(e)) from e
            print(f"Kuruldu: {ozet_satiri(yeni)}\n(Zamanı gelince panel açıksa iletilir: asistan panel)")
        elif a.alt == "iptal":
            if not g.iptal(a.no):
                raise CliHatasi(f"#{a.no} numaralı bekleyen görev yok.")
            print(f"#{a.no} iptal edildi.")
    finally:
        db.close()


# ------------------------------------------------------------------ sohbet
_YARDIM = "Komutlar: /durum  /yeniden (modeli yeniden başlat)  /cik"


async def _sohbet_dongusu(kasa: Kasa) -> None:
    from tavren.cekirdek.orkestrator import Orkestrator, YedegeGecildi
    from tavren.saglayicilar.temel import AracCagrisi, Bitti, MetinParcasi, SaglayiciHatasi

    ork = Orkestrator(kasa)

    def onay_sor(istek) -> None:
        # Model araç çağrısında beklerken soru sorulur; cevap gelince karar köprüye iletilir.
        async def sor():
            print(f"\n\n[ONAY] Asistan izin istiyor: {istek.ozet}")
            if istek.ayrinti and istek.ayrinti != istek.ozet:
                print("  " + istek.ayrinti.replace("\n", "\n  "))
            cevap = (await asyncio.to_thread(input, "Onaylıyor musun? (e/h): ")).strip().lower()
            evet = cevap in ("e", "evet", "y", "yes")
            if not ork.onay.karar(istek.kimlik, evet):
                print("(Bu sorunun süresi dolmuştu; işlem yapılmadı.)")
            else:
                print("Onaylandı.\n" if evet else "Reddedildi.\n")
        asyncio.get_running_loop().create_task(sor())

    ork.onay.dinle(onay_sor)
    print(f"Tavren · kasa: {kasa.ad} · model: {ork.sohbet_tanimi}")
    _model_uyarilari(ork.ayarlar)
    print(_YARDIM)
    try:
        try:
            await ork.baslat()  # süreç kullanıcı yazarken ısınsın
        except SaglayiciHatasi as e:
            print(f"(Uyarı: model hazırlanamadı: {e})")
        while True:
            try:
                metin = (await asyncio.to_thread(input, "\nSen: ")).strip()
            except EOFError:
                break
            if not metin:
                continue
            if metin in ("/cik", "/çık", "/q"):
                break
            if metin == "/durum":
                for k, v in ork.durum().items():
                    print(f"  {k}: {v}")
                continue
            if metin == "/yeniden":
                await ork.yeniden_baslat()
                print("Model yeniden başlatılacak; ayarlar yeniden okundu.")
                _model_uyarilari(ork.ayarlar)
                continue
            if metin.startswith("/"):
                print(_YARDIM)
                continue

            print("\nAsistan: ", end="", flush=True)
            try:
                async for olay in ork.mesaj(metin, kanal="cli"):
                    if isinstance(olay, MetinParcasi):
                        print(olay.metin, end="", flush=True)
                    elif isinstance(olay, AracCagrisi):
                        print(f"(hafızaya bakıyor: {olay.ad}) ", end="", flush=True)
                    elif isinstance(olay, YedegeGecildi):
                        print(f"[ana model hata verdi, yedek kullanılıyor: {olay.yedek}] ", end="", flush=True)
                    elif isinstance(olay, Bitti):
                        print()
            except SaglayiciHatasi as e:
                print(f"\n[Hata: {e}]")
    finally:
        await ork.kapat()


def _sohbet(a: argparse.Namespace) -> None:
    kasa = _kasa_bul(a.kasa)
    _gunluk_kur(kasa, a.ayrinti)
    try:
        asyncio.run(_sohbet_dongusu(kasa))
    except KeyboardInterrupt:
        print("\nGörüşürüz.")


def _ayristirici() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="asistan", description="Tavren kişisel asistan")
    alt = p.add_subparsers(dest="komut", required=True)

    kasa = alt.add_parser("kasa", help="kasa işlemleri").add_subparsers(dest="alt", required=True)
    k = kasa.add_parser("olustur", help="yeni kasa oluştur")
    k.add_argument("yol")
    k.add_argument("--ad", help="kasa adı (varsayılan: klasör adı)")
    k.add_argument("--port", type=int, help="kasanın panel portu (panel.port)")
    k.add_argument("--sec", action="store_true", help="etkin kasa yap")
    k.set_defaults(fn=_kasa_olustur)
    k = kasa.add_parser("sec", help="etkin kasayı değiştir")
    k.add_argument("yol")
    k.set_defaults(fn=_kasa_sec)
    k = kasa.add_parser("bilgi", help="kasa bilgisi")
    k.add_argument("yol", nargs="?")
    k.set_defaults(fn=_kasa_bilgi)
    k = kasa.add_parser("sifirla", help="önce yedek al, sonra kasayı sıfırla (sohbet silinir; port/şifre/Telegram kalır)")
    k.add_argument("yol", nargs="?")
    k.add_argument("--evet", action="store_true", help="onay (olmadan yalnızca ne olacağını yazar)")
    k.set_defaults(fn=_kasa_sifirla)
    k = kasa.add_parser("yeniden-baslat", help="kasa panelini penceresiz yeniden başlat (asistan kendi kasasını "
                                               "da yeniden başlatabilir; yeni süreç eskisiyle birlikte ölmez)")
    k.add_argument("--kasa", help="varsayılan: komutu çalıştıran kasa (ASISTAN_KASA) ya da etkin kasa")
    k.add_argument("--bekle", type=float, help="komut bittikten sonra kaç saniye beklensin "
                                               "(varsayılan: yonetim.yeniden_baslat_bekleme)")
    k.add_argument("--klasor", help="kapı klasörü (varsayılan: yapılandırma klasörü/kapi)")
    k.set_defaults(fn=_kasa_yeniden_baslat)

    k = alt.add_parser("chat", help="terminalden sohbet")
    k.add_argument("--kasa")
    k.add_argument("--ayrinti", action="store_true", help="ayrıntılı log")
    k.set_defaults(fn=_sohbet)

    ay = alt.add_parser("ayar", help="ayarlar").add_subparsers(dest="alt", required=True)
    k = ay.add_parser("listele", help="tüm ayarlar")
    k.add_argument("--sekme")
    k.add_argument("--kasa")
    k.set_defaults(fn=_ayar_listele)
    k = ay.add_parser("ayarla", help="bir ayarı değiştir")
    k.add_argument("anahtar")
    k.add_argument("deger")
    k.add_argument("--kasa")
    k.set_defaults(fn=_ayar_ayarla)
    k = ay.add_parser("sifirla", help="varsayılana döndür")
    k.add_argument("anahtar", nargs="?")
    k.add_argument("--sekme")
    k.add_argument("--hepsi", action="store_true")
    k.add_argument("--kasa")
    k.set_defaults(fn=_ayar_sifirla)

    ks = alt.add_parser("kisilik", help="kişilik").add_subparsers(dest="alt", required=True)
    k = ks.add_parser("goster", help="oluşan sistem promptunu yazdır")
    k.add_argument("--kasa")
    k.set_defaults(fn=_kisilik_goster)

    pn = alt.add_parser("panel", help="web paneli")
    pn.add_argument("--kasa")
    pn.add_argument("--adres", help="ayarı geçersiz kıl (panel.adres)")
    pn.add_argument("--port", type=int, help="ayarı geçersiz kıl (panel.port)")
    pn.add_argument("--ayrinti", action="store_true", help="ayrıntılı log")
    pn.set_defaults(fn=_panel)
    pa = pn.add_subparsers(dest="alt")
    k = pa.add_parser("ac", help="çalışan paneli tarayıcıda tek kullanımlık biletle aç")
    k.add_argument("--kasa")
    k.add_argument("--port", type=int, help="panelin portu (varsayılan: panel.port ayarı)")
    k.set_defaults(fn=_panel_ac)
    k = pa.add_parser("sifre", help="panel şifresini belirle/değiştir (uzaktan erişim için gerekli)")
    k.add_argument("--kaldir", action="store_true", help="şifreyi kaldır")
    k.add_argument("--kasa")
    k.set_defaults(fn=_panel_sifre)
    k = pa.add_parser("oturumlar", help="giriş yapmış cihazlar")
    k.add_argument("--kapat", action="store_true", help="hepsinin oturumunu kapat")
    k.add_argument("--kasa")
    k.set_defaults(fn=_panel_oturumlar)

    kp = alt.add_parser("kapi", help="tek kapı: tek port, kullanıcı adı + parola, herkes kendi kasasının paneline")
    kp.add_argument("--klasor", help="kapı klasörü (varsayılan: yapılandırma klasörü/kapi)")
    kp.add_argument("--adres", help="ayarı geçersiz kıl (kapi.adres)")
    kp.add_argument("--port", type=int, help="ayarı geçersiz kıl (kapi.port)")
    kp.add_argument("--ayrinti", action="store_true", help="ayrıntılı log")
    kp.set_defaults(fn=_kapi)
    ka = kp.add_subparsers(dest="alt")
    k = ka.add_parser("yonetim", help="yönetim paneli (eski ad; yeni komut: asistan yonetim)")
    k.add_argument("--klasor")
    k.add_argument("--port", type=int, help="ayarı geçersiz kıl (kapi.yonetim_port)")
    k.add_argument("--tarayicisiz", action="store_true", help="tarayıcıyı kendiliğinden açma")
    k.add_argument("--ayrinti", action="store_true")
    k.set_defaults(fn=_kapi_yonetim)
    kh = ka.add_parser("hesap", help="kapı hesapları").add_subparsers(dest="islem", required=True)
    k = kh.add_parser("liste", help="hesaplar")
    k.add_argument("--klasor")
    k.set_defaults(fn=_kapi_hesap)
    k = kh.add_parser("ekle", help="hesap ekle (parola sorulur)")
    k.add_argument("ad")
    k.add_argument("--kasa", required=True, help="hesabın kasası (klasör)")
    k.add_argument("--port", type=int, help="kasa panelinin portu (varsayılan: kasanın panel.port ayarı)")
    k.add_argument("--sahip", action="store_true", help="sahip hesabı: internetten (Funnel) giremez")
    k.add_argument("--klasor")
    k.set_defaults(fn=_kapi_hesap)
    for ad, yardim in (("parola", "parolayı değiştir"), ("sil", "hesabı sil"), ("kapat", "hesabı kapat"), ("ac", "hesabı aç")):
        k = kh.add_parser(ad, help=yardim)
        k.add_argument("ad")
        k.add_argument("--klasor")
        k.set_defaults(fn=_kapi_hesap)

    yn = alt.add_parser("yonetim", help="yönetim paneli: kasalar, kapı, hesaplar, kısıtlamalar (yalnızca bu bilgisayarda)")
    yn.set_defaults(fn=_yonetim_baslat, port=None, tarayicisiz=False, ayrinti=False, klasor=None,
                    acilistakileri_baslatma=False)
    ya = yn.add_subparsers(dest="alt")
    k = ya.add_parser("baslat", help="paneli aç (zaten açıksa tarayıcıda öne getir), açılışta işaretli kasaları ve kapıyı başlat")
    k.add_argument("--klasor", help="kapı klasörü (varsayılan: yapılandırma klasörü/kapi)")
    k.add_argument("--port", type=int, help="ayarı geçersiz kıl (kapi.yonetim_port)")
    k.add_argument("--tarayicisiz", action="store_true", help="tarayıcıyı açma (oturum açılışı)")
    k.add_argument("--acilistakileri-baslatma", dest="acilistakileri_baslatma", action="store_true",
                   help="kasaları/kapıyı başlatma, yalnızca paneli aç")
    k.add_argument("--ayrinti", action="store_true")
    k.set_defaults(fn=_yonetim_baslat)
    k = ya.add_parser("kapat", help="yönetim panelini kapat (--hepsi: önce kapıyı ve kasaları da durdur)")
    k.add_argument("--hepsi", action="store_true")
    k.add_argument("--klasor")
    k.set_defaults(fn=_yonetim_kapat)
    k = ya.add_parser("durum", help="panel, kapı ve kasaların durumu")
    k.add_argument("--klasor")
    k.set_defaults(fn=_yonetim_durum)
    for ad, islem, yardim in (("baslat-kasa", "baslat", "kasayı/kapıyı penceresiz başlat"),
                              ("durdur", "durdur", "kasayı/kapıyı durdur (yalnızca doğrulanmış süreç ağacı)"),
                              ("yeniden-baslat", "yeniden", "kasayı/kapıyı penceresiz yeniden başlat")):
        k = ya.add_parser(ad, help=yardim)
        k.add_argument("hedef", nargs="*", help="kasa klasörü ya da 'kapi'")
        k.add_argument("--hepsi", action="store_true",
                       help="listedekiler (başlatırken: açılışta işaretli ya da çalışanlar)")
        k.add_argument("--klasor")
        k.set_defaults(fn=_yonetim_islem, islem=islem)
    yk = ya.add_parser("kasa", help="kasa listesi").add_subparsers(dest="islem", required=True)
    k = yk.add_parser("liste", help="listedeki kasalar")
    k.add_argument("--klasor")
    k.set_defaults(fn=_yonetim_kasa)
    k = yk.add_parser("ekle", help="kasayı listeye ekle")
    k.add_argument("kok")
    k.add_argument("--port", type=int, help="boş = kasanın panel.port ayarı")
    k.add_argument("--acilista", action="store_true", help="açılışta çalıştır")
    k.add_argument("--klasor")
    k.set_defaults(fn=_yonetim_kasa)
    k = yk.add_parser("cikar", help="kasayı listeden çıkar (durdurmaz)")
    k.add_argument("kok")
    k.add_argument("--klasor")
    k.set_defaults(fn=_yonetim_kasa)
    k = yk.add_parser("bul", help="çalışan ama listede olmayan kasaları bul (ör. cmd penceresinde açılmış)")
    k.add_argument("--ekle", action="store_true", help="bulunanları 'açılışta çalıştır' işaretli ekle")
    k.add_argument("--klasor")
    k.set_defaults(fn=_yonetim_kasa)
    k = yk.add_parser("kapi-acilista", help="kapı açılışta çalışsın mı")
    k.add_argument("durum", choices=("ac", "kapat"))
    k.add_argument("--klasor")
    k.set_defaults(fn=_yonetim_kasa)
    k = ya.add_parser("baslangic", help="Windows/Linux oturum açılışında başlatma (varsayılan kapalı)")
    k.add_argument("islem", choices=("ac", "kapat", "durum"))
    k.add_argument("--klasor")
    k.set_defaults(fn=_yonetim_baslangic)
    k = ya.add_parser("_yardimci")
    k.add_argument("--kasa", required=True)
    k.add_argument("--bekle", type=float, default=3.0)
    k.add_argument("--ust-pid", dest="ust_pid", type=int)
    k.add_argument("--klasor")
    k.set_defaults(fn=_yonetim_yardimci)
    k = ya.add_parser("_gecis")
    k.add_argument("--kasa")
    k.add_argument("--klasor")
    k.set_defaults(fn=_yonetim_gecis)

    tg = alt.add_parser("telegram", help="Telegram botu (telefondan yazmak için)").add_subparsers(dest="alt", required=True)
    k = tg.add_parser("baglan", help="bot token'ını gir ve kendi Telegram hesabını eşleştir")
    k.add_argument("--sure", type=int, default=120, help="/start mesajını bekleme süresi (sn)")
    k.add_argument("--kasa")
    k.set_defaults(fn=_telegram_baglan)
    k = tg.add_parser("durum", help="bağlı bot ve izinli kişiler")
    k.add_argument("--kasa")
    k.set_defaults(fn=_telegram_durum)
    k = tg.add_parser("kaldir", help="bağlantıyı kaldır (ya da --kimlik ile tek kişiyi çıkar)")
    k.add_argument("--kimlik", type=int)
    k.add_argument("--kasa")
    k.set_defaults(fn=_telegram_kaldir)

    uy = alt.add_parser("uyandirma", help="modların/scriptlerin asistanı uyandırması (POST /api/uyandir)").add_subparsers(
        dest="alt", required=True)
    k = uy.add_parser("token", help="dış scriptler için uyandırma token'ı oluştur (bir kez gösterilir)")
    k.add_argument("--yenile", action="store_true", help="varsa eskisini geçersiz kılıp yenisini üret")
    k.add_argument("--kasa")
    k.set_defaults(fn=_uyandirma_token)
    k = uy.add_parser("durum", help="ayarlar ve token durumu")
    k.add_argument("--kasa")
    k.set_defaults(fn=_uyandirma_durum)
    k = uy.add_parser("kaldir", help="token'ı sil")
    k.add_argument("--kasa")
    k.set_defaults(fn=_uyandirma_kaldir)

    md = alt.add_parser("mod", help="modlar: ek yetenek paketleri (ör. pdf)").add_subparsers(dest="alt", required=True)
    k = md.add_parser("liste", help="modlar ve durumları")
    k.add_argument("--kasa")
    k.set_defaults(fn=_mod_liste)
    k = md.add_parser("kur", help="modun bağımlılıklarını kur (pip) ve aç")
    k.add_argument("ad")
    k.add_argument("--kasa")
    k.set_defaults(fn=_mod_kur)
    k = md.add_parser("goster", help="modun tanımını ve kodunu göster (onaydan önce incele)")
    k.add_argument("ad")
    k.add_argument("--kasa")
    k.set_defaults(fn=_mod_goster)
    k = md.add_parser("onayla", help="asistanın yazdığı ya da onay isteyen (ör. takvim) modu onayla (özet: asistan mod goster çıktısındaki)")
    k.add_argument("ad")
    k.add_argument("ozet", help="incelediğin kodun özeti (değiştiyse onay reddedilir)")
    k.add_argument("--kasa")
    k.set_defaults(fn=_mod_onayla)
    k = md.add_parser("sil", help="asistanın yazdığı modu kaldır (yedeğe taşınır)")
    k.add_argument("ad")
    k.add_argument("--kasa")
    k.set_defaults(fn=_mod_sil)
    for ad, yardim in (("ac", "modu aç"), ("kapat", "modu kapat")):
        k = md.add_parser(ad, help=yardim)
        k.add_argument("ad")
        k.add_argument("--kasa")
        k.set_defaults(fn=_mod_ac_kapat)

    ss = alt.add_parser("ses", help="ses: tanıma (Whisper) ve sesli cevap (Piper)").add_subparsers(dest="alt", required=True)
    k = ss.add_parser("durum", help="ses motorları hazır mı, kasadaki sesler")
    k.add_argument("--kasa")
    k.set_defaults(fn=_ses_durum)
    k = ss.add_parser("kur", help="hazır ses indir (kasada yoksa) + Whisper modelini indir")
    k.add_argument("--ses", help="indirilecek hazır ses (ör. tr_TR-dfki-medium)")
    k.add_argument("--kasa")
    k.set_defaults(fn=_ses_kur)
    k = ss.add_parser("paylas", help="kasadaki sesi ortak klasöre kopyala (bu bilgisayardaki tüm kasalar kullanır)")
    k.add_argument("ad", nargs="?", help="ses adı (boşsa seçili ses)")
    k.add_argument("--kasa")
    k.set_defaults(fn=_ses_paylas)
    k = ss.add_parser("dene", help="metni seslendirip dosyaya yaz")
    k.add_argument("metin")
    k.add_argument("-o", "--cikti", default="asistan_deneme.ogg")
    k.add_argument("--geri", action="store_true", help="üretilen sesi tekrar yazıya çevir")
    k.add_argument("--kasa")
    k.set_defaults(fn=_ses_dene)
    k = ss.add_parser("yazi", help="bir ses dosyasını yazıya çevir")
    k.add_argument("dosya")
    k.add_argument("--kasa")
    k.set_defaults(fn=_ses_yazi)

    k = alt.add_parser("disa-aktar", help="sohbet geçmişini Markdown dosyalarına aktar")
    k.add_argument("--hedef", help="klasör (varsayılan: <kasa>/Asistan_Alani/Disa_Aktarim)")
    k.add_argument("--kasa")
    k.set_defaults(fn=_disa_aktar)
    tn = alt.add_parser("tunel", help="Tailscale Funnel: panele internetten sabit https adresi").add_subparsers(
        dest="alt", required=True)
    for ad, yardim in (("ac", "tüneli aç (kasanın hesabı ve panel şifresi gerekir)"), ("kapat", "tüneli kapat"), ("durum", "adres ve durum")):
        k = tn.add_parser(ad, help=yardim)
        k.add_argument("--kasa")
        k.set_defaults(fn=_tunel)
    kt = alt.add_parser("kisitla", help="kısıtlı mod (misafirlere denetirken komut/dış klasörleri kapat)").add_subparsers(
        dest="alt", required=True)
    for ad, yardim in (("ac", "kasaya kisitlama.toml koy"), ("kapat", "kisitlama.toml'u kaldır"), ("durum", "neler kapalı")):
        k = kt.add_parser(ad, help=yardim)
        k.add_argument("--kasa")
        k.set_defaults(fn=_kisitla)
    gv = alt.add_parser("gorev", help="hatırlatmalar ve zamanlanmış görevler").add_subparsers(dest="alt", required=True)
    k = gv.add_parser("liste", help="bekleyen hatırlatma/görevler")
    k.add_argument("--gecmis", type=int, default=0, help="son N biten/iptal görevi de göster")
    k.add_argument("--kasa")
    k.set_defaults(fn=_gorev)
    k = gv.add_parser("ekle", help="hatırlatma ya da görev kur")
    k.add_argument("zaman", help="yerel saat: 'YYYY-AA-GG SS:DD'")
    k.add_argument("metin")
    k.add_argument("--tur", choices=("hatirlatma", "gorev"), default="hatirlatma")
    k.add_argument("--tekrar", help="gunluk / haftaici / haftalik / haftalik:pzt,car / aylik / aralik:<dk>")
    k.add_argument("--telegramsiz", action="store_true", help="sonucu Telegram'a gönderme")
    k.add_argument("--kasa")
    k.set_defaults(fn=_gorev)
    k = gv.add_parser("iptal", help="bekleyen bir görevi iptal et")
    k.add_argument("no", type=int)
    k.add_argument("--kasa")
    k.set_defaults(fn=_gorev)
    k = alt.add_parser("islemler", help="Asistan'nın dosya/komut/web işlemleri ve izin kararları")
    k.add_argument("--adet", type=int, default=50)
    k.add_argument("--kasa")
    k.set_defaults(fn=_islemler)

    hf = alt.add_parser("hafiza", help="Asistan'nın hafızası").add_subparsers(dest="alt", required=True)
    k = hf.add_parser("olgular", help="bildiği olgular")
    k.add_argument("--kasa")
    k.set_defaults(fn=_hafiza_olgular, yalniz_profil=False)
    k = hf.add_parser("profil", help="yalnızca kalıcı olgular")
    k.add_argument("--kasa")
    k.set_defaults(fn=_hafiza_olgular, yalniz_profil=True)
    k = hf.add_parser("sil", help="bir olguyu sil")
    k.add_argument("numara", type=int)
    k.add_argument("--kasa")
    k.set_defaults(fn=_hafiza_sil)
    k = hf.add_parser("bolumler", help="konuşma bölümleri")
    k.add_argument("--adet", type=int, default=30)
    k.add_argument("--ozetli", action="store_true", help="özetleri de göster")
    k.add_argument("--kasa")
    k.set_defaults(fn=_hafiza_bolumler)
    k = hf.add_parser("isle", help="bekleyen özetleme işlerini şimdi yap")
    k.add_argument("--kasa")
    k.set_defaults(fn=_hafiza_isle)
    k = hf.add_parser("ara", help="geçmiş konuşmalarda ara (etiket / metin / tarih)")
    k.add_argument("--etiket", help="tur:ad ya da ad (ör. konu:martılar, martı)")
    k.add_argument("--metin", help="mesajlarda geçen kelime(ler)")
    k.add_argument("--bas", help="başlangıç tarihi YYYY-AA-GG")
    k.add_argument("--bit", help="bitiş tarihi YYYY-AA-GG")
    k.add_argument("--adet", type=int, default=10)
    k.add_argument("--kasa")
    k.set_defaults(fn=_hafiza_ara)
    k = hf.add_parser("oku", help="bir bölümün saatli dökümü")
    k.add_argument("bolum", type=int)
    k.add_argument("--sayfa", type=int, default=1)
    k.add_argument("--kasa")
    k.set_defaults(fn=_hafiza_oku)
    k = hf.add_parser("etiketler", help="etiket listesi")
    k.add_argument("--tur", choices=("kisi", "yer", "konu", "proje", "olay"))
    k.add_argument("--kasa")
    k.set_defaults(fn=_hafiza_etiketler)
    k = hf.add_parser("bakim", help="hafıza bakımı: benzer olguları birleştir, eskiyenleri arşive al (önce önizleme)")
    k.add_argument("--uygula", type=int, metavar="NO", help="önizlemeyi uygula (önce yedek alınır)")
    k.add_argument("--kalicilik", help="kalıcılığı kaldırılacak olgu numaraları (öneridekilerden), ör. 3,5")
    k.add_argument("--haric-birlestir", help="uygulanmayacak birleştirmeler (B0, B1 ... sırası), ör. 0,2")
    k.add_argument("--haric-arsiv", help="arşive alınmayacak olgu numaraları, ör. 12,40")
    k.add_argument("--geri-al", type=int, metavar="NO", help="uygulanmış bakımı geri al")
    k.add_argument("--goster", type=int, metavar="NO", help="bir bakım kaydını göster")
    k.add_argument("--liste", action="store_true", help="geçmiş bakımlar")
    k.add_argument("--adet", type=int, default=20)
    k.add_argument("--kasa")
    k.set_defaults(fn=_hafiza_bakim)
    k = hf.add_parser("olcum", help="prompta giren olgu/özet sayısı ve token")
    k.add_argument("--kasa")
    k.set_defaults(fn=_hafiza_olcum)
    k = hf.add_parser("baglam", help="modele giden tam sistem promptunu (kişilik + hafıza) yazdır")
    k.add_argument("--araclarla", action="store_true", help="araç notunu da ekle")
    k.add_argument("--kasa")
    k.set_defaults(fn=_hafiza_baglam)
    return p


def main(argv: list[str] | None = None) -> int:
    from tavren.kapi.gunluk import cikti_yonlendir
    cikti_yonlendir()  # yönetim panelinin başlattığı penceresiz süreç: çıktı sınırlı günlük dosyasına
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows konsolunda Türkçe karakterler
    a = _ayristirici().parse_args(argv)
    try:
        a.fn(a)
    except (KasaHatasi, kisilik.KisilikHatasi, AyarHatasi, CliHatasi) as e:
        print(f"Hata: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
