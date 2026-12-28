# Tavren

Sürüm 1.0.0 · Lisans: MIT (`LICENSE` dosyası)

Kendi bilgisayarında çalışan kişisel yapay zekâ asistanı. Sohbet eder, konuştuklarını hatırlar, hatırlatma kurar,
dosyalarınla çalışır. Telefonundan da kullanabilirsin.

**Gerekenler:** Windows 10 ya da 11, internet ve bir yapay zekâ bağlantısı. Aşağıdakilerden **biri** yeter; hiçbiri
zorunlu değildir:

| Bağlantı | Gereken | Kurulum dosyası (`setup` klasöründe) |
| --- | --- | --- |
| Claude Code | Ücretli Claude aboneliği (Pro, Max, Team...) ya da Anthropic Console hesabı | `install-claude.bat` |
| Codex CLI | ChatGPT hesabı, Node.js | `install-codex.bat` |
| Gemini CLI | Gemini API anahtarı, Node.js 20+ (henüz gerçek bir hesapla denenmedi) | `install-gemini.bat` |
| opencode | Node.js; ücretsiz modeller için hesap gerekmez | `install-opencode.bat` |

Kurulum gerektirmeyen API bağlantıları da var (Claude dışındakiler: Gemini API, OpenAI uyumlu sunucu). Bunlar
dosyalarında işlem yapamaz, yalnızca sohbet eder.

## Kısa yol: Tavren.exe
Zip'i ayıkla (aşağıdaki 0. adım) ve klasördeki `Tavren.exe` dosyasına çift tıkla. Python eksikse sorar ve kurar, ilk
kurulumu yapar ve sohbeti kendi penceresinde açar. Sohbet aracı kendiliğinden kurulmaz: hiçbiri yoksa `setup`
klasörünü gösterir. Aracını 2. ve 3. adımdaki gibi kur ve giriş yap, sonra panelde bağlantını seç (4. adım).
Pencereyi kapatsan da Tavren saatin yanındaki simgede çalışmaya devam eder; `Tavren.exe`'yi yeniden açmak ikinci bir
kopya başlatmaz, yalnızca pencereyi açar. Zip'inde `Tavren.exe` yoksa ya da elle ilerlemek istersen:

## Kurulum (bir kez, sırayla)

**0. Zip'i aç.** `Tavren.zip` dosyasına sağ tık → **Tümünü ayıkla** → kalıcı bir yer seç (ör. Belgeler). Zip'in
içinden çalıştırma.

**1. Python.** `setup` klasöründeki `install-python.bat` dosyasına çift tıkla. Zaten kuruluysa söyler. Onay penceresi
çıkarsa "Evet" de. Bitince pencereyi kapat.

