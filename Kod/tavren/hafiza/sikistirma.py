"""Sıkıştırma: kapanan bölümleri hafıza modeliyle (`modeller.hafiza`, varsayılan Haiku) özetler,
olguları ve etiketleri çıkarır; biriken bölüm özetlerini uzun vadeli özete katlar; etiketsiz
kalmış eski bölümleri etiketler.

Arşiv asla değişmez; burada yazılan her şey yeniden üretilebilir türev bilgidir.
Her iş bağımsız tek seferlik bir istektir (`SohbetIstegi.bagimsiz`): sohbetin geçmişini taşımaz.
"""

from __future__ import annotations

import contextlib
import json
import logging
from collections.abc import Callable
from importlib import resources

from tavren.cekirdek.ayarlar import Ayarlar
from tavren.hafiza.arsiv import Arsiv, Saat
from tavren.hafiza.baglam import aralik_metni, tarih_metni
from tavren.hafiza.bolumler import Bolum, Bolumler
from tavren.hafiza.etiketler import Etiketler
from tavren.hafiza.olgular import Olgular
from tavren.saglayicilar.temel import Bitti, Mesaj, Saglayici, SaglayiciHatasi, SohbetIstegi

log = logging.getLogger(__name__)


def _sablon(ad: str) -> str:
    return resources.files("tavren.varsayilanlar").joinpath(ad).read_text("utf-8")


def _doldur(sablon: str, **degerler: object) -> str:
    for anahtar, deger in degerler.items():
        sablon = sablon.replace("{" + anahtar + "}", str(deger))
    return sablon


def json_ayikla(metin: str) -> dict:
    """Model cevabından ilk '{' ile son '}' arasını JSON olarak okur (kod bloğu işaretine dayanıklı)."""
    bas, son = metin.find("{"), metin.rfind("}")
    if bas < 0 or son <= bas:
        raise ValueError("cevapta JSON nesnesi yok")
    sonuc = json.loads(metin[bas:son + 1])
    if not isinstance(sonuc, dict):
        raise ValueError("JSON nesne değil")
    return sonuc


