# Tavren için mod yazma

## Bu dosya nasıl kullanılır (insan için)
1. Bu dosyanın **tamamını** kullandığın yapay zekâya ver.
2. Altına ne istediğini yaz. Örnek: "Buna göre, okuduğum kitapları ve sayfa sayısını takip eden bir mod yaz."
3. Sana verdiği dosyaları, söylediği klasör yapısıyla bilgisayarında oluştur. Not Defteri ile kaydederken "Tür: Tüm
   dosyalar", "Kodlama: UTF-8" seç; dosya adı `mod.toml.txt` olmasın.
4. Panelde **Ayarlar → Modlar → Mod ekle**: klasörü seç ya da zip'leyip sürükle (klasöre sağ tık → "ZIP dosyasına
   sıkıştır").
5. Açılan pencerede kodu incele, **Onayla ve aç**. Paket istiyorsa **Kur**'a bas.

> **Dikkat:** onaylanan mod bilgisayarında **senin yetkinle** çalışır (dosya, internet, program). Ne yaptığını
> anlamadığın kodu onaylama; yapay zekâna "bu kod neye erişiyor?" diye sor.

---

# Buradan sonrası mod yazan yapay zekâ için

Tavren, kullanıcının bilgisayarında çalışan Python (3.11+) tabanlı bir kişisel asistandır. **Mod** ona yeni araç
(modelin çağırdığı işlev), isteğe bağlı panel sekmesi, kullanım talimatı (skill) ve arka plan işi ekleyen bir
klasördür. Kaynak kodunu görmene gerek yok; aşağıdakiler sözleşmenin tamamıdır. Burada yazmayan bir işlev **varsayma**.

## 1. Klasör yapısı
```
<ad>/
  mod.toml          zorunlu
  araclar.py        araclar.py ya da sekme.js'ten en az biri zorunlu
  sekme.js          isteğe bağlı: panel sekmesi
  skiller/<ad>.md   isteğe bağlı: kullanım talimatı (dosya adı modun adıyla AYNI olmalı)
```
- `<ad>`: küçük harf (Türkçe harf yok), rakam, `_`; harfle başlar; 2–32 karakter.
- **Yalnızca bu dosyalar alınır.** Yardımcı `.py`, `.json`, resim vb. eklenmez: tüm Python kodu `araclar.py`
  içinde, tüm sekme kodu `sekme.js` içinde olmalı (yerel `import` yok).
- Dosyalar UTF-8 metin, her biri en fazla 512 KB; zip en fazla 6 MB; tek seferde tek mod.
- Uygulamayla gelen mod adları kullanılamaz: `ajanlar`, `excel`, `hafiza_temizlik`, `ingilizce`, `masa_oyunlari`,
  `oturum_guvenligi`, `pdf`, `takvim`, `word`.

## 2. mod.toml
```toml
ad = "ornek"              # klasör adıyla aynı
baslik = "Örnek"          # panelde görünen ad
aciklama = "Ne yapar, 1-2 cümle."
surum = "1.0"

[[bagimlilik]]            # yalnızca ek Python paketi gerekiyorsa; her paket için bir blok
paket = "requests>=2.31"  # pip adı + isteğe bağlı sürüm (adres/URL ya da pip seçeneği olmaz)
modul = "requests"        # import adı

[sekme]                   # yalnızca sekme.js varsa
baslik = "Örnek"          # en fazla 24 karakter
ikon = "liste"            # yildiz grafik takvim not liste kalp para kitap harita kod ev hava saglik alisveris

[yukleme]                 # yalnızca sekme dosya yüklüyorsa
uzantilar = [".txt", ".csv"]
azami_mb = 5
```
Başka alan ekleme (ayarlar için `[[ayar]]` aşağıda). `onay_gerekli` ve `yazan` alanlarını yazma.

### Ayarlar: `[[ayar]]` (isteğe bağlı)
Kullanıcının panelden değiştireceği değerler (hedef, saat, birim, aç/kapat) için her ayara bir blok:
```toml
[[ayar]]
ad = "sinir"              # küçük harf/rakam/_, harfle başlar
varsayilan = 10           # zorunlu; türü de bu belirler: tam sayı, ondalık, metin ya da true/false
aciklama = "Günlük sınır" # panelde ayarın metni
min = 1                   # isteğe bağlı, yalnızca sayı ayarında
max = 100

[[ayar]]
ad = "birim"
varsayilan = "km"
aciklama = "Uzaklık birimi"
secenekler = ["km", "mil"] # isteğe bağlı, yalnızca metin ayarında; varsayılanı içermeli
```
- Panelde **Ayarlar → Modlar** sayfasında mod listesinin altında görünür; mod eklenir eklenmez oradadır.
- Kodda tam adı `mod_<modun adı>.<ayar>`: `b.ayarlar().al("mod_ornek.sinir")` (`araclar.py` araçlarında ve
  `ARKA_PLAN` içinde). `ayarlar` bir **yöntemdir**, parantezle çağır. Değeri her kullanımda yeniden oku.
