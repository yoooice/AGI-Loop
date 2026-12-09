#!/usr/bin/env python3
# plugin: ping
# layer: heart
# name: 心跳探针
#
# 最小示例插件：每次被调度时往 loop/pulse/events.jsonl 追加一行。
# 它的用途是让你确认「调度 → 插件 → 账本 → 面板」这条链是通的。
# 真实插件照着这个结构写即可：读自己的输入，写自己的账本，退出码 0 表示成功。

import json
from datetime import datetime, timezone
from pathlib import Path

LOOP = Path(__file__).resolve().parents[1]
OUT = LOOP / "pulse" / "events.jsonl"


def main() -> int:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    rec = {
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "kind": "ping",
        "payload": {"text": "心跳探针跑了一次"},
    }
    with OUT.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(json.dumps(rec, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
