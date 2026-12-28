"""Mod araçları (v0.12.1): asistan kendine mod yazar (`mod_yaz`) ve kendi modunu okur (`mod_oku`).

Yazılan mod kasanın `Sistem/Modlar/<ad>/` klasörüne **taslak** olarak gider: kullanıcı panelde (Ayarlar → Modlar →
Kodu gör → Onayla) onaylayana kadar kod içe aktarılmaz, çalıştırılmaz. Değiştirilen modun onayı düşer, eski hâli
`Sistem/Yedekler/modlar/`a kopyalanır. Kısıtlı modda `izinler.mod_yaz` kapalıdır (kisitlama.toml `mod_yaz`, komut kapalıysa her zaman).
"""

from __future__ import annotations

from tavren import modlar
from tavren.araclar.kayit import AracBaglami, AracHatasi, AracTanimi

SABLON = '''from tavren.araclar.kayit import AracBaglami, AracHatasi, AracTanimi


def _calistir(b: AracBaglami, g: dict) -> str:
    import requests  # bağımlılığı fonksiyon içinde içe aktar
    ...
    return "modele dönecek düz metin"


ARACLAR = (
    AracTanimi("hava_durumu", "Bir şehrin hava durumunu getirir. ...",
               {"type": "object", "properties": {"sehir": {"type": "string"}}, "required": ["sehir"]},
               _calistir, "mod", gunlukle=True),
)'''

ARKA_PLAN_SABLONU = '''ARKA_PLAN_SANIYE = 300  # 5 dakikada bir


def ARKA_PLAN(b: AracBaglami) -> None:
    import datetime, json
    deger = _olc()  # kendi ölçümün (kısa, zaman aşımlı)
    if deger is None or deger < ESIK:
        return
    dosya = b.veri_klasoru() / "durum.json"
    bugun = datetime.date.today().isoformat()
    durum = json.loads(dosya.read_text("utf-8")) if dosya.exists() else {}
    if durum.get("tarih") == bugun:
        return  # bugün zaten uyandırdı
    b.uyandir(f"Eşik aşıldı: {deger}. Kullanıcıya kısaca haber ver.", telegram=True)
    dosya.write_text(json.dumps({"tarih": bugun}), "utf-8")'''

# v0.20: sessiz uyandırma + yüklenen dosya okuma (ödev değerlendirme örneği)
SESSIZ_SABLONU = '''def _gonder(b: AracBaglami, g: dict) -> str:       # sekme çağırır: v.arac("odev_gonder", {...})
    import json
    no, yol = int(g["odev"]), str(g["dosya"])     # dosya: v.yukle'nin döndürdüğü yol
    (b.veri_klasoru() / f"odev{no}.json").write_text(json.dumps({"durum": "bekliyor", "dosya": yol}), "utf-8")
    return b.uyandir(f"Ödev {no} teslim edildi. dosya_oku_odev ile '{yol}' dosyasını oku, değerlendir, "
                     f"odev_degerlendir ile notu ve geri bildirimi kaydet.", sessiz=True)   # "... (iş: s3) ..."


def _dosya_oku(b: AracBaglami, g: dict) -> str:   # model çağırır
    return b.yuklenen_oku(str(g["yol"]))           # metin; .zip ise içindeki metin dosyaları; ikiliyse "okunamaz"


def _degerlendir(b: AracBaglami, g: dict) -> str: # model çağırır: sonucu kaydeder, sekme buradan okur
    import json
    dosya = b.veri_klasoru() / f"odev{int(g['odev'])}.json"
    durum = json.loads(dosya.read_text("utf-8"))
    durum.update(durum="degerlendirildi", puan=g["puan"], geri_bildirim=g["geri_bildirim"])
    dosya.write_text(json.dumps(durum, ensure_ascii=False), "utf-8")
    return "kaydedildi"'''

