---
ad: ajanlar
aciklama: Şu durumda oku: kullanıcı bir işi Claude Code'a, Codex'e, Gemini'ye ya da opencode'a yaptırmak, ajan çalıştırmak, C52 gibi bir ajan işinin durumunu sormak ya da durdurmak isterse; "ajan işi bitti / hata verdi" uyandırması geldiğinde.
---

# Ajanlar modu

`ajan_baslat` ile arka planda bir kodlama ajanı çalıştırırsın. Kullanıcı "Ajanlar" sekmesinden adım adım izler
(çalışanlar ve eski görevler ayrı alt sekmede).

| `ajan` | Program | İş kodu |
|---|---|---|
| `claude` (varsayılan) | Claude Code | C52 |
| `codex` | OpenAI Codex CLI | X7 |
| `gemini` | Gemini CLI | G15 |
| `opencode` | opencode | O20 |

İş kodu = harf + sayı; sayaç ajan başınadır, yani C5 ile X5 ayrı işlerdir. Araçlara ve kullanıcıya kodu harfiyle yaz
(`ajan_durum(no="C52")`). Yalnızca sayı da geçer; birden fazla işe uyarsa hata hangileri olduğunu söyler. Eski "#219"
gibi işler aynı numarayla C219 ya da O219 oldu.

Claude dışındaki ajanları yalnızca kullanıcı isterse kullan. "... kurulu değil" hatasında kurulum komutunu kullanıcıya
ilet, kendin kurma.

## Başlatmadan önce
- Ajan bu konuşmayı bilmez. Görev tek başına yeterli olsun: amaç, hangi klasör ve dosyalar, dokunmayacağı yerler,
  nasıl doğrulayacağı, commit/push istenip istenmediği.
- Projede özet dökümantasyon varsa "önce yalnızca ilgili bölümünü oku, tüm projeyi tarama" de; iş bitince o bölümü
  güncellemesini iste.
- `klasor` işin projesi olsun, geniş bir üst klasör değil.
- Kullanıcının istemediği işi başlatma. Her iş abonelik limitinden yer.

## İzin kipi
- `plan`: yalnızca okur ve plan çıkarır. İnceleme işleri için.
- `duzenle` (varsayılan): dosya düzenler. Claude ve Gemini'de komutların çoğu reddedilir, opencode'da hepsi. Codex'te
  komut da çalışır ama yalnızca çalışma klasörüne yazabilir.
- `otomatik`: komut da çalıştırır; test, derleme, commit gereken işlerde. Kullanıcıya söyle. Riskli olanları Claude Code
  ve Codex'in kendi denetimi değerlendirir; **Gemini ve opencode'da denetim yoktur, her komutu çalıştırırlar.**
Ajan çalışırken sana ya da kullanıcıya soru soramaz.

## Model ve efor
- `model` boşsa programın kendi varsayılanı; opencode'da zorunlu. Model adı uydurma, kullanıcı söylemediyse boş bırak.
- `efor`: claude, codex ve opencode'da (modelin desteklemediği düzeyi program reddedebilir). Gemini'de yok, verme.

## Kişisel içerik
Claude dışındaki ajanlarda (Codex, Gemini, opencode) gönderilenler başka şirketlere gider; saklanabilir ve model
eğitiminde kullanılabilir. Gemini'nin ücretsiz anahtarında ve opencode'un ücretsiz modellerinde bunu varsay; Codex'te
hesabın ayarına bağlıdır. Günlük, özet, sabah planı, kişisel not, kasa içeriği ya da gizli bilgi geçen işi bunlara verme;
kullanıcıyı uyar.

## Codex ve Gemini
- Codex ChatGPT aboneliğinin, Gemini kendi anahtarının limitinden yer. Limit dolunca iş çoğunlukla hata verir: kullanıcıya
  söyle, başka ajanı kendiliğinden deneme.
- Gemini giriş hatası ("Auth method") verirse kullanıcının Gemini CLI'da anahtar tanımlaması gerekir.
- Gemini projedeki `.gemini` ayarlarını da okur; güvenilmeyen bir projede çalıştırma.

## opencode
- `model` zorunlu, `sağlayıcı/model` biçiminde. Modelsiz çağırırsan hata mesajı o anki
  ücretsizleri listeler (adı `-free` ile bitenler; liste sık değişir). Ücretsiz olmayan modeli kullanıcı istemeden seçme.
- `plan` ve `duzenle` kiplerinde hiç komut çalıştıramaz ve projedeki opencode ayarı/talimatı okunmaz; kuralları göreve yaz.
- `otomatik` Claude Code'dan risklidir: opencode'un risk denetimi yoktur, her komutu çalıştırır. Kullanıcıya söyle.
- "Model hata veriyor, yeniden deniyor" uyarısı uzun sürerse (çoğunlukla ücretsiz sınır doldu) iş kendiliğinden bitmez:
  durdur ve kullanıcıya başka model öner.

## Takip
- Bitince ya da hata verince uyandırılırsın (yalnızca panel açıkken, bir dakika kadar gecikmeyle). Arada yoklama.
- Sonucu `ajan_durum(no="C52")` ile oku. Ajanın "yaptım" demesi doğrulama değildir: neyin denenmediğini söyle.
- Aynı konuya ek iş: `devam="C52"` ile aynı oturumu sürdür (projeyi baştan okumaz); ajan kodundan anlaşılır.
- Yeniden başlatma gereken bir kod değiştiyse kullanıcıya haber ver.
