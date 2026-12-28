"""Ayar şeması.

Her ayar burada BİR KEZ tanımlanır. Panel bu şemadan üretilecek.
Kasada (`Ayarlar/ayarlar.toml`) yalnızca varsayılandan farklı değerler durur;
bir değeri silmek onu varsayılana döndürür.

Yeni ayar: `_tanimla(...)` satırı ekle. Koda sabit değer gömme; `ayarlar.al("...")` kullan.
"""

from __future__ import annotations

import json
import logging
import re
import tomllib
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from tavren.cekirdek.kasa import Kasa

log = logging.getLogger(__name__)

Deger = str | int | float | bool


@dataclass(frozen=True)
class Ayar:
    anahtar: str          # "bolum.ad"
    varsayilan: Deger
    sekme: str
    aciklama: str
    secenekler: tuple[str, ...] | None = None
    min: float | None = None
    max: float | None = None
    yollar: bool = False  # ';' ile ayrılmış yol listesi: panel her yolu ayrı satırda gösterir

    @property
    def tur(self) -> type:
        return type(self.varsayilan)

    def dogrula(self, deger: Any) -> Deger:
        tur = self.tur
        if tur is float and isinstance(deger, int) and not isinstance(deger, bool):
            deger = float(deger)
        if type(deger) is not tur:
            raise AyarHatasi(f"{self.anahtar}: {tur.__name__} bekleniyordu, gelen {deger!r}")
        if self.secenekler is not None and deger not in self.secenekler:
            raise AyarHatasi(f"{self.anahtar}: şunlardan biri olmalı: {', '.join(self.secenekler)}")
        if self.min is not None and deger < self.min:
            raise AyarHatasi(f"{self.anahtar}: en az {self.min}")
        if self.max is not None and deger > self.max:
            raise AyarHatasi(f"{self.anahtar}: en fazla {self.max}")
        return deger

    def metinden(self, metin: str) -> Deger:
        """CLI/panelden gelen metni doğru türe çevirir."""
        tur = self.tur
        try:
            if tur is bool:
                if metin.lower() in ("1", "evet", "true", "acik", "açık"):
                    return self.dogrula(True)
                if metin.lower() in ("0", "hayir", "hayır", "false", "kapali", "kapalı"):
                    return self.dogrula(False)
                raise ValueError
            return self.dogrula(tur(metin))
        except ValueError as e:
            raise AyarHatasi(f"{self.anahtar}: {metin!r} {tur.__name__} değil") from e


class AyarHatasi(Exception):
    pass


SEMA: dict[str, Ayar] = {}


def _tanimla(anahtar: str, varsayilan: Deger, sekme: str, aciklama: str, **kw: Any) -> None:
    assert anahtar.count(".") == 1, "anahtar 'bolum.ad' biçiminde olmalı"
    SEMA[anahtar] = Ayar(anahtar, varsayilan, sekme, aciklama, **kw)


# ---------------------------------------------------------------- Modeller
_tanimla("modeller.sohbet", "claude_cli:sonnet", "Modeller",
         "Ana sohbet modeli: önce bağlantıyı, sonra modeli seç. Gemini API ve OpenAI uyumlu bağlantılar araç kullanamaz.")
_tanimla("modeller.hafiza", "claude_cli:haiku", "Modeller",
         "Arka plan işleri (özetleme, etiketleme) için ucuz/hızlı model.")
_tanimla("modeller.yedek", "", "Modeller",
         "Ana model limit/bağlantı hatası verirse kullanılacak model. Boş = yedek yok.")

_tanimla("claude_api.anahtar_degiskeni", "ANTHROPIC_API_KEY", "Modeller",
         "Claude API anahtarını tutan ortam değişkeninin ADI (anahtarın kendisi değil; anahtarı buraya yazma).")
_tanimla("codex_cli.komut", "codex", "Modeller", "Codex komutu ya da tam yolu (Codex aboneliği ve Codex API).")
_tanimla("codex_cli.caba", "low", "Modeller",
         "Codex modellerinin düşünme düzeyi. Düşük = daha hızlı ve az kullanım. Boş = modelin varsayılanı.",
         secenekler=("", "low", "medium", "high", "xhigh"))
_tanimla("codex_cli.tur_azami_sure", 900, "Modeller",
         "Tek bir Codex cevabı (tüm araç adımlarıyla) en fazla bu kadar saniye sürebilir; aşılırsa durdurulur.",
         min=60, max=7200)
_tanimla("codex_api.anahtar_degiskeni", "OPENAI_API_KEY", "Modeller",
         "OpenAI API anahtarını tutan ortam değişkeninin ADI (anahtarın kendisi değil; anahtarı buraya yazma).")
_tanimla("claude_cli.komut", "claude", "Modeller", "Claude Code komutu ya da tam yolu.")
_tanimla("claude_cli.cevap_zaman_asimi", 180, "Modeller",
         "Claude turu bu kadar saniye ilerlemezse (metin, araç ya da adım gelmezse; bağlantı yeniden denemeleri "
         "sayılmaz) süreç yeniden başlatılır.", min=10, max=3600)
_tanimla("claude_cli.tur_azami_sure", 900, "Modeller",
         "Tek bir cevap (tüm araç adımlarıyla) en fazla bu kadar saniye sürebilir; aşılırsa süreç durdurulur.",
         min=60, max=7200)
_tanimla("claude_cli.caba", "low", "Modeller",
         "Modelin düşünme düzeyi (--effort): low, medium, high, xhigh, max. Düşük = daha hızlı ve az token. "
         "Boş = modelin varsayılanı. Sesli aramada ses.arama_caba doluysa o geçerli.")
