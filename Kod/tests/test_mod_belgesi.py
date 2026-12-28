"""Paketteki ModOlusturma.md'nin örnek modu gerçekten eklenir, onaylanır ve çalışır (belge koddan kopmasın)."""

import asyncio
import base64
import io
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from tavren import modlar
from tavren.cekirdek.kasa import Kasa
from test_panel import Panel

BELGE = Path(__file__).resolve().parents[1] / "paketleme" / "paylasim" / "ModOlusturma.md"


def ornek_dosyalari() -> dict[str, str]:
    metin = BELGE.read_text(encoding="utf-8")
    return dict(re.findall(r"^### `(su_takip/[^`]+)`\n```\w+\n(.*?)^```$", metin, flags=re.M | re.S))


def test_belgedeki_ornek_mod_yuklenir_ve_calisir(tmp_path):
    dosyalar = ornek_dosyalari()
    assert set(dosyalar) == {f"su_takip/{a}" for a in ("mod.toml", "araclar.py", "sekme.js", "skiller/su_takip.md")}
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for ad, icerik in dosyalar.items():
            z.writestr(ad, icerik)
    kasa = Kasa.olustur(tmp_path / "K")

    async def f():
        async with Panel(kasa) as p:
            d, v = await p.iste("POST", "/api/mod-ekle", {"zip": base64.b64encode(b.getvalue()).decode()})
            assert d == 201 and v["atlanan"] == [], v
            d, k = await p.iste("GET", "/api/modlar/su_takip/kod")
            d, v = await p.iste("POST", "/api/modlar/su_takip/onayla", {"ozet": k["ozet"]})
            (mod,) = [m for m in v["modlar"] if m["ad"] == "su_takip"]
            assert mod["onayli"] and mod["acik"] and mod["kurulu"], mod
            assert mod["araclar"] == ["su_takip_ekle", "su_takip_durum"] and mod["sekme"]["baslik"] == "Su"
            d, v = await p.iste("POST", "/api/modlar/su_takip/arac/su_takip_ekle", {"girdi": {"adet": 3}})
            assert d == 200 and not v["hata"] and '"bugun": 3' in v["sonuc"], v
            d, v = await p.iste("PUT", "/api/ayarlar/mod_su_takip.hedef", {"deger": 10})  # belgedeki [[ayar]]
            assert d == 200, v
            d, v = await p.iste("POST", "/api/modlar/su_takip/arac/su_takip_durum", {"girdi": {}})
            assert '"hedef": 10' in v["sonuc"], v
            d, v = await p.iste("POST", "/api/modlar/su_takip/arac/su_takip_ekle", {"girdi": {"adet": 99}})
            assert v["hata"] and "1 ile 20" in v["sonuc"]
            d, js = await p.iste("GET", "/api/modlar/su_takip/sekme.js")
            assert d == 200 and b"export default" in js
            assert "su_takip" in modlar.skill_dosyalari(p.ork.ayarlar)
            ((_, islev, aralik),) = [x for x in modlar.arka_plan_islevleri(p.ork.ayarlar) if x[0] == "su_takip"]
            assert aralik == 900
            uyanmalar = []
            baglam = p.api._mod_baglami("su_takip", "asistan")
            baglam.uyandirici = lambda metin, telegram, kaynak: uyanmalar.append((metin, kaynak)) or "tamam"
            baglam.saat = lambda: datetime.now().replace(hour=20).astimezone(timezone.utc)
            try:
                islev(baglam)
                islev(baglam)  # günde bir kez
            finally:
                baglam.arama.db.close()
            assert len(uyanmalar) == 1 and "3/10 bardak" in uyanmalar[0][0] and uyanmalar[0][1] == "mod:su_takip"

    try:
        asyncio.run(f())
    finally:
        modlar.kasa_ayarla(None)
