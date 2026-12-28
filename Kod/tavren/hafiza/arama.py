"""Hafızada arama (Mimari §6.6): etiket + tam metin + tarih. Sonuçlar model ve CLI için
okunur metin olarak biçimlenir. Anlamsal (vektör) arama v0.5'te.

Tarihler kullanıcının yerel takvim günüdür ("2026-11-17"); veritabanında zamanlar UTC.
"""

from __future__ import annotations

import sqlite3
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from itertools import groupby

from tavren.depolama.metin import normallestir
from tavren.hafiza.arsiv import Arsiv, ArsivMesaji, tahmini_token, zaman_metni
from tavren.hafiza.baglam import aralik_metni
from tavren.hafiza.bolumler import Bolum, Bolumler
from tavren.hafiza.etiketler import Etiketler
from tavren.hafiza.olgular import DURUM_ADLARI, Olgu, Olgular


class AramaHatasi(ValueError):
    pass


def yerel_zaman(iso: str) -> str:
    """ISO-UTC -> yerel 'YYYY-AA-GG SS:DD:ss' (modele giden zaman damgası biçimi)."""
    return datetime.fromisoformat(iso).astimezone().strftime("%Y-%m-%d %H:%M:%S")


def tarih_coz(metin: str | None) -> date | None:
    if metin is None or not str(metin).strip():
        return None
    try:
        return date.fromisoformat(str(metin).strip()[:10])
    except ValueError as e:
        raise AramaHatasi(f"Tarih YYYY-AA-GG biçiminde olmalı: {metin!r}") from e


def _gun_basi_utc(gun: date) -> str:
    return zaman_metni(datetime.combine(gun, time()).astimezone())


@dataclass
class Sonuc:
    bolum: Bolum
    etiketler: list[str] = field(default_factory=list)
    eslesen_mesajlar: list[ArsivMesaji] = field(default_factory=list)


# --- panel sohbetinde mesaj araması
EN_AZ_KELIME = 2            # trigram dizini 3 harften kısayı bulamaz; 2 harfliler düz taramayla aranır
AZAMI_KELIME = 8
AZAMI_SORGU = 200           # karakter
PARCA_GENISLIGI = 160       # telefonda birkaç satır
# Sohbette gösterilmeyen talimatlar (görev/uyandırma promptu, v0.24.1) panel aramasında da çıkmaz.
_GORUNUR = ("m.rol IN ('kullanici', 'asistan') "
            "AND NOT (m.rol = 'kullanici' AND m.kanal IN ('zamanlayici', 'uyandirma'))")


@dataclass(frozen=True)
class MesajEslesmesi:
    mesaj: ArsivMesaji
    parca: list[tuple[str, bool]]      # (metin, eşleşme mi): arayüz vurguyu buradan çizer


