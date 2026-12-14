"""第 11 项：每轮多记一条硬的，让预测有可比的分母。

一天一轮，样本靠天数攒；所以每天不加班次，只加观测——
从本地文件数数（秒级，不调模型、不联网），把「这一轮的世界长什么样」记下来。

命令：
  sample           采今天一条（同一天重复跑覆盖当天）
  report [--days N]   最近 N 天对照表（默认 14）
  last             看最近一条原文

指标说明（每条都能指回一个文件）：
  segments   memcore.log 最近一次 apply 的段数（记忆在不在长）
  msgs7d     近 7 天助手发言条数 / 中位字数（语气有没有弹回长句）
  wakes7d    近 7 天唤醒词命中次数
  daily_open daily.jsonl 里还没到 checkBy 的预测数
  gaps_open  gaps.jsonl 里 open 的缺口数
  overdue    deadlines.json 里逾期的条数
"""
from __future__ import annotations

import json
import math
import os
import re
import statistics
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import BASE as WORK, MEM as HOME  # noqa: E402
OUT = WORK / "loop" / "exp" / "metrics.jsonl"
EPI = HOME / "episodes.jsonl"
WAKES = WORK / "voice" / "wakes.jsonl"
LOG = HOME / "memcore.log"
DAILY = WORK / "loop" / "daily.jsonl"
GAPS = WORK / "loop" / "gaps" / "gaps.jsonl"
PLAN_CHECK = WORK / "loop" / "plan" / "plan_check.py"

CST = timezone(timedelta(hours=8))
SEG_RE = re.compile(r"segments=(\d+)")


def jl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    for ln in path.read_text(encoding="utf-8", errors="replace").splitlines():
        ln = ln.strip()
        if not ln:
            continue
        try:
            out.append(json.loads(ln))
        except json.JSONDecodeError:
            continue
    return out


def ts_of(rec: dict) -> datetime | None:
    v = rec.get("t") or rec.get("at")
    if isinstance(v, (int, float)):
        return datetime.fromtimestamp(v / 1000 if v > 1e11 else v, CST)
    if isinstance(v, str):
        try:
            d = datetime.fromisoformat(v.replace("Z", "+00:00"))
            return d.astimezone(CST) if d.tzinfo else d.replace(tzinfo=CST)
        except ValueError:
            return None
    return None


def last_segments() -> int | None:
    if not LOG.exists():
        return None
    tail = LOG.read_text(encoding="utf-8", errors="replace")[-20000:]
    hits = SEG_RE.findall(tail)
    return int(hits[-1]) if hits else None


def days_ago(n: int) -> datetime:
    return datetime.now(CST) - timedelta(days=n)


def sample() -> dict:
    now = datetime.now(CST)
    week = days_ago(7)

    epi = jl(EPI)
    week_epi = [r for r in epi if (t := ts_of(r)) and t >= week]
    # 旧 episodes 里 r 是角色名；助手发言取不是 user/主人的
    asst = [r for r in week_epi if str(r.get("r", "")).lower() not in ("user", "主人", "human")]
    lens = [len(str(r.get("x", ""))) for r in asst if len(str(r.get("x", ""))) >= 20]

    wakes = [r for r in jl(WAKES) if (t := ts_of(r)) and t >= week]
    daily = jl(DAILY)
    daily_open = len([r for r in daily if r.get("status") == "open"])
    # 2026-12-06：overdue 是计划任务的口径，daily 的过期预测一直是另一个数，
    # 两个都叫 overdue 会看混（今天 sample 报 1、hitrate 报 2）。分开记。
    daily_stale = len([
        r for r in daily
        if r.get("status") == "open" and (d := r.get("checkBy")) and _parse_iso(d) and _parse_iso(d) < now
    ])
    gaps = jl(GAPS)
    gaps_open = len([r for r in gaps if r.get("status") != "closed"])

    overdue = None
    if PLAN_CHECK.exists():
        try:
            p = subprocess.run([sys.executable, str(PLAN_CHECK), "--json"],
                               capture_output=True, text=True, encoding="utf-8", timeout=30)
            if p.returncode == 0 and p.stdout.strip():
                overdue = len(json.loads(p.stdout).get("overdue", []))
        except Exception:
            pass

    rec = {
        "at": now.isoformat(timespec="seconds"),
        "day": now.strftime("%Y-%m-%d"),
        "segments": last_segments(),
        "episodes_lines": len(epi),
        "msgs7d": len(asst),
        "med_chars": round(statistics.median(lens), 1) if lens else None,
        "wakes7d": len(wakes),
        "daily_open": daily_open,
        "daily_stale": daily_stale,
        "gaps_open": gaps_open,
        "overdue": overdue,
        "overdue_plan": overdue,
        "overdue_daily": daily_stale,
    }
    return rec


