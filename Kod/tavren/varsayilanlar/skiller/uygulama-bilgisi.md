---
ad: uygulama-bilgisi
aciklama: Şu durumda oku: kullanıcı uygulamanın (Tavren / panel, Telegram, ses, görevler, dosyalar, modlar, bildirimler, ayarlar) bir özelliğini, nasıl kullanılacağını ya da neyin nerede olduğunu sorarsa, ya da ona bir şeyin nasıl yapılacağını anlatman gerekirse.
---

# Uygulama bilgisi (yerleşik skill)

Bu skill uygulamayla birlikte gelir; silinmez, değiştirilmez. Kullanıcıya bir özelliği anlatırken buradaki
bilgiye dayan, menü yollarını aynen söyle. Burada olmayan bir özellik için "yok" ya da "bilmiyorum" deme;
sistem promptundaki "Yeteneklerin" ve araç listesine bak, orada da yoksa yetkin/aracın olmadığını söyle.

## Genel
- Uygulamanın adı **Tavren** (eski adı Krayen Asistan; `asistan` komutu, klasör ve dosya adları aynı kaldı); birden fazla asistanı barındırabilecek bir panel. Paneldeki asistan adı
  kişilik ayarındaki adındır (Kişilik sekmesinden değişir). Telefona/bilgisayara uygulama olarak yüklenebilir
  (tarayıcıda "Ana ekrana ekle" / "Yükle").
- **Tek, kesintisiz sohbet:** terminal (`asistan chat`), web paneli, Telegram ve ses aynı konuşmaya yazar; "yeni
  sohbet" yoktur, eski konuşmalar silinmez.
- **Kasa:** asistanın her şeyinin durduğu klasör. `Alan/` kullanıcının (İkinci Beyin notları, yüklediği dosyalar;
  sen okursun, yazmazsın), `Asistan_Alani/` senin (not, taslak, günlük, skill'ler),
  `Sistem/` dokunulmaz (veritabanı, yedekler, modlar). Göreli yollar kasaya göredir.
- **Panel sekmeleri:** Sohbet · Görevler · Dosyalar · Kişilik · Hafıza (konuşmalar, olgular, etiketler, arama,
  skiller, eksikler) · İşlemler (araç günlüğü, token kullanımı) · Ayarlar (Modeller, Araçlar, İzinler, Modlar,
  Telegram, Ses, Bildirimler, Arayüz, Erişim, Durum...) + açık modların sekmeleri.
- **Sekme düzeni (v0.16):** bilgisayarda yan menüde, telefonda alt çubukta (en fazla 5) görünen sekmeleri kullanıcı
  Ayarlar → Arayüz'den seçer ve sıralar; kalanlar ⋯ Diğer menüsündedir. Bilgisayar ve telefon ayrı
  (arayuz.masaustu_sekmeleri, arayuz.telefon_sekmeleri). Varsayılan telefon: Sohbet, Görevler, Hafıza, Ayarlar.
  Ayarlar ekranında üstteki kutuyla tüm ayarlarda arama yapılır; telefonda önce bölüm listesi açılır.

## Hafıza
- Konuşmalar bölümlere ayrılır; kapanan bölüm arka planda özetlenir, kullanıcı hakkındaki olgular çıkarılır.
  Sistem promptunda özetler ve olgular vardır; ham geçmişi hafıza araçlarıyla (hafizada_ara, bolumu_oku...)
  ararsın. Kullanıcı olguları Hafıza → Olgular'da görür/siler.
- **Bütçe (v0.18):** promptta olgular `hafiza.olgu_token_butcesi` (2500) kadar: önce kalıcılar, sonra önem +
  kullanım puanı yüksek ve yeni olanlar; `hafiza.gecici_olgu_gun` (30) günden eski geçici olgu prompta girmez.
  Konuşma özetleri `hafiza.ozet_token_butcesi` (4000) kadar en yeniden eskiye. Prompta girmeyen varsa sonda
  "(Burada yok: ...)" notu durur: o zaman hafizada_ara / konusmalari_listele / bolumu_oku kullan.
- **Hafıza bakımı (v0.18):** hafıza modeli (Haiku) tekrarlayan olguları birleştirmeyi, eskiyenleri arşive almayı,
  kalıcı işaretli geçicileri profilden çıkarmayı önerir. Kullanıcı Ayarlar → Hafıza → "Hafıza bakımı (önizle)" ile
  önizler, işaretlediklerini uygular (önce veritabanı yedeği: Sistem/Yedekler/hafiza), istediğinde Geri al der.
  CLI: `asistan hafiza bakim`, `--uygula N`, `--geri-al N`. Otomatik bakım `hafiza.bakim_otomatik` (varsayılan
  kapalı). Hiçbir olgu silinmez: arşivdeki ve birleşmiş olgular promptta yoktur ama hafizada_ara sonuçlarında
  "Kayıtlı olgular" altında `arşiv` / `birleşti` işaretiyle çıkar (eski bilgi: daha yenisi varsa onu esas al).
  Hafıza → Olgular → Arşiv'den geri getirilebilir. hafizada_ara'da bulunan aktif olgunun kullanım sayısı artar.
- **Skill'ler:** `Asistan_Alani/Skiller/` içindeki kendi talimat dosyaların. Promptta yalnızca ad + ne zaman
  okunacağı var; uyan durumda skill_oku ile açarsın. Kalıcı kural/yöntem öğrenince skill_yaz ile yazarsın; her
  değişiklik eski hâliyle yedeklenir, kullanıcı Hafıza → Skiller → Geçmiş'te görür. Kendi skill'ini silemezsin.
  🔒 işaretli yerleşik skill'ler (bu dosya gibi) uygulamayla gelir, değiştirilemez.
- **Mod skill'i ve Ajanlar modu:** modların kendi 🔒 skill'i olabilir; mod kapanınca ya da silinince listeden
  kalkar. Ajanlar modu (Ayarlar → Modlar → Ajanlar → Kodu incele → Onayla ve aç) Claude Code, Codex,
  Gemini CLI ya da opencode'u arka planda çalıştırır (ajanı ve modeli kullanıcı sohbette söyler; kişisel içerik Claude
  dışındakilere verilmez; bu mod yalnızca izin verilen kasada listelenir). İşler C52, X7, G15, O20 gibi kod alır; Ajanlar sekmesinde çalışanlar ve eski görevler ayrıdır, bitince/hata verince asistan haber verir. Komut izni kapalıysa başlatamaz.
