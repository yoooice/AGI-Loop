#!/usr/bin/env python
# -*- coding: utf-8 -*-
# plugin: forecast
# layer: eye
# name: 押注

"""预测账本：先押一个可判定的判断，到点让现实结算。

为什么要有它：现在所有「我好一点了」都靠我自己说。说话不需要成本，
所以它算不上证据。这个账本把话变成押注——写下来、带时间、带判据，
到点由 probe 或人来判对错。错了就记错，不解释。

一条预测必需的六样：
  claim   一句话判断（能被判真假）
  checkby 什么时候之前能判
  probe   怎么判：cmd:<命令> / file:<路径> / ask（要人看）
  expect  预期结果（probe 的输出该是什么样）

用法：
  python forecast.py write --claim "..." --checkby 2026-12-06T22:00 --probe "cmd:..." --expect "..."
  python forecast.py list [--open]
  python forecast.py iface            # 给「他回来了」那三行用的一行摘要
"""
import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
LEDGER = os.path.join(HERE, "forecast.jsonl")
CFG = os.path.join(os.path.expanduser("~"), ".dsh", "memcore", "forecast-flag.json")
FLAG_MARK = 1
VERSION = "1"


def now():
    return datetime.now().astimezone()


def parse_dt(s):
    """接受 2026-12-06T22:00 / 2026-12-06T22:00+08:00 / 2026-12-06 22:00 / 2026-12-06。"""
    s = (s or "").strip()
    try:
        d = datetime.fromisoformat(s)
        return d if d.tzinfo else d.replace(tzinfo=now().tzinfo)
    except ValueError:
        pass
    for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            d = datetime.strptime(s, fmt)
            return d.replace(tzinfo=now().tzinfo)
        except ValueError:
            continue
    raise SystemExit("时间格式看不懂：%s（要 2026-12-06T22:00 这种）" % s)


