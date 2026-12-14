#!/usr/bin/env python
"""预测判据预检：写出去之前先看这条能不能判。

背景（2026-12-11）：三次被判据坑——switch.log 找不到、dims.*.gap 恒 0、样本只有 1 条评论。
共同点不是预测错，是写的时候没确认「用什么判」。这个脚本把判据分成三档：
  auto   —— 文里给了路径或命令（[A-Z]:\\ 、~/.dsh、cmd:、脚本名），到期能直接跑
  him    —— 明说要人判（你/主人点头），或 judge=him
  soft   —— 只有数字/感觉，没有可指的东西；这类到期最容易判成 void
用法：python validate.py [--since 2026-12-01] [--strict]
"""
import argparse
import json
import re
import sys
from pathlib import Path

DAILY = Path(__file__).resolve().parent.parent / "daily.jsonl"
PATHY = re.compile(r"[A-Za-z]:\\|~/\.dsh|cmd:|\.jsonl|\.json|\.py\b|\.log\b|\.md\b")
HIM = re.compile(r"你(来)?判|主人判|问主人|他说|你点头|judge.*him")
NUM = re.compile(r"\d")


def classify(row):
    pred = " ".join(str(row.get(k, "")) for k in ("prediction", "sampleNote", "note"))
    judge = str(row.get("judge") or "").lower()
    if judge == "him" or HIM.search(pred):
        return "him", "明说由人判"
    if PATHY.search(pred):
        return "auto", "给了路径或命令"
    if NUM.search(pred):
        return "soft", "只有数字，没指到哪份文件/哪条命令"
    return "soft", "没给可判的东西"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default="")
    ap.add_argument("--strict", action="store_true")
    a = ap.parse_args()

    rows = []
    for line in DAILY.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    rows = [r for r in rows if r.get("prediction") and r.get("status") == "open"]
    if a.since:
        rows = [r for r in rows if str(r.get("at", ""))[:10] >= a.since]

    buckets = {"auto": [], "him": [], "soft": []}
    for r in rows:
        kind, why = classify(r)
        buckets[kind].append((r.get("day"), str(r.get("prediction", ""))[:60], why))

    total = len(rows) or 1
    print(f"待判预测 {len(rows)} 条：auto {len(buckets['auto'])} / him {len(buckets['him'])} / soft {len(buckets['soft'])}")
    for kind in ("soft", "auto", "him"):
        for day, pred, why in buckets[kind]:
            print(f"  [{kind}] day{day} · {pred} —— {why}")
    soft_ratio = len(buckets["soft"]) / total
    print(f"不可自动判占比 {soft_ratio:.0%}（目标：写的时候就知道用什么判）")
    if a.strict and buckets["soft"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