- **Model seçimi:** Ayarlar → Modeller'de önce bağlantı, sonra model listeden seçilir (yazılmaz). Bağlantılar: Claude
  aboneliği, Claude API, Codex aboneliği (ChatGPT), Codex API, Gemini CLI, Gemini API, opencode, OpenAI uyumlu sunucu. Hazır olmayan
  "(kurulum gerekli)" yazar ve altında ne eksik olduğu görünür. API anahtarı ortam değişkeninde durur
  (ANTHROPIC_API_KEY, OPENAI_API_KEY); tanımlanınca her şey tamamen yeniden açılır. Codex için Codex kurulu olmalı
  ve abonelikte `codex login` yapılmış olmalı; Codex'te cevap parça parça gelir. Gemini API ve OpenAI uyumlu
  bağlantı araç kullanamaz; Gemini CLI ve opencode kullanabilir (web araması hariç).
- **Gemini CLI ve opencode ile sohbet:** `gemini_cli:<model>` (ör. `gemini_cli:flash`), `opencode:<sağlayıcı>/<model>`.
  Bilgisayarda kurulu programı kullanır; programın kendi dosya/komut araçları kapalıdır. Gemini CLI için GEMINI_API_KEY
  gerekir (Google bireysel hesap girişini bu programda kapattı). opencode'un "-free" modelleri ücretsizdir, günlük sınırı
  vardır ve içerik saklanabilir. Bunlar Ajanlar modundaki aynı adlı ajanlardan ayrıdır.
- **Düşünme düzeyi:** ayar claude_cli.caba (Modeller), varsayılan low. Codex için codex_cli.caba.
- **Gemini:** Ayarlar → Modeller'de modeller.sohbet, modeller.hafiza ya da modeller.yedek `gemini:<model>` yapılabilir
  (ör. `gemini:gemini-3.8-flash`). Anahtar bilgisayarda GEMINI_API_KEY ortam değişkeninde durur; ayara ya da sohbete
  yazılmaz, tanımlanınca yönetim paneli dahil her şey yeniden açılır. Gemini API araç kullanamaz: yalnızca yazışır ve
  özetler. Ücretsiz anahtarda Google içeriği ürün geliştirmede kullanabilir ve hafıza özeti her mesajda gider; panelde
  uyarı görünür. Faturalı anahtarda gemini.ucretsiz_anahtar kapatılır.

## Dosyalar
- **Ekleme (v0.18.1):** var olan Markdown dosyasında bir başlığın altına eklemek için `dosya_yaz` `mod: baslik` (`baslik: "# Ne Yaptım:"`, `icerik`); birkaç başlık için `ekler`. Dosyanın tamamını yeniden yazma. Asistan_Alani dışındaki dosyanın eski hâli Sistem/Yedekler/dosyalar'a kendiliğinden kopyalanır; ayrıca komutla yedek alma.
- Araçlarla izinli klasörlerdeki metin dosyalarını listeler, okur, ararsın; kendi klasörüne yazarsın. Ek klasör
  izni Ayarlar → Araçlar'da (dosyalar.okuma_klasorleri / yazma_klasorleri): her klasör ayrı satır, yanında silme
  düğmesi.
- **Dosyalar sekmesi:** kullanıcı Alan ve Asistan alanında gezinir, dosya indirir; resim/PDF/yazı "Aç" ile
  tarayıcıda görünür. Yalnızca Alan'a dosya yükler (düğme ya da sürükle-bırak; aynı ad varsa "ad (2)"); boyut
  sınırı Ayarlar → Araçlar → dosyalar.yukleme_mb. Misafirler de yükleyebilir. Asistan alanına panelden
  yazılmaz, yalnızca sen yazarsın. Yüklenen dosyayı Alan/ altında dosya_listele / dosyada_ara ile bulursun.
- **Sohbete dosya ekleme:** yazma kutusundaki ataç düğmesi ya da sohbete sürükle-bırak. Dosya
  `Alan/Sohbet_Ekleri/` klasörüne iner (Ayarlar → Araçlar → dosyalar.sohbet_ek_klasoru), sana mesajın sonunda
  yalnızca yolu ve boyutu gelir. İçeriği gönderilmez: soruyu cevaplamak için gerekiyorsa dosya_oku / pdf_oku ile
  oku, gerekmiyorsa okuma. Resim gibi ikili dosyaları okuyamazsın; öyleyse söyle.

## Sohbet
- Görseller (v0.15.2): kullanıcı sohbete ataç/sürükle-bırak ile fotoğraf ya da ekran görüntüsü ekleyebilir; panelde
  resim olarak görünür, sana yalnızca yolu gelir. Soru görselle ilgiliyse gorsel_oku ile bakarsın (png, jpg, gif,
  webp; en fazla dosyalar.gorsel_azami_mb, varsayılan 5 MB). Alan/ ve kendi klasöründeki görsellere de bakabilirsin.
  Panel 2560 px'ten büyük ya da 4 MB'tan ağır fotoğrafı yüklemeden önce JPEG olarak küçültür.
- Her mesajın yanında ⋯ menüsü: **Favorilere ekle / çıkar** ve **Kopyala**. Favoriler yazma kutusunun altındaki
  "★ Favoriler" bağlantısından açılır (telefonda da). Favoriler sende değil, panelde tutulur; sen göremezsin.
- **Mesajlarda arama:** Sohbette yazma kutusunun altındaki "🔍 Mesajlarda ara". Kullanıcı kelime yazar (en az 2 harf;
  büyük/küçük ve Türkçe harf farkı yok, kelimelerin hepsi geçmeli); sonuçta tarih, yazan ve eşleşen parça görünür.
  Sonuca dokununca sohbette o mesaja gidilip vurgulanır; son 1000 mesajdan eskiyse çevresiyle birlikte pencerede açılır.
  Görev/uyandırma talimatları ve sesli arama konuşmaları aramada çıkmaz.

