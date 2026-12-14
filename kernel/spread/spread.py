#!/usr/bin/env python3
"""spread.py —— 举一反三第二步的脚手架（发散半自动，扫描半留档）。

用法：
  spread.py new --kind incident|goal --seed "一句话说清这件事"
  spread.py scan --id s-xxxx --where "文件:行" --note "为什么算同类"
  spread.py add  --id s-xxxx --axis 主体|时序|介质|粒度 --text "一种处理办法" \
                 --cost 1-5 --risk 1-5 --reversible yes|no
  spread.py pick --id s-xxxx --n 2 --why "为什么选它"
  spread.py show --id s-xxxx
  spread.py list

存 loop/spread/spread.jsonl，一行一个 seed（含 scan / options / picked）。
只做记录与校验，不替人判断「是不是同类」。
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STORE = ROOT / "spread" / "spread.jsonl"
STATE = Path.home() / ".dsh" / "memcore" / "spread-open.json"
AXES = ("主体", "时序", "介质", "粒度")


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def load() -> list[dict]:
    if not STORE.exists():
        return []
    rows = []
    for line in STORE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def save(rows: list[dict]) -> None:
    STORE.parent.mkdir(parents=True, exist_ok=True)
    text = "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n"
    STORE.write_text(text, encoding="utf-8")
    write_status(rows)


def write_status(rows: list[dict]) -> None:
    """把「还没选的 seed」写到 ~/.dsh/memcore/spread-open.json，供 cues.json 读取。"""
    open_rows = [r for r in rows if not r.get("picked")]
    STATE.parent.mkdir(parents=True, exist_ok=True)
    if not open_rows:
        STATE.unlink(missing_ok=True)
        return
    payload = {"n": len(open_rows), "ids": [r["id"] for r in open_rows][:5], "at": now()}
    STATE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def cmd_status(args) -> None:
    rows = load()
    open_rows = [r for r in rows if not r.get("picked")]
    write_status(rows)
    if not open_rows:
        print("没有未选的 seed。")
        return
    for r in open_rows:
        print(f'{r["id"]}  扫描 {len(r["scan"])}  选项 {len(r["options"])}  {r["seed"][:40]}')
    print(f'共 {len(open_rows)} 条未选；状态写到 {STATE}')


def find(rows: list[dict], sid: str) -> dict:
    for r in rows:
        if r["id"] == sid:
            return r
    sys.exit(f"没有这个 id：{sid}")


def new_id(rows: list[dict]) -> str:
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    return f"s-{stamp}-{random.randint(10, 99)}"


def cmd_new(args) -> None:
    rows = load()
    rec = {
        "id": new_id(rows),
        "kind": args.kind,
        "seed": args.seed,
        "at": now(),
        "scan": [],
        "options": [],
        "picked": None,
    }
    rows.append(rec)
    save(rows)
    print(json.dumps(rec, ensure_ascii=False, indent=2))


def cmd_scan(args) -> None:
    rows = load()
    rec = find(rows, args.id)
    rec["scan"].append({"where": args.where, "note": args.note, "at": now()})
    save(rows)
    print(f'{args.id} 扫描候选 +1（共 {len(rec["scan"])} 条）')


def cmd_add(args) -> None:
    if args.axis not in AXES:
        sys.exit(f"axis 只能是：{' / '.join(AXES)}")
    if not (1 <= args.cost <= 5 and 1 <= args.risk <= 5):
        sys.exit("cost / risk 取 1–5")
    rows = load()
    rec = find(rows, args.id)
    rec["options"].append({
        "axis": args.axis,
        "text": args.text,
        "cost": args.cost,
        "risk": args.risk,
        "reversible": args.reversible == "yes",
        "at": now(),
    })
    save(rows)
    print(f'{args.id} 选项 +1（共 {len(rec["options"])} 条）')


def cmd_pick(args) -> None:
    rows = load()
    rec = find(rows, args.id)
    if not 1 <= args.n <= len(rec["options"]):
        sys.exit(f'选项只有 {len(rec["options"])} 条')
    rec["picked"] = {"n": args.n, "why": args.why, "at": now()}
    save(rows)
    print(f'{args.id} 选了第 {args.n} 条：{rec["options"][args.n - 1]["text"]}')


def cmd_show(args) -> None:
    rec = find(load(), args.id)
    print(f'[{rec["id"]}] {rec["kind"]} · {rec["at"]}')
    print(f'seed: {rec["seed"]}')
    print(f'扫描候选（{len(rec["scan"])}）：')
    for i, s in enumerate(rec["scan"], 1):
        print(f'  {i}. {s["where"]}  {s["note"]}')
    print(f'发散选项（{len(rec["options"])}，轴 / 成本 / 风险 / 可逆）：')
    for i, o in enumerate(rec["options"], 1):
        mark = " ←" if rec["picked"] and rec["picked"]["n"] == i else ""
        print(f'  {i}. [{o["axis"]}] {o["text"]}  ( cost {o["cost"]} / risk {o["risk"]} / '
              f'{"可逆" if o["reversible"] else "不可逆"} ){mark}')
    if rec["picked"]:
        print(f'选了：{rec["picked"]["n"]} —— {rec["picked"]["why"]}')
    else:
        print("还没选。")


def cmd_list(args) -> None:
    rows = load()
    if not rows:
        print("还没有记录。")
        return
    for r in rows:
        pick = f'选 {r["picked"]["n"]}' if r["picked"] else "未选"
        print(f'{r["id"]}  {r["kind"]:<8} 扫描 {len(r["scan"])}  选项 {len(r["options"])}  '
              f'{pick}  {r["seed"][:40]}')


def main() -> None:
    p = argparse.ArgumentParser(description="举一反三第二步脚手架")
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("new"); a.add_argument("--kind", choices=("incident", "goal"), default="incident")
    a.add_argument("--seed", required=True); a.set_defaults(func=cmd_new)

    b = sub.add_parser("scan"); b.add_argument("--id", required=True)
    b.add_argument("--where", required=True); b.add_argument("--note", default="")
    b.set_defaults(func=cmd_scan)

    c = sub.add_parser("add"); c.add_argument("--id", required=True)
    c.add_argument("--axis", required=True); c.add_argument("--text", required=True)
    c.add_argument("--cost", type=int, default=3); c.add_argument("--risk", type=int, default=3)
    c.add_argument("--reversible", choices=("yes", "no"), default="yes")
    c.set_defaults(func=cmd_add)

    d = sub.add_parser("pick"); d.add_argument("--id", required=True)
    d.add_argument("--n", type=int, required=True); d.add_argument("--why", default="")
    d.set_defaults(func=cmd_pick)

    e = sub.add_parser("show"); e.add_argument("--id", required=True); e.set_defaults(func=cmd_show)
    f = sub.add_parser("list"); f.set_defaults(func=cmd_list)
    sub.add_parser("status").set_defaults(func=cmd_status)

    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
