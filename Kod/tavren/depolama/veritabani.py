"""Kasa veritabanı: SQLite bağlantısı ve sıralı şema göçleri.

Her göç bir kez çalışır; `PRAGMA user_version` hangi göçe kadar gelindiğini tutar.
Yeni tablo/sütun = listenin sonuna yeni göç. Eski göçler asla değiştirilmez.
"""

from __future__ import annotations

import logging
import re
import sqlite3
from datetime import datetime
from pathlib import Path

from tavren.depolama.metin import normallestir

log = logging.getLogger(__name__)

GOCLER: list[str] = [
    # 1 — arşiv: her mesaj birebir. Bölümler/etiketler/olgular v0.2-v0.3'te gelecek.
    """
    CREATE TABLE mesajlar (
        id          INTEGER PRIMARY KEY,
        zaman       TEXT    NOT NULL,              -- ISO 8601, UTC
        rol         TEXT    NOT NULL CHECK (rol IN ('kullanici', 'asistan', 'sistem', 'arac')),
        icerik      TEXT    NOT NULL,
        kanal       TEXT    NOT NULL DEFAULT 'cli', -- cli / web / telegram / ses
        model       TEXT,                           -- cevabı üreten model (asistan mesajlarında)
        ek          TEXT                            -- JSON: araç çağrısı vb.
    );
    CREATE INDEX mesajlar_zaman ON mesajlar (zaman);
    """,
    # 2 — v0.2 sürekli sohbet: bölümler, olgular (profil = kalıcı olgular), uzun vadeli özet.
    """
    CREATE TABLE bolumler (
        id              INTEGER PRIMARY KEY,
        durum           TEXT NOT NULL DEFAULT 'acik'
                        CHECK (durum IN ('acik', 'kapali', 'ozetlendi', 'katlandi')),
        baslangic       TEXT NOT NULL,             -- ilk mesajın zamanı (ISO, UTC)
        bitis           TEXT NOT NULL,             -- son mesajın zamanı
        kapanis_sebebi  TEXT,                      -- sessizlik / boyut
        ozet            TEXT,
        ozet_modeli     TEXT
    );
    ALTER TABLE mesajlar ADD COLUMN bolum_id INTEGER REFERENCES bolumler(id);
    CREATE INDEX mesajlar_bolum ON mesajlar (bolum_id);

    CREATE TABLE olgular (
        id          INTEGER PRIMARY KEY,
        zaman       TEXT    NOT NULL,
        tur         TEXT    NOT NULL,              -- tercih / karar / tarih / kisi / gorev / bilgi
        metin       TEXT    NOT NULL,
        kalici      INTEGER NOT NULL DEFAULT 0,    -- 1 = profil
        durum       TEXT    NOT NULL DEFAULT 'aktif' CHECK (durum IN ('aktif', 'eskidi', 'silindi')),
        bolum_id    INTEGER REFERENCES bolumler(id),
        kaynak      TEXT                           -- JSON: kaynak mesaj id listesi
    );

    CREATE TABLE uzun_ozetler (                    -- her katlamada yeni satır; en sonuncusu geçerli
        id          INTEGER PRIMARY KEY,
        zaman       TEXT    NOT NULL,
        icerik      TEXT    NOT NULL,
        son_bolum   INTEGER                        -- içine katlanan en yeni bölüm
    );
    """,
    # 3 — v0.3 etiketler + tam metin arama. `normal()` her bağlantıda Python'dan kaydedilir (metin.py).
    """
    CREATE TABLE etiketler (
        id          INTEGER PRIMARY KEY,
        tur         TEXT NOT NULL CHECK (tur IN ('kisi', 'yer', 'konu', 'proje', 'olay')),
        ad          TEXT NOT NULL,                 -- görünen ad
        zaman       TEXT NOT NULL
    );
    CREATE TABLE etiket_adlari (                   -- normalleştirilmiş ad + takma adlar (aramada eşleşir)
        etiket_id   INTEGER NOT NULL REFERENCES etiketler(id) ON DELETE CASCADE,
        ad          TEXT NOT NULL,
        PRIMARY KEY (etiket_id, ad)
    );
    CREATE INDEX etiket_adlari_ad ON etiket_adlari (ad);
    CREATE TABLE bolum_etiketleri (
        bolum_id    INTEGER NOT NULL REFERENCES bolumler(id),
        etiket_id   INTEGER NOT NULL REFERENCES etiketler(id) ON DELETE CASCADE,
        PRIMARY KEY (bolum_id, etiket_id)
    );
    ALTER TABLE bolumler ADD COLUMN etiketlendi INTEGER NOT NULL DEFAULT 0;

    -- Tam metin: normalleştirilmiş kopya, rowid = mesajlar.id. Trigram: kelime içinden de bulur.
    CREATE VIRTUAL TABLE mesajlar_fts USING fts5(icerik, tokenize = 'trigram');
    INSERT INTO mesajlar_fts (rowid, icerik) SELECT id, normal(icerik) FROM mesajlar;
    CREATE TRIGGER mesajlar_fts_ekle AFTER INSERT ON mesajlar BEGIN
        INSERT INTO mesajlar_fts (rowid, icerik) VALUES (new.id, normal(new.icerik));
    END;
    CREATE TRIGGER mesajlar_fts_sil AFTER DELETE ON mesajlar BEGIN
        DELETE FROM mesajlar_fts WHERE rowid = old.id;
    END;
    CREATE TRIGGER mesajlar_fts_degistir AFTER UPDATE OF icerik ON mesajlar BEGIN
        UPDATE mesajlar_fts SET icerik = normal(new.icerik) WHERE rowid = new.id;
    END;
    """,
    # 4 — v0.6 işlem günlüğü: dosya / komut / web işlemleri ve izin kararları.
    """
    CREATE TABLE islemler (
        id          INTEGER PRIMARY KEY,
        zaman       TEXT NOT NULL,
        arac        TEXT NOT NULL,
        girdi       TEXT,                          -- JSON
        sonuc       TEXT,                          -- kısaltılmış
        durum       TEXT NOT NULL CHECK (durum IN ('serbest', 'onaylandi', 'reddedildi', 'kapali', 'hata', 'yerlesik')),
        sure_ms     INTEGER
    );
    CREATE INDEX islemler_zaman ON islemler (zaman);
    """,
    # 5 — v0.9 hatırlatmalar ve zamanlanmış görevler (cekirdek/gorevler.py).
    """
    CREATE TABLE gorevler (
        id              INTEGER PRIMARY KEY,
        tur             TEXT NOT NULL CHECK (tur IN ('hatirlatma', 'gorev')),
        metin           TEXT NOT NULL,                 -- hatırlatma cümlesi ya da Asistan'nın kendine talimatı
        zaman           TEXT NOT NULL,                 -- bir sonraki çalışma (UTC ISO)
        ilk_zaman       TEXT NOT NULL,                 -- ilk kurulan zaman (aylık tekrarın günü buradan)
        tekrar          TEXT NOT NULL DEFAULT '',      -- '' / gunluk / haftaici / haftalik[:pzt,car] / aylik / aralik:<dk>
        durum           TEXT NOT NULL DEFAULT 'bekliyor'
                        CHECK (durum IN ('bekliyor', 'bitti', 'iptal', 'kacirildi')),
        kaynak          TEXT NOT NULL DEFAULT 'asistan', -- asistan / panel / cli
        olusturma       TEXT NOT NULL,
        son_calisma     TEXT,
        calisma_sayisi  INTEGER NOT NULL DEFAULT 0,
        son_hata        TEXT
    );
    CREATE INDEX gorevler_sira ON gorevler (durum, zaman);
    """,
    # 6 — v0.10 skill değişiklik kaydı (cekirdek/skiller.py): sessiz değişiklik olmasın.
    """
    CREATE TABLE skill_degisiklikleri (
        id          INTEGER PRIMARY KEY,
        zaman       TEXT NOT NULL,
        ad          TEXT NOT NULL,
        kaynak      TEXT NOT NULL,                 -- asistan / panel / cli
        islem       TEXT NOT NULL CHECK (islem IN ('olustur', 'degistir', 'sil')),
        eski        TEXT,                          -- dosyanın eski tam metni (olusturmada NULL)
        yeni        TEXT,                          -- yeni tam metin (silmede NULL)
        yedek       TEXT                           -- eski hâlin yedek dosyası (kasaya göreli)
    );
    CREATE INDEX skill_degisiklikleri_ad ON skill_degisiklikleri (ad);
    """,
    # 7 — v0.10.1 Web Push abonelikleri (istemciler/panel/bildirim.py) + görev başına Telegram tercihi.
    """
    CREATE TABLE bildirim_abonelikleri (
        id          INTEGER PRIMARY KEY,
        endpoint    TEXT NOT NULL UNIQUE,          -- tarayıcının push servisi adresi (Apple / Google / Mozilla)
        p256dh      TEXT NOT NULL,                 -- tarayıcının şifreleme anahtarı (base64url)
        auth        TEXT NOT NULL,
        cihaz       TEXT,                          -- panelin cihaz kimliği (görünürlük denetimi)
        ad          TEXT,                          -- gösterim adı (ör. "iPhone · Safari")
        olusturma   TEXT NOT NULL,
        son_basari  TEXT,
        son_hata    TEXT,
        hata_sayisi INTEGER NOT NULL DEFAULT 0
    );
    ALTER TABLE gorevler ADD COLUMN telegram INTEGER NOT NULL DEFAULT 1;
    """,
    # 8 — v0.10.2 token kullanımı (cekirdek/tokenler.py): her cevap ve arka plan hafıza işi; araç sonucunun boyutu.
    """
    CREATE TABLE token_kullanimi (
        id              INTEGER PRIMARY KEY,
        zaman           TEXT NOT NULL,
        tur             TEXT NOT NULL,             -- sohbet / hafiza
        ayrinti         TEXT,                      -- hafıza işinin adı (ozet / etiket / katlama)
        mesaj_id        INTEGER,                   -- sohbet: arşivdeki asistan mesajı
        kanal           TEXT,
        model           TEXT,
        girdi           INTEGER NOT NULL DEFAULT 0,
        cikti           INTEGER NOT NULL DEFAULT 0,
        onbellek_okuma  INTEGER NOT NULL DEFAULT 0,
        onbellek_yazma  INTEGER NOT NULL DEFAULT 0,
        dusunme         INTEGER NOT NULL DEFAULT 0,
        adimlar         TEXT,                      -- JSON: [{girdi, cikti, onbellek_okuma, onbellek_yazma, araclar}]
        maliyet_usd     REAL                       -- liste fiyatı karşılığı (abonelikte ödenmez)
    );
    CREATE INDEX token_kullanimi_zaman ON token_kullanimi (zaman);
    ALTER TABLE islemler ADD COLUMN tahmini_token INTEGER;
    """,
    # 9 — v0.11 Veyra_Alani/ → Asistan_Alani/ (cekirdek/kasa.py): bekleyen görev talimatlarındaki yollar.
    """
    UPDATE gorevler SET metin = replace(metin, 'Veyra_Alani', 'Asistan_Alani') WHERE durum = 'bekliyor';
    """,
    # 10 — v0.13.2 favori mesajlar (panel sohbetindeki ⋯ menüsü). Arşiv değişmez; favori ayrı tabloda.
    """
    CREATE TABLE IF NOT EXISTS favoriler (
        mesaj_id    INTEGER PRIMARY KEY REFERENCES mesajlar(id),
        zaman       TEXT NOT NULL
    );
    """,
    # 11 — v0.15 sesli arama ayrı oturum: arama mesajları sohbet arşivine girmez; döküm ayrı tabloda
    # (ses.arama_dokum_gun kadar tutulur). Olgunun kanalı: asistanın hafizaya_kaydet ile kaydettiği (sohbet/arama);
    # NULL = arka plan özetinden çıkarılan.
    """
    {olgular.kanal TEXT}
    CREATE TABLE IF NOT EXISTS aramalar (
        id          INTEGER PRIMARY KEY,
        kimlik      TEXT    NOT NULL UNIQUE,     -- tarayıcının arama kimliği
        baslangic   TEXT    NOT NULL,
        bitis       TEXT,
        mesaj_id    INTEGER                      -- sohbete düşen iz mesajı
    );
    CREATE TABLE IF NOT EXISTS arama_dokumu (
        id          INTEGER PRIMARY KEY,
        arama_id    INTEGER NOT NULL REFERENCES aramalar(id) ON DELETE CASCADE,
        zaman       TEXT    NOT NULL,
        rol         TEXT    NOT NULL,            -- kullanici / asistan
        icerik      TEXT    NOT NULL
    );
    CREATE INDEX IF NOT EXISTS arama_dokumu_arama ON arama_dokumu (arama_id);
    """,
    # 12 — v0.18 hafıza bakımı: olgu durumlarına 'arsiv' (prompta girmez, aramada bulunur) ve 'birlesti'
    # (yerine birleşik olgu geldi; birlesen_id) eklenir. CHECK değişemediği için tablo yeniden kurulur; satırlar aynen
    # taşınır. onem 1-5 (bakım modeli), kullanim = hafizada_ara'da bulunma sayısı. hafiza_bakim: her bakımın önerisi,
    # uygulanan değişiklikler (eski hâlleriyle, geri alma için) ve alınan yedek.
    """
    CREATE TABLE olgular_yeni (
        id          INTEGER PRIMARY KEY,
        zaman       TEXT    NOT NULL,
        tur         TEXT    NOT NULL,
        metin       TEXT    NOT NULL,
        kalici      INTEGER NOT NULL DEFAULT 0,
        durum       TEXT    NOT NULL DEFAULT 'aktif'
                    CHECK (durum IN ('aktif', 'eskidi', 'silindi', 'arsiv', 'birlesti')),
        bolum_id    INTEGER REFERENCES bolumler(id),
        kaynak      TEXT,
        kanal       TEXT,
        onem        INTEGER,
        kullanim    INTEGER NOT NULL DEFAULT 0,
        birlesen_id INTEGER,
        arsiv_sebebi TEXT
    );
    INSERT INTO olgular_yeni (id, zaman, tur, metin, kalici, durum, bolum_id, kaynak, kanal)
        SELECT id, zaman, tur, metin, kalici, durum, bolum_id, kaynak, kanal FROM olgular;
    DROP TABLE olgular;
    ALTER TABLE olgular_yeni RENAME TO olgular;
    CREATE INDEX IF NOT EXISTS olgular_durum ON olgular (durum);
    CREATE TABLE IF NOT EXISTS hafiza_bakim (
        id          INTEGER PRIMARY KEY,
        zaman       TEXT NOT NULL,                 -- öneri zamanı
        model       TEXT,
        durum       TEXT NOT NULL DEFAULT 'onizleme'
                    CHECK (durum IN ('onizleme', 'uygulandi', 'geri_alindi', 'vazgecildi')),
        oneri       TEXT NOT NULL,                 -- JSON: doğrulanmış öneri (birlestir / arsivle / kalicilik / onem)
        uygulanan   TEXT,                          -- JSON: yapılan değişiklikler + eski hâller
        yedek       TEXT,                          -- uygulamadan önce alınan veritabanı yedeği (kasaya göreli)
        uygulama    TEXT,                          -- uygulama zamanı
        geri_alma   TEXT,
        otomatik    INTEGER NOT NULL DEFAULT 0
    );
    """,
]