- Değer kasada saklanır, mod güncellenince korunur. Yeni sınırlara uymayan eski değer yerine varsayılan gelir.
- `sekme.js` ayarları doğrudan okuyamaz: gereken değeri bir aracın sonucunda döndür.
- Ayar değiştirmek kullanıcının işi: modun koddan ayar yazmasın. Modun kendi biriktirdiği veri veri klasörüne gider.

## 3. araclar.py
```python
from tavren.araclar.kayit import AracBaglami, AracHatasi, AracTanimi

def _selamla(b: AracBaglami, g: dict) -> str:
    ad = str(g.get("ad") or "").strip()
    if not ad:
        raise AracHatasi("ad boş olamaz.")
    return f"Merhaba {ad}"            # her zaman düz metin döndür

ARACLAR = (
    AracTanimi("ornek_selamla", "Verilen kişiyi selamlar.",
               {"type": "object", "properties": {"ad": {"type": "string"}}, "required": ["ad"]},
               _selamla, "mod", gunlukle=True),
)
```
`AracTanimi(ad, aciklama, json_semasi, islev, grup, gunlukle=...)`
- `ad`: `[a-z][a-z0-9_]`; **modun adıyla başlat** (`ornek_...`). Yerleşik bir araçla aynı ad olursa seninki yok sayılır.
- `aciklama`: kısa; her mesajda modele gider. Ne zaman kullanılacağı anlaşılmalı.
- `json_semasi`: JSON Schema nesnesi. Girdi otomatik **doğrulanmaz**: işlev içinde `g.get(...)` ile denetle, tür çevir.
- `grup`: `"mod"` (modele de sekmeye de açık) ya da `"ic"` (yalnızca sekme çağırır, modele verilmez).
- `gunlukle=True`: çağrı işlem günlüğüne yazılır (veri değiştiren araçlarda kullan).
- `izin_ayari="izinler.komut"`: araç program/komut çalıştırıyorsa ekle; kullanıcının komut izni geçerli olur.
- Hata: `raise AracHatasi("Türkçe, anlaşılır açıklama")`.
- Toplu çağrı (isteğe bağlı): art arda çok çağrılan ekleme araçlarında `properties`'e
  `"toplu": {"type": "array", "items": {"type": "object"}}` ekle; işlev değişmez, program her öğe için ayrı çağırır.
  Silme ve geri alınamaz işlere ekleme.

### `b` (AracBaglami) ile yapılabilenler
| Çağrı | Ne verir |
|---|---|
| `b.veri_klasoru()` | `pathlib.Path`: modun kalıcı klasörü. **Tüm durumu burada tut** (JSON, sqlite). |
| `b.ayarlar().al("mod_<ad>.<ayar>")` | modun `[[ayar]]` değeri (bölüm 2). |
| `b.saat()` | şu an (UTC, saat dilimli). Yerel için `b.saat().astimezone()`. |
| `b.uyandir(metin, telegram=False, sessiz=False)` | asistana talimat bırakır (aşağıda). |
| `b.yuklenenler()` | `[{"yol", "boyut"}]`: sekmeden yüklenen dosyalar. |
| `b.yuklenen_oku(yol, azami_karakter=20000)` | dosyanın metni (zip ise içindeki metinler). |
| `b.yuklenen_gorsel(yol)` | png/jpg/gif/webp; aracın sonucu olarak `return` edilir. |

Kullanıcının kendi dosyalarına erişmek gerekiyorsa izin kurallarına uy:
`from tavren.araclar.dosya_araclari import Politika` → `Politika(b).coz(yol)` (okuma), `Politika(b).coz(yol, yazma=True)`.