_tanimla("claude_cli.azami_baglam", 150_000, "Modeller",
         "Süreç bağlamı bu kadar tokeni aşınca, bir sonraki mesajda taze bağlamla yeniden başlatılır.",
         min=10_000, max=1_000_000)

_tanimla("gemini_cli.komut", "gemini", "Modeller", "Gemini CLI komutu ya da tam yolu.")
_tanimla("gemini_cli.tur_azami_sure", 900, "Modeller",
         "Tek bir Gemini CLI cevabı (tüm araç adımlarıyla) en fazla bu kadar saniye sürebilir; aşılırsa durdurulur.",
         min=60, max=7200)
_tanimla("opencode.komut", "opencode", "Modeller", "opencode komutu ya da tam yolu.")
_tanimla("opencode.tur_azami_sure", 900, "Modeller",
         "Tek bir opencode cevabı (tüm araç adımlarıyla) en fazla bu kadar saniye sürebilir; aşılırsa durdurulur.",
         min=60, max=7200)

_tanimla("openai_uyumlu.adres", "http://localhost:1234/v1", "Modeller",
         "OpenAI uyumlu API adresi. LM Studio: http://localhost:1234/v1, Ollama: http://localhost:11434/v1")
_tanimla("openai_uyumlu.anahtar_degiskeni", "", "Modeller",
         "API anahtarını tutan ortam değişkeninin ADI (anahtarın kendisi değil). Yerel sunucu için boş.")
_tanimla("openai_uyumlu.zaman_asimi", 180, "Modeller", "İstek zaman aşımı (saniye).", min=5, max=3600)

_tanimla("gemini.anahtar_degiskeni", "GEMINI_API_KEY", "Modeller",
         "Gemini API anahtarını tutan ortam değişkeninin ADI (anahtarın kendisi değil; anahtarı buraya yazma).")
_tanimla("gemini.ucretsiz_anahtar", True, "Modeller",
         "Gemini anahtarı ücretsiz (faturasız). Açıkken ve bir model gemini: ise panelde ve terminalde gizlilik uyarısı "
         "görünür: Google ücretsiz anahtarla gönderilen içeriği ürün geliştirmede kullanabilir. Hiçbir şeyi engellemez.")
_tanimla("gemini.adres", "https://generativelanguage.googleapis.com/v1beta", "Modeller", "Gemini API adresi.")
_tanimla("gemini.zaman_asimi", 180, "Modeller",
         "Gemini bu kadar saniye hiç veri göndermezse istek hata verir.", min=5, max=3600)

# ---------------------------------------------------------------- Hafıza
_tanimla("hafiza.ham_token_butcesi", 24_000, "Hafıza",
         "Modele birebir gönderilen son mesajların toplam bütçesi (yaklaşık token).",
         min=1_000, max=500_000)
_tanimla("hafiza.ham_yalniz_acik_bolum", True, "Hafıza",
         "Birebir gönderilen son mesajlar yalnızca açık (henüz özetlenmemiş) konuşma bölümünden olsun; özeti promptta "
         "olan bölümler yeniden gönderilmez. Her yeniden başlatmada daha az token yazılır, her adımda daha az okunur. "
         "ham_token_butcesi üst sınır olarak kalır.")
_tanimla("hafiza.ham_asgari_mesaj", 6, "Hafıza",
         "ham_yalniz_acik_bolum açıkken bile birebir gönderilen en az son mesaj sayısı (bölüm yeni açıldıysa süreklilik "
         "kopmasın).", min=0, max=200)
_tanimla("hafiza.bolum_sessizlik_dakika", 180, "Hafıza",
         "Bu kadar dakika mesaj gelmezse konuşma bölümü kapanır ve arka planda özetlenir.",
         min=5, max=10_080)
_tanimla("hafiza.bolum_azami_token", 16_000, "Hafıza",
         "Açık bölüm bu boyutu (yaklaşık token) aşınca sessizlik beklenmeden kapanır. "
         "Ham bütçeden küçük olmalı.", min=1_000, max=200_000)
_tanimla("hafiza.bolum_ozeti_sayisi", 8, "Hafıza",
         "Bağlamda ayrı ayrı tutulan son bölüm özeti sayısı; fazlası uzun vadeli özete katlanır.",
         min=1, max=100)
_tanimla("hafiza.uzun_ozet_kelime", 500, "Hafıza",
         "Uzun vadeli özetin hedef uzunluğu (kelime).", min=100, max=5_000)
_tanimla("hafiza.olgu_token_butcesi", 2_500, "Hafıza",
         "Sistem promptuna konan olgu listesinin bütçesi (yaklaşık token). Önce kalıcılar, sonra önemli/sık bulunan ve "
         "yeni olanlar. Sığmayanlar hafizada_ara ile bulunur.", min=200, max=50_000)
_tanimla("hafiza.ozet_token_butcesi", 4_000, "Hafıza",
         "Sistem promptuna konan konuşma özetlerinin bütçesi (yaklaşık token). En yeniden eskiye eklenir, dolunca "
         "durur; daha eskiler hafizada_ara / konusmalari_listele / bolumu_oku ile okunur.", min=0, max=100_000)
_tanimla("hafiza.gecici_olgu_gun", 30, "Hafıza",
         "Kalıcı olmayan olgu bu kadar günden eskiyse prompta girmez (silinmez, aramada bulunur). 0 = süre sınırı yok.",
         min=0, max=3_650)
