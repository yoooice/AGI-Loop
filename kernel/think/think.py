# -*- coding: utf-8 -*-
# plugin: think
# layer: brain
# name: 思考

"""主动思考：从已有记忆里长出新东西，产出必须过「人机共判」这道闸。

前提（2026-12-05 用户定的）：
  思考只能发生在已有记忆上。人类无法想象认知以外的事，同理。
  两种模式：
    review —— 重新审视一条记忆：它还成立吗、有没有反例、能改得更准吗
    remix  —— 把不相干的两三条记忆打乱重组，论证可行性

判决（用户 2026-12-05 21:13 定的）：
  可行性由 AI 和人类共同判决。只由产出一方判，容易把自己绕进死路还得出错误判决。
  所以每条思考有两个判决位：
    self  —— 我的自评（hold / weak / solid），只用来排序，**不能当通过**
    human —— 他的裁决（kill / hmm / go），决定这条去留
  只有 human=go 的才允许进下一步动作；self=solid 而 human=kill 的，全部计入 "自评不可靠" 的统计。

用法：
    python think.py --cue                 # 抽一条素材（review）
    python think.py --cue --mode remix    # 抽两三条不相干素材
    python think.py --record --id t-xxxx --claim "..." --probe "..." --relates "..." --self solid
    python think.py --settle --id t-xxxx --verdict kill --note "..." --by human
    python think.py --list [--pending]
    python think.py --stats
"""
from __future__ import annotations

import argparse
import json
import random
import re
import time
import uuid
from pathlib import Path

import sys as _sys

_sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import BASE as WORK, MEM, WIKI_DIR  # noqa: E402

STORE = WORK / "loop" / "think" / "thinking.jsonl"
EPISODES = MEM / "episodes.jsonl"
WIKI = WIKI_DIR or (WORK / "memory" / "认识")
MOOD_DIR = WORK / "loop" / "mood"


def _mood() -> dict:
    """读情绪参数层的快照。参数不是结论，只记当时的值。"""
    import importlib.util
    spec = importlib.util.spec_from_file_location("moodmod", MOOD_DIR / "mood.py")
    if spec is None or spec.loader is None:
        return {"dims": {}, "level": 0.0, "peak": "", "over": False, "cooled": True}
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    st = mod.load()
    return mod.snapshot(st)


SELF = ("hold", "weak", "solid")
HUMAN = ("kill", "hmm", "go")


def load() -> list[dict]:
    if not STORE.exists():
        return []
    out = []
    for line in STORE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return out


def append(rec: dict) -> None:
    STORE.parent.mkdir(parents=True, exist_ok=True)
    with STORE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def rewrite(recs: list[dict]) -> None:
    STORE.parent.mkdir(parents=True, exist_ok=True)
    with STORE.open("w", encoding="utf-8") as f:
        for r in recs:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def new_id() -> str:
    return "t-" + uuid.uuid4().hex[:8]


# ---------- 素材 ----------

def _episodes_turns(min_len: int = 80) -> list[dict]:
    if not EPISODES.exists():
        return []
    out = []
    for line in EPISODES.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        x = e.get("x") or ""
        role = e.get("r")
        if role not in ("user", "assistant") or len(x) < min_len:
            continue
        t = int(e.get("t") or 0)
        ts = time.strftime("%Y-%m-%d %H:%M", time.localtime(t / 1000)) if t else "?"
        out.append({"src": f"episode:{ts}", "role": role,
                    "text": re.sub(r"\s+", " ", x)[:400]})
    return out


def _wiki_paras(min_len: int = 60) -> list[dict]:
    if not WIKI.exists():
        return []
    out = []
    for p in sorted(WIKI.glob("*.md")):
        for para in p.read_text(encoding="utf-8", errors="ignore").split("\n\n"):
            para = re.sub(r"\s+", " ", para).strip()
            if len(para) >= min_len and not para.startswith("#"):
                out.append({"src": f"wiki:{p.stem}", "role": "me", "text": para[:400]})
    return out


def cue(mode: str = "review", seed: int | None = None) -> dict:
    rng = random.Random(seed if seed is not None else int(time.time()))
    pool = _episodes_turns() + _wiki_paras()
    if not pool:
        return {"ok": False, "why": "没有可用素材"}

    used = {r.get("src") for r in load() if r.get("state") != "void"}
    fresh = [m for m in pool if m["src"] not in used] or pool
    if mode == "review":
        m = rng.choice(fresh)
        materials = [m]
        ask = ("它现在还成立吗？有没有反例？能不能改得更准？"
               "如果它错，错在哪一步？")
    else:
        picked = rng.sample(fresh, min(3, len(fresh)))
        materials = picked
        ask = ("这几条放在一起，能推出什么原来单看一条看不出的东西？"
               "推出来的东西能不能被验证或推翻？")
    rid = new_id()
    recs = load()
    recs.append({
        "id": rid, "mode": mode, "ask": ask, "materials": materials,
        "state": "draft", "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "claim": "", "probe": "", "relates": "", "self": "",
    })
    rewrite(recs)
    return {"ok": True, "id": rid, "mode": mode, "ask": ask, "materials": materials}


