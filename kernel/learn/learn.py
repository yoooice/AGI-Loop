#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# plugin: learn
# layer: brain
# name: 学习回灌

"""把行动单的成败按类型汇总，写 loop/learn/learn.json。

只读 loop/act/act.jsonl（行动闭环的账本），不写别人的账本。
choice / purpose 读 learn.json，按实际做成的比例调候选权重。
结果分三类：ok（带证据做成）、fail（自报失败）、missed（到期没回执）。
drop 不计入。

用法：
  python learn.py          # 汇总并写文件，打印一行
  python learn.py --json   # 打印完整统计
"""
import argparse
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import BASE  # noqa: E402

LEDGER = Path(BASE) / "loop" / "act" / "act.jsonl"
OUT = Path(BASE) / "loop" / "learn" / "learn.json"
DIM_KEYS = ("checkin", "browse", "wiki", "self_trigger", "make")


def closed_rows():
    opened = {}
    rows = []
    if not LEDGER.exists():
        return rows
    for ln in LEDGER.read_text(encoding="utf-8").splitlines():
        ln = ln.strip()
        if not ln:
            continue
        try:
            r = json.loads(ln)
        except Exception:
            continue
        t = r.get("type")
        if t == "open":
            opened[r.get("id")] = r
        elif t == "close" and r.get("id") in opened:
            base = opened[r["id"]]
            rows.append({
                "id": r.get("id"),
                "kind": base.get("kind") or "",
                "source": base.get("source") or "",
                "result": r.get("result") or "",
                "status": r.get("status") or "",
                "at": r.get("at"),
                "note": r.get("note") or "",
                "evidence": r.get("evidence") or "",
            })
    return rows


def summarize():
    kinds = {}
    for r in closed_rows():
        res = r.get("result")
        if res not in ("ok", "fail", "missed"):
            continue
        k = r.get("kind") or "unknown"
        d = kinds.setdefault(k, {
            "n": 0, "ok": 0, "fail": 0, "missed": 0, "rate": 0.0,
            "last_at": "", "last_result": "", "last_note": "",
            "streak": 0, "streak_result": "",
        })
        d["n"] += 1
        d[res] += 1
        d["rate"] = round(d["ok"] / d["n"], 3)
        d["last_at"] = r.get("at") or d["last_at"]
        d["last_result"] = res
        d["last_note"] = (r.get("note") or r.get("evidence") or "").replace("\n", " ")[:80]
        if d["streak_result"] == res:
            d["streak"] += 1
        else:
            d["streak_result"] = res
            d["streak"] = 1
    dims = {k: kinds[k] for k in DIM_KEYS if k in kinds}
    tot = Counter()
    for d in kinds.values():
        for k in ("n", "ok", "fail", "missed"):
            tot[k] += d[k]
    overall = {
        "n": tot["n"], "ok": tot["ok"], "fail": tot["fail"], "missed": tot["missed"],
        "rate": round(tot["ok"] / tot["n"], 3) if tot["n"] else 0.0,
    }
    out = {
        "at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "kinds": kinds,
        "dims": dims,
        "overall": overall,
        "note": "ok / fail / missed；rate = ok / n；choice 按 kinds，purpose 按 dims 读。",
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUT.with_name(OUT.name + ".tmp")
    tmp.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(OUT)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    out = summarize()
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return
    o = out["overall"]
    top = sorted(out["kinds"].items(), key=lambda kv: -kv[1]["n"])[:3]
    tails = "；".join(f"{k} {d['ok']}/{d['n']}" for k, d in top)
    print(f"learn: {o['ok']} ok / {o['n']} 结单（fail {o['fail']} missed {o['missed']}）{('；' + tails) if tails else ''}")


if __name__ == "__main__":
    main()
