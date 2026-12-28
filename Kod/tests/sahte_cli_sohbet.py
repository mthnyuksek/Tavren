"""Gemini CLI ve opencode taklidi (test_cli_saglayicilar). Olay biçimleri gerçek programların (gemini 0.66.0, opencode
1.19.6) yerel sahte sunucuya karşı çıktısından alındı. Çağrı SAHTE_CLI_KAYIT dosyasına yazılır, kip SAHTE_CLI_KIP."""

import json
import os
import sys
import time
from pathlib import Path

arg = sys.argv[1:]
if arg == ["models"]:
    print("opencode/ucretli\nopencode/a-free\nbozuk satir\nopenrouter/x/y:free")
    sys.exit()
girdi = sys.stdin.buffer.read().decode("utf-8")
kayit = Path(os.environ["SAHTE_CLI_KAYIT"])
sayi = json.loads(kayit.read_text(encoding="utf-8"))["sayi"] + 1 if kayit.exists() else 1
ayar = Path(".gemini/settings.json")
sistem = os.environ.get("GEMINI_SYSTEM_MD")
kayit.write_text(json.dumps({
    "argv": arg, "stdin": girdi, "cwd": os.getcwd(), "ortam": dict(os.environ), "sayi": sayi,
    "ayar": json.loads(ayar.read_text(encoding="utf-8")) if ayar.exists() else None,
    "kural": Path(arg[arg.index("--policy") + 1]).read_text(encoding="utf-8") if "--policy" in arg else None,
    "sistem": Path(sistem).read_text(encoding="utf-8") if sistem else None}), encoding="utf-8")
kip = os.environ.get("SAHTE_CLI_KIP", "")


def yaz(tur, **p):
    print(json.dumps({"type": tur, **p}, ensure_ascii=False), flush=True)


def hata(metin):
    print(metin, file=sys.stderr, flush=True)


if arg[0] == "run":
    if kip == "kilitli" and sayi == 1:
        hata("\x1b[91mError: \x1b[0mUnexpected error\ndatabase is locked")
        sys.exit(1)
    if kip == "limit":
        hata('timestamp=x level=ERROR message="stream error" modelID=m small=false error.error="AI_APICallError: Free '
             'usage limit reached. ' + "x" * 600 + '"')
        time.sleep(60)
    if kip == "giris":
        yaz("error", error={"name": "APIError", "data": {"message": "no key sk-gizligizli1", "statusCode": 401}})
        sys.exit(1)
    if kip == "yabanci":
        yaz("tool_use", part={"tool": "bash", "state": {"status": "completed", "input": {"command": "x"}}})
    yaz("step_start", part={})
    yaz("tool_use", part={"tool": "asistan_dosya_oku", "state": {"status": "completed", "input": {"yol": "Alan/a.md"}}})
    yaz("step_finish", part={"reason": "tool-calls", "cost": 0.01, "tokens": {"input": 10, "output": 2, "reasoning": 1,
                                                                              "cache": {"read": 5, "write": 0}}})
    yaz("text", part={"text": "Bitti, çğış."})
    yaz("step_finish", part={"reason": "stop", "cost": 0.02, "tokens": {"input": 20, "output": 3}})
    time.sleep(60)  # gerçek program bazen iş bitince kapanmıyor
else:
    if kip == "kural":
        hata("[USER] Policy file error in kural.toml:")
    if kip == "limit":
        for i in range(1, 4):
            hata(f"Attempt {i} failed with status 429. Retrying with backoff... RESOURCE_EXHAUSTED")
        time.sleep(60)
    if kip == "giris":
        hata("Error authenticating: IneligibleTierError: This client is no longer supported for Gemini Code Assist")
        time.sleep(60)
    yaz("init", session_id="s", model="gemini-gercek")
    ad = "run_shell_command" if kip == "yabanci" else "mcp_asistan_dosya_oku"
    yaz("tool_use", tool_name=ad, tool_id="1", parameters={"yol": "Alan/a.md"})
    yaz("tool_result", tool_id="1", status="success")
    yaz("message", role="user", content="soru")
    yaz("message", role="assistant", content="Bitti, ", delta=True)
    yaz("message", role="assistant", content="çğış.", delta=True)
    if kip == "kural":
        time.sleep(0.3)
    yaz("result", status="success", stats={"input_tokens": 30, "cached": 5, "output_tokens": 6})
