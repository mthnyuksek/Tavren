"""Testler için sahte `claude -p --input-format stream-json ...` süreci.

Cevap: "[<tur>] <mesaj>" (+ " (tohumlu)" mesajın başında konuşma dökümü varsa (v0.17.3; döküm yanıta girmez), + " (araçlı)" MCP verildiyse,
+ " (önbelleksiz)" DISABLE_PROMPT_CACHING ortamdaysa).
Özel mesajlar: COK_BIR_KEZ, YARIM, HATA, SESSIZ, UZUN, LIMIT.
"""

import json
import os
import sys
import time
from pathlib import Path


def yaz(o):
    sys.stdout.write(json.dumps(o, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main():
    sys.stdout.reconfigure(encoding="utf-8")  # gerçek claude da UTF-8 yazar
    sys.stdin.reconfigure(encoding="utf-8")
    arg = sys.argv[1:]
    sistem = Path(arg[arg.index("--system-prompt-file") + 1]).read_text(encoding="utf-8")
    model = arg[arg.index("--model") + 1]
    tohumlu = False
    aracli = "--mcp-config" in arg
    tur = 0
    maliyet = 0.0
    for satir in sys.stdin:
        icerik = json.loads(satir)["message"]["content"]
        if "# Konuşmanın şimdiye kadarki kısmı" in icerik:  # tohum: döküm + "# Yeni mesaj" + asıl mesaj
            tohumlu = True
            icerik = icerik.split("Kullanıcının şimdi yazdığı (buna cevap ver):\n\n", 1)[1]
        tur += 1
        yaz({"type": "system", "subtype": "init", "model": f"sahte-{model}"})

        if icerik == "COK_BIR_KEZ":
            isaret = Path("cokme_isareti")
            if not isaret.exists():
                isaret.write_text("x")
                sys.exit(3)
        if icerik == "SESSIZ":
            time.sleep(60)
        if icerik == "SESSIZ_BIR_KEZ":  # v0.19.4: ilk süreçte sessiz, yeniden denemede cevap verir
            isaret = Path("sessiz_isareti")
            if not isaret.exists():
                isaret.write_text("x")
                time.sleep(60)
        if icerik == "YENIDEN_DENE":
            # v0.19.4: gerçek claude 2.1.x'in askıda bağlantıda yazdığı satırlar; tur hiç ilerlemez.
            for deneme in range(1, 200):
                yaz({"type": "system", "subtype": "api_retry", "attempt": deneme, "max_retries": 10,
                     "retry_delay_ms": 300, "error_status": None, "error": "unknown",
                     "no_response": {"waited_ms": 60000, "retry_wait_ms": 300}})
                yaz({"type": "rate_limit_event", "rate_limit_info": {"status": "allowed"}})
                time.sleep(0.2)
        if icerik in ("UZUN_ARAC", "ARAC_SONRASI_SESSIZ"):
            # Araç çalışırken satır gelmez; sonuç geldikten sonraki sessizlik yine zaman aşımıdır.
            yaz({"type": "stream_event", "event": {"type": "content_block_start", "content_block": {
                "type": "tool_use", "id": "t1", "name": "mcp__asistan__x"}}})
            if icerik == "UZUN_ARAC":
                time.sleep(2)
            yaz({"type": "user", "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "t1", "content": "tamam"}]}})
            if icerik == "ARAC_SONRASI_SESSIZ":
                time.sleep(60)
            yaz({"type": "result", "subtype": "success", "is_error": False, "result": "bitti",
                 "usage": {"input_tokens": 1, "output_tokens": 1}})
            continue
        if icerik.startswith("YAVAS"):
            # v0.19.4: uzun ama ilerleyen tur (her 0.3 sn'de metin); YAVAS_ARACLI önce araç çağırır.
            if icerik == "YAVAS_ARACLI":
                yaz({"type": "stream_event", "event": {"type": "content_block_start",
                                                       "content_block": {"type": "tool_use", "name": "mcp__asistan__x"}}})
            for _ in range(8):
                time.sleep(0.3)
                yaz({"type": "stream_event", "event": {"type": "content_block_delta",
                                                       "delta": {"type": "text_delta", "text": "."}}})
            yaz({"type": "result", "subtype": "success", "is_error": False, "result": "........",
                 "usage": {"input_tokens": 1, "output_tokens": 1}})
            continue
        if icerik == "LIMIT":
            yaz({"type": "rate_limit_event", "rate_limit_info": {"status": "rejected"}})
            yaz({"type": "result", "subtype": "error", "is_error": True, "result": "usage limit reached"})
            continue
        if icerik == "HATA":
            yaz({"type": "result", "subtype": "error", "is_error": True, "result": "bir şey bozuldu"})
            continue

        if icerik == "ADIMLI":
            # Gerçek claude 2.1.x akışı (Haiku denemesinden): adım başına message_start + message_delta,
            # result.usage turun toplamı, total_cost_usd liste fiyatı karşılığı.
            def ev(e):
                yaz({"type": "stream_event", "event": e})
            ev({"type": "message_start", "message": {"usage": {"input_tokens": 2, "cache_creation_input_tokens": 3000,
                                                               "cache_read_input_tokens": 1000, "output_tokens": 1}}})
            ev({"type": "content_block_start", "content_block": {"type": "tool_use", "name": "mcp__asistan__hafizada_ara"}})
            ev({"type": "message_delta", "usage": {"input_tokens": 2, "cache_creation_input_tokens": 3000,
                                                   "cache_read_input_tokens": 1000, "output_tokens": 50}})
            ev({"type": "message_start", "message": {"usage": {"input_tokens": 3, "cache_creation_input_tokens": 600,
                                                               "cache_read_input_tokens": 4000, "output_tokens": 1}}})
            ev({"type": "content_block_delta", "delta": {"type": "text_delta", "text": "buldum"}})
            ev({"type": "message_delta", "usage": {"input_tokens": 3, "cache_creation_input_tokens": 600,
                                                   "cache_read_input_tokens": 4000, "output_tokens": 70,
                                                   "output_tokens_details": {"thinking_tokens": 20}}})
            maliyet += 0.0123  # gerçek claude gibi: total_cost_usd süreç boyunca birikir
            yaz({"type": "result", "subtype": "success", "is_error": False, "result": "buldum", "total_cost_usd": maliyet,
                 "usage": {"input_tokens": 5, "output_tokens": 120, "cache_read_input_tokens": 5000,
                           "cache_creation_input_tokens": 3600, "output_tokens_details": {"thinking_tokens": 20}}})
            continue

        metin = (f"[{tur}] {icerik}" + (" (tohumlu)" if tohumlu else "") + (" (araçlı)" if aracli else "")
                 + (" (önbelleksiz)" if os.environ.get("DISABLE_PROMPT_CACHING") else ""))
        yarisi = len(metin) // 2
        for parca in (metin[:yarisi], metin[yarisi:]):
            yaz({"type": "stream_event", "event": {"type": "content_block_delta",
                                                   "delta": {"type": "text_delta", "text": parca}}})
            if icerik == "YARIM":
                sys.exit(4)
        yaz({"type": "rate_limit_event", "rate_limit_info": {
            "status": "allowed", "unifiedWindows": {"five_hour": {"utilization": 0.25}}}})
        girdi = 500_000 if icerik == "UZUN" else 10
        yaz({"type": "result", "subtype": "success", "is_error": False, "result": metin,
             "usage": {"input_tokens": girdi, "output_tokens": 5,
                       "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}})


if __name__ == "__main__":
    main()