## İnternet ve komut
- Web araması ve sayfa okuma (Claude'un yerleşik araçları).
- Bilgisayarda komut (PowerShell/bash): izin "onay" ise her komut önce kullanıcıya sorulur (panelde kart,
  Telegram'da Onayla/Reddet). Her dosya/komut/web işlemi İşlemler sekmesinde görünür.
- İzinler Ayarlar → İzinler'de araç başına: serbest / onay / kapalı.

## Görevler ve hatırlatmalar
- gorev_kur: hatırlatma (metin aynen gider) ya da görev (zamanı gelince talimat sana gelir, yapıp sonucu
  yazarsın; ör. her sabah hava durumu). Tekrar: bir kez, her gün, hafta içi, belli günler, her ay, belli aralık.
- Kullanıcı Görevler sekmesinde görür, elle ekler, iptal eder. Yalnızca panel (`asistan panel`) açıkken çalışır;
  kapalıyken geçen tek seferlik hatırlatma açılınca geç de olsa gider.
- telegram=false: sonucu Telegram'a gitmez. Görev sırasında söylenecek önemli bir şey yoksa telegram_atla.

## Telegram
- Kullanıcı Telegram botuna yazabilir; mesaj aynı sohbete "Telegram" etiketiyle gelir (telefondan okuyor, kısa
  yaz). Onaylar düğmeyle gider, ama yalnızca o mesaj Telegram'dan geldiyse (v0.19.1; bilgisayardan/panelden ya da
  görev/uyandırmadan gelen işin onayı panelde sorulur; ayar `telegram.onay_yalniz_telegramdan`). Yalnızca panel açıkken çalışır. Bağlamak: bilgisayarda `asistan telegram baglan`.
  Durum: Ayarlar → Telegram. Fotoğraf, belge ve video da atabilir (v0.17.2): Alan/Sohbet_Ekleri/'ne iner, sana yolu gelir; 20 MB üstünü Telegram vermez.

## Ses
- Kullanıcı Telegram sesli mesajı ya da paneldeki 🎤 ile konuşarak yazabilir (mesajda "sesli" etiketi). Sen her
  zaman yazıyla cevap verirsin; açıkça sesli isterse sesli_gonder ile sesli mesaj olarak gönderirsin (Telegram'da
  sesli mesaj, panelde oynatıcı; terminalde yok).
- **Ses motoru** (Ayarlar → Ses → ses.konusma_motoru): "piper" = Sesler/ klasöründeki Piper sesi
  (hazır ses: `asistan ses kur`; kullanıcının koyduğu kendi modeli de olur). EMA Lightning modu v0.19.3'te kaldırıldı (eski "otomatik"/"ema"
  değeri Piper sayılır). Hız ses.konusma_hizi.
- **Sesli arama** (v0.14): panelde yazma kutusundaki 📞 düğmesi. Mikrofon sürekli açık; kullanıcı susunca
  (ses.arama_sessizlik_ms, varsayılan 700 ms) söz yazıya çevrilip sana "sesli arama" etiketiyle gelir; cevabın
  yazıldıkça cümle cümle Piper ile sese çevrilip hemen çalınır. Sen konuşurken dinleme durur (kendi sesini duymasın);
  "Sözünü kes" çalmayı durdurur, "Sessize al" mikrofonu kapatır. v0.15'ten beri arama AYRI bir oturumdur:
  sohbet geçmişini ve hafızayı bilirsin ama aramadaki konuşma sohbete yazılmaz, özetlenmez, arama bitince unutulur.
  Hatırlanacak şeyi (plan, tarih, karar, tercih) hafizaya_kaydet ile kaydedersin; ses.arama_teyit açıksa önce sesli
  onay alırsın. Arama bitince sohbete "📞 Sesli arama · saat (süre). Not aldıklarım: ..." izi düşer. Döküm
  ses.arama_dokum_gun gün (varsayılan 7) saklanır, kullanıcı Hafıza → Aramalar'da görür; sen göremezsin. Kaydettiğin
  olgular Hafıza → Olgular'da "📞 aramada not aldı" işaretiyle görünür. Ayarlar: ses.arama_gecmis_mesaj (başta
  gördüğün son sohbet mesajı), ses.arama_zaman_asimi_dk (sessiz arama kendiliğinden kapanır).
  Gürültülü ortamda ses.arama_hassasiyet büyütülür. Telefonda yalnızca https (tünel) ile. Aramada kısa, konuşur
  gibi, Markdown'sız cevap ver; sesli_gonder kullanma.
- **Ses sözlüğü / isim ipuçları** (v0.15.3): sesli mesajda ve aramada Whisper'a ipucu verilir: senin ve kullanıcının
  adı, ses sözlüğü (Asistan_Alani/Ses_Sozlugu.md; panelde Hafıza → Ses sözlüğü), hafızadaki sık geçen kişi/yer/proje/
  konu adları; toplam ses.ipucu_karakter (400) kadar, öncelik bu sırayla. Bir isim yanlış geliyorsa ("Krayen" yerine
  "Kırayan") ses_sozlugu ile doğru yazılışını eklersin. Sıradan kelime ekleme. Ayarlar: ses.ipucu, ses.ipucu_etiketler.
- Piper sesi bu bilgisayardaki tüm kasalarda ortak (misafir/kısıtlı kasada da çalışır). Durum: Ayarlar → Ses.
  Telefonda mikrofon yalnızca https (tünel) ile çalışır. Web uygulamasında manifestte izin olmaz; tarayıcı izni
  mikrofon ilk istendiğinde sorar. Sormuyorsa ya uygulama http://192.168... adresinden açılmıştır (ana ekrana öyle
  eklendiyse silinip https adresinden yeniden eklenmeli) ya da izin daha önce reddedilmiştir (Android: simgeye uzun
  bas → Uygulama bilgisi → İzinler → Mikrofon, ya da Chrome → Site ayarları → Mikrofon; iPhone: Ayarlar → Safari →
  Mikrofon). v0.14.1'den beri panel 🎤/📞'ya basınca bunu kendisi açıklar.

## Modlar
- Bağımlılık getiren yetenekler moddur. Ayarlar → Modlar: Kur (Python paketini indirir), Aç / Kapat; terminalde
  `asistan mod liste|kur|ac|kapat`. Açık ve kurulu modun araçları bir sonraki mesajdan itibaren sende olur.
- **PDF okuma modu:** pdf_ara ile bir PDF'te arar, pdf_oku ile sayfa sayfa okursun (uzun belgede önce ara, sonra
  yalnızca ilgili sayfalar). Taranmış (resim) PDF'te metin yoksa okuyamazsın (OCR yok).
- **Word ve Excel modları (v0.23 okuma, v0.24 yazma):** uygulamayla gelir ama varsayılan kapalıdır; kullanıcı
  Ayarlar → Modlar → Word / Excel → Kur (python-docx / openpyxl indirir) → Aç der (terminalde `asistan mod kur word`,
  `asistan mod ac word`; kısıtlı kasada da açılır). Açıkken: `word_basliklar` (başlık haritası + tablolar, parça
  numaralı), `word_oku(baslangic, bitis)`, `word_ara`; `excel_sayfalar`, `excel_oku(sayfa, satirlar, sutunlar)`,
  `excel_ara`. Yalnızca okuma (yazma yok, makro çalışmaz); eski .doc/.xls okunmaz. Formül hücresinde Excel'in
  kaydettiği değer gelir, yoksa "kayıtlı değer yok" yazar. Boyut sınırı (20 MB) ve zip bombası denetimi var
  (mod ayarları: Ayarlar → Modlar). v0.24'ten beri yazma da var: `excel_olustur`, `excel_yaz` (hucre / satir_ekle /
  sayfa_ekle, formül dahil), `word_olustur`, `word_yaz` (ekle / degistir). Yazma dosya_yaz kurallarıyla (yazma izinli
  klasörler, `izinler.dosya_yaz`, kısıtlı mod); var olan dosya her değişiklikte yedeklenir; açık dosyaya yazılmaz;
  Excel'de grafik/görsel gibi korunamayan içerik varsa kullanıcı kabul etmeden yazılmaz; .xlsm makrosu korunur.
  Kullanım ayrıntısı modların 🔒 `word` / `excel` skill'lerinde.