class Sikistirici:
    def __init__(self, arsiv: Arsiv, bolumler: Bolumler, olgular: Olgular, etiketler: Etiketler, ayarlar: Ayarlar,
                 saglayici_al: Callable[[], Saglayici], asistan_adi: str, kullanici_adi: str,
                 saat: Saat):
        self.arsiv = arsiv
        self.bolumler = bolumler
        self.olgular = olgular
        self.etiketler = etiketler
        self.ayarlar = ayarlar
        self._saglayici_al = saglayici_al
        self.asistan_adi = asistan_adi
        self.kullanici_adi = kullanici_adi
        self.saat = saat

    # ------------------------------------------------------------------ yardımcılar
    async def _cagir(self, sistem: str, metin: str, is_adi: str = "") -> tuple[str, str]:
        """Tek seferlik istek; (cevap metni, model) döndürür. Harcanan token kaydedilir (tur=hafiza)."""
        istek = SohbetIstegi(sistem=sistem, mesajlar=(Mesaj("kullanici", metin),), bagimsiz=True)
        saglayici = self._saglayici_al()
        async with contextlib.aclosing(saglayici.sohbet(istek)) as akis:
            async for olay in akis:
                if isinstance(olay, Bitti):
                    try:
                        from tavren.cekirdek import tokenler
                        tokenler.kaydet(self.arsiv.db, self.saat(), "hafiza", olay.model, olay.kullanim, olay.adimlar,
                                        ayrinti=is_adi or None, maliyet_usd=olay.maliyet_usd)
                    except Exception:
                        log.exception("Hafıza işinin token kaydı yazılamadı")
                    return olay.metin, olay.model
        raise SaglayiciHatasi("Hafıza modeli cevabı bitirmedi.")

    def _kisiler(self) -> dict[str, str]:
        return {"asistan_adi": self.asistan_adi, "kullanici_adi": self.kullanici_adi}

    def katlama_gerekli(self) -> bool:
        return len(self.bolumler.ozetliler()) > self.ayarlar.al("hafiza.bolum_ozeti_sayisi")

    def bekleyen_var(self) -> bool:
        return (bool(self.bolumler.ozetlenecekler()) or bool(self.bolumler.etiketlenecekler())
                or self.katlama_gerekli())

    def _etiket_listesi(self) -> list[str]:
        satirlar = ["# Mevcut etiketler"]
        for e in self.etiketler.liste():
            takma = f" (takma adlar: {', '.join(e.takma_adlar)})" if e.takma_adlar else ""
            satirlar.append(f"- {e.gorunen}{takma}")
        if len(satirlar) == 1:
            satirlar.append("(henüz yok)")
        return satirlar

    def _dokum(self, bolum: Bolum, mesajlar) -> list[str]:
        satirlar = [f"# Konuşma bölümü ({aralik_metni(bolum)})"]
        for m in mesajlar:
            kim = self.kullanici_adi if m.rol == "kullanici" else self.asistan_adi
            satirlar.append(f"#{m.id} [{tarih_metni(m.zaman)}] {kim}: {m.icerik}")
        return satirlar

    # ------------------------------------------------------------------ bölüm özeti
    async def bolum_ozetle(self, bolum: Bolum) -> None:
        mesajlar = self.arsiv.bolum_mesajlari(bolum.id)
        if not mesajlar:
            self.bolumler.ozet_yaz(bolum.id, "(boş bölüm)", None)
            return
        bilinen = self.olgular.aktifler()
        dokum = ["# Bilinen olgular"]
        dokum += [f"[{o.id}] ({o.tur}) {o.metin}" for o in bilinen] or ["(henüz yok)"]
        dokum += [""] + self._etiket_listesi() + [""] + self._dokum(bolum, mesajlar)

        cevap, model = await self._cagir(_doldur(_sablon("hafiza_ozetleme.md"), **self._kisiler()), "\n".join(dokum),
                                         "ozet")
        try:
            veri = json_ayikla(cevap)
            ozet = str(veri.get("ozet") or "").strip()
            if not ozet:
                raise ValueError("özet boş")
        except ValueError as e:
            # Model biçime uymadı: düz metni özet say, olgu çıkarma. Bölüm yine de ilerlesin.
            log.warning("Bölüm %d özeti JSON değil (%s); düz metin kullanılıyor.", bolum.id, e)
            self.bolumler.ozet_yaz(bolum.id, cevap.strip() or "(özetlenemedi)", model)
            return

        if not self.bolumler.ozet_yaz(bolum.id, ozet, model):
            log.info("Bölüm %d başka bir süreçte özetlenmiş; atlanıyor.", bolum.id)
            return
        simdi = self.saat()
        mesaj_idleri = {m.id for m in mesajlar}
        bilinen_idler = {o.id for o in bilinen}
        for i in veri.get("eskiyen") or []:
            if isinstance(i, int) and i in bilinen_idler:
                self.olgular.durum_degistir(i, "eskidi")
        for o in veri.get("olgular") or []:
            if not isinstance(o, dict) or not str(o.get("metin") or "").strip():
                continue
            kaynak = [i for i in (o.get("kaynak") or []) if isinstance(i, int) and i in mesaj_idleri]
            self.olgular.ekle(str(o.get("tur") or "bilgi"), str(o["metin"]), o.get("kalici") is True,
                              simdi, bolum.id, kaynak)
        if isinstance(veri.get("etiketler"), list):
            self.etiketler.bolume_ata(bolum.id, veri["etiketler"], simdi)
        log.info("Bölüm %d özetlendi (%d mesaj).", bolum.id, len(mesajlar))

    # ------------------------------------------------------------------ geriye dönük etiketleme
    async def bolum_etiketle(self, bolum: Bolum) -> None:
        mesajlar = self.arsiv.bolum_mesajlari(bolum.id)
        etiketler: list = []
        if mesajlar:
            girdi = self._etiket_listesi() + [""] + self._dokum(bolum, mesajlar)
            cevap, _ = await self._cagir(_doldur(_sablon("hafiza_etiketleme.md"), **self._kisiler()), "\n".join(girdi),
                                         "etiket")
            try:
                etiketler = json_ayikla(cevap).get("etiketler") or []
            except ValueError as e:
                log.warning("Bölüm %d etiketleri okunamadı (%s); etiketsiz bırakılıyor.", bolum.id, e)
        self.etiketler.bolume_ata(bolum.id, etiketler if isinstance(etiketler, list) else [], self.saat())

    # ------------------------------------------------------------------ katlama
    async def katla(self) -> None:
        ozetliler = self.bolumler.ozetliler()
        sinir = self.ayarlar.al("hafiza.bolum_ozeti_sayisi")
        if len(ozetliler) <= sinir:
            return
        # Her seferinde birkaç bölüm birden katlanır: sistem promptu (ve Claude süreci) daha seyrek değişir.
        katlanacak = ozetliler[: len(ozetliler) - sinir // 2]
        uzun = self.bolumler.uzun_ozet()
        girdi = ["# Şimdiye kadarki uzun vadeli özet", uzun.icerik if uzun else "(henüz yok)", "",
                 "# Sonraki bölümlerin özetleri"]
        for b in katlanacak:
            girdi.append(f"## {aralik_metni(b)}\n{b.ozet or ''}")
        sistem = _doldur(_sablon("hafiza_katlama.md"), **self._kisiler(),
                         kelime=self.ayarlar.al("hafiza.uzun_ozet_kelime"))
        cevap, _ = await self._cagir(sistem, "\n".join(girdi), "katlama")
        if not cevap.strip():
            raise SaglayiciHatasi("Hafıza modeli boş uzun özet döndürdü.")
        self.bolumler.katla([b.id for b in katlanacak], cevap.strip(), self.saat())
        log.info("%d bölüm uzun vadeli özete katlandı.", len(katlanacak))

    # ------------------------------------------------------------------ hepsi
    async def bekleyenleri_isle(self) -> int:
        """Özetlenmemiş bölümleri eskiden yeniye özetler, gerekirse katlar. Yapılan iş sayısı."""
        is_sayisi = 0
        while (sira := self.bolumler.ozetlenecekler()):
            await self.bolum_ozetle(sira[0])
            is_sayisi += 1
        while (sira := self.bolumler.etiketlenecekler()):
            await self.bolum_etiketle(sira[0])
            is_sayisi += 1
        while self.katlama_gerekli():
            await self.katla()
            is_sayisi += 1
        return is_sayisi