SEKME_SABLONU = '''export default {
  async ac(kok, v) {
    const anlatim = await v.arac("konu_getir", { konu: "isaretciler" });   // Markdown metin
    const cevap = v.metinKutusu({ monospace: true, satir: 8, taslak: "odev3", yerTutucu: "Kodunu yaz..." });
    const secici = v.dosyaSecici({ uzantilar: [".cpp", ".h", ".zip"], klasor: "odev3" });
    const durum = v.el("p", { sinif: "soluk" });
    const gonder = v.el("button", { sinif: "dugme birincil", onclick: async () => {
      const yol = secici.dosyalar.at(-1)?.yol;
      if (!yol) return v.bildir("Önce dosya seç", true);
      durum.textContent = "Değerlendiriliyor…";
      try {
        const kabul = await v.arac("odev_gonder", { odev: 3, dosya: yol });   // içinde b.uyandir(..., sessiz=True)
        await v.isBekle(kabul);                                              // sessiz iş bitene kadar
        const s = JSON.parse(await v.arac("odev_durum", { odev: 3 }));
        durum.replaceChildren(v.markdown(`**Puan:** ${s.puan}\\n\\n${s.geri_bildirim}`));
        cevap.taslakSil();
      } catch (e) { durum.textContent = e.message; }
    } }, "Gönder");
    kok.replaceChildren(v.el("div", { sinif: "kart" }, v.markdown(anlatim)),
                        v.el("div", { sinif: "kart yigin" }, cevap, secici, gonder, durum));
  },
};'''


def _yaz(b: AracBaglami, g: dict) -> str:
    zaman = b.saat().isoformat(timespec="seconds")
    try:
        m, islem = modlar.yaz(b.kasa.kok, str(g.get("ad") or ""), str(g.get("baslik") or ""),
                              str(g.get("aciklama") or ""), list(g.get("bagimliliklar") or []),
                              str(g.get("kod") or ""), b.kasa.yedekler / "modlar", zaman,
                              str(g.get("sekme_js") or ""), str(g.get("sekme_baslik") or ""),
                              str(g.get("sekme_ikon") or ""), str(g.get("skill") or ""),
                              str(g.get("skill_aciklama") or ""))
    except modlar.ModHatasi as e:
        raise AracHatasi(str(e)) from e
    ne = "oluşturuldu" if islem == "olustur" else "güncellendi (eski hâli yedeklendi, önceki onay düştü)"
    bag = ", ".join(x.paket for x in m.bagimliliklar)
    return (f"`{m.ad}` modu taslak olarak {ne}. Kod henüz ÇALIŞMIYOR: kullanıcı panelde Ayarlar → Modlar → "
            f"'{m.baslik}' → Kodu gör → Onayla demeli" + (f", sonra Kur ile bağımlılıkları ({bag}) kurmalı" if bag else "")
            + ". Bunu kullanıcıya kısaca söyle. Onaylanınca araçları bir sonraki mesajdan itibaren sende olur.")


