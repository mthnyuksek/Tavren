"""Asistan araçlarının MCP sunucusu (stdio, bağımlılıksız).

Claude CLI bunu `--mcp-config` ile alt süreç olarak başlatır:
    python -m tavren.araclar.mcp_sunucu --kasa <kasa yolu> [--araclar ad1,ad2]
`--araclar` verilirse yalnızca o araçlar listelenir ve çalıştırılır.
Protokol: satır başına bir JSON-RPC 2.0 iletisi (MCP stdio taşıması). Desteklenen yöntemler:
initialize, ping, tools/list, tools/call. Bildirimler (id'siz) cevaplanmaz.
"""

from __future__ import annotations

import argparse
import base64
import json
import logging
import sys
from typing import Any

from tavren import __version__
from tavren.araclar import kayit
from tavren.cekirdek import onay
from tavren.araclar.kayit import AracBaglami
from tavren.cekirdek.ayarlar import Ayarlar
from tavren.cekirdek.kasa import Kasa
from tavren.depolama import veritabani
from tavren.hafiza.arama import Arama, AramaHatasi
from tavren.hafiza.arsiv import Arsiv
from tavren.hafiza.bolumler import Bolumler
from tavren.hafiza.etiketler import Etiketler

log = logging.getLogger("tavren.mcp")

SUNUCU_ADI = "asistan"
VARSAYILAN_PROTOKOL = "2025-06-18"


class Sunucu:
    def __init__(self, baglam: AracBaglami, izinli: tuple[str, ...] | None = None):
        self.baglam = baglam
        # Yerleşik araçlar (web) sağlayıcıda çalışır; burada sunulmaz.
        self.araclar = [t for t in kayit.tumu() if t.calistir is not None and (izinli is None or t.ad in izinli)]

    def isle(self, ileti: dict[str, Any]) -> dict[str, Any] | None:
        yontem, kimlik = ileti.get("method"), ileti.get("id")
        if kimlik is None:  # bildirim
            return None
        try:
            sonuc = self._yontem(yontem, ileti.get("params") or {})
        except _RpcHatasi as e:
            return {"jsonrpc": "2.0", "id": kimlik, "error": {"code": e.kod, "message": str(e)}}
        return {"jsonrpc": "2.0", "id": kimlik, "result": sonuc}

    def _yontem(self, yontem: str | None, p: dict[str, Any]) -> dict[str, Any]:
        if yontem == "initialize":
            return {
                "protocolVersion": p.get("protocolVersion") or VARSAYILAN_PROTOKOL,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": SUNUCU_ADI, "version": __version__},
            }
        if yontem == "ping":
            return {}
        if yontem == "tools/list":
            return {"tools": [{"name": t.ad, "description": t.aciklama, "inputSchema": t.model_semasi}
                              for t in self.araclar]}
        if yontem == "tools/call":
            arac = next((t for t in self.araclar if t.ad == p.get("name")), None)
            if arac is None:
                raise _RpcHatasi(-32602, f"Bilinmeyen araç: {p.get('name')}")
            try:
                metin, hata = kayit.calistir_denetimli(arac, self.baglam, p.get("arguments") or {})
            except AramaHatasi as e:
                metin, hata = f"Hata: {e}", True
            except Exception as e:  # sunucu çökmesin; model hatayı görsün
                log.exception("Araç hatası: %s", arac.ad)
                metin, hata = f"Beklenmeyen hata: {e}", True
            icerik = [{"type": "text", "text": str(metin)}]
            if isinstance(metin, kayit.GorselSonuc):  # v0.15.2: görsel modele resim olarak gider
                icerik += [{"type": "image", "data": base64.b64encode(veri).decode("ascii"), "mimeType": tur}
                           for tur, veri in metin.gorseller]
            return {"content": icerik, "isError": hata}
        raise _RpcHatasi(-32601, f"Bilinmeyen yöntem: {yontem}")


class _RpcHatasi(Exception):
    def __init__(self, kod: int, mesaj: str):
        super().__init__(mesaj)
        self.kod = kod


def arama_kur(kasa: Kasa) -> Arama:
    db = veritabani.ac(kasa.veritabani_yolu)
    arsiv = Arsiv(db)
    return Arama(db, Bolumler(db, Ayarlar(kasa)), Etiketler(db), arsiv)


def baglam_kur(kasa: Kasa) -> AracBaglami:
    from tavren import modlar
    modlar.kasa_ayarla(kasa.kok)
    b = AracBaglami(kasa=kasa, arama=arama_kur(kasa))
    if (isteyici := onay.ortamdan_isteyici()) is not None:  # ana Asistan sürecinin onay köprüsü
        b.onay_iste = isteyici
    b.kopru = onay.ortamdan_kopru()
    return b


def calistir(girdi, cikti, sunucu: Sunucu) -> None:
    for satir in girdi:
        satir = satir.strip()
        if not satir:
            continue
        try:
            ileti = json.loads(satir)
        except json.JSONDecodeError:
            cevap = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "JSON değil"}}
        else:
            cevap = sunucu.isle(ileti) if isinstance(ileti, dict) else None
        if cevap is not None:
            cikti.write(json.dumps(cevap, ensure_ascii=False) + "\n")
            cikti.flush()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="asistan-mcp")
    p.add_argument("--kasa", required=True)
    p.add_argument("--araclar", help="virgülle ayrılmış izinli araçlar (yoksa hepsi)")
    a = p.parse_args(argv)
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    kasa = Kasa.ac(a.kasa)
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        handlers=[logging.FileHandler(kasa.loglar / "mcp.log", encoding="utf-8")])
    izinli = tuple(a for a in (a.araclar or "").split(",") if a) or None
    calistir(sys.stdin, sys.stdout, Sunucu(baglam_kur(kasa), izinli))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