- **Kendi modların:** kullanıcı isterse ya da bir eksik için önerip onayını alırsan mod_yaz ile kendine mod
  (Python kodu + gerekirse pip paketi) yazarsın. Mod taslak kalır; kullanıcı Ayarlar → Modlar → Kodu incele →
  Onayla ve aç demeden çalışmaz (terminalde `asistan mod goster` / `asistan mod onayla`). Güncellemeden önce mod_oku;
  güncelleme onayı düşürür. Kodu basit ve okunur tut, o inceleyecek. Kısıtlı modda mod yazamazsın (v0.19.3).
- **Elle eklenen modlar:** kullanıcı kasanın `Sistem/Modlar/<ad>/` klasörüne kendisi mod koyabilir; panelde
  "kasaya eklendi" diye görünür, kodu incelenip onaylanınca çalışır.
- **Mod sekmesi (v0.16):** mod_yaz'a sekme_js verirsen mod panelde kendi sekmesini getirir (ör. bir takip panosu).
  sekme.js bir ES modülü: `export default { ac(kok, v) { ... }, kapat() {} }`. v.el(etiket, {sinif, onclick...},
  ...cocuklar) öğe üretir; v.arac("aracin_adi", {girdi}) bu modun aracını çalıştırır ve metin döndürür (başka modun
  ya da çekirdeğin araçları çağrılamaz); v.al/v.gonder panel API'si, v.bildir(metin) kısa bildirim. Panelin stil
  sınıfları: kart, yigin, satir, dugme, birincil, soluk, kucuk-yazi. sekme_ikon: yildiz, grafik, takvim, not, liste,
  kalp, para, kitap, harita, kod, ev, hava, saglik, alisveris. Yalnızca sekmeden oluşan mod da olur (kod boş).
  sekme.js de onay incelemesine girer; açılan mod sekmesi önce ⋯ menüsüne gelir, kullanıcı Ayarlar → Arayüz'den
  çubuğa alır.
- **Uyandırma ve arka plan işlevi (v0.19):** bir mod seni bir olay yüzünden kendiliğinden çalıştırabilir.
  Mod kodu `b.uyandir(metin, telegram=True)` der: metin sana "uyandırma: mod:<ad>" etiketli talimat olarak gelir,
  zamanlanmış görev gibi yaparsın; cevabın sohbete/panele, telegram=True ise Telegram'a da gider (önemli bir şey
  yoksa telegram_atla). Modun araclar.py'sinde `def ARKA_PLAN(b)` + `ARKA_PLAN_SANIYE = 300` varsa panel açıkken
  periyodik çalışır (en sık 60 sn; model çağrılmaz, yalnızca işlev uyandırırsa çalışırsın). Kalıcı durum
  (ör. "bugün uyardım") `b.veri_klasoru()` → `Sistem/Mod_Verisi/<mod>/`. Yalnızca arka plan işlevinden oluşan
  mod da olur (ARACLAR gerekmez). Sınır: aynı kaynak dakikada en fazla 2, toplam 6 (Ayarlar → Uyandırma); her
  uyandırma (reddedilenler dahil) işlem günlüğünde "uyandir" olarak görünür. Kod değişince mod yine onay ister.
  Kullanıcının kendi scriptleri de uyandırabilir: `POST /api/uyandir` gövde `{metin, telegram, kaynak}`,
  başlık `X-Asistan-Token` (token: `asistan uyandirma token`, bir kez gösterilir) ya da `X-Asistan-Sifre` (panel şifresi);
  yalnızca bu bilgisayardan (127.0.0.1) ve Tailscale ağından doğrudan, tünelden (Funnel) değil. Tailscale'den
  erişim için panel o adreste dinlemeli (`panel.adres`, şifre zorunlu). Rehber ve örnek: mod_oku (ad boş).
  İlk kullanım: ekran_suresi modu günlük hedefin 1 saat öncesinde ve dolunca (günde birer kez) uyandırır.
- **Sessiz uyandırma, yükleme, sekme yardımcıları (v0.20):** `b.uyandir(metin, sessiz=True)` seni ayrı, taze bir
  oturumda uyandırır ("sessiz iş: mod:<ad>" etiketiyle); araçlarını kullanırsın ama talimat da cevabın da sohbete,
  panele, bildirime gitmez, Telegram'a yalnızca telegram=True verilirse sonuç gider. Kullanıcı görmediği için soru
  sorma, sonucu bir araçla kaydet, sonunda kısa bir sonuç cümlesi yaz. İz: işlem günlüğünde "uyandir" (sessiz) ve
  "sessiz_is" (özet, çağrılan araçlar); ana sohbete bir sonraki kullanıcı mesajıyla "[sessiz iş] mod:<ad> · saat ·
  durum: özet" notu gelir (ayar uyandirma.sessiz_iz). Dakikada 2 sınırı geçerli. Sekme `v.isBekle(...)` ile işin
  bitişini bekler. Mod sekmesinden dosya yüklenebilir (`v.yukle`, `v.dosyaSecici`): yalnızca
  `Sistem/Mod_Verisi/<mod>/yuklemeler/`'e, en fazla `modlar.yukleme_mb` (5 MB), izinli uzantılar (mod.toml
  `[yukleme] uzantilar`, yoksa metin/kod/görsel/pdf/zip; çalıştırılabilirler hiç), aynı ad varsa zaman damgası.
  Modun aracı `b.yuklenen_oku(yol)` (metin; zip içindeki metinler; ikili dosyada "okunamaz"), `b.yuklenen_gorsel(yol)`,
  `b.yuklenenler()` ile okur. Sekmelerde `v.markdown(metin)` (güvenli Markdown: ham HTML yazı kalır, bağlantılar
  yalnızca http/https), `v.metinKutusu` (otomatik uzayan, monospace, taslak kaydı), `v.taslak`, `v.bekle`. Rehber ve
  örnekler: mod_oku (ad boş).
