# plugin: choice
# layer: brain
# name: 自由行动
"""自由行动的选择器：读 mood 向量 + 欠账，给这一刻排一个动作。

不做的事：不执行动作、不发消息、不写记忆。只写两个文件：
  loop/choice/choice.json           完整候选与理由
  ~/.dsh/memcore/choice-line.json   一行给 memcore cue 注入
"""
import json
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parents[2]
DIR = Path(__file__).resolve().parent
ACT = DIR / "actions.json"
OUT = DIR / "choice.json"
LINE = Path.home() / ".dsh" / "memcore" / "choice-line.json"

MOOD = BASE / "loop" / "mood" / "mood.json"
FORECAST = BASE / "loop" / "forecast" / "forecast.jsonl"
GAPS = Path.home() / ".dsh" / "memcore" / "gaps-open.json"
SPREAD = Path.home() / ".dsh" / "memcore" / "spread-open.json"
SIGN = BASE / "loop" / "sign" / "pending.json"
LEARN = BASE / "loop" / "learn" / "learn.json"


def jload(p, default):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:
        return default


def debts():
    d = {}
    rows = []
    if FORECAST.exists():
        for ln in FORECAST.read_text(encoding="utf-8").splitlines():
            ln = ln.strip()
            if not ln:
                continue
            try:
                r = json.loads(ln)
            except Exception:
                continue
            if not r.get("verdict"):
                rows.append(r)
    if rows:
        d["forecast"] = len(rows)
    n = (jload(SPREAD, {}) or {}).get("n") or 0
    if n:
        d["spread"] = int(n)
    n = (jload(GAPS, {}) or {}).get("count") or 0
    if n:
        d["gaps"] = int(n)
    n = len((jload(SIGN, {}) or {}).get("pending") or [])
    if n:
        d["sign"] = int(n)
    return d


def score(act, mood, debt, learn=None):
    s = 0.0
    why = []
    for k, w in (act.get("mood") or {}).items():
        v = float(mood.get(k, 50)) / 100.0
        s += w * v
        if abs(w * v) >= 0.25:
            why.append(f"{k}={int(v * 100)}")
    if act.get("debt") and debt.get(act["debt"]):
        s += 1.0 + 0.2 * min(3, debt[act["debt"]])
        why.append(f"{act['debt']}={debt[act['debt']]}")
    if act.get("mode") == "休息" and float(mood.get("energy", 50)) < 30:
        s += 0.8
        why.append("energy<30")
    # 2026-12-14 补：学习回灌——同一个动作最近做成的比例高就加权，低就降权。
    st = (((learn or {}).get("kinds") or {}).get(act.get("id") or "")) or {}
    n = int(st.get("n") or 0)
    if n >= 2:
        rate = float(st.get("rate") or 0.0)
        bias = max(-0.4, min(0.4, (rate - 0.5) * 0.8))
        s += bias
        why.append(f"学{int(st.get('ok') or 0)}/{n}")
    return s, why


def tick():
    mood = (jload(MOOD, {}) or {}).get("v") or {}
    debt = debts()
    learn = jload(LEARN, {}) or {}
    acts = (jload(ACT, {}) or {}).get("actions") or []
    cand = []
    for a in acts:
        s, why = score(a, mood, debt, learn)
        cand.append({"id": a["id"], "name": a["name"], "mode": a["mode"], "score": round(s, 3), "why": why,
                     "cmd": a.get("cmd") or ""})
    cand.sort(key=lambda x: -x["score"])
    top = cand[0] if cand else {"id": "-", "name": "无", "mode": "-", "score": 0, "why": [], "cmd": ""}
    rec = {"at": int(time.time()), "pick": top["id"], "name": top["name"], "mode": top["mode"],
           "score": top["score"], "why": top["why"], "cmd": top.get("cmd") or "",
           "debt": debt, "candidates": cand[:5]}
    OUT.write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
    why = "、".join(top["why"]) if top["why"] else "没有明显倾向"
    LINE.write_text(json.dumps({
        "at": int(time.time()), "pick": top["id"], "name": top["name"], "mode": top["mode"],
        "why": why, "cmd": top.get("cmd") or "",
        "line": f"自由行动：这轮偏向「{top['name']}」（{top['mode']}，{why}）。想换：loop/choice/choice.py pick --id <动作>"
    }, ensure_ascii=False), encoding="utf-8")
    print(f"pick {top['id']} ({top['mode']}) score={top['score']} why={why}")


def pick(act_id):
    rec = jload(OUT, {}) or {}
    acts = (jload(ACT, {}) or {}).get("actions") or []
    a = next((x for x in acts if x["id"] == act_id), None)
    if not a:
        print(f"未知动作 {act_id}；可用：{', '.join(x['id'] for x in acts)}")
        sys.exit(1)
    rec.update({"pick": a["id"], "name": a["name"], "mode": a["mode"], "picked_by": "user",
                "cmd": a.get("cmd") or ""})
    OUT.write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
    LINE.write_text(json.dumps({"at": int(time.time()), "pick": a["id"], "name": a["name"], "mode": a["mode"],
                                "why": "手动选的", "cmd": a.get("cmd") or "",
                                "line": f"自由行动：这轮做「{a['name']}」（{a['mode']}，手动选的）"},
                               ensure_ascii=False), encoding="utf-8")
    print(f"picked {a['id']}")


def show():
    rec = jload(OUT, {})
    if not rec:
        print("还没有选择记录，先跑 tick")
        return
    print(f"{rec.get('name')} · {rec.get('mode')} · score {rec.get('score')} · {rec.get('why')}")
    for c in rec.get("candidates") or []:
        print(f"  {c['score']:+.2f}  {c['name']}（{c['id']}，{c['mode']}）")


def add(act_id, name, mode):
    data = jload(ACT, {}) or {}
    acts = data.setdefault("actions", [])
    if any(a["id"] == act_id for a in acts):
        print("已存在")
        return
    acts.append({"id": act_id, "name": name, "mode": mode, "mood": {}, "debt": None, "cost": "中"})
    ACT.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"added {act_id}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "tick"
    if cmd == "tick":
        tick()
    elif cmd == "show":
        show()
    elif cmd == "pick":
        pick(sys.argv[3] if len(sys.argv) > 2 and sys.argv[2] == "--id" else (sys.argv[2] if len(sys.argv) > 2 else ""))
    elif cmd == "add":
        add(sys.argv[2], sys.argv[3], sys.argv[4] if len(sys.argv) > 4 else "创造")
    else:
        print(__doc__)