_tanimla("hafiza.bakim_otomatik", False, "Hafıza",
         "Hafıza bakımı (benzer olguları birleştirme, eskiyenleri arşive alma) kendiliğinden çalışıp uygulansın. "
         "Kapalıyken yalnızca Ayarlar → Hafıza → Hafıza bakımı ile önizleyip onaylayınca. Her uygulamadan önce yedek "
         "alınır, geri alınabilir.")
_tanimla("hafiza.bakim_aralik_gun", 7, "Hafıza",
         "Otomatik bakım en fazla bu kadar günde bir çalışır (olgular bütçenin 1,5 katını aşarsa beklemeden).",
         min=1, max=365)
_tanimla("hafiza.bakim_yedek_sayisi", 10, "Hafıza",
         "Hafıza bakımından önce alınan veritabanı yedeklerinden en fazla kaç tanesi tutulsun (Sistem/Yedekler/hafiza).",
         min=1, max=200)
_tanimla("hafiza.otomatik_sikistirma", True, "Hafıza",
         "Kapanan bölümleri arka planda hafıza modeliyle özetle, olguları ve etiketleri çıkar.")
_tanimla("hafiza.tazeleme_bekleme_dk", 55, "Hafıza",
         "Yeni özetler/olgular sistem promptuna hemen değil, sohbete bu kadar dakika ara verilince yansır (o arada "
         "önbellek zaten soğur; sıcakken yansıtmak tüm konuşmayı yeniden önbelleğe yazdırır). Kapanan bölümün ham "
         "mesajları o sırada zaten bağlamda durur. 0 = hemen yansıt.", min=0, max=1440)
_tanimla("hafiza.baglam_esigi", 80_000, "Hafıza",
         "Süren sohbetin bağlamı (gerçek token) bu kadarı VE taban + baglam_payi'nı geçince hafıza tazelenir ve sohbet "
         "son mesajlarla (ham_token_butcesi) yeniden başlar. Taban: süreç yeni başladığında ölçülen bağlam (sabit "
         "prompt + araçlar + tohum). Büyüdükçe her mesaj daha çok önbellek okur; küçüldükçe daha sık yeniden yazılır.",
         min=10_000, max=1_000_000)
_tanimla("hafiza.baglam_payi", 30_000, "Hafıza",
         "Yeniden başlatmadan önce bağlamın tabanın üstüne en az bu kadar büyümesine izin verilir (v0.13.2: sabit kısım "
         "eşiği aşınca süreç her mesajda yeniden başlıyor, her şey yeniden önbelleğe yazılıyordu).",
         min=1_000, max=1_000_000)
_tanimla("hafiza.okuma_uyari_orani", 0.5, "Hafıza",
         "Sohbet sürerken önbellekten okunan girdinin oranı bunun altına düşerse panel uyarır (süreç her mesajda yeniden "
         "başlıyor demektir; v0.13.2'deki hata günlerce fark edilmemişti). 0 = uyarı kapalı.", min=0.0, max=1.0)
_tanimla("hafiza.okuma_uyari_pencere", 20, "Hafıza",
         "Okuma oranı son kaç sıcak sohbet turundan hesaplansın (sıcak: önceki turdan en fazla tazeleme_bekleme_dk "
         "dakika sonra gelen; uzun aradan sonraki ilk mesaj sayılmaz).", min=5, max=200)
_tanimla("hafiza.zaman_damgasi", True, "Hafıza",
         "Modele giden her kullanıcı mesajının başına gönderim zamanını [YYYY-AA-GG SS:DD:ss] ekle.")

# ---------------------------------------------------------------- Araçlar
_tanimla("araclar.hafiza", True, "Araçlar",
         "Model geçmiş konuşmaları kendisi arayıp okuyabilsin (hafizada_ara, bolumu_oku...). "
         "Yalnızca araç destekleyen bağlantılarda (Claude, Codex, Gemini CLI, opencode).")
_tanimla("araclar.onay_zaman_asimi", 120, "Araçlar",
         "Onay isteyen bir işlem bu kadar saniye cevapsız kalırsa reddedilmiş sayılır.", min=10, max=3600)
_tanimla("araclar.toplu_azami", 20, "Araçlar",
         "Toplu araç çağrısında (birkaç dosya, takvim işi... tek çağrıda) en fazla işlem sayısı.", min=1, max=100)
_tanimla("araclar.toplu_azami_cikti", 40000, "Araçlar",
         "Toplu çağrının sonuçları toplam bu kadar karakteri geçerse kısaltılır, kalan işlemler yapılmaz.",
         min=2000, max=200000)
_tanimla("araclar.toplu_sure", 600, "Araçlar",
         "Toplu çağrı bu kadar saniyeyi geçince yeni işleme başlamaz (tek cevabın üst süresinden kısa tut).",
         min=30, max=3600)
_tanimla("dosyalar.okuma_klasorleri", "", "Araçlar",
         "Asistan'nın OKUYABİLECEĞİ ek klasörler (ör. D:\\Notlar). Kasanın Alan/ ve Asistan_Alani/ klasörleri "
         "her zaman okunabilir.", yollar=True)
_tanimla("dosyalar.yazma_klasorleri", "", "Araçlar",
         "Asistan'nın YAZABİLECEĞİ ek klasörler (okunabilir de olurlar). Varsayılan olarak yalnızca kendi "
         "klasörüne (Asistan_Alani/) yazar; Alan/ senindir. Üzerine yazılan dosyalar yedeklenir.", yollar=True)
