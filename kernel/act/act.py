#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# plugin: act
# layer: hand
# name: 行动闭环

"""行动单：投递出去的动作要有回执。

闭环三段：
  1. 投递（tick 扫两处）：purpose 抽出的那一维、memcore 自触发推出去的自由行动。
  2. 回执（done）：做完带证据 --ok；没做或做坏 --fail；开单时登记了 --check 就 --check 跑退出码。
  3. 过期（tick 自动）：due 到点还没有回执，结单成 missed，不假装做过。

账本：
  loop/act/act.jsonl      追加日志（open / close 两种事件）
  loop/act/act.json       当前快照（本模块写，其它模块只读）
  loop/act/scan.json      扫过的水位
  ~/.dsh/memcore/act-open.json  给 memcore cue 读的一行

结果由 learn.py 汇总成 loop/learn/learn.json，choice / purpose 读它调权重。

用法：
  python act.py tick
  python act.py open --kind read-book --what "读一章" [--why "..."] [--check "命令"] [--due-hours 24]
  python act.py done <id> --ok --evidence "书架.md 更新"
  python act.py done <id> --fail --note "没读成"
  python act.py done <id> --check
  python act.py list [--all]
  python act.py show <id>
  python act.py stats
"""
import argparse
import json
import os
import re
import subprocess
import sys
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import BASE, MEM  # noqa: E402

DIR = Path(BASE) / "loop" / "act"
LEDGER = DIR / "act.jsonl"
STATE = DIR / "act.json"
SCAN = DIR / "scan.json"
FLAG = Path(MEM) / "act-open.json"
WAKE_LOG = Path(MEM) / "wake.log.jsonl"
PURPOSE = Path(BASE) / "loop" / "purpose" / "purpose.jsonl"
ACTIONS = Path(BASE) / "loop" / "choice" / "actions.json"
DEFAULT_DUE_H = 24.0
NAME_RE = re.compile(r"自由行动这轮做「([^」]+)」")


def now():
    return datetime.now().astimezone()


def iso(dt=None):
    return (dt or now()).isoformat(timespec="seconds")


