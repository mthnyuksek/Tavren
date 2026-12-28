"""Ajanlar modu testleri için sahte `codex exec --json` ve `gemini --output-format stream-json` (model ve hesap yok).
İlk argüman hangisi olduğunu söyler. Olay adları ve alanları codex 0.166.0 ikilisindeki adlardan ve gemini 0.66.0
paketinin kodundan alındı; gerçek bir çalışmanın çıktısı DEĞİLDİR. Davranış görevdeki sözcükle seçilir."""
import json
import os
import sys
import time

hangi, arg = sys.argv[1], sys.argv[2:]
gorev = sys.stdin.buffer.read().decode("utf-8")
with open(os.environ["SAHTE_CAGRI"], "w", encoding="utf-8") as f:
    json.dump({"arg": arg, "gorev": gorev, "cwd": os.getcwd()}, f)


def yaz(tur, **alanlar):
    print(json.dumps({"type": tur, **alanlar}, ensure_ascii=False), flush=True)


def tuhaf():
    print("düz yazı, JSON değil\n[1, 2]\nnull", flush=True)
    yaz("gelecekte.eklenen", x=1)


def codex():
    tuhaf()
    yaz("item.completed", item="nesne değil")
    yaz("item.completed", item={"id": "i9", "type": "yeni_tur"})
    yaz("turn.failed", error="nesne değil")
    yaz("thread.started", thread_id="t-1")
    yaz("turn.started")
    if "COK" in gorev:
        sys.stderr.write("stream disconnected\n")
        sys.exit(1)
    if "HATA" in gorev:
        yaz("error", message="Reconnecting... 1/5")
        yaz("turn.failed", error={"message": "usage limit"})
        sys.exit(1)
    if "BEKLE" in gorev:
        time.sleep(60)
    yaz("item.completed", item={"id": "i0", "type": "reasoning", "text": "düşünce"})
    for tur, durum in (("item.started", "in_progress"), ("item.completed", "completed")):
        yaz(tur, item={"id": "i1", "type": "command_execution", "command": "git status", "status": durum})
    yaz("item.completed", item={"id": "i2", "type": "command_execution", "command": "rm x", "status": "declined"})
    yaz("item.completed", item={"id": "i3", "type": "file_change", "status": "completed",
                                "changes": [{"path": "a.py", "kind": "add"}, {"path": "b.py", "kind": "update"}]})
    yaz("error", message="Reconnecting... 1/5")
    yaz("item.completed", item={"id": "i4", "type": "agent_message", "text": "Bitti, çğış."})
    yaz("turn.completed", usage={"input_tokens": 1, "output_tokens": 1})


def gemini():
    tuhaf()
    yaz("tool_use", tool_name="x", tool_id={"nesne": 1}, parameters=[1])
    yaz("init", session_id="g-1", model="gemini-x")
    yaz("message", role="user", content=gorev)
    if "HATA" in gorev:
        yaz("error", severity="error", message="kota doldu")
        yaz("result", status="error", stats={})
        sys.exit(1)
    if "GIRIS" in gorev:  # kimlik yoksa akışa bir şey yazmadan kapanır
        sys.stderr.write("Please set an Auth method\n")
        sys.exit(41)
    yaz("message", role="assistant", content="Önce ", delta=True)
    yaz("message", role="assistant", content="bakıyorum.", delta=True)
    yaz("tool_use", tool_name="read_file", tool_id="a1", parameters={"file_path": "a.txt"})
    yaz("tool_result", tool_id="a1", status="success", output="x")
    yaz("tool_use", tool_name="run_shell_command", tool_id="a2", parameters={"command": "dir"})
    yaz("tool_result", tool_id="a2", status="error", error={"type": "policy_violation", "message": "denied"})
    yaz("message", role="assistant", content="Bitti, ", delta=True)
    yaz("message", role="assistant", content="çğış.", delta=True)
    yaz("result", status="success", stats={"total_tokens": 3})


{"codex": codex, "gemini": gemini}[hangi]()