_tanimla("dosyalar.yukleme_mb", 100, "Araçlar",
         "Panelin Dosyalar sekmesinden ya da sohbetten Alan/ klasörüne yüklenebilecek en büyük dosya (MB).", min=1, max=2000)
_tanimla("dosyalar.gorsel_azami_mb", 5, "Araçlar",
         "gorsel_oku ile asistana gösterilebilecek en büyük görsel (MB). Claude tek görselde 5 MB'tan büyüğünü almaz; "
         "panel sohbete eklenen büyük fotoğrafları zaten küçültür.", min=1, max=5)
_tanimla("dosyalar.sohbet_ek_klasoru", "Sohbet_Ekleri", "Araçlar",
         "Sohbete eklenen dosyaların kaydedildiği Alan/ altındaki klasör. Modele dosyanın yalnızca yolu gider; "
         "okuyup okumamaya asistan karar verir.")
_tanimla("modlar.acik", "pdf", "Modlar",
         "Açık modlar, noktalı virgülle ayrılmış (ör. pdf). Bağımlılığı kurulu olmayan açık mod yine çalışmaz; "
         "kurmak için bu sekmedeki Kur düğmesi ya da: asistan mod kur <ad>.")
_tanimla("modlar.kurulum_zaman_asimi", 1800, "Modlar",
         "Bir modun paketlerini kurmak (pip) en fazla bu kadar saniye sürebilir (büyük paketler uzun sürer).",
         min=60, max=7200)
_tanimla("modlar.yukleme_mb", 5, "Modlar",
         "Mod sekmesinden yüklenen bir dosyanın en büyük boyutu (MB). Dosyalar modun kendi klasörüne "
         "(Sistem/Mod_Verisi/<mod>/yuklemeler/) gider.", min=1, max=100)
_tanimla("komut.zaman_asimi", 60, "Araçlar", "Bir komut bu kadar saniyede bitmezse durdurulur.", min=5, max=3600)

# ---------------------------------------------------------------- İzinler
_IZIN = ("serbest", "onay", "kapali")
_tanimla("izinler.web_ara", "serbest", "İzinler", "İnternette arama. serbest / onay (her seferinde sorar) / kapali.",
         secenekler=_IZIN)
_tanimla("izinler.web_oku", "serbest", "İzinler", "Bir web sayfasını okuma.", secenekler=_IZIN)
_tanimla("izinler.dosya_oku", "serbest", "İzinler", "İzinli klasörlerdeki dosyaları listeleme, okuma, arama.",
         secenekler=_IZIN)
_tanimla("izinler.dosya_yaz", "serbest", "İzinler",
         "İzinli klasörlere (varsayılan yalnızca Asistan_Alani/) dosya yazma.", secenekler=_IZIN)
_tanimla("izinler.komut", "onay", "İzinler",
         "Bilgisayarda komut çalıştırma. 'serbest' önerilmez: komutlar bilgisayarda her şeyi yapabilir.",
         secenekler=_IZIN)
_tanimla("izinler.gorev", "serbest", "İzinler",
         "Hatırlatma ve zamanlanmış görev kurma, listeleme, iptal. Görev çalışırken kullandığı araçlar "
         "kendi izinlerine tabidir.", secenekler=_IZIN)
_tanimla("izinler.mod_yaz", "serbest", "İzinler",
         "Asistanın kendine mod (Python kodu) yazması (mod_yaz). Yazılan mod sen panelde (Ayarlar → Modlar → Kodu gör "
         "→ Onayla) onaylamadan çalışmaz. Kısıtlı modda komut kapalıysa bu da kapalıdır.", secenekler=_IZIN)
_tanimla("izinler.skill_yaz", "serbest", "İzinler",
         "Asistan'nın skill oluşturması/değiştirmesi (skill_yaz). Her değişiklik eski hâliyle yedeklenir ve "
         "Hafıza → Skiller → Geçmiş'te görünür. Okuma her zaman açık.", secenekler=_IZIN)


# ---------------------------------------------------------------- Skiller (v0.10)
_tanimla("skiller.etkin", True, "Skiller",
         "Skill hafızası: Asistan_Alani/Skiller/ içindeki .md dosyalarının adı ve açıklaması Asistan'ya verilir, "
         "içeriği gerektiğinde skill_oku ile açar.")
_tanimla("skiller.aciklama_uyari_token", 1500, "Skiller",
         "Tüm skill açıklamalarının toplamı bu kadar tokeni (yaklaşık) aşınca uyar. Açıklamalar her mesajda "
         "modele gider; uzadıkça yük artar.", min=100, max=50_000)
_tanimla("skiller.aciklama_azami_karakter", 300, "Skiller",
         "Tek bir skill açıklamasının en fazla uzunluğu (karakter). 1-2 cümlelik tetikleyici: \"Şu durumda oku: ...\".",
         min=50, max=2000)


# ---------------------------------------------------------------- Görevler (v0.9)
_tanimla("gorevler.etkin", True, "Görevler",
         "Hatırlatmalar ve zamanlanmış görevler panel (asistan panel) açıkken zamanında çalışsın.")
_tanimla("gorevler.kontrol_saniye", 15, "Görevler",
         "Zamanı gelen görev var mı diye bakma aralığı (sn). Hatırlatma en fazla bu kadar gecikir.",
         min=5, max=300)
_tanimla("gorevler.gecikme_toleransi_saat", 6, "Görevler",
         "Tavren kapalıyken zamanı geçen görev en fazla bu kadar saat gecikmişse açılınca yine yapılır, "
         "daha eskiyse atlanır. Tek seferlik hatırlatmalar geç de olsa iletilir.", min=1, max=168)
