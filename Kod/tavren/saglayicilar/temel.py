"""Modelden bağımsız sözleşme. Çekirdek YALNIZCA bu dosyadaki tipleri bilir.

Sözleşme bilinçli olarak **durumsuz** (stateless): orkestratör her çağrıda modelin görmesi
gereken bağlamın tamamını (sistem + mesajlar) verir. Durumlu bir sağlayıcı (ör. kalıcı Claude
süreci) bunu kendi içinde optimize eder: zaten bildiği kısmı tekrar göndermez. Böylece
orkestratör hangi modelle konuştuğunu bilmek zorunda kalmaz.

Yeni sağlayıcı eklemek: `Saglayici`dan türet, `sohbet` yaz, `@kaydet("ad")` ile kaydet.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar, Literal

if TYPE_CHECKING:
    from tavren.cekirdek.ayarlar import Ayarlar
    from tavren.cekirdek.kasa import Kasa

Rol = Literal["kullanici", "asistan"]


@dataclass(frozen=True)
class Mesaj:
    rol: Rol
    icerik: str
    # İleride: görsel/araç parçaları için `parcalar` alanı eklenecek (geriye uyumlu).


@dataclass(frozen=True)
class SohbetIstegi:
    sistem: str
    mesajlar: tuple[Mesaj, ...]  # son eleman yanıtlanacak kullanıcı mesajı
    azami_cikti: int | None = None
    # True: önceki hiçbir konuşmayla ilgisi olmayan tek seferlik iş (özetleme vb.). Durumlu
    # sağlayıcı, istekte olmayan bir geçmişi bildiği bir oturumda bunu çalıştırmamalı.
    bagimsiz: bool = False
    # Modelin kullanabileceği Asistan araçlarının adları (tavren/araclar). Yalnızca `yetenekler.arac`
    # olan sağlayıcılara verilir.
    araclar: tuple[str, ...] = ()
    # `araclar` içindeki YERLEŞİK araçlardan (ör. web_ara) kullanıcı onayı isteyenler. Asistan'nın kendi
    # araçları onayı kendileri ister; bu yalnızca sağlayıcının kendi araçları içindir.
    onayli_araclar: tuple[str, ...] = ()
    # Araçları çalıştıran sürece verilecek ortam değişkenleri (ör. onay köprüsü). Sağlayıcı için opak.
    arac_ortami: tuple[tuple[str, str], ...] = ()
    # Durum tutan sağlayıcı (kalıcı süreç) bağlamı bu istekte daraltsın: taze başlayıp yalnızca `mesajlar`ı
    # bilsin. Orkestratör bağlam eşiği aşılınca ister (v0.10.3). Durumsuz sağlayıcı yok sayar.
    taze: bool = False


@dataclass(frozen=True)
class Kullanim:
    girdi: int = 0               # önbelleğe girmeyen yeni girdi
    cikti: int = 0
    onbellek_okuma: int = 0      # önbellekten okunan girdi (ucuz)
    onbellek_yazma: int = 0      # bu istekte önbelleğe yazılan girdi
    dusunme: int = 0             # çıktının düşünme kısmı (çıktıya dahil)

    @property
    def baglam(self) -> int:
        """Bu istekten sonra bağlam penceresinde duran toplam token (yaklaşık). Tek bir model çağrısı için
        anlamlı; birden çok adımlı bir turun toplamında değil (bkz. Bitti.adimlar)."""
        return self.girdi + self.onbellek_okuma + self.onbellek_yazma + self.cikti

    @property
    def toplam_girdi(self) -> int:
        return self.girdi + self.onbellek_okuma + self.onbellek_yazma


@dataclass(frozen=True)
class Adim:
    """Bir turun içindeki tek model çağrısı (araç kullanan turda birden çok olur). `araclar`: bu çağrının
    sonunda istediği araçlar; bir sonraki adımın girdisi o araçların sonuçlarını da içerir."""
    kullanim: Kullanim
    araclar: tuple[str, ...] = ()


# --- akış olayları ---
@dataclass(frozen=True)
class MetinParcasi:
    metin: str


@dataclass(frozen=True)
class Bitti:
    metin: str  # cevabın tamamı
    model: str  # cevabı gerçekten üreten model ("claude_cli:claude-sonnet-5-5" gibi)
    kullanim: Kullanim = field(default_factory=Kullanim)  # turun toplamı (tüm adımlar)
    durdurma: str = "bitti"  # bitti / uzunluk / diger
    adimlar: tuple[Adim, ...] = ()       # sağlayıcı biliyorsa adım adım döküm
    maliyet_usd: float | None = None     # sağlayıcının bildirdiği liste fiyatı karşılığı (abonelikte ödenmez)


@dataclass(frozen=True)
class AracCagrisi:
    """Bilgi olayı: model bir araç çağırıyor (arayüz "hafızaya bakıyor..." gösterebilir)."""
    ad: str
    hedef: str = ""  # neyi okuduğu/aradığı (kısa; yalnızca arayüz notu için)


Olay = MetinParcasi | AracCagrisi | Bitti


# --- hatalar ---
class SaglayiciHatasi(Exception):
    """Genel hata. `yeniden_denenebilir` ise orkestratör yedek modele geçebilir."""

    yeniden_denenebilir: bool = True


class LimitHatasi(SaglayiciHatasi):
    """Abonelik/kota limiti doldu."""


class YapilandirmaHatasi(SaglayiciHatasi):
    """Ayar yanlış (komut yok, adres yok...). Yedeğe geçmek anlamsız değil ama kullanıcı düzeltmeli."""


@dataclass(frozen=True)
class Yetenekler:
    akis: bool = True       # kelime kelime akış
    arac: bool = False      # araç çağırma (v0.3+)
    yerlesik_araclar: frozenset[str] = frozenset()  # kendi içinde çalıştırdığı Asistan araçları (ör. web_ara)
    gorsel: bool = False    # görsel girdi
    durumlu: bool = False   # kendi içinde oturum tutuyor


@dataclass(frozen=True)
class Katalog:
    """Ayarlar'daki model seçicinin bir bağlantı için gösterdikleri."""
    hazir: bool
    durum: str                                   # hazır değilse ne yapılacağı; hazırsa kısa not ("" olabilir)
    modeller: tuple[tuple[str, str], ...] = ()   # (model adı, görünen ad); ilki önerilen