def _sutun_ekle(baglanti: sqlite3.Connection, betik: str) -> str:
    """`{tablo.sutun TÜR}` işaretini, sütun yoksa ALTER TABLE ADD COLUMN'a çevirir (SQLite'ta IF NOT EXISTS yok;
    göç yarıda kalıp yeniden çalışırsa ya da kopyalanmış şemada sütun zaten varsa hata vermesin)."""
    def cevir(m: re.Match) -> str:
        tablo, sutun, tur = m.group(1), m.group(2), m.group(3)
        var = any(s[1] == sutun for s in baglanti.execute(f"PRAGMA table_info({tablo})"))
        return "" if var else f"ALTER TABLE {tablo} ADD COLUMN {sutun} {tur};"
    return re.sub(r"\{(\w+)\.(\w+) ([^}]+)\}", cevir, betik)


def ac(yol: Path) -> sqlite3.Connection:
    yol.parent.mkdir(parents=True, exist_ok=True)
    baglanti = sqlite3.connect(yol)
    baglanti.row_factory = sqlite3.Row
    baglanti.create_function("normal", 1, normallestir, deterministic=True)
    baglanti.execute("PRAGMA journal_mode = WAL")
    baglanti.execute("PRAGMA busy_timeout = 5000")  # MCP sunucusu (ayrı süreç) da günlüğe yazar
    baglanti.execute("PRAGMA foreign_keys = ON")
    _goc_et(baglanti)
    return baglanti