def parse_ts(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


def jload(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8-sig"))
    except Exception:
        return {} if default is None else default


def jwrite(p, obj):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, p)


def read_events():
    out = []
    if not LEDGER.exists():
        return out
    for ln in LEDGER.read_text(encoding="utf-8").splitlines():
        ln = ln.strip()
        if not ln:
            continue
        try:
            r = json.loads(ln)
        except Exception:
            continue
        if isinstance(r, dict):
            out.append(r)
    return out


def append_event(ev):
    DIR.mkdir(parents=True, exist_ok=True)
    with open(LEDGER, "a", encoding="utf-8") as f:
        f.write(json.dumps(ev, ensure_ascii=False) + "\n")


def fold():
    """把追加日志折成 tickets（id → 状态）与顺序表。"""
    tickets = {}
    order = []
    closed = []
    for e in read_events():
        t = e.get("type")
        if t == "open":
            tid = e.get("id")
            if not tid or tid in tickets:
                continue
            tickets[tid] = {
                "id": tid, "at": e.get("at"), "kind": e.get("kind") or "",
                "what": e.get("what") or "", "why": e.get("why") or "",
                "source": e.get("source") or "manual", "due": e.get("due") or "",
                "check": e.get("check") or "", "src": e.get("src") or "",
                "status": "open",
            }
            order.append(tid)
        elif t == "close":
            tid = e.get("id")
            if tid not in tickets:
                continue
            cur = tickets[tid]
            if cur.get("status") != "open":
                continue
            cur["status"] = e.get("status") or "done"
            cur["result"] = e.get("result") or ""
            cur["closed_at"] = e.get("at") or ""
            cur["evidence"] = e.get("evidence") or ""
            cur["note"] = e.get("note") or ""
            cur["via"] = e.get("via") or "manual"
            cur["duration_min"] = e.get("duration_min")
            closed.append(dict(cur))
    return tickets, order, closed


def counts(tickets):
    c = {"open": 0, "ok": 0, "fail": 0, "drop": 0, "missed": 0}
    for t in tickets.values():
        if t.get("status") == "open":
            c["open"] += 1
        else:
            r = t.get("result") or "unknown"
            if r in c:
                c[r] += 1
    return c


def refresh():
    tickets, order, closed = fold()
    opens = [tickets[i] for i in order if tickets[i].get("status") == "open"]
    opens.sort(key=lambda x: x.get("at") or "")
    snap = {
        "updated": iso(),
        "open": [{k: t.get(k) for k in ("id", "at", "kind", "what", "why", "source", "due", "check")}
                 for t in opens],
        "counts": counts(tickets),
        "recent": [{k: t.get(k) for k in ("id", "kind", "status", "result", "closed_at", "note", "evidence")}
                   for t in closed[-10:]],
    }
    jwrite(STATE, snap)
    if opens:
        first = opens[0]
        w = (first.get("what") or "").replace("\n", " ").strip()
        if len(w) > 18:
            w = w[:18] + "…"
        line = (f"行动单 {len(opens)} 条未回执（{first['id']} {first.get('kind')}「{w}」）："
                f"loop/act/act.py list；做完 --ok --evidence，没做 --fail")
    else:
        line = ""
    jwrite(FLAG, {"updated": iso(), "n": len(opens), "line": line})
    return snap


def new_id(tickets):
    base = "a-" + datetime.now().strftime("%Y%m%d-%H%M%S")
    tid = base
    n = 2
    while tid in tickets:
        tid = f"{base}-{n}"
        n += 1
    return tid


def open_ticket(kind, what, why="", source="manual", due_hours=DEFAULT_DUE_H, check="", src=""):
    tickets, _order, _closed = fold()
    if src:
        for t in tickets.values():
            if t.get("src") == src:
                return None, t
    tid = new_id(tickets)
    at = now()
    ev = {
        "type": "open", "id": tid, "at": iso(at), "kind": kind, "what": what,
        "why": why, "source": source, "due": iso(at + timedelta(hours=float(due_hours))),
        "check": check,
    }
    if src:
        ev["src"] = src
    append_event(ev)
    return tid, None


def action_id_by_name(name):
    for a in (jload(ACTIONS, {}) or {}).get("actions", []) or []:
        if a.get("name") == name:
            return str(a.get("id") or "")
    return ""


def scan_sources():
    """返回 (新增 wake 事件, 新增 purpose 行, 新水位)。首次跑只记水位，不补历史。"""
    scan = jload(SCAN, {}) or {}
    last_wake = parse_ts(scan.get("wake_at"))
    last_purpose = parse_ts(scan.get("purpose_at"))

    wakes = []
    max_wake = last_wake
    if WAKE_LOG.exists():
        for ln in WAKE_LOG.read_text(encoding="utf-8-sig").splitlines():
            ln = ln.strip()
            if not ln:
                continue
            try:
                r = json.loads(ln)
            except Exception:
                continue
            t = parse_ts(r.get("at"))
            if not t:
                continue
            if max_wake is None or t > max_wake:
                max_wake = t
            if last_wake is not None and t > last_wake:
                wakes.append(r)

    purposes = []
    max_purpose = last_purpose
    if PURPOSE.exists():
        for ln in PURPOSE.read_text(encoding="utf-8-sig").splitlines():
            ln = ln.strip()
            if not ln:
                continue
            try:
                r = json.loads(ln)
            except Exception:
                continue
            t = parse_ts(r.get("at"))
            if not t:
                continue
            if max_purpose is None or t > max_purpose:
                max_purpose = t
            if last_purpose is not None and t > last_purpose:
                purposes.append(r)

    new_scan = dict(scan)
    if max_wake is not None:
        new_scan["wake_at"] = iso(max_wake)
    if max_purpose is not None:
        new_scan["purpose_at"] = iso(max_purpose)
    return wakes, purposes, new_scan


def expire():
    tickets, order, _closed = fold()
    n = now()
    expired = 0
    for tid in order:
        t = tickets[tid]
        if t.get("status") != "open":
            continue
        due = parse_ts(t.get("due"))
        if due is None or n < due:
            continue
        ta = parse_ts(t.get("at"))
        dur = round((n - ta).total_seconds() / 60.0, 1) if ta else None
        append_event({"type": "close", "id": tid, "at": iso(n), "status": "expired",
                      "result": "missed", "evidence": "", "note": "到期未回执",
                      "via": "auto", "duration_min": dur})
        expired += 1
    return expired


def tick():
    DIR.mkdir(parents=True, exist_ok=True)
    wakes, purposes, new_scan = scan_sources()
    opened = 0
    for r in wakes:
        if r.get("kind") != "mood":
            continue
        text = str(r.get("text") or "")
        m = NAME_RE.search(text)
        if m:
            name = m.group(1)
            aid = action_id_by_name(name)
            tid, _ = open_ticket(aid or "mood", f"自由行动「{name}」", "自触发投递",
                                 source="mood", src=f"wake:{r.get('at')}")
        else:
            tid, _ = open_ticket("think", "自触发：想一条", "自触发投递",
                                 source="mood", src=f"wake:{r.get('at')}")
        if tid:
            opened += 1
    for r in purposes:
        picked = r.get("picked")
        if not picked:
            continue
        tid, _ = open_ticket(str(picked), str(r.get("action") or picked), f"目的向量抽中 {picked}",
                             source="purpose", src=f"purpose:{r.get('at')}:{picked}")
        if tid:
            opened += 1
    jwrite(SCAN, new_scan)
    expired = expire()
    snap = refresh()
    c = snap["counts"]
    print(f"act: opened {opened} expired {expired} | open {c['open']} ok {c['ok']} fail {c['fail']} missed {c['missed']}")


def cmd_open(args):
    tid, existing = open_ticket(args.kind, args.what, args.why, args.source,
                                args.due_hours, args.check)
    refresh()
    if existing:
        print(f"已有同源行动单 {existing['id']}（{existing.get('status')}）")
        return 0
    print(f"开单 {tid}（{args.kind}）")
    return 0


def cmd_done(args):
    tickets, _order, _closed = fold()
    t = tickets.get(args.id)
    if not t:
        print(f"没有行动单 {args.id}")
        return 2
    if t.get("status") != "open":
        print(f"{args.id} 已结单（{t.get('status')}）")
        return 2
    if args.ok and args.fail:
        print("--ok 和 --fail 只能给一个")
        return 2
    result = None
    evidence = args.evidence or ""
    via = "manual"
    if args.check or (not args.ok and not args.fail and t.get("check")):
        if not t.get("check"):
            print("这张行动单开单时没有登记 --check 判据")
            return 2
        try:
            p = subprocess.run(t["check"], shell=True, cwd=str(BASE), capture_output=True,
                               encoding="utf-8", errors="replace", timeout=180)
            result = "ok" if p.returncode == 0 else "fail"
            tail = ((p.stdout or "") + "\n" + (p.stderr or "")).strip().splitlines()
            ev = f"check rc={p.returncode}" + (f" {tail[-1][:160]}" if tail else "")
            evidence = (evidence + "；" + ev) if evidence else ev
            via = "check"
        except Exception as exc:
            print(f"check 跑失败：{exc}")
            return 2
    elif args.ok:
        if not evidence.strip():
            print("--ok 要带 --evidence：文件路径 / 命令输出 / 一句可核的事实")
            return 2
        result = "ok"
    elif args.fail:
        if not (args.note.strip() or evidence.strip()):
            print("--fail 要带 --note 或 --evidence 说清卡在哪")
            return 2
        result = "fail"
    else:
        print("done 要给 --ok / --fail / --check 之一")
        return 2
    at = now()
    ta = parse_ts(t.get("at"))
    dur = round((at - ta).total_seconds() / 60.0, 1) if ta else None
    append_event({"type": "close", "id": args.id, "at": iso(at), "status": "done",
                  "result": result, "evidence": evidence, "note": args.note or "",
                  "via": via, "duration_min": dur})
    snap = refresh()
    c = snap["counts"]
    print(f"结单 {args.id} = {result}（open {c['open']} ok {c['ok']} fail {c['fail']} missed {c['missed']}）")
    return 0


def cmd_list(all_):
    tickets, order, _closed = fold()
    rows = [tickets[i] for i in order if all_ or tickets[i].get("status") == "open"]
    if not rows:
        print("没有任何行动单" if all_ else "没有未回执的行动单")
        return 0
    for t in rows:
        st = t.get("status") or "open"
        res = f"/{t.get('result')}" if t.get("result") else ""
        print(f"{t['id']}  [{st}{res}] {t.get('kind')}  {t.get('what')}  due={t.get('due') or '-'}")
    return 0


def cmd_stats():
    tickets, order, _closed = fold()
    agg = defaultdict(lambda: {"ok": 0, "fail": 0, "missed": 0})
    for tid in order:
        t = tickets[tid]
        if t.get("status") == "open":
            continue
        r = t.get("result")
        if r in ("ok", "fail", "missed"):
            agg[t.get("kind") or "unknown"][r] += 1
    if not agg:
        print("还没有结单记录")
        return 0
    print("%-14s %4s %4s %4s %6s" % ("kind", "ok", "fail", "miss", "rate"))
    for k, v in sorted(agg.items()):
        n = v["ok"] + v["fail"] + v["missed"]
        print("%-14s %4d %4d %4d %6.2f" % (k, v["ok"], v["fail"], v["missed"], v["ok"] / n if n else 0))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="行动单：投递→回执→学习")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("tick", help="扫投递并过期未回执")
    p = sub.add_parser("open", help="手动开一张行动单")
    p.add_argument("--kind", required=True)
    p.add_argument("--what", required=True)
    p.add_argument("--why", default="")
    p.add_argument("--source", default="manual")
    p.add_argument("--check", default="")
    p.add_argument("--due-hours", type=float, default=DEFAULT_DUE_H)
    p = sub.add_parser("done", help="回执一张行动单")
    p.add_argument("id")
    p.add_argument("--ok", action="store_true")
    p.add_argument("--fail", action="store_true")
    p.add_argument("--check", action="store_true", help="执行开单时登记的 --check 命令")
    p.add_argument("--evidence", default="")
    p.add_argument("--note", default="")
    p = sub.add_parser("list", help="列出行动单")
    p.add_argument("--all", action="store_true")
    p = sub.add_parser("show", help="看一张行动单")
    p.add_argument("id")
    sub.add_parser("stats", help="按类型统计")
    args = ap.parse_args(argv)

    if args.cmd in (None, "tick"):
        tick()
        return 0
    if args.cmd == "open":
        return cmd_open(args)
    if args.cmd == "done":
        return cmd_done(args)
    if args.cmd == "list":
        return cmd_list(args.all)
    if args.cmd == "show":
        tickets, _order, _closed = fold()
        t = tickets.get(args.id)
        print(json.dumps(t, ensure_ascii=False, indent=2) if t else f"没有行动单 {args.id}")
        return 0
    if args.cmd == "stats":
        return cmd_stats()
    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
