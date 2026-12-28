"""Ajanlar modu testleri için sahte `opencode` (model ve hesap yok). Olay biçimi opencode 1.19.6'nın gerçek
çıktısından alındı. Davranış görev metnindeki sözcükle seçilir; gelen argüman/ortam/klasör cagri.json'a yazılır."""
import json
import os
import sys
import time

arg = sys.argv[1:]
if arg[:1] == ["models"]:
    print("opencode/big-pickle\nopencode/a-free\nopencode/ucretli\nopencode/b-free")
    sys.exit()
gorev = sys.stdin.buffer.read().decode("utf-8")
with open(os.environ["SAHTE_CAGRI"], "w", encoding="utf-8") as f:
    json.dump({"arg": arg, "gorev": gorev, "cwd": os.getcwd(),
               "ortam": {a: d for a, d in os.environ.items() if a == "PWD" or a.startswith("OPENCODE_")}}, f)


def yaz(tur, **p):
    ek = p if tur == "error" else {"part": p}
    print(json.dumps({"type": tur, "timestamp": 1, "sessionID": "ses_1", **ek}, ensure_ascii=False), flush=True)


if "HATA" in gorev:
    yaz("error", error={"name": "APIError", "data": {"message": "model yok", "statusCode": 401}})
    sys.exit(1)
if "SINIR" in gorev:
    sys.stderr.write('timestamp=x level=ERROR message="stream error" providerID=o error.error="AI_APICallError: dolu"\n')
    sys.stderr.flush()
    time.sleep(60)
yaz("step_start", type="step-start")
yaz("tool_use", tool="read", state={"status": "completed", "input": {"filePath": "a.txt"}})
yaz("tool_use", tool="read", state={"status": "error", "input": {"filePath": ".env"},
                                    "error": "The user has specified a rule which prevents you from using this"})
yaz("step_finish", reason="tool-calls", cost=0.01)
if "YARIM" in gorev:  # izin sorusu reddedilince gerçek program da böyle, 0 koduyla kapanır
    sys.exit(0)
yaz("step_start", type="step-start")
yaz("text", text="Bitti, çğış.")
yaz("step_finish", reason="length" if "UZUN" in gorev else "stop", cost=0.02)
if "ASILI" in gorev:  # gerçek programda görüldü: iş bitti, süreç kapanmadı
    time.sleep(60)