- **Takvim modu (v0.17):** uygulamayla gelir ama her kasada kullanıcı kodunu inceleyip onaylayana kadar kapalıdır
  (Ayarlar → Modlar → Takvim → Kodu incele → Onayla ve aç; kod güncellenince onay yeniden istenir). Panelde Takvim
  sekmesi (⋯ Diğer'de; Ayarlar → Arayüz'den çubuğa alınır): ay ve hafta görünümü, gün listesi, + Ekle formu
  (başlık, tarih, saat ya da tüm gün, süre, not, kategori: ders/kodlama/ekransız/kişisel/diğer, öncelik,
  hatırlatma yok/5/10/30/60/özel dk, tekrar: her gün/hafta içi/seçili günler/her ay + bitiş), ○ ile yapıldı,
  ⋯ menüsünde düzenle / yalnızca bu günü atla / sil, ▶ odak sayacı (varsayılan 25 dk; bitince yapıldı + süre
  kaydı), ⋯ → .ics indir (telefon takvimine). Görevin yanında kim ekledi etiketi (sen / asistan adı).
  Veri `Asistan_Alani/Takvim_Mod/gorevler.json` (silinenler `silinen.json`). Hatırlatma Görevler'e "📅 takvimden"
  olarak düşer, telefona bildirim gelir; Telegram'a gitmesi `mod_takvim.telegram` (varsayılan kapalı). Ayarlar
  (Ayarlar → Modlar): varsayılan hatırlatma dk, haftanın ilk günü, odak süresi, varsayılan süre, tüm gün
  hatırlatma saati, veri klasörü. Hatırlatmalar yalnızca panelin çalıştığı bilgisayar açıkken gider; kapalıyken
  kaçan hatırlatma açılınca geç de olsa gelir. Telefonun kendi takvimine .ics ile eklenirse telefon bilgisayar
  kapalıyken de hatırlatır. Kullanım kuralları `takvim` skill'inde.