_tanimla("gorevler.telegram", True, "Görevler",
         "Hatırlatmalar ve görev sonuçları Telegram'a da gönderilsin (bot bağlıysa). Kapalıysa hiçbiri gitmez; "
         "açıksa yine her görevin kendi Telegram seçeneği ve Asistan'nın o seferki kararı (telegram_atla) geçerli.")


# ---------------------------------------------------------------- Uyandırma (v0.19)
_tanimla("uyandirma.etkin", True, "Uyandırma",
         "Modlar ve yerel scriptler (POST /api/uyandir) asistanı kendiliğinden çalıştırabilsin; asistan talimatı "
         "zamanlanmış görev gibi yapar. Yalnızca panel açıkken.")
_tanimla("uyandirma.dakikada_en_fazla", 2, "Uyandırma",
         "Aynı kaynak (bir mod ya da script) dakikada en fazla kaç kez uyandırabilir.", min=1, max=10)
_tanimla("uyandirma.dakikada_toplam", 6, "Uyandırma",
         "Tüm kaynaklar birlikte dakikada en fazla kaç uyandırma yapabilir.", min=1, max=30)
_tanimla("uyandirma.azami_karakter", 2000, "Uyandırma", "Bir uyandırma talimatının en fazla uzunluğu (karakter).",
         min=50, max=20_000)
_tanimla("uyandirma.arka_plan", True, "Uyandırma",
         "Modların arka plan işlevleri (ARKA_PLAN) panel açıkken periyodik çalışsın. Model çağrılmaz; yalnızca "
         "işlev uyandırırsa asistan çalışır.")
_tanimla("uyandirma.arka_plan_en_kisa_saniye", 60, "Uyandırma",
         "Bir modun arka plan işlevi en sık bu kadar saniyede bir çalışır (mod daha kısa isterse bu uygulanır).",
         min=10, max=3600)
_tanimla("uyandirma.sessiz_iz", True, "Uyandırma",
         "Sessiz uyandırma (b.uyandir(..., sessiz=True)) bitince asistan bunu bir sonraki mesajında tek satırlık "
         "not olarak görsün (\"[sessiz iş] mod:<ad> ...\"). Talimat ve cevabın kendisi sohbete hiç girmez.")


# ---------------------------------------------------------------- Bildirimler (v0.10.1; pip install -e .[bildirim])
_tanimla("bildirim.etkin", True, "Bildirimler",
         "Telefona/bilgisayara Web Push bildirimi gönder (bildirim açılan cihazlara; panel açıkken çalışır).")
_tanimla("bildirim.cevaplar", True, "Bildirimler", "Asistan'nın panelden yazdıklarına verdiği cevaplar.")
_tanimla("bildirim.hatirlatmalar", True, "Bildirimler", "Hatırlatmalar ve zamanlanmış görev sonuçları.")
_tanimla("bildirim.onaylar", True, "Bildirimler", "Onay bekleyen işlemler (ör. komut çalıştırma).")
_tanimla("bildirim.skiller", True, "Bildirimler", "Asistan bir skill'i oluşturduğunda ya da değiştirdiğinde.")
_tanimla("bildirim.telegram_cevaplari", False, "Bildirimler",
         "Telegram'dan yazdıklarına gelen cevaplar da bildirim olsun (Telegram zaten kendisi bildirir).")
_tanimla("bildirim.onde_iken", "hepsi", "Bildirimler",
         "Panel bir cihazda önde açıkken: hepsi = hiçbir cihaza bildirim gitmez (zaten başındasın); "
         "cihaz = yalnızca o cihaza gitmez, diğerlerine gider.", secenekler=("hepsi", "cihaz"))
_tanimla("bildirim.azami_karakter", 300, "Bildirimler",
         "Bildirimde görünen metnin en fazla uzunluğu (karakter).", min=40, max=1500)
_tanimla("bildirim.vapid_konu", "mailto:asistan@example.org", "Bildirimler",
         "Push servislerine bildirilen iletişim adresi (VAPID 'sub'; mailto: ya da https:). Apple bir bildirimi "
         "reddederse kendi adresinle değiştir. Kişisel bilgi istemiyorsan olduğu gibi bırak.")


# ---------------------------------------------------------------- Panel
_tanimla("panel.adres", "127.0.0.1", "Panel",
         "Panelin dinlediği adres. 127.0.0.1 = yalnızca bu bilgisayar; 0.0.0.0 = ağdaki diğer cihazlar da "
         "(hesap ve şifre zorunlu). İnternetten erişim için adresi değiştirme; tünel kullan ('asistan tunel ac'). "
         "Değişiklik panel yeniden açılınca geçerli.")
_tanimla("panel.port", 8765, "Panel", "Panelin portu. Değişiklik panel yeniden açılınca geçerli.",
         min=1024, max=65535)
_tanimla("panel.telefon_otomatik", True, "Panel",
         "Panel açılırken, kasanın hesabı ve panel şifresi varsa ve Tailscale bağlıysa telefon bağlantısı "
         "kendiliğinden kurulur (yalnızca kendi Tailscale cihazların; internete açılmaz).")
_tanimla("panel.tunel_portu", "443", "Panel",
         "Tailscale tünelinin https portu. Aynı bilgisayarda birden fazla kasa internete açılacaksa her kasaya "
         "farklı port ver: 443 (adres portsuz), 8443, 10000 (adres https://...ts.net:8443). asistan tunel ac ile geçerli olur.",
         secenekler=("443", "8443", "10000"))