# v0.17.4: kod yazma rehberi araç açıklamasında değil (her istekte ~1,5k token gidiyordu); mod_oku boş adla verir.
REHBER = (
    "# Mod yazma rehberi\n"
    "- Kod tek dosya (araclar.py): `ARACLAR = (AracTanimi(ad, aciklama, json_sema, fonksiyon, 'mod', gunlukle=True), ...)`; "
    "fonksiyon (b: AracBaglami, g: dict) -> str (modele dönecek düz metin). Hata için `raise AracHatasi(\"...\")`.\n"
    "- Bağımlılıkları fonksiyonun İÇİNDE içe aktar; mod_yaz'ın bagimliliklar alanına pip adı + modül adı yaz.\n"
    "- Dosya erişimi: `from tavren.araclar.dosya_araclari import Politika` ve `Politika(b).coz(yol)` (izin kuralları).\n"
    "- Araç adları mevcut araçlarla çakışmasın; açıklamaları kısa tut (her mesajda modele gider).\n"
    "- Toplu çağrı (her araç adımında tüm konuşma yeniden okunur): arka arkaya birkaç kez çağrılabilecek araçta "
    "(okuma, ekleme, işaretleme) şemanın properties'ine `\"toplu\": {\"type\": \"array\", \"items\": {\"type\": "
    "\"object\"}}` ekle; `required` aynı kalır. Fonksiyonun değişmez: program her öğeyi (ortak alanlarla birleştirip) "
    "ayrı çağrı gibi izin, onay ve günlükten geçirerek çalıştırır. `toplu` adını başka anlamda kullanma. Silme, "
    "cihaz açma/kapatma gibi geri alınamaz işlere ekleme.\n"
    "- Panel sekmesi (isteğe bağlı, sekme_js): ES modülü `export default { ac(kok, v) {...}, kapat() {} }`. "
    "v.el(etiket, ozellikler, ...cocuklar), v.arac(ad, girdi) (yalnızca bu modun araçları; metin döner), v.al/v.gonder "
    "(panel API), v.bildir(metin), v.asistanAdi(). Stil sınıfları: kart, dugme, birincil, soluk, yigin, satir. "
    "Araçsız yalnızca sekme de olur (kod boş).\n"
    "- Mod skill'i (isteğe bağlı, mod_yaz'ın skill + skill_aciklama alanları): modun nasıl kullanılacağını anlatan "
    "talimat. Adı mod adıyla aynı olur, mod açıkken 🔒 skill olarak listelenir, mod kaldırılınca kendiliğinden gider. "
    "Verilmezse var olan korunur. Araç açıklamasına sığmayan kullanım kurallarını buraya yaz.\n"
    "- Sekme ikonları: yildiz, grafik, takvim, not, liste, kalp, para, kitap, harita, kod, ev, hava, saglik, alisveris.\n"
    "- Uyandırma (olaya bağlı tetikleme): `b.uyandir(metin, telegram=True)` sana talimat bırakır; zamanlanmış görev gibi "
    "hemen yaparsın, cevabın sohbete/panele (telegram=True ise Telegram'a da) gider. Metni sana talimat olarak, bağlamı "
    "hatırlamayacakmış gibi açık yaz. Sınır: aynı kaynak dakikada en fazla 2 (ayar); aşılırsa AracHatasi. Her uyandırma "
    "işlem günlüğüne düşer. Yalnızca panel açıkken.\n"
    "- Arka plan işlevi (isteğe bağlı): araclar.py'de `def ARKA_PLAN(b): ...` ve `ARKA_PLAN_SANIYE = 300`. Panel açıkken "
    "periyodik çalışır (en sık 60 sn), model çağrılmaz; yalnızca işlev b.uyandir derse çalışırsın. Ağ/dosya işini "
    "kısa tut (zaman aşımı koy), hata olursa sessizce dön. Kalıcı durum (ör. 'bugün uyardım') için "
    "`b.veri_klasoru()` (Sistem/Mod_Verisi/<mod>/) içine JSON yaz; günde bir kez için tarihi sakla.\n"
    "\n## v0.20 eklenenler\n"
    "- Sessiz uyandırma: `b.uyandir(metin, telegram=False, sessiz=True) -> str`. Sen ayrı bir oturumda uyanır, "
    "araçlarını kullanırsın (ör. sonucu kaydeden araç); talimat da cevabın da sohbete girmez, Telegram'a gitmez "
    "(telegram=True açıkça verilmedikçe). Araç çağrıları işlem günlüğüne, işin özeti 'sessiz_is' olarak düşer; ana "
    "sohbete bir sonraki mesajda tek satır not gelir. Dönen metinde iş kimliği var (\"iş: s3\"). Aynı dakikada 2 sınırı "
    "geçerli. Sessiz işte soru soramazsın: talimat tek başına yeterli olsun, sonucu mutlaka bir araçla kaydettir.\n"
    "- Yüklenen dosyalar (araclar.py): `b.yuklenenler() -> [{yol, boyut}]`, `b.yuklenen_oku(yol, azami_karakter=20000) "
    "-> str` (metin; .zip içindeki metin dosyaları; ikiliyse \"okunamaz\"), `b.yuklenen_gorsel(yol)` (png/jpg/gif/webp; "
    "aracın sonucu olarak return et, görseli görürsün). Dosyalar Sistem/Mod_Verisi/<mod>/yuklemeler/ altında.\n"
    "- Yükleme ayarı (mod.toml, isteğe bağlı): `[yukleme]` `uzantilar = [\".cpp\", \".h\", \".zip\"]`, `azami_mb = 5`. "
    "Yoksa metin/kod/görsel/pdf/zip kabul edilir; .exe/.bat/.ps1 gibi çalıştırılabilirler hiçbir zaman. Genel sınır "
    "ayarı modlar.yukleme_mb (varsayılan 5). Aynı ad varsa üzerine yazılmaz, ada zaman damgası eklenir.\n"
    "- Sekme (sekme_js) yeni yardımcılar:\n"
    "  - `v.markdown(metin) -> HTMLElement`: güvenli Markdown (başlık, kalın/eğik, liste, `kod`, ``` blok, tablo, "
    "bağlantı); ham HTML yazı olarak görünür, bağlantılar yalnızca http/https (yeni sekmede). Tema renklerini alır, "
    "telefonda kod/tablo yatay kayar. Ör: `kok.append(v.markdown(await v.arac(\"konu_getir\", {})))`.\n"
    "  - `v.yukle(dosya | input | FileList, {klasor?, uzantilar?, ad?}) -> Promise<{ad, yol, boyut}>` (input multiple "
    "ise dizi). `yol` modun veri klasörüne göre (\"yuklemeler/odev3/cozum.cpp\"): araca bunu ver. klasor yalnızca "
    "harf/rakam/_/- (en fazla 3 düzey). Ör: `const {yol} = await v.yukle(input, {klasor: \"odev3\"})`.\n"
    "  - `v.isBekle(kimlikVeyaKabulMetni, ms=300000) -> Promise<is>`: sessiz iş bitene kadar bekler (canlı akış + "
    "yoklama); `is` = {kimlik, durum: \"bitti\", sonuc, araclar}; iş hata verirse reddeder. Kimliksiz çağrıda bu modun "
    "bir sonraki işini bekler. Sonucu sonra kendi aracınla oku.\n"
    "  - `v.bekle(kosulFn, {ms=60000, aralik=1000}) -> Promise<deger>`: kosulFn (async olabilir) doğru bir şey "
    "döndürene kadar yoklar. Ör: `await v.bekle(async () => JSON.parse(await v.arac(\"odev_durum\", {odev: 3})).puan)`.\n"
    "  - `v.metinKutusu({deger, satir=3, azamiSatir=30, monospace=false, yerTutucu, taslak: \"anahtar\", oninput}) -> "
    "<textarea>`: kendiliğinden uzar; monospace'te Tab girinti yapar; `taslak` verilirse yazılan bu tarayıcıda saklanır "
    "(sayfa kapansa da geri gelir), gönderince `kutu.taslakSil()`.\n"
    "  - `v.dosyaSecici({uzantilar, coklu=false, klasor, etiket, otomatik=true, onyukle(sonuc), onhata}) -> HTMLElement`: "
    "düğme + liste; seçileni hemen yükler, sonuçlar `secici.dosyalar` ([{ad, yol, boyut}]).\n"
    "  - `v.taslak.al(anahtar) / kaydet(anahtar, deger) / sil(anahtar)`: modun tarayıcı taslakları.\n"
    "- Güvenlik: yükleme yalnızca kendi modunun klasörüne; '..' ya da '/' içeren ad, izinsiz uzantı, sınırı aşan "
    "boyut reddedilir. Yüklenen dosyalar panelden geri indirilmez.\n\n"
    "Örnek araclar.py:\n" + SABLON + "\n\nÖrnek arka plan işlevi:\n" + ARKA_PLAN_SABLONU
    + "\n\nÖrnek sessiz değerlendirme (araclar.py parçası; ARACLAR'a odev_gonder/dosya_oku_odev/odev_degerlendir/"
      "odev_durum tanımlarını ekle):\n" + SESSIZ_SABLONU + "\n\nÖrnek sekme.js (soru-cevap + dosya + sessiz iş):\n"
    + SEKME_SABLONU)