class Arama:
    def __init__(self, baglanti: sqlite3.Connection, bolumler: Bolumler, etiketler: Etiketler, arsiv: Arsiv):
        self.db = baglanti
        self.bolumler = bolumler
        self.etiketler = etiketler
        self.arsiv = arsiv

    # ------------------------------------------------------------------ çekirdek sorgular
    def _tarih_kosulu(self, bas: date | None, bit: date | None) -> tuple[str, tuple]:
        kosul, args = [], []
        if bas is not None:
            kosul.append("b.bitis >= ?")
            args.append(_gun_basi_utc(bas))
        if bit is not None:
            kosul.append("b.baslangic < ?")
            args.append(_gun_basi_utc(bit + timedelta(days=1)))
        return " AND ".join(kosul), tuple(args)

    def _metin_eslesmeleri(self, metin: str) -> dict[int, list[int]]:
        """bolum_id -> eşleşen mesaj id'leri. Kelimelerin hepsi geçmeli (3 harften kısalar yok sayılır)."""
        kelimeler = [k for k in normallestir(metin).split() if len(k) >= 3]
        if not kelimeler:
            raise AramaHatasi("Metin araması için en az 3 harfli bir kelime gerekli.")
        sorgu = " AND ".join('"' + k.replace('"', '""') + '"' for k in kelimeler)
        sonuc: dict[int, list[int]] = {}
        for mesaj_id, bolum_id in self.db.execute(
            "SELECT m.id, m.bolum_id FROM mesajlar_fts f JOIN mesajlar m ON m.id = f.rowid "
            "WHERE mesajlar_fts MATCH ? AND m.bolum_id IS NOT NULL ORDER BY m.id", (sorgu,)
        ):
            sonuc.setdefault(bolum_id, []).append(mesaj_id)
        return sonuc

    def ara(self, etiket: str | None = None, metin: str | None = None,
            baslangic: str | None = None, bitis: str | None = None, adet: int = 5) -> list[Sonuc]:
        """Ölçütlerin hepsine uyan bölümler, yeniden eskiye."""
        etiket, metin = (etiket or "").strip(), (metin or "").strip()
        bas, bit = tarih_coz(baslangic), tarih_coz(bitis)
        if not (etiket or metin or bas or bit):
            raise AramaHatasi("En az bir ölçüt ver: etiket, metin ya da tarih.")

        kosullar, args = [], []
        if etiket:
            idler = self.etiketler.eslesenler(etiket)
            if not idler:
                return []
            kosullar.append(f"b.id IN (SELECT bolum_id FROM bolum_etiketleri WHERE etiket_id IN "
                            f"({','.join('?' * len(idler))}))")
            args += idler
        eslesme: dict[int, list[int]] = {}
        if metin:
            eslesme = self._metin_eslesmeleri(metin)
            if not eslesme:
                return []
            kosullar.append(f"b.id IN ({','.join('?' * len(eslesme))})")
            args += list(eslesme)
        tarih, targs = self._tarih_kosulu(bas, bit)
        if tarih:
            kosullar.append(tarih)
            args += list(targs)

        bolum_idleri = [i for (i,) in self.db.execute(
            f"SELECT b.id FROM bolumler b WHERE {' AND '.join(kosullar)} ORDER BY b.id DESC LIMIT ?",
            (*args, max(1, min(adet, 50))))]
        sonuclar = []
        for i in bolum_idleri:
            mesaj_idleri = set(eslesme.get(i, [])[:3])
            mesajlar = [m for m in self.arsiv.bolum_mesajlari(i) if m.id in mesaj_idleri]
            sonuclar.append(Sonuc(self.bolumler.al(i), [e.gorunen for e in self.etiketler.bolumun(i)], mesajlar))
        return sonuclar

    def listele(self, baslangic: str | None = None, bitis: str | None = None, adet: int = 30) -> list[Sonuc]:
        """Tarih aralığındaki bölümler, eskiden yeniye (aralık yoksa en son `adet` bölüm)."""
        tarih, args = self._tarih_kosulu(tarih_coz(baslangic), tarih_coz(bitis))
        nerede = f"WHERE {tarih}" if tarih else ""
        idler = [i for (i,) in self.db.execute(
            f"SELECT b.id FROM bolumler b {nerede} ORDER BY b.id DESC LIMIT ?", (*args, max(1, min(adet, 200))))]
        return [Sonuc(self.bolumler.al(i), [e.gorunen for e in self.etiketler.bolumun(i)])
                for i in reversed(idler)]

    def olgu_ara(self, etiket: str | None = None, metin: str | None = None, adet: int = 8,
                 say: bool = True) -> list[Olgu]:
        """v0.18: olgularda (arşiv dahil) metin ya da etiket adıyla arama. Bulunan aktif olguların kullanım sayacı
        artar (prompttaki sıralamada sık bulunan öne geçer)."""
        olgular = Olgular(self.db)
        sorgu = (metin or "").strip() or (etiket or "").strip().split(":", 1)[-1]
        if not sorgu:
            return []
        bulunan = olgular.ara(sorgu, adet)
        if say:  # yalnızca asistanın aramaları sayılır (panelde kullanıcının araması sayılmaz)
            olgular.kullanim_artir([o.id for o in bulunan if o.durum == "aktif"])
        return bulunan

    # ------------------------------------------------------------------ tek tek mesajlar (panel sohbeti)
    def mesaj_ara(self, metin: str, once: int | None = None, adet: int = 20) -> tuple[list[MesajEslesmesi], bool]:
        """Sohbette görünen mesajlarda arama, yeniden eskiye; dönen: (sonuçlar, daha eski sonuç var mı).
        Bölümlere bakmaz (açık bölüm dahil her mesaj). Kelimelerin hepsi geçmeli, kelime içinden de bulur;
        büyük/küçük harf ve Türkçe harf farkı gözetilmez (`normallestir`). `once`: bu id'den eskiler."""
        ham = unicodedata.normalize("NFC", metin or "").replace("\x00", " ")[:AZAMI_SORGU]
        kelimeler = [k for k in dict.fromkeys(normallestir(ham).split()) if len(k) >= EN_AZ_KELIME][:AZAMI_KELIME]
        if not kelimeler:
            raise AramaHatasi(f"Aramak için en az {EN_AZ_KELIME} harfli bir kelime yaz.")
        kosullar, args = [_GORUNUR], []
        if uzunlar := [k for k in kelimeler if len(k) >= 3]:
            kosullar.append("mesajlar_fts MATCH ?")
            args.append(" AND ".join('"' + k.replace('"', '""') + '"' for k in uzunlar))
        for k in kelimeler:
            if len(k) < 3:
                kosullar.append("instr(f.icerik, ?) > 0")
                args.append(k)
        if once is not None:
            kosullar.append("m.id < ?")
            args.append(once)
        adet = max(1, min(adet, 50))
        idler = [i for (i,) in self.db.execute(
            f"SELECT m.id FROM mesajlar_fts f JOIN mesajlar m ON m.id = f.rowid WHERE {' AND '.join(kosullar)} "
            f"ORDER BY m.id DESC LIMIT ?", (*args, adet + 1))]
        sonuclar = []
        for i in idler[:adet]:
            m = self.arsiv.al(i)
            parca = _parca(m.icerik, ham, PARCA_GENISLIGI, EN_AZ_KELIME)
            sonuclar.append(MesajEslesmesi(m, _vurgula(parca, kelimeler)))
        return sonuclar, len(idler) > adet

    def mesaj_cevresi(self, mesaj_id: int, komsu: int = 5) -> tuple[list[ArsivMesaji], int] | None:
        """Görünen bir mesaj ve iki yanındaki `komsu` mesaj (eskiden yeniye) + mesajın sondan uzaklığı (kendisi
        dahil kaç görünen/gizli sohbet mesajı yüklenirse ona ulaşılır). Mesaj yoksa ya da gizliyse None."""
        def getir(kosul: str, sira: str, sinir: int) -> list[int]:
            return [i for (i,) in self.db.execute(
                f"SELECT m.id FROM mesajlar m WHERE {_GORUNUR} AND m.id {kosul} ? ORDER BY m.id {sira} LIMIT ?",
                (mesaj_id, sinir))]

        if not getir("=", "ASC", 1):
            return None
        idler = [*reversed(getir("<", "DESC", komsu)), mesaj_id, *getir(">", "ASC", komsu)]
        uzaklik = self.db.execute(
            "SELECT count(*) FROM mesajlar WHERE id >= ? AND rol IN ('kullanici', 'asistan')", (mesaj_id,)).fetchone()[0]
        return [self.arsiv.al(i) for i in idler], uzaklik

    # ------------------------------------------------------------------ metin biçimleri
    def ara_metni(self, **olcutler) -> str:
        sonuclar = self.ara(**olcutler)
        olgular = self.olgu_ara(olcutler.get("etiket"), olcutler.get("metin"))
        if not sonuclar and not olgular:
            return "Eşleşen konuşma ya da olgu bulunamadı."
        satirlar = []
        if olgular:
            satirlar.append(f"Kayıtlı olgular ({len(olgular)}, yeniden eskiye; arşiv/birleşti = eski bilgi, prompttaki "
                            f"listede yok):")
            for o in olgular:
                durum = "" if o.durum == "aktif" else f", {DURUM_ADLARI.get(o.durum, o.durum)}"
                satirlar.append(f"- [#{o.id}, {yerel_zaman(o.zaman)[:10]}{durum}] {o.metin}")
            if not sonuclar:
                return "\n".join(satirlar + ["", "Eşleşen konuşma bulunamadı."])
            satirlar.append("")
        satirlar.append(f"{len(sonuclar)} konuşma bulundu (yeniden eskiye). Tamamını okumak için bolumu_oku kullan.")
        for s in sonuclar:
            satirlar.append("")
            satirlar.append(self._bolum_basligi(s))
            satirlar.append("Özet: " + (s.bolum.ozet or "(henüz özetlenmedi)").strip())
            for m in s.eslesen_mesajlar:
                satirlar.append(f"  [{yerel_zaman(m.zaman)}] {_kim(m)}: {_parca(m.icerik, olcutler.get('metin'))}")
        return "\n".join(satirlar)

    def listele_metni(self, **olcutler) -> str:
        sonuclar = self.listele(**olcutler)
        if not sonuclar:
            return "Bu aralıkta konuşma yok."
        satirlar = []
        for s in sonuclar:
            ozet = (s.bolum.ozet or "(henüz özetlenmedi)").strip().split("\n")[0]
            satirlar.append(self._bolum_basligi(s) + "\n  " + _kisalt(ozet, 300))
        return "\n".join(satirlar)

    def oku_metni(self, bolum_id: int, sayfa: int = 1, sayfa_token: int = 12_000) -> str:
        bolum = self.bolumler.al(int(bolum_id))
        if bolum is None:
            raise AramaHatasi(f"Bölüm yok: {bolum_id}")
        mesajlar = self.arsiv.bolum_mesajlari(bolum.id)
        sayfalar: list[list[str]] = [[]]
        toplam = 0
        for m in mesajlar:
            satir = f"[{yerel_zaman(m.zaman)}] {_kim(m)}: {m.icerik}"
            t = tahmini_token(satir)
            if sayfalar[-1] and toplam + t > sayfa_token:
                sayfalar.append([])
                toplam = 0
            sayfalar[-1].append(satir)
            toplam += t
        sayfa = max(1, min(int(sayfa), len(sayfalar)))
        etiket = ", ".join(e.gorunen for e in self.etiketler.bolumun(bolum.id))
        bas = [f"Bölüm {bolum.id} · {aralik_metni(bolum)} · {len(mesajlar)} mesaj"
               + (f" · etiketler: {etiket}" if etiket else "")
               + (f" · sayfa {sayfa}/{len(sayfalar)}" if len(sayfalar) > 1 else "")]
        return "\n".join(bas + [""] + sayfalar[sayfa - 1])

    def etiketler_metni(self, tur: str | None = None) -> str:
        etiketler = self.etiketler.liste(tur or None)
        if not etiketler:
            return "Henüz etiket yok."
        return "\n".join(
            f"{e.gorunen} ({e.bolum_sayisi} konuşma)" + (f" — takma adlar: {', '.join(e.takma_adlar)}" if e.takma_adlar else "")
            for e in etiketler)

    def _bolum_basligi(self, s: Sonuc) -> str:
        etiket = f" · {', '.join(s.etiketler)}" if s.etiketler else ""
        return f"[Bölüm {s.bolum.id}] {aralik_metni(s.bolum)}{etiket}"