_tanimla("panel.gunluk_azami_kb", 2048, "Panel",
         "Sistem/Loglar/asistan.log bu boyutu (KB) geçince döndürülür; 2 eski dosya saklanır.", min=64, max=102400)
_tanimla("panel.oturum_gun", 30, "Panel",
         "Bir cihaz bu kadar gün hiç kullanılmazsa yeniden şifre sorulur.", min=1, max=365)
_tanimla("panel.yalniz_bilet", False, "Panel",
         "Panel şifresi yokken bu bilgisayarda da yalnızca tek kullanımlık biletle açılsın: yönetim panelinden "
         "\"Aç\" ya da terminalde asistan panel ac. Kapalıyken localhost adresi doğrudan açılır.")
_tanimla("panel.yoklama_saniye", 2, "Panel",
         "Başka bir yerden (ör. terminal) yazılan mesajları panele taşımak için arşive bakma aralığı.",
         min=1, max=60)


# ---------------------------------------------------------------- Arayüz (v0.16)
# Sekme düzeni: çubukta görünen sekmeler, sırasıyla, noktalı virgülle. Listede olmayan sekmeler (yeni mod sekmeleri
# dahil) ⋯ menüsünde durur. Panel Ayarlar → Arayüz'deki düzenleyiciyle değiştirilir.
_tanimla("arayuz.masaustu_sekmeleri", "sohbet;gorevler;dosyalar;kisilik;hafiza;islemler;ayarlar", "Arayüz",
         "Bilgisayarda yan menüde görünen sekmeler (sırasıyla, ; ile). Diğerleri ⋯ Diğer menüsünde.")
_tanimla("arayuz.telefon_sekmeleri", "sohbet;gorevler;hafiza;ayarlar", "Arayüz",
         "Telefonda alt çubukta görünen sekmeler (sırasıyla, ; ile; en fazla 5). Diğerleri ⋯ menüsünde.")
_tanimla("arayuz.tasarim", "eski", "Arayüz",
         "Panelin görünümü: eski = alışılmış arayüz, yeni = Paperclip'ten esinlenen arayüz.",
         secenekler=("eski", "yeni"))


# ---------------------------------------------------------------- Telegram (v0.7; bağlama: asistan telegram baglan)
_tanimla("telegram.etkin", True, "Telegram",
         "Telegram botu bağlıysa panel açıkken çalışsın. Değişiklik panel yeniden açılınca geçerli.")
_tanimla("telegram.onay_sorulari", True, "Telegram",
         "Onay isteyen işlemler (ör. komut) Telegram'a da Onayla/Reddet düğmeleriyle gelsin.")
_tanimla("telegram.onay_yalniz_telegramdan", True, "Telegram",
         "Onay soruları Telegram'a yalnızca o anki mesaj Telegram'dan geldiyse gitsin (bilgisayardan, panelden, "
         "zamanlanmış görev ya da uyandırmadan gelenlerde sorulmaz; panel kartı ve bildirim yine çıkar). "
         "Kapalıysa her onay sorusu Telegram'a da gider.")
_tanimla("telegram.duzenleme_saniye", 1.5, "Telegram",
         "Cevap akarken Telegram mesajını güncelleme aralığı (sn). Çok düşük olursa Telegram sınırlar.",
         min=0.5, max=10)
_tanimla("telegram.yoklama_saniye", 25, "Telegram",
         "Yeni Telegram mesajlarını bekleme süresi (uzun yoklama, sn).", min=1, max=50)
_tanimla("telegram.api_adresi", "https://api.telegram.org", "Telegram",
         "Telegram Bot API adresi. Yalnızca kendi Bot API sunucunu kullanıyorsan değiştir. "
         "Değişiklik panel yeniden açılınca geçerli.")


# ---------------------------------------------------------------- Ses (v0.8; kurulum: pip install -e .[ses])
_tanimla("ses.duyma", True, "Ses",
         "Sesli mesajları (Telegram) ve paneldeki mikrofonu yazıya çevir. Çeviri bu bilgisayarda yapılır.")
_tanimla("ses.duyma_motoru", "faster_whisper", "Ses", "Ses tanıma motoru. faster_whisper: bu bilgisayarda. groq: hızlı, ama ses Groq şirketine gider; "
         "anahtar ~/.tavren/groq.key, sorun olursa yerel tanımaya döner.")
_tanimla("ses.duyma_modeli", "small", "Ses",
         "Whisper modeli: büyüdükçe daha doğru ama daha yavaş. İlk kullanımda indirilir "
         "(small ~500 MB, Sistem/Modeller). large-v3-turbo en doğrusu, ekran kartıyla önerilir.",
         secenekler=("tiny", "base", "small", "medium", "large-v3-turbo"))
_tanimla("ses.duyma_cihazi", "cpu", "Ses",
         "Ses tanıma nerede çalışsın: cpu (her yerde çalışır) ya da cuda (NVIDIA ekran kartı, CUDA kütüphaneleri gerekir).",
         secenekler=("cpu", "cuda", "auto"))
_tanimla("ses.ipucu", True, "Ses",
         "Ses tanımaya isim ipuçları ver (v0.15.3): asistanın ve senin adın, ses sözlüğü (Hafıza → Ses sözlüğü) ve "
         "hafızadaki sık geçen adlar. İsimler daha doğru yazılır.")
_tanimla("ses.ipucu_etiketler", True, "Ses",
         "İpuçlarına hafızadaki etiketleri (kişi, yer, proje, konu adları; en çok konuşulandan başlayarak) de ekle.")
