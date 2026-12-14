# plugin: brief
# layer: ear
# name: 听觉简报

# 回来定场：人回来那一刻，三行现状已经查好，不用等他想
#
# 写给 `~/.dsh/memcore/wake-brief.md`，首行是生成时间（memcore 只在 40 分钟内读它）。
# 三条：停在哪 / 待办 / 盘。任何一条查不到就写「没查到（原因）」，不编。
import json
import os
import time
import urllib.request
from datetime import datetime, timezone, timedelta

import sys as _sys
from pathlib import Path as _Path

_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
from config import BASE as _BASE, MEM as _MEM, QUOTE_URL  # noqa: E402

WORK = str(_BASE)
OUT = str(_MEM / "wake-brief.md")
TZ = timezone(timedelta(hours=8))


def read_text(path, limit=4000):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read(limit)
    except Exception:
        return ""


def line_one():
    txt = read_text(os.path.join(str(_MEM), "handoff.md"))
    for ln in txt.splitlines():
        s = ln.strip()
        if s.startswith("- ") and "停在哪" in s:
            body = s.split("：", 1)[-1].strip()
            return body[:120]
    return "没查到（handoff.md 里没有「停在哪」）"


def pending():
    rows = []
    try:
        with open(os.path.join(WORK, "loop", "gaps", "gaps.jsonl"), "r", encoding="utf-8") as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    r = json.loads(ln)
                except Exception:
                    continue
                if r.get("status") == "open":
                    rows.append(r)
    except Exception:
        return "没查到（gaps.jsonl 打不开）"
    if not rows:
        return "没有 open 的缺口"
    dates = [r.get("at", "") for r in rows if r.get("at")]
    oldest = min(dates) if dates else ""
    days = ""
    if oldest:
        try:
            d = datetime.strptime(oldest[:10], "%Y-%m-%d")
            days = "，最老 %d 天" % (datetime.now(TZ).date() - d.date()).days
        except Exception:
            pass
    first = rows[0].get("missing", "")[:40]
    return "%d 条 open%s：%s" % (len(rows), days, first)


def deadlines():
    try:
        with open(os.path.join(WORK, "loop", "plan", "deadlines.json"), "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return ""
    rows = data if isinstance(data, list) else data.get("items", [])
    today = datetime.now(TZ).date()
    due = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        if r.get("done"):
            continue
        d = str(r.get("due") or r.get("date") or "")[:10]
        try:
            dt = datetime.strptime(d, "%Y-%m-%d").date()
        except Exception:
            continue
        if dt <= today:
            due.append(r.get("title") or r.get("name") or d)
    if not due:
        return ""
    return "；今日到期 %d 条（%s）" % (len(due), "、".join(str(x)[:16] for x in due[:2]))


def account():
    if not QUOTE_URL:
        return "未配置（quoteUrl）"
    try:
        with urllib.request.urlopen(QUOTE_URL, timeout=1.5) as r:
            d = json.loads(r.read().decode("utf-8"))
    except Exception as e:
        return "没查到（%s 不可用：%s）" % (QUOTE_URL, type(e).__name__)
    cash = d.get("cash")
    total = d.get("total") or d.get("equity")
    ret = d.get("return_pct") or d.get("ret")
    parts = []
    if total is not None:
        parts.append("总 %.0f" % float(total))
    if cash is not None:
        parts.append("现金 %.0f" % float(cash))
    if ret is not None:
        parts.append("收益 %.2f%%" % float(ret))
    return "，".join(parts) if parts else "拿到了但字段没认出来"


def main():
    now = datetime.now(TZ)
    lines = [
        "<!-- at: %s -->" % now.isoformat(timespec="seconds"),
        "- 停在哪：%s" % line_one(),
        "- 待办：%s%s" % (pending(), deadlines()),
        "- 盘：%s" % account(),
    ]
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(json.dumps({"out": OUT, "lines": len(lines), "bytes": len("\n".join(lines))}, ensure_ascii=False))


if __name__ == "__main__":
    main()