### Kurallar
- Kod her kullanımda **baştan yüklenir**: global değişkende durum tutma.
- `@dataclass` kullanma (modül `sys.modules`'e kaydedilmez).
- Ek paketleri **işlevin içinde** import et (dosyanın başında değil).
- Ağ isteklerine zaman aşımı koy; dosyaları `encoding="utf-8"` ile oku/yaz.
- Windows ve Linux'ta çalışsın: `pathlib` kullan.

## 4. Uyandırma ve arka plan işi
`b.uyandir(metin, telegram=False)`: asistan bu metni talimat olarak alır, zamanlanmış görev gibi yapar ve cevabı
sohbete düşer (`telegram=True` ise Telegram'a da). Metni, hiçbir şey hatırlamayan birine yazar gibi açık yaz. Aynı mod
dakikada en fazla 2 kez uyandırabilir (aşarsa `AracHatasi`). Yalnızca panel açıkken çalışır.

`sessiz=True`: asistan ayrı bir oturumda çalışır; talimat ve cevap sohbete girmez. Sonucu **mutlaka bir araçla
kaydettir** (soru soramaz). Dönen metinde iş kimliği olur; sekme `await v.isBekle(donenMetin)` ile bitişi bekler.

Arka plan işi (isteğe bağlı), `araclar.py` içinde:
```python
ARKA_PLAN_SANIYE = 300          # en sık 60

def ARKA_PLAN(b):
    ...                         # panel açıkken periyodik çağrılır; model çağrılmaz, dönüş değeri yok
```
Gereksiz uyandırma yapma: "bugün uyardım" gibi bilgiyi `b.veri_klasoru()` içine yaz. Hata olursa sessizce dön.

## 5. sekme.js
Tarayıcıda çalışan ES modülü. Harici kütüphane ve `import` yok.
```js
export default {
  async ac(kok, v) { /* kok: boş <div>; içini doldur */ },
  kapat() { /* sekmeden çıkınca: zamanlayıcıları temizle (isteğe bağlı) */ },
};
```
`v` yardımcıları:
- `v.el(etiket, ozellikler, ...cocuklar)`: eleman. `sinif` → class, `onclick` vb. → olay; metin çocuklar güvenli eklenir.
- `await v.arac(ad, girdi)`: **yalnızca bu modun** araçlarını çağırır; aracın metnini döndürür, araç hata verirse atar.
  Veriyi JSON olarak döndürüp `JSON.parse` et.
- `v.bildir(metin, hataMi)`, `v.markdown(metin)` (güvenli HTML elemanı), `v.asistanAdi()`.
- Dil: panel beş dildedir ama katalogda eklenen modun metinleri yoktur. Çeviri istersen `import { dil } from "/js/dil.js"`
  (`tr`, `en`, `de`, `pt`, `zh`) ile kendi sözlüğünden seç; bu tek izinli `import`tur.
- `v.metinKutusu({satir, yerTutucu, monospace, taslak})`, `v.dosyaSecici({uzantilar, klasor, coklu})` (seçileni yükler;
  `secici.dosyalar.at(-1).yol` araca verilir), `v.yukle(dosya, {klasor})`, `v.bekle(async () => deger)`,
  `v.isBekle(kabulMetni)`.

Hazır CSS sınıfları: `kart`, `yigin` (alt alta), `satir` (yan yana), `dugme`, `birincil`, `tehlike`, `kucuk`,
`soluk`, `kucuk-yazi`, `cip`, `liste`. Renk değişkenleri: `--metin`, `--soluk`, `--vurgu`, `--cizgi`, `--yuzey`.
Kullanıcı verisini `innerHTML` ile basma. Dar (telefon) ekranda da sığsın.

## 6. Skill: skiller/<ad>.md
Araç açıklamasına sığmayan kullanım kuralları. Mod açıkken asistan gerektiğinde okur. Biçim (başlık zorunlu):
```markdown
---
ad: ornek
aciklama: Bu skill ne zaman okunmalı (tek satır)
---

Talimatlar...
```

## 7. Onay ve izinler
- Eklenen mod onaylanana kadar **hiç çalışmaz**. Kullanıcı tüm dosyaları görür.
- Herhangi bir dosya değişirse onay düşer, yeniden incelenir.
- Güncellemek için aynı `ad` ile yeniden eklenir; panel "değiştirilsin mi?" diye sorar, eskisi yedeklenir.
  `veri_klasoru` içindekiler korunur.
- Modu silmek: Ayarlar → Modlar → Kodu gör → Sil.

## 8. Çıktını nasıl vereceksin
1. Her dosyayı, yolu (`<ad>/...`) başlıkta yazılı ayrı bir kod bloğunda, **eksiksiz** ver ("devamı aynı" deme).
2. Kullanıcıya ek paket, internet erişimi ya da dosya erişimi varsa açıkça söyle.
3. Ekleme adımlarını kısaca hatırlat.
4. Kontrol et: `ad` = klasör adı = skill dosya adı; araç adları `<ad>_` ile başlıyor; kodda okunan her
   `mod_<ad>.<ayar>` mod.toml'da `[[ayar]]` olarak tanımlı; sekmenin çağırdığı her araç `ARACLAR`'da var; TOML ve
   Python sözdizimi doğru.

## 9. Tam örnek: su takibi (`su_takip`)
İki araç, iki ayar, bir sekme, bir skill ve akşam hatırlatması.

### `su_takip/mod.toml`
```toml
ad = "su_takip"
baslik = "Su takibi"
aciklama = "İçilen suyu bardak olarak sayar, akşam hedefin altındaysa hatırlatır."
surum = "1.0"

[sekme]
baslik = "Su"
ikon = "saglik"

[[ayar]]
ad = "hedef"
varsayilan = 8
aciklama = "Günlük su hedefi (bardak)"
min = 1
max = 30

[[ayar]]
ad = "hatirlatma_saati"
varsayilan = 18
aciklama = "Hedefin altındaysan bu saatten sonra hatırlatır"
min = 0
max = 23
```

### `su_takip/araclar.py`
```python
import json

from tavren.araclar.kayit import AracBaglami, AracHatasi, AracTanimi

ARKA_PLAN_SANIYE = 900


def _oku(b: AracBaglami) -> dict:
    dosya = b.veri_klasoru() / "su.json"
    return json.loads(dosya.read_text(encoding="utf-8")) if dosya.exists() else {"gunler": {}, "uyari": ""}


def _yaz(b: AracBaglami, veri: dict) -> None:
    (b.veri_klasoru() / "su.json").write_text(json.dumps(veri, ensure_ascii=False), encoding="utf-8")


def _hedef(b: AracBaglami) -> int:
    return b.ayarlar().al("mod_su_takip.hedef")


def _bugun(b: AracBaglami) -> str:
    return b.saat().astimezone().date().isoformat()


def _ekle(b: AracBaglami, g: dict) -> str:
    adet = int(g.get("adet", 1))
    if not 1 <= adet <= 20:
        raise AracHatasi("adet 1 ile 20 arasında olmalı.")
    veri = _oku(b)
    veri["gunler"][_bugun(b)] = veri["gunler"].get(_bugun(b), 0) + adet
    _yaz(b, veri)
    return _durum(b, {})


def _durum(b: AracBaglami, g: dict) -> str:
    return json.dumps({"bugun": _oku(b)["gunler"].get(_bugun(b), 0), "hedef": _hedef(b)})


def ARKA_PLAN(b: AracBaglami) -> None:
    if b.saat().astimezone().hour < b.ayarlar().al("mod_su_takip.hatirlatma_saati"):
        return
    veri = _oku(b)
    icilen = veri["gunler"].get(_bugun(b), 0)
    hedef = _hedef(b)
    if icilen >= hedef or veri["uyari"] == _bugun(b):
        return
    b.uyandir(f"Su takibi: kullanıcı bugün {icilen}/{hedef} bardak su içti. Tek cümleyle nazikçe hatırlat.")
    veri["uyari"] = _bugun(b)
    _yaz(b, veri)


ARACLAR = (
    AracTanimi("su_takip_ekle", "Kullanıcı su içtiğini söyleyince bardak sayısını ekler.",
               {"type": "object", "properties": {"adet": {"type": "integer", "description": "bardak"}}},
               _ekle, "mod", gunlukle=True),
    AracTanimi("su_takip_durum", "Bugün içilen su ve hedef.", {"type": "object", "properties": {}},
               _durum, "mod"),
)
```

### `su_takip/sekme.js`
```js
export default {
  async ac(kok, v) {
    const sayi = v.el("h2", {}, "…");
    const goster = (metin) => {
      const d = JSON.parse(metin);
      sayi.textContent = `${d.bugun} / ${d.hedef} bardak`;
    };
    const ekle = v.el("button", { sinif: "dugme birincil", type: "button", onclick: async () => {
      try { goster(await v.arac("su_takip_ekle", { adet: 1 })); } catch (e) { v.bildir(e.message, true); }
    } }, "+1 bardak");
    kok.replaceChildren(v.el("div", { sinif: "kart yigin" }, sayi, ekle));
    goster(await v.arac("su_takip_durum"));
  },
};
```

### `su_takip/skiller/su_takip.md`
```markdown
---
ad: su_takip
aciklama: Kullanıcı su içmekten ya da su hedefinden söz edince
---

"Su içtim" derse su_takip_ekle çağır (miktar söylemezse 1). Cevapta bugünkü sayıyı tek cümleyle söyle.
```