_tanimla("ses.ipucu_karakter", 400, "Ses",
         "İpucu listesinin en fazla uzunluğu (karakter). Whisper yalnızca ~224 token kullanır; çok uzunu işe yaramaz.",
         min=50, max=800)
_tanimla("ses.dil", "tr", "Ses", "Konuşma dili (Whisper dil kodu). Boş = kendisi algılasın.")
_tanimla("ses.konusma", True, "Ses",
         "Asistan istenince sesli cevap gönderebilsin (\"bunu sesli gönder\"). Sesi bu bilgisayarda Piper üretir.")
_tanimla("ses.konusma_motoru", "piper", "Ses",
         "Ses üretme motoru. piper: Sesler/ klasöründeki Piper sesi.")
_tanimla("ses.konusma_sesi", "", "Ses",
         "Kullanılacak ses: kasadaki Sesler/ klasöründeki bir .onnx modelinin adı. Boş = ilk bulunan.")
_tanimla("ses.konusma_hizi", 1.0, "Ses", "Konuşma hızı (1 = normal).", min=0.5, max=2.0)
_tanimla("ses.azami_karakter", 1500, "Ses",
         "Tek seferde seslendirilecek en uzun metin (karakter). Uzun metinler hem yavaş hem dinlemesi zor.",
         min=100, max=10000)
_tanimla("ses.arama", True, "Ses",
         "Sesli arama (v0.14): paneldeki 📞 düğmesiyle konuşarak sohbet. Seni sürekli dinler, susunca söylediğini "
         "gönderir, cevabı cümle cümle sesli okur. Arama ayrı bir oturumdur (v0.15): geçmişi hatırlar ama "
         "konuşmalar sohbete yazılmaz ve özetlenmez; asistan önemli bir şeyi kendisi not alır, arama bitince "
         "sohbete kısa bir iz düşer.")
_tanimla("ses.arama_caba", "", "Ses",
         "Sesli aramada modelin düşünme düzeyi (Claude ve Codex): low, medium, high. Düşük = daha hızlı "
         "cevap. Boş = genel düşünme düzeyi geçerli. Yazılı sohbeti etkilemez.")
_tanimla("ses.arama_sessizlik_ms", 700, "Ses",
         "Aramada bu kadar milisaniye susunca sözün bitti sayılır ve gönderilir. Kısa = daha hızlı cevap, "
         "uzun = düşünürken sözün kesilmez.", min=300, max=4000)
_tanimla("ses.arama_hassasiyet", 3.0, "Ses",
         "Aramada konuşmayı ortam gürültüsünden ayırma eşiği (gürültünün kaç katı ses konuşma sayılır). "
         "Gürültülü ortamda büyüt, kısık sesle konuşuyorsan küçült.", min=1.5, max=10.0)
_tanimla("ses.arama_teyit", True, "Ses",
         "Aramada asistan bir şeyi hafızasına kaydetmeden önce sesli onay alsın (\"Cuma doktor, not alayım mı?\"). "
         "Ses tanıma yanlış duyabildiği için açık kalması önerilir.")
_tanimla("ses.arama_gecmis_mesaj", 10, "Ses",
         "Arama başlarken asistanın birebir gördüğü son sohbet mesajı sayısı (özetler ve olgular zaten görünür). "
         "0 = yalnızca hafıza.", min=0, max=50)
_tanimla("ses.arama_dokum_gun", 7, "Ses",
         "Arama dökümü (söylediklerin ve cevaplar) kaç gün saklansın; panelde Hafıza → Aramalar'da görünür, "
         "hafızaya ve aramaya girmez. 0 = hiç saklanmaz.", min=0, max=365)
_tanimla("ses.arama_zaman_asimi_dk", 10, "Ses",
         "Bu kadar dakika konuşulmayan açık arama kendiliğinden kapatılır (tarayıcı kapanırsa iz yine düşsün).",
         min=1, max=240)


_tanimla("panel.oturum_kapatma_gecikme_saniye", 8, "Panel",
         "Asistan oturumu_kapat aracını kullanınca cevabı bittikten kaç saniye sonra oturumlar kapatılsın.",
         min=0, max=60)
_tanimla("panel.oturum_kapatma_azami_saniye", 120, "Panel",
         "oturumu_kapat sonrası cevap bitmese de en geç kaç saniye sonra kapatılsın.", min=5, max=600)


_MOD_ANAHTARI = re.compile(r"mod_[a-z0-9_]+\.[a-z0-9_]+")  # `modlar.*` çekirdek ayarları buna uymaz


def mod_ayarlarini_esitle() -> None:
    """Modların kendi ayarlarını (mod.toml [[ayar]]) şemayla eşitler: "Modlar" sekmesinde `mod_<ad>.<ayar>`.

    Bir kez yapmak yetmez: kasaya eklenen modlar ancak kasa belli olunca (`modlar.kasa_ayarla`) görünür ve panel
    açıkken de eklenip silinebilir. Bu yüzden her `Ayarlar` kurulurken çağrılır."""
    from tavren import modlar
    yeni = {anahtar: Ayar(anahtar, varsayilan, "Modlar", aciklama, **kw)
            for anahtar, varsayilan, aciklama, kw in modlar.ayar_tanimlari()}
    for anahtar in list(SEMA):
        if _MOD_ANAHTARI.fullmatch(anahtar) and anahtar not in yeni:
            SEMA.pop(anahtar, None)
    for anahtar, ayar in yeni.items():
        if SEMA.get(anahtar) != ayar:
            SEMA[anahtar] = ayar