def surum(baglanti: sqlite3.Connection) -> int:
    return baglanti.execute("PRAGMA user_version").fetchone()[0]


def _goc_yedegi(baglanti: sqlite3.Connection, mevcut: int) -> None:
    """v0.18: var olan veritabanında göç çalışmadan önce tam yedek (veritabanının yanındaki Yedekler/ klasörüne,
    `asistan_goc_<eski>-<yeni>_<zaman>.db`). Panel açıkken MCP süreci yeni kodla açılıp göçü çalıştırabildiği için
    (v0.18'de ana kasada böyle oldu) yedek koda değil buraya bağlı. Yedek alınamazsa göç yine yapılır, loglanır."""
    try:
        yol = Path(baglanti.execute("PRAGMA database_list").fetchone()[2] or "")
        if not yol.name:
            return  # bellek içi veritabanı
        klasor = yol.parent / "Yedekler"
        klasor.mkdir(parents=True, exist_ok=True)
        hedef = klasor / f"asistan_goc_{mevcut}-{len(GOCLER)}_{datetime.now():%Y-%m-%d_%H%M%S}.db"
        if not hedef.exists():
            yedek = sqlite3.connect(hedef)
            try:
                baglanti.backup(yedek)
            finally:
                yedek.close()
    except (sqlite3.Error, OSError) as e:
        log.warning("Göç öncesi yedek alınamadı: %s", e)


def _goc_et(baglanti: sqlite3.Connection) -> None:
    mevcut = surum(baglanti)
    if mevcut > len(GOCLER):
        raise RuntimeError(
            f"Veritabanı şema sürümü {mevcut}, bu Tavren en fazla {len(GOCLER)} biliyor."
        )
    if 0 < mevcut < len(GOCLER):
        _goc_yedegi(baglanti, mevcut)
    for no in range(mevcut, len(GOCLER)):
        # Her göç kendi işleminde; yarım kalırsa geri alınır.
        try:
            baglanti.executescript(
                "BEGIN;" + _sutun_ekle(baglanti, GOCLER[no]) + f"; PRAGMA user_version = {no + 1}; COMMIT;"
            )
        except sqlite3.Error:
            if baglanti.in_transaction:
                baglanti.rollback()
            raise
