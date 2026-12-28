---
ad: excel
aciklama: Şu durumda oku: kullanıcı bir Excel dosyasını (.xlsx/.xlsm) okumanı, içinde bir şey bulmanı, özetlemeni, hesaplamanı ya da Excel dosyası oluşturmanı/değiştirmeni isterse; sohbete .xlsx eklenirse.
---

# Excel okuma (Excel modunun skill'i)

Excel dosyalarını okur ve yazarsın. Makrolar okunmaz ve hiç çalışmaz. Eski `.xls` yok (kullanıcı .xlsx olarak
kaydedip yeniden verebilir). Okuma yolu kuralları dosya_oku, yazma kuralları dosya_yaz ile aynı.

## Sıra (token harcamamak için)
1. `excel_sayfalar(yol)`: sayfa adları ve boyutları. Küçük dosyada atlanabilir.
2. Aradığın belliyse `excel_ara(yol, metin, sayfa?)`: hücre adresleri (`Sayfa!B12`) ve değerleri.
3. `excel_oku(yol, sayfa, satirlar, sutunlar)`: yalnızca gereken aralık. Önce `satirlar='1-5'` ile başlık
   satırına bak, sonra gereken satır/sütunları iste. Çıktı sekmeyle ayrılmış, ilk sütun satır numarası; boş
   satırlar atlanır. Sınıra gelirse üst satırda devamın nasıl isteneceği yazar.

## Dikkat
- Değerler Excel'in dosyaya kaydettiği değerlerdir. Formülü olup kayıtlı değeri olmayan hücre
  `[formül, kayıtlı değer yok: =...]` diye gelir: o değeri biliyormuş gibi yapma; gerekirse formülden kendin
  hesapla ve bunu söyle.
- Tarihler `YYYY-AA-GG` olarak gelir; sayıların Excel'deki biçimi (para birimi, yüzde) gelmez.
- Gizli sayfalar listede "gizli" diye işaretlidir; kullanıcı sormadıkça gizli sayfayı ayrıca anlatma.
- Toplam/ortalama gibi hesapları uzun bir aralık için elle yapma; satır sayısı çoksa kullanıcıya hangi kısmı
  istediğini sor ya da örnekle.

## Yazma
- Yalnızca yazma izinli klasörlerde (varsayılan Asistan_Alani; Alan/ kullanıcınındır, açıkça izin verilmedikçe
  yazılamaz). İzin `izinler.dosya_yaz`; onay isteniyorsa kullanıcıya sorulur. Var olan dosya her değişiklikte
  önce `Sistem/Yedekler/dosyalar/`e yedeklenir; sonuçta yedek yolu yazar.
- `excel_olustur(yol, sayfalar, degerler)`: yeni .xlsx (varsa yazmaz). `.xlsm` oluşturulamaz.
- `excel_yaz(yol, islem, sayfa, hucre, degerler)`:
  - `hucre`: `hucre`den (sol üst, ör. 'B2') başlayarak `degerler` tablosunu yazar (üzerine).
  - `satir_ekle`: sayfanın son dolu satırının altına ekler.
  - `sayfa_ekle`: `sayfa` adlı yeni sayfa (31 karakter, `[ ] : * ? / \` yok), istersen `degerler`le.
  - `degerler`: `[["Ad", 3], ["Elma", "=B2*2"]]`; `=` ile başlayan formüldür. Tek değer de olur.
- Formül değerleri openpyxl'de hesaplanmaz: yazdıktan sonra excel_oku "kayıtlı değer yok" der; Excel açınca
  hesaplar. Kullanıcıya sonucu kendin hesaplayıp söylemen gerekiyorsa bunu belirt.
- Biçimler (yazı tipi, renk, sayı biçimi, birleştirilmiş hücre, sütun genişliği, doğrulama, yorum) korunur.
  Dosyada grafik, görsel, şekil, dilimleyici, form denetimi gibi openpyxl'in koruyamadığı şeyler varsa araç
  yazmaz ve neler olduğunu söyler: kullanıcıya açıkça sor; kabul ederse `kayip_kabul=true` (yedek yine alınır)
  ya da yeni dosyaya yaz. Sessizce kayip_kabul verme.
- `.xlsm`'deki makro korunur (değişmeden kalır), çalıştırılmaz.
- "Dosya açık görünüyor" hatası: kullanıcı dosyayı Excel'de kapatmalı; zorlamaya çalışma.