mod_ayarlarini_esitle()  # uygulamayla gelen modlarınkiler: Ayarlar kurmadan SEMA'ya bakanlar için


class Ayarlar:
    """Şema + kasadaki değişiklikler. Kasa yoksa sadece varsayılanlar."""

    DOSYA_ADI = "ayarlar.toml"

    def __init__(self, kasa: "Kasa | None" = None):
        self.kasa = kasa
        mod_ayarlarini_esitle()
        self._degisenler: dict[str, Deger] = self._oku()

    # --- okuma ---
    def al(self, anahtar: str) -> Any:
        if anahtar not in SEMA:
            raise AyarHatasi(f"Bilinmeyen ayar: {anahtar}")
        kilitli = self.kilitliler()
        if anahtar in kilitli:  # kasadaki kisitlama.toml (misafir modu) zorluyor
            return kilitli[anahtar]
        ayar = SEMA[anahtar]
        deger = self._degisenler.get(anahtar, ayar.varsayilan)
        if _MOD_ANAHTARI.fullmatch(anahtar):  # kayıtlı değer modun eski sürümünden kalmış olabilir
            try:
                return ayar.dogrula(deger)
            except AyarHatasi as e:
                log.warning("Kayıtlı mod ayarı geçersiz, varsayılan kullanılıyor: %s", e)
                return ayar.varsayilan
        return deger

    def kilitliler(self) -> dict[str, Any]:
        """Kısıtlı modun zorladığı ayarlar (cekirdek/kisitlama.py)."""
        from tavren.cekirdek import kisitlama
        return kisitlama.yukle(self.kasa.kok if self.kasa else None).kilitli_ayarlar()

    def degisenler(self) -> dict[str, Deger]:
        return {a: d for a, d in self._degisenler.items() if a in SEMA}

    # --- yazma ---
    def ayarla(self, anahtar: str, deger: Any) -> None:
        if anahtar not in SEMA:
            raise AyarHatasi(f"Bilinmeyen ayar: {anahtar}")
        if anahtar in self.kilitliler():
            raise AyarHatasi(f"{anahtar} kısıtlı modda kilitli (kasadaki kisitlama.toml). Değiştirmek için o dosyayı düzenle.")
        deger = SEMA[anahtar].dogrula(deger)
        if deger == SEMA[anahtar].varsayilan:
            self._degisenler.pop(anahtar, None)  # varsayılana eşitse saklamaya gerek yok
        else:
            self._degisenler[anahtar] = deger
        self._yaz()

    def sifirla(self, anahtar: str | None = None, sekme: str | None = None) -> list[str]:
        """Tek ayarı, bir sekmeyi ya da (ikisi de None ise) hepsini varsayılana döndürür."""
        if anahtar is not None and anahtar not in SEMA:
            raise AyarHatasi(f"Bilinmeyen ayar: {anahtar}")
        silinecek = [
            a for a in self._degisenler
            if (anahtar is None or a == anahtar) and (sekme is None or (a in SEMA and SEMA[a].sekme == sekme))
        ]
        for a in silinecek:
            del self._degisenler[a]
        self._yaz()
        return silinecek

    # --- dosya ---
    def _dosya(self):
        return None if self.kasa is None else self.kasa.ayarlar / self.DOSYA_ADI

    def _oku(self) -> dict[str, Deger]:
        dosya = self._dosya()
        if dosya is None or not dosya.is_file():
            return {}
        try:
            ham = tomllib.loads(dosya.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as e:
            raise AyarHatasi(f"{dosya} bozuk: {e}") from e
        sonuc: dict[str, Deger] = {}
        for bolum, icerik in ham.items():
            if not isinstance(icerik, dict):
                log.warning("Ayar dosyasında beklenmeyen satır yok sayıldı: %s", bolum)
                continue
            for ad, deger in icerik.items():
                anahtar = f"{bolum}.{ad}"
                # Mod değerleri olduğu gibi tutulur (denetim `al`da): mod o an görünmüyorsa bir sonraki yazmada
                # kaybolmasın, sınırı değişen mod da açılışı engellemesin.
                if _MOD_ANAHTARI.fullmatch(anahtar) and isinstance(deger, Deger):
                    sonuc[anahtar] = deger
                    continue
                if anahtar not in SEMA:
                    # Yeni Asistan bir ayarı kaldırmış olabilir: açılışı engelleme.
                    log.warning("Bilinmeyen ayar yok sayıldı: %s", anahtar)
                    continue
                sonuc[anahtar] = SEMA[anahtar].dogrula(deger)
        return sonuc

    def _yaz(self) -> None:
        dosya = self._dosya()
        if dosya is None:
            return
        if not self._degisenler:
            dosya.unlink(missing_ok=True)
            return
        bolumler: dict[str, list[str]] = {}
        for anahtar in sorted(self._degisenler):
            bolum, ad = anahtar.split(".")
            bolumler.setdefault(bolum, []).append(f"{ad} = {_toml_deger(self._degisenler[anahtar])}")
        metin = "# Yalnızca varsayılandan farklı ayarlar. Satırı silmek = varsayılana dönmek.\n"
        for bolum, satirlar in bolumler.items():
            metin += f"\n[{bolum}]\n" + "\n".join(satirlar) + "\n"
        dosya.write_text(metin, encoding="utf-8")


def _toml_deger(deger: Deger) -> str:
    if isinstance(deger, bool):
        return "true" if deger else "false"
    if isinstance(deger, (int, float)):
        return repr(deger)
    return json.dumps(deger, ensure_ascii=False)