def _oku(b: AracBaglami, g: dict) -> str:
    ad = str(g.get("ad") or "").strip()
    if not ad:
        return REHBER
    m = modlar.bul(ad)
    if m is None:
        raise AracHatasi("Böyle bir mod yok.")
    k = modlar.kod(m)
    durum = "onaylı" if m.onayli else "onay bekliyor"
    return (f"Mod `{m.ad}` ({m.kaynak}, {durum}, {'kurulu' if m.kurulu else 'bağımlılık eksik'})\n\n"
            f"--- mod.toml ---\n{k['mod_toml']}\n--- araclar.py ---\n{k['araclar_py']}"
            + (f"\n--- sekme.js ---\n{k['sekme_js']}" if k["sekme_js"] else "")
            + "".join(f"\n--- skiller/{a} ---\n{t}" for a, t in k["skiller"].items()))


def _yaz_ozet(g: dict) -> tuple[str, str]:
    kod = ((f"# skill\n{g['skill']}\n\n" if g.get("skill") else "") + str(g.get("kod") or "")
           + (("\n\n// sekme.js\n" + str(g["sekme_js"])) if g.get("sekme_js") else ""))
    return (f"Mod yazma: {g.get('ad')} — {str(g.get('aciklama') or '')[:150]}",
            kod[:2000] + ("\n…" if len(kod) > 2000 else ""))