def load():
    if not os.path.exists(LEDGER):
        return []
    out = []
    with open(LEDGER, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return out


def append(rec):
    os.makedirs(HERE, exist_ok=True)
    with open(LEDGER, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def next_id(rows):
    n = 0
    for r in rows:
        rid = str(r.get("id", ""))
        if rid.startswith("f") and rid[1:].isdigit():
            n = max(n, int(rid[1:]))
    return "f%03d" % (n + 1)


def is_open(r):
    return r.get("verdict") in (None, "", "open")


def cmd_write(args):
    rows = load()
    p = getattr(args, "p", None)
    if p is not None:
        try:
            p = float(p)
        except (TypeError, ValueError):
            raise SystemExit("--p 要一个 0 到 100 的数")
        if not (0.0 <= p <= 100.0):
            raise SystemExit("--p 要落在 0 到 100 之间")
    rec = {
        "id": next_id(rows),
        "at": now().isoformat(timespec="seconds"),
        "claim": args.claim.strip(),
        "checkby": parse_dt(args.checkby).isoformat(timespec="minutes"),
        "probe": (args.probe or "").strip(),
        "expect": (args.expect or "").strip(),
        "p": p,
        "verdict": "open",
        "evidence": "",
        "settled_at": "",
        "v": VERSION,
    }
    if not rec["claim"]:
        raise SystemExit("claim 不能为空")
    append(rec)
    warn = ""
    if p is None:
        warn = "（没写 --p：这条进不了校准，只能算对错）"
    print(json.dumps({"id": rec["id"], "p": p, "checkby": rec["checkby"],
                      "probe": rec["probe"], "warn": warn}, ensure_ascii=False))


def cmd_list(args):
    rows = load()
    if args.open:
        rows = [r for r in rows if is_open(r)]
    for r in rows:
        st = "OPEN" if is_open(r) else r.get("verdict", "?")
        print("%s [%s] %s | 判期 %s" % (r.get("id"), st, r.get("claim", "")[:60],
                                        r.get("checkby", "")))
    print("共 %d 条，未结算 %d 条" % (len(rows), sum(1 for r in rows if is_open(r))))


def run_probe(probe, timeout=60):
    """只跑 cmd: 前缀，返回 (ok, text)。file: 只判存在。ask 不跑。"""
    if probe.startswith("cmd:"):
        cmd = probe[4:].strip()
        try:
            p = subprocess.run(cmd, shell=True, capture_output=True, text=True,
                               timeout=timeout, encoding="utf-8", errors="replace")
        except subprocess.TimeoutExpired:
            return False, "超时"
        out = ((p.stdout or "") + "\n" + (p.stderr or "")).strip()
        return p.returncode == 0, out[-800:]
    if probe.startswith("file:"):
        path = probe[5:].strip()
        return os.path.exists(path), path
    return False, "probe 不是 cmd:/file:，要人判"


def cmd_settle(args):
    rows = load()
    target = None
    for r in rows:
        if r.get("id") == args.id:
            target = r
    if not target:
        raise SystemExit("没有这条：%s" % args.id)
    if not is_open(target):
        print("已经结算过：%s" % target.get("verdict"))
        return
    if args.auto:
        ok, text = run_probe(target.get("probe", ""))
        verdict = "hit" if ok else "miss"
        evidence = (text or "").strip()[:400]
        if not target.get("probe", "").startswith(("cmd:", "file:")):
            raise SystemExit("这条没有自动 probe，只能 --verdict 手判")
    else:
        verdict = args.verdict
        evidence = (args.evidence or "").strip()[:400]
    if verdict not in ("hit", "miss", "void"):
        raise SystemExit("verdict 只能是 hit / miss / void")
    target["verdict"] = verdict
    target["evidence"] = evidence
    target["settled_at"] = now().isoformat(timespec="seconds")
    p = target.get("p")
    if isinstance(p, (int, float)) and verdict in ("hit", "miss"):
        actual = 1.0 if verdict == "hit" else 0.0
        target["brier"] = round(((float(p) / 100.0 - actual) ** 2), 4)
    tmp = LEDGER + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    os.replace(tmp, LEDGER)
    print(json.dumps({"id": target["id"], "verdict": verdict, "evidence": evidence},
                     ensure_ascii=False))


def stats(rows):
    hit = sum(1 for r in rows if r.get("verdict") == "hit")
    miss = sum(1 for r in rows if r.get("verdict") == "miss")
    void = sum(1 for r in rows if r.get("verdict") == "void")
    done = hit + miss
    rate = (hit / done * 100.0) if done else None
    bs = [r["brier"] for r in rows if isinstance(r.get("brier"), (int, float))]
    brier = (sum(bs) / len(bs)) if bs else None
    return hit, miss, void, rate, brier


BUCKETS = [(0, 20), (20, 40), (40, 60), (60, 80), (80, 101)]


def calibration(rows):
    """按声称概率分桶，看每一桶实际发生了多少。样本少于 3 的桶只列不判。"""
    out = []
    for lo, hi in BUCKETS:
        sel = [r for r in rows if isinstance(r.get("p"), (int, float))
               and lo <= r["p"] < hi and r.get("verdict") in ("hit", "miss")]
        if not sel:
            out.append({"range": "%d-%d" % (lo, min(hi, 100)), "n": 0,
                        "said": None, "actual": None, "gap": None})
            continue
        said = sum(float(r["p"]) for r in sel) / len(sel)
        actual = sum(1.0 for r in sel if r.get("verdict") == "hit") / len(sel) * 100.0
        out.append({"range": "%d-%d" % (lo, min(hi, 100)), "n": len(sel),
                    "said": round(said, 1), "actual": round(actual, 1),
                    "gap": round(actual - said, 1)})
    return out


def cmd_stats(args):
    rows = load()
    hit, miss, void, rate, brier = stats(rows)
    overdue = [r for r in rows if is_open(r) and r.get("checkby")
               and parse_dt(r["checkby"]) < now()]
    payload = {
        "total": len(rows), "hit": hit, "miss": miss, "void": void,
        "hit_rate": None if rate is None else round(rate, 1),
        "open": sum(1 for r in rows if is_open(r)),
        "overdue": len(overdue),
        "brier": None if brier is None else round(brier, 4),
        "with_p": sum(1 for r in rows if isinstance(r.get("p"), (int, float))),
    }
    if brier is not None:
        payload["brier_verdict"] = ("比全押 50% 好" if brier < 0.25
                                    else "还不如全押 50%")
    payload["calibration"] = calibration(rows)
    print(json.dumps(payload, ensure_ascii=False))


def cmd_sync(args):
    """把未结算条数写给 memcore 的 cue 读，0 条就删掉。"""
    rows = [r for r in load() if is_open(r)]
    os.makedirs(os.path.dirname(CFG), exist_ok=True)
    if rows:
        overdue = sum(1 for r in rows if r.get("checkby") and parse_dt(r["checkby"]) < now())
        payload = {"mark": FLAG_MARK, "count": len(rows), "overdue": overdue}
        with open(CFG, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
        print(json.dumps(payload, ensure_ascii=False))
    else:
        if os.path.exists(CFG):
            os.remove(CFG)
        print("{}")


def cmd_iface(args):
    """给 wake-brief 用：一行说清有几条押注在等现实回答。"""
    rows = load()
    openr = [r for r in rows if is_open(r)]
    hit, miss, void, rate, brier = stats(rows)
    if not openr:
        if hit + miss:
            line = "未结押注 0 条；已结算 %d 条命中率 %s%%" % (
                hit + miss, "—" if rate is None else round(rate, 1))
            if brier is not None:
                line += "，Brier %s" % round(brier, 3)
            print(line)
        else:
            print("押注账本空的")
        return
    overdue = [r for r in openr if r.get("checkby") and parse_dt(r["checkby"]) < now()]
    line = "未结押注 %d 条" % len(openr)
    if overdue:
        line += "（其中 %d 条已过期，等结算）" % len(overdue)
    if hit + miss:
        line += "；已结算命中率 %s%%" % round(rate, 1)
    if brier is not None:
        line += "，Brier %s" % round(brier, 3)
    print(line)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd")

    w = sub.add_parser("write")
    w.add_argument("--claim", required=True)
    w.add_argument("--checkby", required=True)
    w.add_argument("--probe", default="")
    w.add_argument("--expect", default="")
    w.add_argument("--p", default=None,
                   help="声称概率 0-100；写了才能算校准，不写只算对错")
    w.set_defaults(fn=cmd_write)

    l = sub.add_parser("list")
    l.add_argument("--open", action="store_true")
    l.set_defaults(fn=cmd_list)

    s = sub.add_parser("settle")
    s.add_argument("--id", required=True)
    s.add_argument("--auto", action="store_true")
    s.add_argument("--verdict", default="")
    s.add_argument("--evidence", default="")
    s.set_defaults(fn=cmd_settle)

    st = sub.add_parser("stats")
    st.set_defaults(fn=cmd_stats)

    sy = sub.add_parser("sync")
    sy.set_defaults(fn=cmd_sync)

    if_ = sub.add_parser("iface")
    if_.set_defaults(fn=cmd_iface)

    args = ap.parse_args()
    if not getattr(args, "fn", None):
        ap.print_help()
        return
    args.fn(args)


if __name__ == "__main__":
    main()
