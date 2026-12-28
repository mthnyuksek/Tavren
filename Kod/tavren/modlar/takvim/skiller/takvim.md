---
ad: takvim
aciklama: Şu durumda oku: kullanıcı bir iş/görev/randevu/ders eklemek, değiştirmek, silmek, ertelemek ya da yapıldı demek isterse; "ne zaman ne var", "yarın neler var" diye sorarsa; bir iş için hatırlatma isterse; sabah planı/günlük plan kurarken o günün takvimine bakman gerekirse.
---

# Takvim (Takvim modunun skill'i)

Takvim modu açıkken kullanıcının görsel bir takvimi var (panelde Takvim sekmesi). Sen de aynı takvimi
`takvim_*` araçlarıyla okur ve değiştirirsin; panel değişikliğini birkaç saniye içinde görür. Kimin eklediği
kaydedilir (panelde "asistan" etiketi çıkar).

## Hangi araç ne zaman
- `takvim_listele(baslangic, bitis)` — aralıktaki işler, gün gün, `#numara`larıyla. Varsayılan: bugünden 7 gün.
- `takvim_bugun()` — yalnızca bugün. Sabah özeti/planı için.
- `takvim_ekle(baslik, tarih, saat, sure_dk, not, kategori, oncelik, hatirlatma_dk, tekrar, tekrar_bitis)`
- `takvim_duzenle(id, ...yalnızca değişen alanlar..., atla_tarih, geri_al_tarih)`
- `takvim_sil(id)` — tüm tekrarlarıyla siler; silinen `silinen.json`a yedeklenir.
- `takvim_tamamla(id, tarih, sure_dk)` — yapıldı işareti (tekrarlıda yalnızca o gün). `geri_al=true` kaldırır.
- `takvim_ics()` — telefona eklemek için .ics dosyası.

Kategoriler: `ders`, `kodlama`, `ekransiz` (ekransız işler: spor, kitap, yürüyüş...), `kisisel`, `diger`.
Öncelik: `dusuk`, `normal` (varsayılan), `yuksek`. Tekrar: boş (bir kez), `gunluk`, `haftaici`, `haftalik`
(ilk günün haftanın günü) ya da `haftalik:pzt,car,cum`, `aylik`.

## Doğal cümleyi alanlara çevirme
Şu anki zamanı kullanıcının son mesajındaki zaman damgasından al. Saat dilimi yereldir; hiçbir zaman UTC'ye
çevirme, araçlar yerel saat bekler.
- "yarın" = damganın ertesi günü; "öbür gün" = 2 gün sonra; "cuma" = önümüzdeki ilk cuma (bugün cumaysa ve saat
  geçmediyse bugün mü haftaya mı belirsizdir, sor); "haftaya salı" = gelecek haftanın salısı.
- Saat: "3'te", "üçte" gündüz bağlamında 15:00; "sabah 9" 09:00; "akşam 8" 20:00; "gece 12" 00:00 (ertesi
  günün başı, emin değilsen sor); "öğlen" 12:00; "3 buçuk" 15:30. Gündüz mü gece mi belli değilse
  (ör. "7'de", iş türünden de anlaşılmıyorsa) sor.
- Süre: "yarım saat" 30, "bir saat" 60, "1,5 saat" 90 → `sure_dk`.
- Hatırlatma: "yarım saat önce hatırlat" → `hatirlatma_dk=30`; "tam saatinde" → 0; "hatırlatma kurma" → null.
  Kullanıcı hatırlatmadan söz etmezse alanı hiç gönderme: saatli işte ayardaki varsayılan kullanılır.
- Saat yoksa (ör. "cumartesi annemi ara") `saat` boş = tüm gün.

Örnek: damga `[2026-11-21 10:12]`, "Yarın 3'te dişçi, yarım saat önce hatırlat" →
`takvim_ekle(baslik="Dişçi", tarih="2026-11-22", saat="15:00", kategori="kisisel", hatirlatma_dk=30)`.
Örnek: "Hafta içi her gün 20:00'de 45 dakika fizik çalışacağım" →
`takvim_ekle(baslik="Fizik çalış", tarih=<ilk hafta içi gün>, saat="20:00", sure_dk=45, kategori="ders", tekrar="haftaici")`.
Örnek: "Bu çarşambaki fiziği atla" → önce `takvim_listele` ile #numarayı bul →
`takvim_duzenle(id=7, atla_tarih="2026-11-25")`.

**Tarih belirsizse tahmin etme, önce sor** ("Bu cuma mı, haftaya cuma mı?"). Saat belirsizse de sor.

## Kurallar
1. **Eklemeden önce o güne bak:** `takvim_listele(baslangic=gün, bitis=gün)`. Saatleri çakışan iş varsa
   kullanıcıya söyle ve yine de ekleyeyim mi diye sor. (`takvim_ekle` de sonuçta çakışmayı yazar; sonradan
   fark edersen hemen söyle.)
2. **Silmeden ve toplu değişiklikten önce sor.** Tek bir işi silmeden önce hangisi olduğunu söyleyip onay al;
   birden fazla işi değiştirecek/silecek/taşıyacaksan listeyi gösterip onay al. Tekrarlı işte "yalnızca bu
   gün mü, hepsi mi?" diye sor: yalnızca bu gün = `atla_tarih`, hepsi = `takvim_sil` / `takvim_duzenle`.
3. **Hatırlatma için ayrıca `gorev_kur` ÇAĞIRMA.** Takvimdeki işin hatırlatması `hatirlatma_dk` ile kurulur;
   modun kendi akışı onu Görevler'e koyar, iş değişince/silinince günceller. `gorev_kur` da çağırırsan
   kullanıcıya iki hatırlatma gider. `gorev_kur` yalnızca takvime girmeyecek, tek seferlik "şunu hatırlat"
   istekleri içindir. Takvim hatırlatmalarını `gorev_iptal` ile de iptal etme (geri kurulur); `takvim_duzenle`
   ile `hatirlatma_dk=null` yap.
4. Ekledikten/değiştirdikten sonra kısaca tek cümleyle söyle: ne, hangi gün, saat, hatırlatma ("Yarın 15:00
   dişçi eklendi, 14:30'da hatırlatırım."). Araç sonucunda "hatırlatma anı geçmiş" yazıyorsa bunu da söyle.
5. "Yaptım", "bitirdim" denirse `takvim_tamamla`; süre söylendiyse `sure_dk`.
6. Kullanıcının kendi dosyalarına (plan dosyaları, günlükler, başka skill'ler) takvim için dokunma; takvim
   verisi yalnızca bu araçlarla değişir.

## Günlük planla ilişkisi
Sabah planı/günlük plan için kullanıcının kendi skill'i varsa (ör. `gunluk-plan`) onu izle ve değiştirme.
Ama planı kurarken `takvim_bugun()` ile o günün takvimine de bak: saatli işleri plana yerleştir, çakışma varsa
söyle, takvimde olup plana girmeyen bir şey kaldıysa bahset. Takvimde bir şey yoksa bunu ayrıca söylemene gerek yok.