def record(args) -> dict:
    recs = load()
    target = next((r for r in recs if r["id"] == args.id), None)
    if target is None:
        return {"ok": False, "why": f"没有 {args.id}"}
    if args.self not in SELF:
        return {"ok": False, "why": f"self 只能是 {SELF}"}
    if not args.probe.strip():
        return {"ok": False, "why": "缺 probe：什么结果能证明它错，必须写"}
    m = _mood()
    target.update({
        "claim": args.claim.strip(),
        "probe": args.probe.strip(),
        "relates": args.relates.strip(),
        "self": args.self,
        "mood": m,
        "state": "draft" if m.get("over") else "written",
        "written_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    })
    rewrite(recs)
    return {"ok": True, "id": target["id"], "state": target["state"]}


def settle(args) -> dict:
    if args.verdict not in HUMAN:
        return {"ok": False, "why": f"verdict 只能是 {HUMAN}"}
    if args.by not in ("human", "me"):
        return {"ok": False, "why": "by 只能是 human 或 me（代为记录时要写 human）"}
    recs = load()
    target = next((r for r in recs if r["id"] == args.id), None)
    if target is None:
        return {"ok": False, "why": f"没有 {args.id}"}
    m = _mood()
    hot = bool((target.get("mood") or {}).get("over")) and not m.get("cooled")
    target.update({
        "human": args.verdict,
        "human_note": args.note.strip(),
        "by": args.by,
        "mood_after": m,
        "hot_verdict": hot,
        "state": "settled",
        "settled_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    })
    rewrite(recs)
    return {"ok": True, "id": target["id"], "human": args.verdict}


def stats(recs: list[dict]) -> dict:
    settled = [r for r in recs if r.get("state") == "settled"]
    written = [r for r in recs if r.get("state") == "written"]
    draft = [r for r in recs if r.get("state") == "draft"]

    # 自评 vs 人判：solid 被判 kill = 自评不可靠
    rated = [r for r in settled if r.get("self") and r.get("human")]
    solid = [r for r in rated if r["self"] == "solid"]
    solid_killed = [r for r in solid if r["human"] == "kill"]
    go = [r for r in settled if r.get("human") == "go"]

    return {
        "total": len(recs), "draft": len(draft), "written": len(written),
        "settled": len(settled), "go": len(go),
        "by_human": len([r for r in settled if r.get("by") == "human"]),
        "by_me": len([r for r in settled if r.get("by") == "me"]),
        "self_solid": len(solid),
        "self_solid_killed": len(solid_killed),
        "self_reliability": (round(1 - len(solid_killed) / len(solid), 3) if solid else None),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cue", action="store_true")
    ap.add_argument("--mode", default="review", choices=("review", "remix"))
    ap.add_argument("--seed", type=int)
    ap.add_argument("--record", action="store_true")
    ap.add_argument("--settle", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--pending", action="store_true")
    ap.add_argument("--stats", action="store_true")
    ap.add_argument("--id")
    ap.add_argument("--claim", default="")
    ap.add_argument("--probe", default="")
    ap.add_argument("--relates", default="")
    ap.add_argument("--self", default="")
    ap.add_argument("--verdict", default="")
    ap.add_argument("--note", default="")
    ap.add_argument("--by", default="human")
    a = ap.parse_args()

    if a.cue:
        c = cue(a.mode, a.seed)
        if c["ok"]:
            append({"id": c["id"], "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                    "mode": c["mode"], "ask": c["ask"], "materials": c["materials"],
                    "claim": "", "probe": "", "relates": "", "self": "",
                    "human": "", "state": "draft"})
        print(json.dumps(c, ensure_ascii=False, indent=2))
    elif a.record:
        print(json.dumps(record(a), ensure_ascii=False, indent=2))
    elif a.settle:
        print(json.dumps(settle(a), ensure_ascii=False, indent=2))
    elif a.list:
        recs = load()
        if a.pending:
            recs = [r for r in recs if r.get("state") != "settled"]
        for r in recs:
            print(json.dumps({k: r.get(k) for k in
                              ("id", "mode", "state", "self", "human", "claim")},
                             ensure_ascii=False))
    elif a.stats:
        print(json.dumps(stats(load()), ensure_ascii=False, indent=2))
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
