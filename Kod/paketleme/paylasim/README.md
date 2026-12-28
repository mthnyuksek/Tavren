# Tavren

Kendi bilgisayarında çalışan kişisel yapay zekâ asistanı. Sohbet eder, konuştuklarını hatırlar, hatırlatma kurar,
dosyalarınla çalışır. Telefonundan da kullanabilirsin.

**Gerekenler:** Windows 10 ya da 11, internet, **ücretli bir Claude aboneliği** (Pro, Max, Team...) ya da Anthropic
Console hesabı. Ücretsiz claude.ai hesabı yetmez.

## Kısa yol: Tavren.exe
Zip'i ayıkla (aşağıdaki 0. adım) ve klasördeki `Tavren.exe` dosyasına çift tıkla. Python ya da Claude Code eksikse
sorar ve kurar, ilk kurulumu yapar ve sohbeti kendi penceresinde açar. Claude girişi (3. adım) yine bir kez gerekir.
Pencereyi kapatsan da Tavren saatin yanındaki simgede çalışmaya devam eder; `Tavren.exe`'yi yeniden açmak ikinci bir
kopya başlatmaz, yalnızca pencereyi açar. Zip'inde `Tavren.exe` yoksa ya da elle ilerlemek istersen:

## Kurulum (bir kez, sırayla)

**0. Zip'i aç.** `Tavren.zip` dosyasına sağ tık → **Tümünü ayıkla** → kalıcı bir yer seç (ör. Belgeler). Zip'in
içinden çalıştırma.

**1. Python.** `1-Python-Kur.bat` dosyasına çift tıkla. Zaten kuruluysa söyler. Onay penceresi çıkarsa "Evet" de.
Bitince pencereyi kapat.

**2. Claude Code.** `2-Claude-Kur.bat` dosyasına çift tıkla. Bitince pencereyi kapat.

**3. Giriş.** Başlat menüsüne `cmd` yaz, **Komut İstemi**'ni aç, `claude` yazıp Enter'a bas. Açılan tarayıcıda Claude
hesabınla giriş yap. Pencereyi kapat.

**4. Başlat.** `baslat.bat` dosyasına çift tıkla. İlk seferde birkaç dakika sürer; kendiliğinden boş bir kasa (verilerinin
duracağı klasör, `TavrenKasa`) oluşur ve yönetim paneli açılır.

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

**"claude komutu bulunamadı" ya da asistan cevap vermiyor.** Pencereleri kapat (ya da bilgisayarı yeniden başlat),
Komut İstemi'ne `claude` yaz. Açılmıyorsa `2-Claude-Kur.bat`'ı tekrar çalıştır; giriş istiyorsa giriş yap. Sonra
`baslat.bat`.

**Kullanım sınırı uyarısı.** Claude aboneliğinin sınırı dolmuştur; bir süre sonra yeniden dene.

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