class Saglayici(ABC):
    ad: ClassVar[str] = ""
    etiket: ClassVar[str] = ""      # listede görünen ad (boşsa `ad`)
    aciklama: ClassVar[str] = ""    # yeni kullanıcı için tek cümle: bu bağlantı ne, ne ister
    yetenekler: ClassVar[Yetenekler] = Yetenekler()

    @classmethod
    @abstractmethod
    def ayarlardan(cls, model: str, ayarlar: "Ayarlar", kasa: "Kasa | None") -> "Saglayici":
        """`"ad:model"` tanımındaki model + Asistan ayarlarından örnek oluşturur."""

    @classmethod
    def katalog(cls, ayarlar: "Ayarlar") -> Katalog:
        """Bu bağlantı kullanıma hazır mı ve hangi modeller seçilebilir. Bloklayabilir (ağ): panel ayrı iş
        parçacığında çağırır. Model çağrısı yapmaz."""
        return Katalog(True, "")

    @classmethod
    def uyarilar(cls, ayarlar: "Ayarlar", yerler: tuple[str, ...]) -> tuple[str, ...]:
        """Bu sağlayıcı seçiliyken kullanıcının bilmesi gerekenler (gizlilik, eksik yetenek). `yerler`: onu seçen
        ayarların anahtarları. Örnek oluşturulmadan sorulur: anahtar eksik olsa da uyarı görünür."""
        return ()

    async def baslat(self, istek: "SohbetIstegi | None" = None) -> None:
        """İsteğe bağlı ön ısıtma. `istek`: bir sonraki istekte gelmesi beklenen bağlam; `mesajlar`
        son kullanıcı mesajı HARİÇ geçmiştir. Durumlu sağlayıcılar bununla hazırlanır; diğerleri yok sayar."""

    async def kapat(self) -> None:
        """Kaynakları bırak. Tekrar çağrılabilir olmalı."""

    @abstractmethod
    def sohbet(self, istek: SohbetIstegi) -> AsyncIterator[Olay]:
        """Cevabı akış olarak üretir; son olay her zaman `Bitti`dir. Hata -> SaglayiciHatasi."""

    def durum(self) -> dict[str, Any]:
        """Panel/CLI için okunabilir durum bilgisi."""
        return {}
