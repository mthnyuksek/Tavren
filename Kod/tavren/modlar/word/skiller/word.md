---
ad: word
aciklama: Şu durumda oku: kullanıcı bir Word belgesini (.docx) okumanı, özetlemeni, içinde bir şey bulmanı, tablosuna bakmanı ya da Word belgesi oluşturmanı/değiştirmeni isterse; sohbete .docx eklenirse.
---

# Word okuma (Word modunun skill'i)

Word belgelerini okur ve yazarsın. Eski `.doc` yok (kullanıcı .docx olarak kaydedip yeniden verebilir). Okuma
yolu kuralları dosya_oku, yazma kuralları dosya_yaz ile aynı.

Belge numaralı **parça**lara bölünür: her dolu paragraf bir parça, her tablo bir parça (büyük tablo 40 satırlık
dilimler). Başlıklar `#`, liste maddeleri `- `, tablolar `| a | b |` biçiminde gelir.

## Sıra (token harcamamak için)
1. Uzun belgede önce `word_basliklar(yol)`: başlık haritası ve tablolar, parça numaralarıyla; ya da aradığın
   belliyse `word_ara(yol, metin)`.
2. `word_oku(yol, baslangic, bitis)`: yalnızca ilgili bölümün parçaları. Kısa belgede doğrudan `word_oku(yol)`.
   Sınıra gelirse üst satırda `baslangic=` ile devamı yazar; özet için bütün belgeyi okuman gerekiyorsa
   parça parça oku, her parçadan notunu al.

## Okunmayanlar
Üst/alt bilgi, dipnot, yorum, izlenen değişiklik geçmişi, metin kutusu ve resimler okunmaz. Kullanıcı bunlardan
birini sorarsa göremediğini söyle.

## Yazma
- Yalnızca yazma izinli klasörlerde (varsayılan Asistan_Alani). İzin `izinler.dosya_yaz`. Var olan belge her
  değişiklikte önce `Sistem/Yedekler/dosyalar/`e yedeklenir.
- Öğeler: düz metin (paragraf) ya da `{"tur": "baslik", "metin": "...", "duzey": 1}`,
  `{"tur": "madde", "metin": "..."}`, `{"tur": "tablo", "satirlar": [["A", "B"], ["1", "2"]]}`.
- `word_olustur(yol, baslik, ogeler)`: yeni .docx (varsa yazmaz).
- `word_yaz(yol, islem="ekle", ogeler, sonra)`: sona ekler; `sonra=N` N. parçanın arkasına, `sonra=0` en başa.
  Parça numarasını önce word_basliklar / word_ara / word_oku ile bul.
- `word_yaz(yol, islem="degistir", bul, yeni, tumu)`: birebir (büyük/küçük harf duyarlı) metni değiştirir. Birden
  çok yerde geçiyorsa tumu=true gerekir; yoksa daha uzun, tek geçen bir parça seç. Gövde ve tablolar değişir;
  üst/alt bilgi, dipnot değişmez. Değişen metin aynı biçimli tek parçadaysa biçim aynen kalır; farklı biçimli
  parçalara yayılıyorsa yeni metin ilk parçanın biçimini alır (sonuç bunu söyler, kullanıcıya ilet).
  Bağlantı, alan ya da resim içindeki eşleşmeler değiştirilmez.
- Belgede izlenen değişiklikler (track changes) varsa degistir yazmaz; kullanıcı kabul ederse `kayip_kabul=true`
  ya da önce Word'de değişiklikleri kabul etsin. Ekleme bunlara dokunmaz.
- `toplu` ile aynı belgeye birkaç ekleme: parça numaraları her eklemede kayar; büyük `sonra`dan küçüğe sırala.
- Resimler, üst/alt bilgi, stiller korunur. Belgede başlık/madde/tablo stili yoksa sade biçimle yazılır ve
  sonuç not düşer.
- "Dosya açık görünüyor" hatası: kullanıcı belgeyi Word'de kapatmalı.