def _kim(m: ArsivMesaji) -> str:
    return {"kullanici": "Kullanıcı", "asistan": "Sen"}.get(m.rol, m.rol)


def _kisalt(metin: str, uzunluk: int) -> str:
    return metin if len(metin) <= uzunluk else metin[: uzunluk - 1] + "…"


def _vurgula(parca: str, kelimeler: list[str]) -> list[tuple[str, bool]]:
    """Parçayı eşleşen / eşleşmeyen dilimlere böler (`kelimeler` normalleştirilmiş)."""
    normal = normallestir(parca)  # uzunluk korunur: konumlar parçanınkiyle aynı
    isaretli = [False] * len(parca)
    for k in kelimeler:
        yer = normal.find(k)
        while yer >= 0:
            isaretli[yer: yer + len(k)] = [True] * len(k)
            yer = normal.find(k, yer + 1)
    return [("".join(h for h, _ in grup), isaret) for isaret, grup in groupby(zip(parca, isaretli), lambda c: c[1])]


def _parca(icerik: str, aranan: str | None, genislik: int = 240, en_az: int = 3) -> str:
    """Mesajın aranan kelime çevresindeki kısmı."""
    tek = " ".join(icerik.split())
    if len(tek) <= genislik:
        return tek
    yer = -1
    if aranan:
        normal = normallestir(tek)  # uzunluk korunur: karakter başına çeviri
        for k in normallestir(aranan).split():
            if len(k) >= en_az and (yer := normal.find(k)) >= 0:
                break
    bas = max(0, yer - genislik // 3) if yer >= 0 else 0
    return ("…" if bas else "") + tek[bas: bas + genislik] + ("…" if bas + genislik < len(tek) else "")
