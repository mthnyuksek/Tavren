"""`codex exec --json` taklidi (test_baglantilar): çağrıyı SAHTE_CODEX_KAYIT dosyasına yazar, olay satırları basar."""

import json
import os
import sys
import time

girdi = sys.stdin.buffer.read().decode("utf-8")
if yol := os.environ.get("SAHTE_CODEX_KAYIT"):
    with open(yol, "w", encoding="utf-8") as f:
        json.dump({"argv": sys.argv[1:], "stdin": girdi, "ortam": {a: d for a, d in os.environ.items()
                   if "OPENAI" in a or "CODEX" in a or a.startswith("ASISTAN_ONAY")}}, f)


def yaz(**o):
    print(json.dumps(o), flush=True)


kip = os.environ.get("SAHTE_CODEX_KIP", "")
yaz(type="thread.started", thread_id="t")
yaz(type="turn.started")
if kip == "limit":
    yaz(type="error", message="stream error")
    yaz(type="turn.failed", error={"message": "You've hit your usage limit."})
    sys.exit(1)
if kip == "kapan":
    print("bir seyler bozuldu", file=sys.stderr)
    sys.exit(2)
if kip == "takil":
    time.sleep(60)
yaz(type="item.completed", item={"type": "agent_message", "text": "Bakıyorum."})
yaz(type="item.started", item={"type": "mcp_tool_call", "tool": "dosya_oku", "arguments": {"yol": "Alan/not.txt"}})
yaz(type="item.completed", item={"type": "web_search", "query": "hava durumu"})
yaz(type="item.completed", item={"type": "agent_message", "text": "Merhaba."})
yaz(type="turn.completed", usage={"input_tokens": 100, "cached_input_tokens": 60, "output_tokens": 7})