ARACLAR: tuple[AracTanimi, ...] = (
    AracTanimi(
        "mod_yaz",
        "Kendine mod (yeni yetenek: Python araçları, isteğe bağlı panel sekmesi ve seni uyandıran arka plan işlevi) yazar ya da kendi modunu günceller. "
        "Yalnızca kullanıcı isterse ya da önerip onay aldıysan. Önce mod_oku'yu adsız çağırıp rehberi oku. Mod taslak "
        "kaydedilir; kullanıcı panelde onaylamadan çalışmaz.",
        {"type": "object", "properties": {
            "ad": {"type": "string", "description": "küçük harf, rakam, _"},
            "baslik": {"type": "string", "description": "panelde görünen kısa ad"},
            "aciklama": {"type": "string", "description": "1-2 cümle"},
            "bagimliliklar": {"type": "array", "items": {
                "type": "object", "properties": {
                    "paket": {"type": "string", "description": "pip adı, ör. 'requests>=2.31'"},
                    "modul": {"type": "string", "description": "içe aktarma adı"}},
                "required": ["paket", "modul"]}},
            "kod": {"type": "string", "description": "araclar.py tam içeriği"},
            "sekme_js": {"type": "string"},
            "sekme_baslik": {"type": "string", "description": "en fazla 24 karakter"},
            "sekme_ikon": {"type": "string"},
            "skill": {"type": "string", "description": "modun kullanım talimatı (Markdown)"},
            "skill_aciklama": {"type": "string", "description": "skill ne zaman okunur"}},
         "required": ["ad", "baslik", "aciklama"]},
        _yaz, "mod", "izinler.mod_yaz", ozetle=_yaz_ozet, gunlukle=True),
    AracTanimi(
        "mod_oku",
        "Bir modun tanımını ve kodunu okur. Ad boşsa mod yazma rehberini verir (mod_yaz'dan önce).",
        {"type": "object", "properties": {"ad": {"type": "string"}}},
        _oku, "mod"),
)