**2. Sohbet aracı.** Yukarıdaki tablodan kullanacağın aracın dosyasını çalıştır. Codex, Gemini CLI ve opencode için
önce [Node.js](https://nodejs.org/en/download) kurulu olmalı; dosya yoksa söyler.

**3. Giriş** (bir kez). Başlat menüsüne `cmd` yaz, **Komut İstemi**'ni aç:
- Claude Code: `claude` yaz, açılan tarayıcıda giriş yap.
- Codex: `codex login` yaz, açılan tarayıcıda ChatGPT hesabınla giriş yap.
- Gemini CLI: [API anahtarı al](https://aistudio.google.com/app/apikey) ve `GEMINI_API_KEY` adlı ortam değişkenine yaz
  (Google bireysel hesapların girişini bu programda kapattı).
- opencode: ücretsiz modeller için gerekmez; başka sağlayıcı için `opencode auth login`.

**4. Başlat ve bağlantını seç.** `baslat.bat` dosyasına çift tıkla. İlk seferde birkaç dakika sürer; kendiliğinden boş
bir kasa (verilerinin duracağı klasör, `TavrenKasa`) oluşur ve yönetim paneli açılır. Claude kullanmıyorsan ilk
mesajdan önce sohbet ekranında **Ayarlar → Modeller → modeller.sohbet**'ten bağlantını ve modelini seç (varsayılan
Claude'dur). Arka plandaki hafıza işleri, Claude Code yoksa ve `modeller.hafiza` ayarına dokunmadıysan seçtiğin sohbet
modeliyle yapılır.

Asistanla konuşmak için tarayıcıda: <http://localhost:8765>. Adını ve üslubunu **Kişilik** sekmesinden ayarla.

Sonraki günlerde yalnızca `baslat.bat`. Saatin yanındaki simgeye sağ tık: **Durdur** ya da **Çıkış**.

## Güncelleme (daha önce kurduysan)
Saatin yanındaki simgeden **Çıkış** de, zip'i ayıkla ve `Tavren` klasörünün **içindekileri** eski klasörünün (eski
paketlerde adı `Asistan`) üzerine kopyala, sonra `baslat.bat`. Klasörün adını değiştirme: kurulum ve oturum
açılışındaki kısayol o yolu kullanır. Eski `AsistanKasa` klasörün aynen kullanılmaya devam eder; taşıma ya da
yeniden adlandırma yapma.

## Telefondan bağlanma
Bilgisayarda panelde **Ayarlar → Erişim → Telefondan bağlan**:
1. Bir panel şifresi belirle.
2. "Tailscale'i kur" (ücretsiz bir güvenli bağlantı programı), Windows onayına "Evet" de.
3. Google, Microsoft ya da Apple hesabınla giriş yap.
4. Bağlantı kendiliğinden kurulur (kurulmazsa "Bağlantıyı kur"a bas).
5. Telefona **Tailscale** uygulamasını indir, **aynı hesapla** gir, ekrandaki kare kodu (QR) kamerayla okut.

Adres yalnızca senin cihazlarına açıktır. Bilgisayar ve Tavren açık olmalı.

## Mod ekleme (yeni yetenek)
PDF, Word, Excel, Takvim gibi hazır modlar: **Ayarlar → Modlar** → Aç / Kur.

Dışarıdan mod: aynı sayfada **Mod ekle** → klasör ya da zip seç → kodu incele → **Onayla ve aç**. Yalnızca güvendiğin
modu onayla; onaylanan mod bilgisayarında senin yetkinle çalışır.

Kendi modunu yapmak istersen: [ModOlusturma.md](ModOlusturma.md) dosyasını bir yapay zekâya verip ne istediğini yaz.

## Sık sorunlar

**"Windows bilgisayarınızı korudu" uyarısı çıktı.** İnternetten gelen dosyalarda olur. Güvendiğin kişiden aldıysan:
"Ek bilgi" → "Yine de çalıştır".

**"Python bulunamadı".** 1. adımdan sonra bütün pencereleri kapatıp tekrar dene; olmazsa bilgisayarı yeniden başlat.

**"... bulunamadı" ya da asistan cevap vermiyor.** **Ayarlar → Modeller**'de seçili bağlantıya bak. Saatin yanındaki
simgeden **Çıkış** de, Komut İstemi'ne aracın adını yaz (`claude`, `codex`, `gemini`, `opencode`). Açılmıyorsa
`setup` klasöründeki dosyasını tekrar çalıştır; giriş istiyorsa giriş yap. Sonra `baslat.bat`.

**Kullanım sınırı uyarısı.** Seçili sağlayıcının sınırı dolmuştur; bir süre sonra yeniden dene.

**`baslat.bat` hata verip durdu.** İnternetini kontrol edip tekrar çalıştır. Yine olmazsa `.venv` klasörünü sil ve
yeniden çalıştır.

**Panel açılmıyor.** Saatin yanındaki simgeye bak; yoksa `baslat.bat`. Günlük dosyası:
`%LOCALAPPDATA%\Tavren\Loglar\yonetim_paneli.log`.

## Verilerin nerede?
Sohbetler, hafıza, şifre ve anahtarlar bu klasörde değil; `TavrenKasa` klasöründe (eski kurulumlarda `AsistanKasa`) ve `%APPDATA%\Tavren` (eski kurulumlarda `%APPDATA%\Asistan`) içindedir.
Uygulamayı başkasına verirken bu klasörleri ve `.venv`'i **verme**.

## İsteğe bağlı (bilenler için)
- Linux: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`, sonra
  `.venv/bin/asistan kasa olustur ~/TavrenKasa --sec` ve `.venv/bin/asistan panel` (eskiden kurduysan kasan
  `~/AsistanKasa`: yenisini oluşturma).
- Sesli mesaj ve telefon bildirimi için `requirements.txt` içindeki açıklamaya bak. Telegram: `asistan telegram baglan`.