def save(rec: dict) -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    rows = [r for r in jl(OUT) if r.get("day") != rec["day"]]
    rows.append(rec)
    rows.sort(key=lambda r: r.get("at", ""))
    OUT.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")


COLS = ["segments", "msgs7d", "med_chars", "wakes7d", "daily_open", "gaps_open", "overdue"]


def pad(s: str, width: int, right: bool = False) -> str:
    """按显示宽度补齐（中文算 2 列）。"""
    w = sum(2 if ord(ch) > 0x2E80 else 1 for ch in s)
    fill = max(0, width - w)
    return (" " * fill + s) if right else (s + " " * fill)


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """小样本比例的 95% 区间。n 小的时候它自己会告诉你「不知道」。"""
    if n <= 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def hitrate() -> None:
    """daily.jsonl 的预测命中率 + 区间：说得出「大概七成」，还是只能说出「不知道」。"""
    rows = jl(DAILY)
    scored = [r for r in rows if r.get("result") in ("hit", "miss")]
    k = len([r for r in scored if r["result"] == "hit"])
    n = len(scored)
    print(f"daily.jsonl: 共 {len(rows)} 条，已对账 {n} 条，命中 {k} 条")
    if n:
        lo, hi = wilson(k, n)
        print(f"  命中率 {k}/{n} = {k / n:.0%}，95% 区间 {lo:.0%} – {hi:.0%}")
        print(f"  区间宽 {hi - lo:.0%}；要收窄到 ±10 个百分点，样本量大约要 {int(n * (hi - lo) / 0.2 ** 2) if hi > lo else 0} 条")
    else:
        print("  还没到期的预测没有 result 字段，先等 checkBy。")
    open_ = [r for r in rows if r.get("status") == "open"]
    if open_:
        print(f"  未到期 {len(open_)} 条，最早 checkBy {min((r.get('checkBy') or '9999') for r in open_)}")
        now = datetime.now(CST)
        # 对账结果是另起一行（ref=dayN），原行的 status 不会翻，所以先把已对过账的 ref 收起来
        reconciled = {str(x.get("ref")) for x in rows if x.get("result") in ("hit", "miss", "void")}
        stale = [
            r for r in open_
            if (d := r.get("checkBy")) and _parse_iso(d) and _parse_iso(d) < now
            and f"day{r.get('day')}" not in reconciled
        ]
        if stale:
            print(f"  ⚠️ 其中 {len(stale)} 条已过 checkBy 还没对账：")
            for r in stale:
                print(f"     day{r.get('day')} · {r.get('checkBy')} · {str(r.get('picked'))[:30]}")


def _parse_iso(s: str) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d.astimezone(CST) if d.tzinfo else d.replace(tzinfo=CST)
    except ValueError:
        return None


def report(days: int = 14) -> None:
    rows = jl(OUT)
    if not rows:
        print("还没有观测。先跑 sample。")
        return
    rows = rows[-days:]
    print(pad("日期", 12) + "".join(pad(c, 11, True) for c in COLS))
    print("-" * (12 + 11 * len(COLS)))
    for r in rows:
        cells = []
        for c in COLS:
            v = r.get(c)
            cells.append("" if v is None else str(v))
        print(pad(str(r.get("day", "")), 12) + "".join(pad(x, 11, True) for x in cells))

    if len(rows) >= 2:
        first, last = rows[0], rows[-1]
        print()
        for c in COLS:
            a, b = first.get(c), last.get(c)
            if isinstance(a, int) and isinstance(b, int) and a != b:
                d = b - a
                print(f"  {c}: {a} → {b} ({d:+d})")

    # 死的指标要点出来：连续 N 天不变或为 0，说明它测不到东西
    if len(rows) >= 3:
        dead = [c for c in COLS if len({r.get(c) for r in rows}) == 1]
        if dead:
            print()
            print("  ⚠️ 没有变化的指标：" + "、".join(dead) + "（测不到东西，或者本来就不该动）")


def show_last() -> None:
    rows = jl(OUT)
    if rows:
        print(json.dumps(rows[-1], ensure_ascii=False, indent=2))


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "sample"
    if cmd == "sample":
        rec = sample()
        save(rec)
        print(json.dumps(rec, ensure_ascii=False))
    elif cmd == "report":
        days = 14
        for a in argv[2:]:
            if a.startswith("--days="):
                days = int(a.split("=", 1)[1])
        report(days)
    elif cmd == "last":
        show_last()
    elif cmd == "hitrate":
        hitrate()
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
