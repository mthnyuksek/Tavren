"""Orkestratör: tek sonsuz sohbetin döngüsü.

Kullanıcı mesajı -> arşiv + bölüm -> bağlam kur -> sağlayıcı -> akış -> cevabı arşivle.
Hangi modelle konuştuğunu bilmez; yalnızca `Saglayici` sözleşmesini kullanır.

Bağlam: kişilik + hafıza (olgular, uzun özet, bölüm özetleri) sistem promptunda, son mesajlar
token bütçesi kadar birebir (kullanıcı mesajları zaman damgalı). Kapanan bölümler arka planda
özetlenir ve etiketlenir (`hafiza/`). Araç destekleyen modele hafıza araçları verilir (v0.3).

Skill'ler (v0.10): sistem promptunda skill listesinin bir anlık görüntüsü durur ve yalnızca
sistem promptunun geri kalanı zaten değişirken (hafıza güncellendi, ayar değişti, program açıldı)
tazelenir. Arada eklenen/değişen skill'ler bir sonraki kullanıcı mesajının arşivdeki `ek.skiller`ine
fark olarak yazılır ve modele o mesajın sonunda not olarak gider. Not arşivden türetildiği için her
seferinde aynı metin: kalıcı Claude süreci skill yüzünden yeniden başlamaz.

Önbellek (v0.10.3): hafıza kısmı da donmuş bir görüntüdür. Arka plan işi bitince hemen değil,
sohbet soğuyunca (`hafiza.tazeleme_bekleme_dk`; önbellek o arada zaten düşer) ya da bağlam
`hafiza.baglam_esigi`ni geçince tazelenir. Eşik geçilince sağlayıcıdan taze başlaması da istenir
(`SohbetIstegi.taze`): bağlam ~ham bütçe ile eşik arasında gidip gelir. Ölçüm: sıcakken yapılan her hafıza
güncellemesi tüm konuşmayı yeniden önbelleğe yazdırıyordu.

Sesli arama (v0.15): ayrı oturum. Arama kendi Claude sürecinde (rol "arama") konuşur; sistem promptu
ana sohbetinkiyle aynı katmanlar (taze hafıza) + arama notu, başta son birkaç sohbet mesajı. Arama mesajları
arşive girmez (bölümlenmez, özetlenmez); asistan hatırlanacak şeyi `hafizaya_kaydet` ile kendisi kaydeder.
Arama bitince sohbete tek bir iz mesajı düşer (süre + kaydedilen notlar), süreç kapanır.

Yan oturum (v0.29): modun ana sohbetten ayrı bir konuşması (ör. masa oyunu). Her istek durumsuz ve araçsız:
kişilik + donmuş hafıza görüntüsü + son birkaç sohbet mesajı + modun notu sistem promptunda (önbellekten okunur),
istek tek kullanıcı mesajı. Arşive hiçbir şey yazılmaz; mod isterse ana sohbetteki sonraki mesaja tek satır not düşer.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import inspect
import shutil
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from importlib import resources

from tavren.araclar import kayit as arac_kaydi
from tavren.araclar import islem_gunlugu
from tavren import modlar
from tavren.cekirdek import kisilik, kisitlama, skiller, tokenler, yetenekler
from tavren.cekirdek.onay import OnayYoneticisi
from tavren.cekirdek.ayarlar import Ayarlar
from tavren.cekirdek.kasa import Kasa
from tavren.depolama import veritabani
from tavren.hafiza.arama import Arama, yerel_zaman
from tavren.hafiza.aramalar import Aramalar
from tavren.araclar.hafiza_araclari import ORTAM_KANAL
from tavren.hafiza.arsiv import Arsiv, Saat, simdi_utc, zaman_metni
from tavren.hafiza.baglam import hafiza_durumu, hafiza_metni
from tavren.hafiza.bolumler import Bolumler
from tavren.hafiza.etiketler import Etiketler
from tavren.hafiza.olgular import Olgular
from tavren.hafiza.bakim import Bakim, BakimHatasi, BakimKaydi
from tavren.hafiza.sikistirma import Sikistirici
from tavren.saglayicilar import kayit
from tavren.ses import SesDosyasi, konusma
from tavren.saglayicilar.temel import (
    AracCagrisi,
    Bitti,
    Mesaj,
    MetinParcasi,
    Olay,
    Saglayici,
    SaglayiciHatasi,
    SohbetIstegi,
)

log = logging.getLogger(__name__)

SaglayiciUretici = Callable[[str, Ayarlar, Kasa | None], Saglayici]
SesHedefi = Callable[[SesDosyasi], "Awaitable[None] | None"]  # sesi o anki kanala ileten (panel/Telegram)


@dataclass(frozen=True)
class YedegeGecildi:
    """Akışta bilgi olayı: ana model hata verdi, yedek kullanılıyor."""
    sebep: str
    yedek: str


@dataclass
class AramaOturumu:
    """Süren bir sesli arama (yalnızca bellekte; döküm `aramalar` tablosunda)."""
    kimlik: str
    no: int                         # aramalar.id
    baslangic: datetime
    sistem: str
    tohum: tuple[Mesaj, ...]        # arama başlarken son sohbet mesajları
    mesajlar: list[Mesaj] = field(default_factory=list)
    son: datetime | None = None     # son söz (zaman aşımı için)


# Mesajın geldiği yer modele bu etiketle söylenir; cli/panel (bilgisayar başı) etiketsizdir.
# "zamanlayici": kullanıcı değil, Asistan'nın kendi kurduğu görevin zamanı geldi (v0.9).
# "uyandirma": bir mod ya da yerel script asistanı uyandırdı (v0.19); etikette kaynağı da yazar.
KANAL_ETIKETI = {"telegram": "Telegram", "zamanlayici": "zamanlanmış görev", "arama": "sesli arama",
                 "uyandirma": "uyandırma"}
GOREV_KANALLARI = ("zamanlayici", "uyandirma")  # kullanıcı yazmadı; cevap teslim edilir (telegram_atla anlamlı)


def ek_notu(dosyalar: list[dict]) -> str:
    """Sohbete eklenen dosyaların modele giden referansı (v0.13.2). İçerik gönderilmez: asistan gerekirse okur.
    Arşivdeki `ek.dosyalar`dan türetilir; her seferinde aynı metin (Claude süreci yeniden başlamaz)."""
    satirlar = []
    for d in dosyalar:
        boyut = int(d.get("boyut") or 0)
        satirlar.append(f"- `{d.get('yol')}` ({boyut / 1024:.0f} KB)" if boyut >= 1024 else f"- `{d.get('yol')}` ({boyut} bayt)")
    return ("[Kullanıcı bu mesaja dosya ekledi; içeriği sana gönderilmedi. Gerekiyorsa dosya araçlarıyla oku "
            "(PDF ise pdf, Word ise word, Excel ise excel araçları, görsel ise gorsel_oku), gerekmiyorsa okuma.]\n" + "\n".join(satirlar))


def sessiz_not_metni(notlar: list[str]) -> str:
    """Arada (kullanıcıya görünmeden) bitmiş sessiz işlerin modele giden izi (v0.20); arşivdeki ekten türetilir."""
    return "[Program notu: bu mesajdan önce arka planda yaptığın sessiz işler]\n" + "\n".join(f"- {n}" for n in notlar)


def program_notu_metni(notlar: list[str]) -> str:
    """Arada, ana sohbetin dışında olan şeylerin (ör. biten masa oyunu) modele giden izi (v0.29)."""
    return ("[Program notu: bu mesajdan önce sohbetin dışında olanlar; kullanıcının yazdığı bir şey değil]\n"
            + "\n".join(f"- {n}" for n in notlar))


def _not(ad: str) -> str:
    return resources.files("tavren.varsayilanlar").joinpath(ad).read_text("utf-8").strip()


class Orkestrator:
    def __init__(self, kasa: Kasa, ayarlar: Ayarlar | None = None,
                 saglayici_uret: SaglayiciUretici = kayit.olustur, saat: Saat = simdi_utc):
        self.kasa = kasa
        modlar.kasa_ayarla(kasa.kok)  # asistanın yazdığı modlar bu kasanın Sistem/Modlar/ klasöründen
        self.ayarlar = ayarlar or Ayarlar(kasa)
        self._uret = saglayici_uret
        self.saat = saat
        self._db = veritabani.ac(kasa.veritabani_yolu)
        self.arsiv = Arsiv(self._db, saat)
        self.olgular = Olgular(self._db)
        self.etiketler = Etiketler(self._db)
        self.aramalar = Aramalar(self._db)
        self._arama: AramaOturumu | None = None
        # (rol, tanım) başına bir örnek: hafıza işleri sohbet sürecine asla karışmaz.
        self._saglayicilar: dict[tuple[str, str], Saglayici] = {}
        self._is_gorevi: asyncio.Task | None = None
        self.son_is_hatasi: str | None = None
        # Onay isteyen işlemler (komut, onaylı web...) arayüze buradan sorulur.
        self.onay = OnayYoneticisi(lambda: self.ayarlar.al("araclar.onay_zaman_asimi"))
        # sesli_gonder aracı köprüden buraya gelir; ses o anki mesajın kanalına gider (v0.8).
        self.onay.isleyiciler["ses"] = self._ses_istegi
        # telegram_atla aracı: zamanlanmış görevin bu seferki sonucu Telegram'a gitmesin (v0.10.1).
        self.onay.isleyiciler["teslim"] = self._teslim_istegi
        self._tur_kanal: str | None = None
        self.tur_teslim: dict[str, bool] = {}
        self._ses_hedefi: SesHedefi | None = None
        self._tur_sesleri: list[str] = []
        # Skill anlık görüntüsü (sistem promptundaki liste) ve modelin bildiği liste (görüntü + mesaj notları).
        self._skill_gorunum: dict[str, str] | None = None
        self._skill_bilinen: dict[str, str] = {}
        self._son_taban: str | None = None
        # Hafıza görüntüsü (sistem promptundaki hafıza metni) ve tazeleme koşulları (v0.10.3).
        self._hafiza_gorunum: str | None = None
        self._son_tur: datetime | None = None      # son tamamlanan sohbet turu
        self._pencere_doldu = False                # son turun bağlamı eşiği geçti: tazele + taze süreç
        self._taban_baglam = 0                     # süreç yeni başladığında ölçülen bağlam (v0.13.2)
        self._son_istek_sistemi: str | None = None
        self._yeni_surec = True                    # bu tur sağlayıcı büyük olasılıkla taze süreçle başlıyor
        # v0.20 sessiz işler: bitenlerin tek satırlık izi, bir sonraki kullanıcı mesajının ekiyle modele gider
        # (arşive ayrı mesaj yazılmaz: ana sohbet süreci yeniden başlamasın).
        self._sessiz_notlar: list[str] = []
        # v0.29 yan oturum (masa oyunu vb.): tek seferde bir istek; hafıza görüntüsü sohbet değişene ya da soğuyana
        # kadar aynı kalır (sistem promptu önbellekten okunsun). Program notları sessiz iş izi gibi sonraki mesajla gider.
        self._yan_kilit = asyncio.Lock()
        self._yan_gorunum: tuple[tuple, str] | None = None
        self._yan_son: datetime | None = None
        self._program_notlari: list[str] = []
        self._hafizayi_kur()

    def _hafizayi_kur(self) -> None:
        """Ayarlara bağlı hafıza nesneleri (ayarlar yeniden okununca yeniden kurulur)."""
        k = kisilik.yukle(self.kasa)
        self._kullanici_adi = kisilik.kullanici_adi(k)
        self._asistan_adi = k["ad"]
        self.bolumler = Bolumler(self._db, self.ayarlar)
        self.arama = Arama(self._db, self.bolumler, self.etiketler, self.arsiv)
        self.sikistirici = Sikistirici(
            self.arsiv, self.bolumler, self.olgular, self.etiketler, self.ayarlar,
            lambda: self._saglayici(self.hafiza_tanimi, "hafiza"),
            k["ad"], self._kullanici_adi, self.saat,
        )
        self.bakim = Bakim(self._db, self.olgular, self.ayarlar, self.kasa.yedekler, self.kasa.veritabani_yolu,
                           self.saat, self.sikistirici._cagir, self.sikistirici._kisiler)

    # --- sağlayıcılar ---
    def _saglayici(self, tanim: str, rol: str = "sohbet") -> Saglayici:
        if (rol, tanim) not in self._saglayicilar:
            saglayici = self._uret(tanim, self.ayarlar, self.kasa)
            if rol == "arama" and hasattr(saglayici, "caba"):
                caba = self.ayarlar.al("ses.arama_caba").strip().lower()
                if caba in ("low", "medium", "high", "xhigh", "max"):  # boşsa genel claude_cli.caba kalır
                    saglayici.caba = caba
            self._saglayicilar[(rol, tanim)] = saglayici
        return self._saglayicilar[(rol, tanim)]

    @property
    def sohbet_tanimi(self) -> str:
        return self.ayarlar.al("modeller.sohbet")

    @property
    def hafiza_tanimi(self) -> str:
        """Hafıza işlerinin modeli. Kullanıcı ayara dokunmadıysa ve varsayılanın istediği Claude Code bu
        bilgisayarda yoksa sohbet modeli kullanılır; yoksa özetleme arka planda sessizce hep başarısız olurdu."""
        tanim = self.ayarlar.al("modeller.hafiza")
        if ("modeller.hafiza" not in self.ayarlar.degisenler() and tanim.startswith("claude_cli:")
                and shutil.which(self.ayarlar.al("claude_cli.komut")) is None):
            return self.sohbet_tanimi
        return tanim

    def sohbet_saglayicisi(self) -> Saglayici:
        return self._saglayici(self.sohbet_tanimi)

    # --- bağlam ---
    @modlar.goruntu()
    def araclar(self, saglayici: Saglayici) -> tuple[str, ...]:
        """Bu sağlayıcıya verilecek Asistan araçları: kapalı olanlar ve sağlayıcının çalıştıramadığı
        yerleşikler hariç. İzin denetimi ayrıca araç çalışırken yapılır."""
        if not saglayici.yetenekler.arac:
            return ()
        adlar = []
        for t in arac_kaydi.tumu():
            if t.grup == "ic" or (t.grup == "hafiza" and not self.ayarlar.al("araclar.hafiza")):
                continue
            if t.grup == "skill" and not self.ayarlar.al("skiller.etkin"):
                continue
            if t.yerlesik and t.ad not in saglayici.yetenekler.yerlesik_araclar:
                continue
            if t.grup == "ses" and konusma.eksik(self.kasa, self.ayarlar) is not None:
                continue
            if t.mod and not modlar.kullanilabilir_mi(self.ayarlar, t.mod):
                continue
            if arac_kaydi.izin_seviyesi(t, self.ayarlar) == "kapali":
                continue
            adlar.append(t.ad)
        return tuple(adlar)

    @modlar.goruntu()
    def onay_isteyenler(self, araclar: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(a for a in araclar if (t := arac_kaydi.bul(a)) and arac_kaydi.izin_seviyesi(t, self.ayarlar) == "onay")

    @modlar.goruntu()
    def _istek(self, saglayici: Saglayici, gecmis: tuple[Mesaj, ...]) -> SohbetIstegi:
        araclar = self.araclar(saglayici)
        onayli = self.onay_isteyenler(araclar)
        sistem = self.sistem(araclar, onayli)
        # Taze süreç ya da değişen sistem promptu = sağlayıcı yeniden başlar; o turun ilk adımı tabanı verir.
        # (Ön ısıtma da süreci başlatır: işaret ilk tur bitene kadar kalır.)
        self._yeni_surec = self._yeni_surec or self._pencere_doldu or sistem != self._son_istek_sistemi
        self._son_istek_sistemi = sistem
        return SohbetIstegi(
            sistem=sistem, mesajlar=gecmis, araclar=araclar,
            onayli_araclar=tuple(a for a in onayli if arac_kaydi.bul(a).yerlesik),
            arac_ortami=tuple(sorted(self.onay.ortam.items())),
            taze=self._pencere_doldu,
        )

    @modlar.goruntu()
    def sistem(self, araclar: tuple[str, ...] = (), onayli: tuple[str, ...] = ()) -> str:
        """Kişilik + hafıza katmanları + yetenekler + (varsa) zaman ve araç notları."""
        return self._sistem_metni(araclar, onayli, self._hafiza_goruntusu())

    @modlar.goruntu()
    def _sistem_metni(self, araclar: tuple[str, ...], onayli: tuple[str, ...], hafiza: str, arama: bool = False,
                      sessiz: bool = False) -> str:
        """`arama`: sesli arama oturumunun promptu (v0.15): skill listesi donmuş görüntüden değil diskten,
        sonuna arama notu. `sessiz`: sessiz iş oturumu (v0.20), aynı şekilde + sessiz iş notu.
        Ana sohbetin görüntülerine dokunmaz."""
        parcalar = [kisilik.sistem_promptu(self.kasa).rstrip()]
        if hafiza:
            parcalar.append(hafiza)
        if self.ayarlar.al("hafiza.zaman_damgasi"):
            parcalar.append(_not("baglam_zaman.md"))
        parcalar.append(_not("baglam_kanal.md"))
        if set(araclar) & set(arac_kaydi.gruptakiler("hafiza")):
            parcalar.append(_not("baglam_araclar.md"))
        if araclar:  # v0.18.1: çok adımlı cevaplar girdinin çoğunu harcıyor (her adım bağlamı yeniden gönderir)
            dosya = (" Var olan dosyaya eklerken dosya_yaz `ekle`/`baslik` (birkaç başlık: `ekler`) kullan, tamamını "
                     "yeniden yazma; eski hâl kendiliğinden yedeklenir, ayrıca kopyalama."
                     if "dosya_yaz" in araclar else "")
            parcalar.append(_not("baglam_adimlar.md").replace("{dosya}", dosya))
        parcalar.append(yetenekler.metin(araclar, self._kullanici_adi, onayli, self.ayarlar))
        if (kisit := kisitlama.yukle(self.kasa.kok)).etkin:
            kapali = [ad for ad, acik in (("komut çalıştırma", kisit.komut), ("kasa dışından dosya okuma", kisit.dis_okuma),
                                          ("Asistan_Alani dışına yazma", kisit.dis_yazma), ("Alan/ klasörünü okuma", kisit.alan_okuma),
                                          ("kendine yeni mod yazma", kisit.komut and kisit.mod_yaz))
                      if not acik]
            if kapali:
                parcalar.append("## Kısıtlı mod\nBu kurulum kısıtlı modda: " + ", ".join(kapali) + " yetkilerin kapalı. "
                                "Bunlar istenirse bu kurulumda kapalı olduğunu söyle; ayarlardan açılamaz.")
        if arama:
            teyit = ("Kaydetmeden önce ne kaydedeceğini tek cümleyle söyleyip onay al (\"Cuma doktor randevun, not alayım mı?\"); "
                     "evet derse kaydet." if self.ayarlar.al("ses.arama_teyit")
                     else "Önemli olduğundan eminsen sormadan kaydedebilirsin; kaydettiğini kısaca söyle.")
            parcalar.append(_not("baglam_arama.md").replace("{kullanici_adi}", self._kullanici_adi).replace("{teyit}", teyit))
        if sessiz:
            parcalar.append(_not("baglam_sessiz.md").replace("{kullanici_adi}", self._kullanici_adi))
        if self._skiller_acik(araclar):
            dizin = skiller.dizin(self.kasa) if arama or sessiz else self._skill_goruntusu("\n\n".join(parcalar))
            parcalar.append(skiller.sistem_bolumu(dizin))
        return "\n\n".join(parcalar) + "\n"

    # --- önbellek dostu hafıza (v0.10.3) ---
    def _hafiza_goruntusu(self) -> str:
        """Sistem promptundaki hafıza metni. Yalnızca ilk kez, sohbet soğuduysa ya da bağlam eşiği geçildiyse
        veritabanından yeniden üretilir; aksi hâlde aynı metin döner (Claude süreci ve önbellek bozulmasın)."""
        bekleme = self.ayarlar.al("hafiza.tazeleme_bekleme_dk")
        soguk = (self._son_tur is None or bekleme == 0
                 or (self.saat() - self._son_tur).total_seconds() > bekleme * 60)
        if self._hafiza_gorunum is None or soguk or self._pencere_doldu:
            self._hafiza_gorunum = hafiza_metni(self.bolumler, self.olgular, self.ayarlar, self._kullanici_adi,
                                                self.etiketler, self.saat())
        return self._hafiza_gorunum

    def hafiza_durumu(self) -> dict:
        """Prompta giren olgu/özet sayısı ve tahmini token (v0.18). Veritabanının şu anki hâline göre: sohbet
        sıcakken donuk görüntü bundan farklı olabilir (`gorunum_token` o an prompttaki gerçek metin)."""
        d = hafiza_durumu(self.bolumler, self.olgular, self.ayarlar, self._kullanici_adi, self.etiketler, self.saat())
        if self._hafiza_gorunum is not None:
            from tavren.hafiza.arsiv import tahmini_token
            d["gorunum_token"] = tahmini_token(self._hafiza_gorunum)
        return d

    def _tur_bitti(self, olay: Bitti) -> None:
        """Soğuma ölçüsü ve bağlam eşiği: son model çağrısının gördüğü bağlam (toplam değil)."""
        self._son_tur = self.saat()
        son = olay.adimlar[-1].kullanim if olay.adimlar else olay.kullanim
        if self._yeni_surec:
            ilk = olay.adimlar[0].kullanim if olay.adimlar else olay.kullanim
            self._taban_baglam = ilk.baglam
            self._yeni_surec = False
        esik = self.baglam_esigi()
        self._pencere_doldu = son.baglam > esik
        if self._pencere_doldu:
            log.info("Bağlam %d token (eşik %d, taban %d): sonraki mesajda hafıza tazelenip sohbet daraltılacak.",
                     son.baglam, esik, self._taban_baglam)

    def baglam_esigi(self) -> int:
        """Etkin eşik: ayardaki mutlak eşik ile taban + pay'ın büyüğü. Sabit kısım (sistem promptu + araçlar +
        tohum) ayardaki eşiği tek başına aşarsa eşik onun üstüne kayar; yoksa her mesajda yeniden başlar."""
        return max(self.ayarlar.al("hafiza.baglam_esigi"), self._taban_baglam + self.ayarlar.al("hafiza.baglam_payi"))

    # --- skiller (v0.10) ---
    def _skiller_acik(self, araclar: tuple[str, ...]) -> bool:
        return bool(self.ayarlar.al("skiller.etkin")) and "skill_oku" in araclar

    def _skill_goruntusu(self, taban: str) -> dict[str, str]:
        """Sistem promptundaki skill listesi. Yalnızca promptun geri kalanı değiştiyse (süreç zaten yeniden
        başlayacak) ya da ilk kez kuruluyorsa diskten tazelenir."""
        if self._skill_gorunum is None or taban != self._son_taban:
            self._skill_gorunum = skiller.dizin(self.kasa)
            self._skill_bilinen = dict(self._skill_gorunum)
        self._son_taban = taban
        return self._skill_gorunum

    def _skill_notu(self) -> dict | None:
        """Modelin bildiği listeden bu yana diskte değişen skill'ler (yeni kullanıcı mesajına eklenecek)."""
        if self._skill_gorunum is None or not self.ayarlar.al("skiller.etkin"):
            return None  # görüntü henüz kurulmadı: ilk sistem promptu zaten güncel listeyi alacak
        f = skiller.fark(self._skill_bilinen, skiller.dizin(self.kasa))
        if f:
            self._skill_bilinen = skiller.uygula(self._skill_bilinen, f)
        return f

    def _gecmis(self, adet: int | None = None) -> tuple[Mesaj, ...]:
        """`adet`: token bütçesi yerine son N mesaj (sesli arama tohumu)."""
        butce = self.ayarlar.al("hafiza.ham_token_butcesi")
        damga = self.ayarlar.al("hafiza.zaman_damgasi")
        skill_notlari = self.ayarlar.al("skiller.etkin")
        # Damga arşivdeki zamandan türetilir: aynı mesaj her seferinde aynı metinle gider
        # (kalıcı Claude süreci "bu geçmişi biliyor muyum" kontrolünü bozmaz).
        # Kanal etiketi de arşivden: Telegram'dan gelen mesaj "[... · Telegram]" ile başlar.
        def icerik(m) -> str:
            if m.rol != "kullanici":
                return m.icerik
            etiket = [yerel_zaman(m.zaman)] if damga else []
            if m.kanal in KANAL_ETIKETI:
                kaynak = (m.ek or {}).get("kaynak") if m.kanal == "uyandirma" else None
                etiket.append(KANAL_ETIKETI[m.kanal] + (f": {kaynak}" if kaynak else ""))
            if (m.ek or {}).get("sesli"):
                etiket.append("sesli")
            metin = f"[{' · '.join(etiket)}] {m.icerik}" if etiket else m.icerik
            if skill_notlari and (m.ek or {}).get("skiller"):
                metin += "\n\n" + skiller.not_metni(m.ek["skiller"])
            if (m.ek or {}).get("dosyalar"):
                metin += "\n\n" + ek_notu(m.ek["dosyalar"])
            if (m.ek or {}).get("sessiz_isler"):
                metin += "\n\n" + sessiz_not_metni(m.ek["sessiz_isler"])
            if (m.ek or {}).get("program_notlari"):
                metin += "\n\n" + program_notu_metni(m.ek["program_notlari"])
            return metin
        kaynak = self.arsiv.son_butceli(butce) if adet is None else (self.arsiv.son(adet) if adet > 0 else [])
        if adet is None and self.ayarlar.al("hafiza.ham_yalniz_acik_bolum"):
            # v0.18.2: özeti promptta olan bölümler birebir yeniden gönderilmez (aynı konuşma iki kez gidiyordu);
            # süreklilik için en az son `ham_asgari_mesaj` mesaj her zaman kalır.
            sinir = self.arsiv.ozetlenmis_son_id()
            asgari = self.ayarlar.al("hafiza.ham_asgari_mesaj")
            bas = next((i for i, m in enumerate(kaynak) if m.id > sinir), len(kaynak))
            kaynak = kaynak[min(bas, max(0, len(kaynak) - asgari)):]
        return tuple(Mesaj(m.rol, icerik(m)) for m in kaynak)  # type: ignore[arg-type]

    async def baslat(self) -> None:
        """Bölümlemeye yetiş, bekleyen hafıza işlerini başlat, ana sağlayıcıyı ön ısıt."""
        self.bolumler.yetis(self.saat())
        self.isleri_tetikle()
        await self.onay.baslat()
        saglayici = self.sohbet_saglayicisi()
        await saglayici.baslat(self._istek(saglayici, self._gecmis()))

    # --- konuşma ---
    async def mesaj(self, metin: str, kanal: str = "cli", ek: dict | None = None,
                    ses_hedefi: SesHedefi | None = None) -> AsyncIterator[Olay | YedegeGecildi]:
        """`ek`: kullanıcı mesajının ek bilgisi (ör. {"sesli": True}). `ses_hedefi`: Asistan bu cevapta
        sesli_gonder kullanırsa sesin gideceği yer; yoksa araç "arayüz yok" der."""
        # Model çökse bile kullanıcının sözü kaybolmaz. Uzun sessizlik varsa burada eski bölüm kapanır.
        goruntu = modlar.Goruntu()  # bu mesajın skill notu ile model isteği aynı mod bilgisini kullanır
        try:
            with modlar.goruntu(goruntu):
                notu = self._skill_notu()
            if notu:
                ek = {**(ek or {}), "skiller": notu}
        except Exception:  # skill klasörü okunamadı diye mesaj kaybolmasın
            log.exception("Skill listesi okunamadı")
        if self._sessiz_notlar:  # v0.20: arada bitmiş sessiz işlerin tek satırlık izi
            ek = {**(ek or {}), "sessiz_isler": self._sessiz_notlar[-10:]}
            self._sessiz_notlar = []
        if self._program_notlari:  # v0.29: sohbetin dışında olanlar (ör. biten masa oyunu)
            ek = {**(ek or {}), "program_notlari": self._program_notlari[-5:]}
            self._program_notlari = []
        self.bolumler.ata(self.arsiv.ekle("kullanici", metin, kanal, ek=ek))
        self._ses_hedefi, self._tur_sesleri = ses_hedefi, []
        self._tur_kanal, self.tur_teslim = kanal, {}
        try:
            async with contextlib.aclosing(self._cevap(kanal, goruntu)) as akis:
                async for olay in akis:
                    yield olay
        finally:
            self._ses_hedefi = None
            self._tur_kanal = None

    async def _cevap(self, kanal: str, goruntu: modlar.Goruntu) -> AsyncIterator[Olay | YedegeGecildi]:
        self.isleri_tetikle()
        await self.onay.baslat()
        gecmis = self._gecmis()

        tanimlar = [self.sohbet_tanimi]
        yedek = self.ayarlar.al("modeller.yedek")
        if yedek and yedek != tanimlar[0]:
            tanimlar.append(yedek)

        for sira, tanim in enumerate(tanimlar):
            metin_geldi = False
            try:
                saglayici = self._saglayici(tanim)
                with modlar.goruntu(goruntu if sira == 0 else None):  # yedeğe geçişte yeniden bakılır
                    istek = self._istek(saglayici, gecmis)
                async with contextlib.aclosing(saglayici.sohbet(istek)) as akis:
                    async for olay in akis:
                        if isinstance(olay, MetinParcasi):
                            metin_geldi = True
                        elif isinstance(olay, AracCagrisi):
                            self._yerlesik_gunlukle(olay.ad)
                        elif isinstance(olay, Bitti):
                            ek = {"sesler": list(self._tur_sesleri)} if self._tur_sesleri else None
                            mesaj_id = self.arsiv.ekle("asistan", olay.metin, kanal, olay.model, ek)
                            self.bolumler.ata(mesaj_id)
                            self._tokenleri_kaydet(olay, "sohbet", mesaj_id=mesaj_id, kanal=kanal)
                            self._tur_bitti(olay)
                            self.isleri_tetikle()
                        yield olay
                return
            except SaglayiciHatasi as e:
                son_care = sira == len(tanimlar) - 1
                if metin_geldi or son_care or not e.yeniden_denenebilir:
                    raise
                log.warning("%s hata verdi (%s); yedeğe geçiliyor: %s", tanim, e, tanimlar[sira + 1])
                yield YedegeGecildi(str(e), tanimlar[sira + 1])

    # --- sesli arama: ayrı oturum (v0.15) ---
    @property
    def arama_oturumu(self) -> AramaOturumu | None:
        return self._arama

    async def arama_baslat(self, kimlik: str) -> AramaOturumu:
        """Arama oturumunu açar (zaten açıksa onu döndürür; başka bir arama açıksa önce onu bitirir)."""
        if self._arama is not None:
            if self._arama.kimlik == kimlik:
                return self._arama
            await self.arama_bitir(self._arama.kimlik)
        saglayici = self._saglayici(self.sohbet_tanimi, "arama")
        with modlar.goruntu():
            araclar = self.araclar(saglayici)
            hafiza = hafiza_metni(self.bolumler, self.olgular, self.ayarlar, self._kullanici_adi, self.etiketler,
                                  self.saat())
            simdi = self.saat()
            tohum = self._gecmis(self.ayarlar.al("ses.arama_gecmis_mesaj"))
            while tohum and tohum[0].rol != "kullanici":  # döküm kullanıcıyla başlasın
                tohum = tohum[1:]
            self._arama = AramaOturumu(kimlik, self.aramalar.baslat(kimlik, simdi), simdi,
                                       self._sistem_metni(araclar, self.onay_isteyenler(araclar), hafiza, arama=True),
                                       tohum, son=simdi)
        return self._arama

    async def arama_mesaj(self, kimlik: str, metin: str) -> AsyncIterator[Olay]:
        """Aramadaki bir söz: arşive yazılmaz, arama sürecine gider. Hata olursa söz oturumdan geri alınır."""
        oturum = await self.arama_baslat(kimlik)
        await self.onay.baslat()
        simdi = self.saat()
        oturum.son = simdi
        etiket = [yerel_zaman(zaman_metni(simdi))] if self.ayarlar.al("hafiza.zaman_damgasi") else []
        soz = Mesaj("kullanici", f"[{' · '.join([*etiket, KANAL_ETIKETI['arama']])}] {metin}")
        ilk_tur = not oturum.mesajlar
        oturum.mesajlar.append(soz)
        saglayici = self._saglayici(self.sohbet_tanimi, "arama")
        with modlar.goruntu():
            araclar = self.araclar(saglayici)
            onayli = self.onay_isteyenler(araclar)
            istek = SohbetIstegi(
                sistem=oturum.sistem, mesajlar=(*oturum.tohum, *oturum.mesajlar), araclar=araclar,
                onayli_araclar=tuple(a for a in onayli if arac_kaydi.bul(a).yerlesik),
                arac_ortami=tuple(sorted({**self.onay.ortam, ORTAM_KANAL: "arama"}.items())),
                taze=ilk_tur,  # önceki aramanın süreci bu aramayı bilmesin
            )
        dokum = self.ayarlar.al("ses.arama_dokum_gun") > 0
        tamam = False
        try:
            async with contextlib.aclosing(saglayici.sohbet(istek)) as akis:
                async for olay in akis:
                    if isinstance(olay, AracCagrisi):
                        self._yerlesik_gunlukle(olay.ad)
                    elif isinstance(olay, Bitti):
                        oturum.mesajlar.append(Mesaj("asistan", olay.metin))
                        oturum.son = self.saat()
                        if dokum:
                            self.aramalar.dokum_ekle(oturum.no, "kullanici", metin, simdi)
                            self.aramalar.dokum_ekle(oturum.no, "asistan", olay.metin, oturum.son)
                        self._tokenleri_kaydet(olay, "sohbet", kanal="arama")
                        tamam = True
                    yield olay
        finally:
            if not tamam and oturum.mesajlar and oturum.mesajlar[-1] is soz:
                oturum.mesajlar.pop()

    async def arama_bitir(self, kimlik: str | None = None) -> dict | None:
        """Aramayı kapatır: konuşulduysa sohbete iz mesajı düşer, arama süreci kapanır. Açık arama yoksa None."""
        oturum = self._arama
        if oturum is None or (kimlik is not None and oturum.kimlik != kimlik):
            return None
        self._arama = None
        simdi = self.saat()
        sozler = sum(1 for m in oturum.mesajlar if m.rol == "kullanici")
        notlar = [o.metin for o in self.olgular.kanaldan("arama", oturum.baslangic)]
        mesaj_id = None
        if sozler or notlar:
            dk = max(1, round((simdi - oturum.baslangic).total_seconds() / 60))
            bas, bit = oturum.baslangic.astimezone(), simdi.astimezone()
            metin = f"📞 Sesli arama · {bas:%H:%M}–{bit:%H:%M} ({dk} dk). "
            metin += ("Not aldıklarım:\n" + "\n".join(f"- {n}" for n in notlar)) if notlar else "Not alınan bir şey olmadı."
            mesaj_id = self.arsiv.ekle("asistan", metin, "arama", None,
                                       {"tur": "arama_izi", "arama": oturum.no, "dakika": dk, "notlar": notlar})
            self.bolumler.ata(mesaj_id)
            self.aramalar.bitir(oturum.no, simdi, mesaj_id)
        else:
            self.aramalar.sil(oturum.no)  # açılıp hiç konuşulmamış
        with contextlib.suppress(Exception):
            self.aramalar.temizle(self.ayarlar.al("ses.arama_dokum_gun"), simdi)
        if (s := self._saglayicilar.pop(("arama", self.sohbet_tanimi), None)) is not None:
            with contextlib.suppress(Exception):
                await s.kapat()
        self.isleri_tetikle()
        return {"mesaj_id": mesaj_id, "notlar": notlar, "soz": sozler}

    def arama_zaman_asimi(self) -> str | None:
        """Uzun süre konuşulmayan açık aramanın kimliği (panel kapatır)."""
        o = self._arama
        if o is None or o.son is None:
            return None
        return o.kimlik if (self.saat() - o.son).total_seconds() > self.ayarlar.al("ses.arama_zaman_asimi_dk") * 60 else None

    # --- sessiz iş (v0.20): modun uyandırması sohbete girmeden ---
    async def sessiz_is(self, metin: str, kaynak: str) -> dict:
        """Talimatı ayrı, taze bir süreçte (rol "sessiz") araçlarla yaptırır. Talimat ve cevap arşive yazılmaz,
        panele yayınlanmaz; araç çağrıları her zamanki gibi işlem günlüğüne, tokenler `kanal=sessiz` ile kayda
        düşer. Bitince (ayar açıksa) tek satırlık iz sonraki kullanıcı mesajıyla modele gider.
        Dönen: {"metin", "araclar": [ad...], "model"}. Hata olursa SaglayiciHatasi yükselir."""
        await self.onay.baslat()
        saglayici = self._saglayici(self.sohbet_tanimi, "sessiz")
        with modlar.goruntu():
            araclar = self.araclar(saglayici)
            onayli = self.onay_isteyenler(araclar)
            hafiza = hafiza_metni(self.bolumler, self.olgular, self.ayarlar, self._kullanici_adi, self.etiketler,
                                  self.saat())
            simdi = self.saat()
            etiket = [yerel_zaman(zaman_metni(simdi))] if self.ayarlar.al("hafiza.zaman_damgasi") else []
            istek = SohbetIstegi(
                sistem=self._sistem_metni(araclar, onayli, hafiza, sessiz=True),
                mesajlar=(Mesaj("kullanici", f"[{' · '.join([*etiket, 'sessiz iş: ' + kaynak])}] {metin}"),),
                araclar=araclar,
                onayli_araclar=tuple(a for a in onayli if arac_kaydi.bul(a).yerlesik),
                arac_ortami=tuple(sorted({**self.onay.ortam, ORTAM_KANAL: "sessiz"}.items())),
                taze=True,  # önceki sessiz işi bilmesin
            )
        cagrilar: list[str] = []
        sonuc: dict = {"metin": "", "araclar": cagrilar, "model": None}
        durum = "hata"
        try:
            async with contextlib.aclosing(saglayici.sohbet(istek)) as akis:
                async for olay in akis:
                    if isinstance(olay, AracCagrisi):
                        cagrilar.append(olay.ad)
                        self._yerlesik_gunlukle(olay.ad)
                    elif isinstance(olay, Bitti):
                        sonuc.update(metin=olay.metin, model=olay.model)
                        self._tokenleri_kaydet(olay, "sohbet", kanal="sessiz")
            durum = "tamamlandı"
            return sonuc
        finally:
            if self.ayarlar.al("uyandirma.sessiz_iz"):
                ozet = " ".join(sonuc["metin"].split())[:160]
                self._sessiz_notlar.append(f"[sessiz iş] {kaynak} · {simdi.astimezone():%H:%M} · {durum}"
                                           + (f" ({len(cagrilar)} araç)" if cagrilar else "")
                                           + (f": {ozet}" if ozet else ""))
            if (s := self._saglayicilar.pop(("sessiz", self.sohbet_tanimi), None)) is not None:
                with contextlib.suppress(Exception):
                    await s.kapat()

    # --- yan oturum (v0.29): modun ana sohbetten ayrı konuşması ---
    def _yan_hafiza(self, gecmis_mesaj: int) -> str:
        """Yan oturumun hafıza kısmı: olgular/özetler + son `gecmis_mesaj` sohbet mesajı. Sohbete mesaj ya da olgu
        eklenmedikçe ve oturum soğumadıkça aynı metin döner."""
        simdi = self.saat()
        bekleme = self.ayarlar.al("hafiza.tazeleme_bekleme_dk")
        soguk = self._yan_son is None or bekleme == 0 or (simdi - self._yan_son).total_seconds() > bekleme * 60
        anahtar = (self.arsiv.son_id(), self.olgular.sayi(), gecmis_mesaj)
        if self._yan_gorunum is None or soguk or self._yan_gorunum[0] != anahtar:
            parcalar = [hafiza_metni(self.bolumler, self.olgular, self.ayarlar, self._kullanici_adi, self.etiketler,
                                     simdi)]
            if gecmis_mesaj > 0 and (son := self.arsiv.son(gecmis_mesaj)):
                satirlar = [f"## {self._kullanici_adi[:1].upper() + self._kullanici_adi[1:]} ile ana sohbetinizin son "
                            "mesajları (hatırlaman için; bunlara şimdi cevap verme)"]
                for m in son:
                    kim = self._kullanici_adi if m.rol == "kullanici" else "Sen"
                    metin = " ".join(m.icerik.split())
                    satirlar.append(f"[{yerel_zaman(m.zaman)}] {kim}: {metin[:400]}{'…' if len(metin) > 400 else ''}")
                parcalar.append("\n".join(satirlar))
            self._yan_gorunum = (anahtar, "\n\n".join(p for p in parcalar if p))
        self._yan_son = simdi
        return self._yan_gorunum[1]

    async def yan_oturum(self, metin: str, sistem_eki: str, gecmis_mesaj: int = 0, model: str = "",
                         kanal: str = "oyun") -> str:
        """Asistana, kendi kişiliği ve hafızasıyla, ana sohbete hiçbir şey yazmadan tek bir istek. Araç verilmez.
        Her istek taze süreçtir (önceki istekler yeniden okunmaz: çağıran gereken durumu `metin`e koyar); değişmeyen
        sistem promptu önbellekten okunur. `model` boşsa sohbet modeli. Tokenler `kanal` ile kayda düşer."""
        async with self._yan_kilit:
            tanim = model.strip() or self.sohbet_tanimi
            sistem = "\n\n".join(p for p in (kisilik.sistem_promptu(self.kasa).rstrip(), self._yan_hafiza(gecmis_mesaj),
                                             sistem_eki.strip()) if p) + "\n"
            etiket = [yerel_zaman(zaman_metni(self.saat()))] if self.ayarlar.al("hafiza.zaman_damgasi") else []
            istek = SohbetIstegi(sistem=sistem, taze=True,
                                 mesajlar=(Mesaj("kullanici", f"[{' · '.join([*etiket, kanal])}] {metin}"),))
            saglayici = self._uret(tanim, self.ayarlar, self.kasa)  # kendi örneği: sohbet süreçlerine karışmaz
            try:
                async with contextlib.aclosing(saglayici.sohbet(istek)) as akis:
                    async for olay in akis:
                        if isinstance(olay, Bitti):
                            self._tokenleri_kaydet(olay, "sohbet", kanal=kanal)
                            return olay.metin
                raise SaglayiciHatasi("Model cevabı bitirmedi.")
            finally:
                with contextlib.suppress(Exception):
                    await saglayici.kapat()

    async def hafiza_sor(self, sistem: str, metin: str, is_adi: str = "mod") -> str:
        """Hafıza modeline (modeller.hafiza) bağımsız tek seferlik iş; token kaydı tur=hafiza."""
        cevap, _ = await self.sikistirici._cagir(sistem, metin, is_adi)
        return cevap

    def program_notu(self, satir: str) -> None:
        """Bir sonraki kullanıcı mesajıyla modele gidecek tek satır (sohbette görünmez, arşive ayrı mesaj yazılmaz)."""
        self._program_notlari.append(" ".join(str(satir).split())[:600])

    # --- zamanlayıcı (v0.9) ---
    @property
    def tur_kanali(self) -> str | None:
        """Şu an cevaplanan mesajın kanalı (panel, telegram, zamanlayici...); cevap yoksa None."""
        return self._tur_kanal

    def kendiliginden(self, metin: str, ek: dict | None = None) -> int:
        """Asistan'nın kullanıcı yazmadan söylediği (hatırlatma): tek sohbete asistan mesajı olarak girer,
        böylece sonraki konuşmada hatırlattığını bilir. Model çalışmaz."""
        kimlik = self.arsiv.ekle("asistan", metin, "zamanlayici", None, ek)
        self.bolumler.ata(kimlik)
        self.isleri_tetikle()
        return kimlik

    # --- ses (v0.8) ---
    async def _ses_istegi(self, istek: dict) -> dict:
        """Köprüden: sesli_gonder aracı. Sesi üretir, Ekler/Ses'e kaydeder, o anki kanala iletir."""
        metin = str(istek.get("metin") or "").strip()
        if self._ses_hedefi is None:
            return {"tamam": False, "neden": "Bu arayüz ses çalamıyor (terminal). Sesli cevap Telegram'da ve panelde var."}
        azami = self.ayarlar.al("ses.azami_karakter")
        if len(metin) > azami:
            return {"tamam": False, "neden": f"Metin çok uzun ({len(metin)} karakter, en fazla {azami}). Kısaltıp tekrar dene."}
        try:
            veri, sure = await asyncio.to_thread(konusma.seslendir, self.kasa, self.ayarlar, metin)
        except konusma.KonusmaHatasi as e:
            return {"tamam": False, "neden": str(e)}
        klasor = self.kasa.ekler / "Ses"
        klasor.mkdir(parents=True, exist_ok=True)
        damga = self.saat().astimezone().strftime("%Y%m%d_%H%M%S")
        yol = klasor / f"{damga}.ogg"
        sira = 1
        while yol.exists():
            sira += 1
            yol = klasor / f"{damga}_{sira}.ogg"
        yol.write_bytes(veri)
        dosya = SesDosyasi(yol, yol.relative_to(self.kasa.kok).as_posix(), metin, sure)
        self._tur_sesleri.append(dosya.goreli)
        try:
            sonuc = self._ses_hedefi(dosya)
            if inspect.isawaitable(sonuc):
                await sonuc
        except Exception as e:
            log.exception("Ses iletilemedi")
            return {"tamam": False, "neden": f"Ses üretildi ama gönderilemedi: {e}"}
        return {"tamam": True, "neden": f"Ses gönderildi ({sure:.0f} sn)."}

    async def _teslim_istegi(self, istek: dict) -> dict:
        """Köprüden: telegram_atla. Yalnızca zamanlanmış görev çalışırken anlamlı."""
        if self._tur_kanal not in GOREV_KANALLARI:
            return {"tamam": False, "neden": "Bu yalnızca zamanlanmış bir görevi yaparken işe yarar; şu an kullanıcıyla "
                                             "konuşuyorsun, cevabın zaten onun yazdığı yere gidiyor."}
        self.tur_teslim["telegram"] = False
        return {"tamam": True, "neden": "Tamam: bu seferki sonuç Telegram'a gönderilmeyecek; sohbette ve panelde "
                                        "yine görünür."}

    def disa_aktar(self, hedef=None):
        """Sohbet geçmişini Markdown'a aktarır (varsayılan: Asistan_Alani/Disa_Aktarim)."""
        from pathlib import Path

        from tavren.hafiza import disa_aktarim
        hedef = Path(hedef) if hedef else self.kasa.asistan_alani / "Disa_Aktarim"
        return disa_aktarim.aktar(self.arsiv, self.bolumler, self.etiketler, hedef,
                                  self._kullanici_adi, self._asistan_adi)

    def _tokenleri_kaydet(self, olay: Bitti, tur: str, **ek) -> None:
        """Token kaydı yazılamadı diye cevap kaybolmasın (v0.10.2)."""
        try:
            tokenler.kaydet(self._db, self.saat(), tur, olay.model, olay.kullanim, olay.adimlar,
                            maliyet_usd=olay.maliyet_usd, **ek)
        except Exception:
            log.exception("Token kaydı yazılamadı")

    def _yerlesik_gunlukle(self, ad: str) -> None:
        """Serbest yerleşik araç kullanımı (ör. web araması) da işlem günlüğünde görünsün.
        Onaylı olanları izin_iste aracı zaten günlüğe yazar."""
        t = next((t for t in arac_kaydi.tumu() if t.yerlesik == ad), None)
        if t is None or arac_kaydi.izin_seviyesi(t, self.ayarlar) != "serbest":
            return
        with contextlib.suppress(Exception):
            islem_gunlugu.ekle(self._db, self.saat(), t.ad, {}, "", "yerlesik")

    # --- arka plan hafıza işleri ---
    def isleri_tetikle(self) -> None:
        """Bekleyen özetleme/katlama varsa arka planda başlat (zaten çalışıyorsa dokunma)."""
        if not self.ayarlar.al("hafiza.otomatik_sikistirma"):
            return
        if self._is_gorevi is not None and not self._is_gorevi.done():
            return
        if not (self.sikistirici.bekleyen_var() or self.bakim.otomatik_gerekli()):
            return
        self._is_gorevi = asyncio.create_task(self._isleri_yap())

    async def _isleri_yap(self) -> int:
        try:
            yapilan = await self.sikistirici.bekleyenleri_isle()
            if self.bakim.otomatik_gerekli():
                await self._otomatik_bakim()
                yapilan += 1
            self.son_is_hatasi = None
            return yapilan
        except SaglayiciHatasi as e:
            # Limit/bağlantı: bölümler 'kapali' kalır, bir sonraki tetiklemede yeniden denenir.
            self.son_is_hatasi = str(e)
            log.warning("Hafıza işi yapılamadı: %s", e)
            return 0
        except Exception:
            self.son_is_hatasi = "beklenmeyen hata (log'a bak)"
            log.exception("Hafıza işinde beklenmeyen hata")
            return 0

    async def _otomatik_bakim(self) -> None:
        """hafiza.bakim_otomatik açıkken: öneri + uygulama (kalıcılık önerileri uygulanmaz, kullanıcıya kalır).
        Model geçersiz JSON verirse yalnızca loglanır; bir sonraki tetiklemede yeniden denenir."""
        try:
            k = await self.bakim.oner(otomatik=True)
            self.bakim.uygula(k.id)
        except BakimHatasi as e:
            log.warning("Otomatik hafıza bakımı yapılamadı: %s", e)

    async def bakim_oner(self) -> "BakimKaydi":
        """Elle başlatılan bakım önerisi (panel / CLI). Arka plan işi bitene kadar bekler (aynı olgulara dokunmasın)."""
        await self.isleri_bekle()
        return await self.bakim.oner()

    async def isleri_bekle(self) -> None:
        """Çalışan arka plan işinin bitmesini bekler."""
        while self._is_gorevi is not None and not self._is_gorevi.done():
            await asyncio.shield(self._is_gorevi)

    async def isleri_simdi_yap(self) -> int:
        """Bölümlemeye yetişir, bekleyen tüm işleri ön planda yapar. Hata olursa yükseltir."""
        await self.isleri_bekle()
        self.bolumler.yetis(self.saat())
        return await self.sikistirici.bekleyenleri_isle()

    def durum(self) -> dict:
        d = {"kasa": self.kasa.ad, "arsivdeki_mesaj": self.arsiv.sayi(), "sohbet_modeli": self.sohbet_tanimi}
        s = self.bolumler.sayilar()
        d["bolumler"] = (f"{sum(s.values())} (özet bekleyen {s.get('kapali', 0)}, "
                         f"özetli {s.get('ozetlendi', 0)}, katlanmış {s.get('katlandi', 0)})")
        d["olgular"] = self.olgular.sayi()
        if self._arama is not None:
            d["arama"] = "sürüyor"
        from tavren.cekirdek.gorevler import Gorevler
        d["bekleyen_gorev"] = len(Gorevler(self._db).bekleyenler())
        if self._is_gorevi is not None and not self._is_gorevi.done():
            d["hafiza_isi"] = "çalışıyor"
        if self.son_is_hatasi:
            d["hafiza_hatasi"] = self.son_is_hatasi
        saglik = self.onbellek_sagligi()
        if saglik["uyari"]:
            d["onbellek_uyarisi"] = saglik["mesaj"]
        if uyarilar := kayit.uyarilar(self.ayarlar):
            d["model_uyarisi"] = "\n".join(uyarilar)
        if ("sohbet", self.sohbet_tanimi) in self._saglayicilar:
            d.update(self._saglayicilar[("sohbet", self.sohbet_tanimi)].durum())
        return d

    def onbellek_sagligi(self) -> dict:
        """Son sıcak sohbet turlarının önbellek okuma oranı + uyarı (v0.17.1, tokenler.onbellek_sagligi)."""
        bekleme = self.ayarlar.al("hafiza.tazeleme_bekleme_dk")
        try:
            return tokenler.onbellek_sagligi(
                self._db, self.ayarlar.al("hafiza.okuma_uyari_pencere"), self.ayarlar.al("hafiza.okuma_uyari_orani"),
                bekleme if bekleme > 0 else 60)  # 0 = hemen tazele; sıcaklık için Claude Code'un 1 sa önbellek süresi
        except Exception:
            log.exception("Önbellek sağlığı hesaplanamadı")
            return {"tur": 0, "oran": 0.0, "yeniden_baslama": 0, "esik": 0.0, "yeterli": False, "uyari": False,
                    "mesaj": None}

    async def yeniden_baslat(self) -> None:
        """Sağlayıcıları kapat; ayarlar yeniden okunur, bir sonraki mesajda yeniden kurulur."""
        await self._is_iptal()
        await self._saglayicilari_kapat()
        self.ayarlar = Ayarlar(self.kasa)
        self._skill_gorunum = None  # süreçler kapandı: bir sonraki prompt güncel listeyi alır
        self._hafiza_gorunum = None
        self._yan_gorunum = None
        self._hafizayi_kur()

    async def _is_iptal(self) -> None:
        # Yarım kalan hafıza işi kaybolmaz: bölüm 'kapali' kalır, sonra yeniden yapılır.
        if self._is_gorevi is not None and not self._is_gorevi.done():
            self._is_gorevi.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._is_gorevi
        self._is_gorevi = None

    async def _saglayicilari_kapat(self) -> None:
        for s in self._saglayicilar.values():
            with contextlib.suppress(Exception):
                await s.kapat()
        self._saglayicilar.clear()

    async def kapat(self) -> None:
        with contextlib.suppress(Exception):
            await self.arama_bitir()
        await self._is_iptal()
        await self._saglayicilari_kapat()
        await self.onay.kapat()
        self._db.close()
