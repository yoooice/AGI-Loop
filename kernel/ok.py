#!/usr/bin/env python
"""任务收尾记一行：跑通或跑挂都留个痕，pulse 读它涨开心或涨难过。

约定（2026-12-07 主人拍板）：
  - 任何脚本干完活，不管成败，往 loop/ok.jsonl 追加一行；
  - 只有「真的收尾了」才写，中途 checkpoint 不写，免得把一次活拆成一堆假成就；
  - task 用一句人话，写得出来是什么活；note 写失败原因或关键数字。

用法：
  python ok.py --task "跑每日自检" --ok --note "6 条对完"
  python ok.py --task "导数据" --fail --note "超时 30s"
"""
import argparse
import json
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
LOG = BASE / "loop" / "ok.jsonl"


def record(task, success, note=""):
    rec = {
        "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "task": str(task)[:80],
        "ok": bool(success),
        "note": str(note)[:200],
    }
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", required=True)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--ok", action="store_true")
    g.add_argument("--fail", action="store_true")
    ap.add_argument("--note", default="")
    a = ap.parse_args(argv)
    rec = record(a.task, a.ok, a.note)
    print(json.dumps(rec, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