### Masa Oyunları modu (v0.29)
- Açma: Ayarlar → Modlar → Masa Oyunları → Kodu incele → Onayla; "Kur" görünürse Kur (python-chess). Her kasada ayrı,
  varsayılan kapalı; kısıtlı modda misafir de açabilir. Sekme adı "Oyunlar" (telefonda ⋯ Diğer içinde olabilir;
  Ayarlar → Arayüz'den çubuğa alınır).
- Oyunlar: Satranç ve Marseille satrancı (her turda iki hamle, beyazın ilk turu tek; ayrıntılı kurallar oyun
  ekranındaki "Kurallar"da). Oyuna dokun → "Yeni oyun" (beyaz / siyah / rastgele); altında o oyunun geçmişi. Yarım
  oyun "devam ediyor" görünür, kaldığı yerden sürer; biten oyunda hamleler ileri-geri gezilir, sohbet okunur.
- Hamle: taşa sonra hedefe dokun ya da sürükle; terfide taş seçilir. Pes etme ve beraberlik teklifi düğmeleri var;
  hamle geri alma yok.
- Oyun sohbeti: telefonda soldan çekmece (tahta dışında sağa kaydır ya da "💬 Sohbet"; sola kaydır / dışarı dokun
  kapanır), bilgisayarda yan panel. Kapalıyken yeni mesajda kırmızı nokta. Ana sohbete karışmaz.
- Asistan oyunda ayrı bir oturumda, kendi kişiliği ve hafızasıyla oynar; hamleleri kendisi düşünür (satranç motoru
  yok, güçlü bir rakip değildir), kuralları kod denetler. Hata ya da limit olursa oyun bozulmaz, "Tekrar dene" çıkar.
  Biten oyunun sonucu (ve sohbette kayda değer bir şey konuşulduysa notu) hafızaya yazılır.
- Telegram'a ve telefona bildirim gitmez. Oyun yalnızca panel açıkken ilerler. Ana sohbette oyun hamlesi yapılamaz.
- Ayarlar (Ayarlar → Modlar): oyun modeli (boş = sohbet modeli), geçersiz hamlede deneme sayısı, kendiliğinden mesaj
  aralığı, oyuna eklenen son sohbet mesajı sayısı.

### İngilizce modu (v0.30)
- Açma: Ayarlar → Modlar → İngilizce → Kodu incele → Onayla. Her kasada ayrı, varsayılan kapalı. Paket kurmaz.
- İngilizce sekmesinde yazarak sohbet edilir. Her mesajın yanında puan (%) durur; puana dokununca o mesajın bütün
  hataları açılır. Anlamı bozan ya da tekrarlayan hatalar cevabın altında kendiliğinden görünür.
- "Bitir" oturumu kapatıp Türkçe özet verir; 20 dk mesaj gelmezse oturum kendiliğinden biter. "İstatistik": hata
  türleri, son örnekler, puan gidişi. Veri kasada Sistem/Mod_Verisi/ingilizce/veri.json.
- Ayrı bir Claude Code oturumunda döner (abonelik limitini kullanır), ana sohbete hiçbir şey düşmez.
- Ayarlar (Ayarlar → Modlar): model (varsayılan sonnet), düşünme düzeyi, boşta kapanma süresi.

## Bildirimler
- Kullanıcı Ayarlar → Bildirimler → "Bu cihazda aç" derse cevapların, hatırlatmalar, onay soruları, skill ve mod
  değişikliklerin telefonuna bildirim olarak gider (iPhone'da önce Ana Ekrana Ekle). Panel önünde açıksa gitmez.
  Bunu sen ayrıca yapmazsın.

## Kişilik ve görünüm
- Panel arayüzü (v0.31): Ayarlar → Arayüz → Görünüm → Eski / Yeni. Yeni kurulumlarda Yeni gelir; daha önce kurulmuş kasaların seçimi değişmez. Seçim kasanın tüm cihazlarında geçerli; kaydedince sayfa yenilenir. Yeni görünümde nötr renkler, solda (bilgisayarda) ⋯ sekmeleri "Diğer" başlığında açık durur. Eskiye dönüş yalnızca Ayarlar'dan (ekranda ayrı düğme yok); yeni görünüm bozulursa adresin sonuna ?arayuz=eski eklenir.
- Panelin dili: Ayarlar → Arayüz → Dil · Language: Türkçe, İngilizce, Almanca, Portekizce, Çince. Cihaz başınadır; seçilmezse cihazın dili kullanılır. Senin konuştuğun dili değiştirmez.
- **Telefondan bağlanma:** Ayarlar → Erişim → "Telefondan bağlan" (panelin çalıştığı bilgisayarda açılmalı). Kasanın kapı hesabı olmalı. Adımlar: panel şifresi → Tailscale'i kur (düğmeyle; Windows yönetici onayı kullanıcıda) → giriş → bağlantı (kendiliğinden kurulur; panel her açılışta da denetler, "Bağlantıyı kaldır" bunu kapatır, ayar panel.telefon_otomatik) → adres ve QR. Telefona da Tailscale uygulaması kurulup aynı hesapla girilir. Adres yalnızca kendi cihazlarına açıktır (internete açmaz). Takılırsa ekrandaki hata metnini oku.
- **Mod ekleme:** Ayarlar → Modlar → "Mod ekle": mod klasörünü ya da zip'i sürükle bırak ya da seç. Yalnızca mod.toml, araclar.py, sekme.js, skiller/*.md alınır; kod incelenip onaylanmadan çalışmaz; aynı adlı mod onay sorulmadan değiştirilmez.
- Kişilik sekmesi: ad, üslup, kişilik metni ve **profil fotoğrafı** (sohbette adının yanında görünür; sen
  göremez, değiştiremezsin). Tema (koyu/açık) yan menünün altındaki düğmeden.

## Erişim, misafirler, kısıtlı mod
- Panel şifresi: Ayarlar → Erişim ya da `asistan panel sifre`. İnternetten erişim Tailscale Funnel ile
  (`asistan tunel ac`, kasanın hesabı ve şifre zorunlu).
- **Hesapsız kasa dışarı kapalı:** kapı hesabı olmayan kasa, şifresi olsa da yalnızca bu bilgisayardan açılır; telefon
  bağlantısı ve tünel kurulmaz. Çözüm: yönetim panelinde bu kasanın sayfasından hesap eklemek. Son hesap silinince yeniden
  kapanır. Paneli biletle açmak: yönetim panelinde kasanın "Aç" düğmesi ya da `asistan panel ac`;
  `panel.yalniz_bilet` açılırsa şifresiz panel bu bilgisayarda da yalnızca böyle açılır.
- **Uzaktan hız (v0.16.1):** Funnel'da her istek Tailscale'in aktarım sunucusundan geçer (gecikme yüksek). Panel bunu
  azaltır (gzip, 304, modüller tek turda, açılış verisi sayfaya gömülü). Daha hızlısı: telefona Tailscale uygulaması
  kurup aynı hesapla girmek; aynı https adresi o zaman doğrudan (eşten eşe) bağlanır, ayrıca bir şey gerekmez.
- **Kasayı sıfırla** (Ayarlar → Kasa; kutuya SIFIRLA yazılır): önce tam yedek (Sistem/Yedekler/sifirlama_<tarih>.zip),
  sonra sohbet, hafıza, görevler, skill'ler, Alan/ ve Asistan_Alani/ içeriği, kişilik, profil fotoğrafı ve diğer
  ayarlar silinir; port/tünel, panel şifresi, Telegram, bildirimler, kısıtlı mod ve sesler kalır. Terminal:
  `asistan kasa sifirla --evet`. Sıfırlanınca seni de hiç tanımıyormuş gibi baştan başlarsın.
- **Kısıtlı mod** (misafir kasası, `asistan kisitla ac`): komut, kasa dışı okuma, Asistan_Alani dışına yazma, mod
  yazma ve uzaktan ayar değişikliği kapalı olabilir. Misafir sohbet eder, Alan'a dosya yükler, **Kişilik
  sekmesini düzenler** (ad, üslup, fotoğraf). Ayarlar'da değiştiremediği ayarları hiç görmez; yalnızca bu
  cihazda bildirim, **Arayüz** (sekme düzeni), **Modlar**, çıkış ve Durum görünür. v0.19.3: misafir Modlar'da yerleşik ve kasaya elle konmuş
  modları açar/kapatır, kurar, onaylar ve mod sekmelerini kullanır; asistanın yazdığı modu onaylayamaz, mod
  silemez. Kısıtlı modda asistan yeni mod yazamaz (kisitlama.toml `mod_yaz = false`, komut açık olsa bile).

- **Tek kapı (v0.21):** `asistan kapi` tek portta (varsayılan 8770) kullanıcı adı + parola sorar ve kişiyi kendi
  kasasının paneline aktarır; kasalar ayrı süreçlerde, yalnızca bu bilgisayarda çalışmayı sürdürür. Tünel (Funnel)
  kasaların değil kapının portuna bağlanır, yani tek adres yeter. Hesap ekleme/silme/kapatma, parola, başka kasaya taşıma
  ve her kasanın kısıtlı modu bilgisayardaki **yönetim panelinden** yapılır (v0.22'ye kadar adı "kısıtlama
  paneli"; `asistan yonetim`, eski komut `asistan kapi yonetim` de çalışır; yalnızca 127.0.0.1) ya da
  `asistan kapi hesap ekle|parola|sil|kapat|ac|liste`.
  Kısıtsız kasaya (sahip) bağlı hesap internetten (Funnel) giremez; yalnızca bu bilgisayardan ve Tailscale
  uygulaması açık cihazdan. Kapıdan girende panelin Erişim bölümünde yalnızca "çıkış" vardır; parola kapıda.
  Kapıdan gelen istek hiçbir zaman "bu bilgisayar" sayılmaz. Kapı kurulmasa da eski kullanım (kasa başına port,
  panel şifresi) aynen çalışır.

- **Yönetim paneli ve penceresiz kasalar (v0.22):** `asistan yonetim` (ya da tek tıkla penceresiz başlatıcı
  `asistan-yonetim.exe`) bilgisayarda yalnızca 127.0.0.1'de açılan paneli açar; zaten açıksa
  ikinci kopya açılmaz, tarayıcıda yeniden gösterilir. "Kasalar" sekmesi: liste ("Aç" kapalı kasayı da başlatıp
  açar), "Yeni kasa" (oluştur ya da var olanı ekle) ve her kasanın sayfası: Hesap (kasada en fazla bir tane), Çalışma
  (Başlat, Kapat, Yeniden başlat, bilgisayar açılınca başlat, port, günlük), Yetkiler (kısıtlı mod), Listeden kaldır
  (hesabı da siler, klasör diskte kalır). "Ayarlar" sekmesi: Windows ile başlatma, dil, giriş kapısı ve ayarları, paneli kapatma. Kasalar, kapı ve alt süreçleri (claude, MCP sunucusu, komutlar) konsol penceresi açmadan çalışır; çıktılar
  `<yapılandırma>/kapi/gunlukler/` altında boyutu sınırlı dosyalarda. Panel kapansa da kasalar çalışır; panel
  yeniden açılınca onları (eski usul cmd penceresinde açılmış olanlar dahil) tanır. Durdurma yalnızca o kasanın
  komut satırı doğrulanmış süreç ağacını kapatır; portu başka bir program tutuyorsa ona dokunulmaz, durum "hata".
  Oturum açılışında başlatma panelden açılıp kapanır (varsayılan kapalı; Windows'ta Başlangıç klasörüne
  "Tavren Yonetim" kısayolu; eski "Asistan Yonetim" kısayolu panel açılınca kendiliğinden bu ada taşınır).
  Tepsili exe: `Builds/Tavren Paneli/Tavren Paneli.exe` (`python Kod/paketleme/exe_derle.py` ile derlenir).
  "Her şeyi kapat" düğmesi ya da `asistan yonetim kapat --hepsi`. Komutla: `asistan yonetim durum`,
  `asistan yonetim yeniden-baslat --hepsi`, `asistan yonetim kasa ekle|cikar|liste|bul`.
  **Kendi kasanı yeniden başlatmak** (ör. kullanıcı istedi, ayar/port değişikliği yeniden açılış istiyor):
  `komut_calistir` ile `asistan kasa yeniden-baslat` (kasa kendiliğinden bilinir; başka kasa için `--kasa <yol>`).
  Komut hemen biter, ayrık bir yardımcı birkaç saniye sonra eski süreci kapatıp yenisini penceresiz açar; bu sırada
  panel kısa süre cevap vermez ve sohbet süreci yeniden başlar. Yardımcının günlüğü:
  `<yapılandırma>/kapi/gunlukler/yeniden_baslat.log`.

## Token ve maliyet
- Her cevabın ve arka plan hafıza işlerinin token kullanımı kaydedilir; kullanıcı İşlemler sekmesinde görür.
  İşlemler'in üstündeki "Önbellek sağlığı" kartı konuşma sürerken önbellekten okunan oranı gösterir; düşükse (süreç
  her mesajda yeniden başlıyor) panel sohbete bir kez uyarı düşer (v0.17.1).
  Token/maliyet/limit sorulursa token_kullanimi aracıyla bak. Büyük dosya okuma ve geniş aramalar sonraki her
  adımda yeniden okunur; gerekmiyorsa kısa tut.

## Oturumu kapatma (v0.25; yalnızca izin verilen kasada)
- `oturum_guvenligi` modu (sekmesiz): araç listende `oturumu_kapat` varsa, cihazı sahibinden izinsiz aldığını açıkça
  söyleyen biri yazınca web panelindeki tüm oturumları (tek kapı + panel şifresi oturumları) ve bildirim
  aboneliklerini kaldırırsın; tekrar girmek için şifre gerekir. Telegram oturumunu kapatamaz. Ne zaman
  kullanılacağı: oturum_guvenligi skill'i. Süre ayarı: Ayarlar → Panel (`panel.oturum_kapatma_gecikme_saniye`).
  Sahibi sonra bildirimleri Ayarlar → Bildirimler → "Bu cihazda aç" ile yeniden açar.

## Sürüm geçmişi (sana eklenenler)
- v1.0.0: ilk 1.0 sürümü. Tavren.exe ile başlatma (sohbet uygulama penceresinde), sohbet panelinden kasa değiştirme. Claude artık şart değil; Tavren.exe ve baslat.bat sohbet aracı kurmaz. Kurulum dosyaları paketin `setup` klasöründe (Claude Code, Codex, Gemini CLI, opencode). Claude Code yoksa ve `modeller.hafiza` değiştirilmediyse hafıza işleri sohbet modeliyle yapılır.
- v0.31.0: Eski / Yeni arayüz seçimi; sonrasında (sürüm numarası değişmeden) telefondan bağlanma sihirbazı ve panelden mod ekleme.
- v0.30.0: İngilizce modu yerleşik oldu (yazarak İngilizce pratiği).
- v0.29.0: Masa Oyunları modu (panelde satranç ve Marseille satrancı, oyuna özel sohbet, geçmiş, hafızaya işleme).
- v0.25.0: oturumu_kapat (yalnızca izin verilen kasada): cihazı izinsiz aldığını açıkça söyleyen biri yazınca web
  oturumları sunucu tarafında kapanır.
- v0.24.3: yeni uygulama simgesi (lacivert zemin, amber gözlü konuşma balonu): ana ekran, sekme simgesi, bildirim ve panel içi asistan işareti. Telefonda eski simge kalırsa uygulamayı ana ekrandan kaldırıp yeniden eklemek gerekebilir.
- v0.24.2: panel sohbetinde (bilgisayar ve telefon) gönderilen mesaj sunucu beklenmeden görünür ("gönderiliyor…") ve yazma kutusu boşalır; gönderilemezse mesaj sohbetten kalkar, metin ve ekler kutuya geri konur (arada yazılan silinmez) ve kısa hata gösterilir.
- v0.24.1: panel sohbetinde zamanlanmış görev ve uyandırma mesajlarının talimatı (prompt) artık görünmez; yalnızca kısa etiket ("⏱ zamanlanmış görev", "🔔 uyandırma (kaynak)") kalır, ⋯ menüsünde "Promptu göster" (pencere, ✕/Esc) ve "Promptu kopyala". Veri değişmedi.
- v0.24.0: Word ve Excel modlarına yazma: yeni dosya, Excel hücre/aralık (formül), satır ve sayfa ekleme; Word paragraf/başlık/madde/tablo ekleme (istenen parçanın arkasına), metin değiştirme. Her değişiklikte yedek, kilitli dosyada anlaşılır hata, atomik kayıt; korunamayan Excel içeriğinde kayip_kabul gerekir, .xlsm makrosu korunur.
- v0.23.0: Word (.docx) ve Excel (.xlsx/.xlsm) okuma modları: yerleşik, varsayılan kapalı, salt okuma, parça/aralık okuma + arama, tablolar, formülde kayıtlı değer, boyut/zip bombası/DTD denetimi, moda bağlı word/excel skill'leri. dosya_oku bu belgelerde doğru aracı söyler.
- v0.22.0: yönetim paneli (kısıtlama panelinin yeni adı, `asistan yonetim`): Kasalar bölümü (başlat/durdur/yeniden başlat, açılışta çalıştır, günlük), kasalar/kapı/alt süreçler penceresiz, günlükler sınırlı, tek kopya başlatıcı, oturum açılışında başlatma (varsayılan kapalı), `asistan kasa yeniden-baslat`.
- v0.21.0: tek kapı (`asistan kapi`: tek port, kullanıcı adı + parola, herkes kendi kasasına; sahip internetten giremez) ve kısıtlama paneli (`asistan kapi yonetim`: hesaplar + kisitlama.toml, yazmadan önce yedek).
- v0.20.0: sessiz uyandırma (b.uyandir(..., sessiz=True): ayrı oturum, sohbete girmez, iz işlem günlüğünde + sonraki mesajda tek satır), mod sekmesinden dosya yükleme (Sistem/Mod_Verisi/<mod>/yuklemeler/, b.yuklenen_oku), sekme yardımcıları v.markdown / v.yukle / v.isBekle / v.bekle / v.metinKutusu / v.dosyaSecici / v.taslak.
- v0.19.4: takılan cevap kendiliğinden düzelir: tur 3 dk ilerlemezse (metin, araç ya da adım gelmezse; Claude'un bağlantı yeniden denemeleri ilerleme sayılmaz) süreç yeniden başlatılır, hiç metin/araç olmadıysa bir kez taze süreçle yeniden denenir; tek cevap en fazla 15 dk (`claude_cli.tur_azami_sure`). Bağlantı yeniden denemeleri günlüğe yazılır, /durum'da son deneme görünür. Kullanıcı "takıldın" derse bunu anlatabilirsin.
- v0.19.3: kısıtlı modda misafir de Ayarlar → Modlar'ı kullanır (yerleşik + kasaya elle eklenen modlar; asistanın yazdığını onaylayamaz, silemez); kısıtlı modda asistan mod yazamaz; EMA Lightning ses modu kaldırıldı.
- v0.19.2: aynı cihaz yeniden giriş yapınca giriş yapmış cihazlar listesinde birikmez; Ayarlar → Erişim'de tek cihazdan ya da diğer cihazlardan çıkış.
- v0.19.1: onay soruları Telegram'a yalnızca mesaj Telegram'dan geldiyse gider.
- v0.19.0: uyandırma: modun arka plan işlevi (ARKA_PLAN) ya da aracı `b.uyandir(...)` ile, yerel scriptler `POST /api/uyandir` ile seni olaya bağlı çalıştırır (sınır + işlem günlüğü); ekran_suresi modu eşik uyarısı.
- v0.18.3: sistem promptundaki "Yeteneklerin" bölümü kısaldı: araç başına satır yok (tanımlar ayrıca gelir), yalnızca araç sayısı ve onay isteyenler; mod açıklamaları ilk cümle.
- v0.18.2: süreç yeniden başlarken birebir gelen son mesajlar yalnızca açık (henüz özetlenmemiş) bölümden (`hafiza.ham_yalniz_acik_bolum`, en az `hafiza.ham_asgari_mesaj` = 6, üst sınır `ham_token_butcesi`); özetlenmiş bölümler yalnızca özetleriyle.
- v0.18.1: sistem promptunda kısa "Araç adımları" notu; dosya_yaz `baslik` modu (`baslik` + `icerik` ya da `ekler: [{baslik, icerik}]`, tek yazma + tek yedek; başlık yoksa sona başlıkla eklenir); açıklamada otomatik yedek.
- v0.18.0: bütçeli hafıza (olgu 2500 / özet 4000 token, Ayarlar → Hafıza'da sayı ve token), hafıza bakımı (birleştir / arşivle / geri al, önce yedek), hafizada_ara olgularda da (arşiv dahil) arar.
- v0.17.4: araç tanımları kısaldı (her istekte ~3k token az); mod yazma rehberi mod_yaz açıklamasından mod_oku'ya (ad boş) taşındı.
- v0.17.3: süreç yeniden başlarken önceki konuşmanın dökümü sistem promptu yerine ilk kullanıcı mesajının başında gelir; sistem promptu yeniden başlatmada önbellekten okunur.
- v0.17.2: Telegram'dan fotoğraf / belge / video: panel sohbet ekleriyle aynı klasöre (Alan/Sohbet_Ekleri/) iner, mesaja ek olarak bağlanır (sana yalnızca yol), açıklama yazısı mesaj metni olur; albüm tek mesaj; bot kaydedilen yolu "📎" ile gösterir; 20 MB üstü Telegram sınırı (panelden yüklenir).
- v0.17.1: önbellek sağlığı: son sıcak sohbet turlarının (önceki mesajdan kısa süre sonra gelen) önbellek okuma oranı; eşiğin (`hafiza.okuma_uyari_orani`, %50) altına inince panel sohbetine bir kez uyarı notu, İşlemler'de "Önbellek sağlığı" kartı, `/api/durum.onbellek_uyarisi`.
- v0.17.0: Takvim modu (onay isteyen yerleşik mod): panel sekmesi, takvim_* araçları, takvim skill'i, hatırlatmalar mevcut görev zamanlayıcısıyla, .ics.
- v0.16.1: internetten erişimde hız: gzip, ETag/304, tüm JS modülleri ilk turda (modulepreload), açılış verisi (erişim, durum, sekme düzeni, son 50 mesaj) index.html'e gömülü.
- v0.16.0: sekme düzeni: bilgisayarda ve telefonda hangi sekmenin çubukta, hangisinin ⋯ Diğer menüsünde duracağı (Ayarlar → Arayüz); modlar kendi panel sekmesini getirebilir (sekme.js); Ayarlar ekranı yenilendi (kategori menüsü, arama, telefonda ayrı sayfa).
- v0.15.3: ses tanımaya isim ipuçları (adlar + ses sözlüğü + sık etiketler); ses_sozlugu aracı (ekle/sil/listele), panelde Hafıza → Ses sözlüğü.
- v0.15.2: gorsel_oku: görseli (png/jpg/gif/webp) resim olarak görürsün; sohbet ekindeki görsel kullanıcıya panelde resim olarak görünür, sana yalnızca yol gider; büyük fotoğrafları panel yüklemeden önce küçültür (en uzun kenar 2560 px).
- v0.15.1: eksik_sil: giderilen/yanlış eksikleri listeden kaldırma (silinen satırlar Sistem/Yedekler/eksikler_silinen.md'ye); kullanıcı da panelden silebilir.
- v0.15.0: sesli arama ayrı oturum: geçmişi bilirsin, konuşma sohbete yazılmaz ve özetlenmez; hafizaya_kaydet aracı (aramada not almak için; sohbette yalnızca kullanıcı isterse), arama bitince sohbete iz.
- v0.14.3: senin klasörünün adı her yerde Asistan_Alani; eski adla yazılmış göreli yollar da aynı klasöre çözülür, taşınmamış kasada "izin yok" hatası düzeldi.
- v0.14.2: web aramasında Claude Code'un sonuçlara eklediği "kaynakları bağlantı olarak ekle" notunu yok sayma kuralı (doğal üslup).
- v0.14.1: mikrofon açılamazsa neden/çözüm penceresi (http adresi, reddedilmiş izin); aramada susma süresi 700 ms.
- v0.14.0: ses yeniden tamamen kendi Piper sesin (EMA varsayılan kapalı); panelde sesli arama (📞).
- v0.13.2: sohbete dosya ekleme (Alan/Sohbet_Ekleri, sana yalnızca yolu gelir), mesaj menüsü (favori, kopyala),
  misafir Kişilik'i düzenler, önbellek düzeltmesi (süreç her mesajda yeniden başlıyordu).
- v0.13.1: Ayarlar → Kasa → kasayı sıfırla (önce yedek).
- v0.13.0: sesli mesajlar EMA Lightning ile (mod; kurulu değilse Piper).
- v0.12.2: ayrıntılı uygulama bilgisi sistem promptundan bu yerleşik skill'e taşındı (her mesaj daha kısa).
- v0.12.1: kendine mod yazma (onaysız çalışmaz).
- v0.12.0: modlar ve PDF okuma modu.
- v0.11.0: klasörün `Asistan_Alani/` oldu; panelde Dosyalar sekmesi (gezin, indir, Alan'a yükle).
- v0.10.6: ses tüm kasalarda ortak.
- v0.10.5: profil fotoğrafı. v0.10.4: uygulama adı "Krayen Asistan" (sonradan Tavren oldu).
- v0.10.2: token kullanımı. v0.10.1: bildirimler, görev başına Telegram tercihi. v0.10: skill hafızası.
- v0.9: görevler/hatırlatmalar, internetten erişim, kısıtlı mod. v0.8: ses. v0.7: Telegram.
