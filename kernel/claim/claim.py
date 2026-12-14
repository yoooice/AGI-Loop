#!/usr/bin/env python
"""判据账：每条判断都得写清「谁来判、什么时候判、怎么判」。

用法：
  claim.py scan                 扫所有账本，列出缺判据 / 缺判期 / 过期未判的条目
  claim.py add --claim "..." --judge data|him|external|self --check-by 2026-12-15 --how "..."
  claim.py set --id <id> --judge ... --check-by ...
  claim.py stats                按判据来源统计

为什么要有这个：没有判期和裁判来源的判断，写下来只是说法，攒三年也长不出能力。
判据来源只有四类：
  data     本地文件/日志能直接算（最硬）
  him      主人会当场否或认（外部）
  external 平台数据、评论、第三方（外部）
  self     只有我自己看（最软，长期会漂）
"""
import argparse
import datetime as dt
import io
import json
import pathlib
import re
import subprocess
import sys

CST = dt.timezone(dt.timedelta(hours=8))
LOOP = pathlib.Path(__file__).resolve().parents[1]
LEDGERS = [
    ("think", LOOP / "think" / "thinking.jsonl"),
    ("daily", LOOP / "daily.jsonl"),
]
FORECAST_DIR = LOOP / "forecast"
JUDGES = ("data", "him", "external", "self")


def now():
    return dt.datetime.now(CST).isoformat(timespec="seconds")


def load(path):
    if not path.exists():
        return []
    rows = []
    for line in io.open(path, encoding="utf-8-sig"):
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def save(path, rows):
    text = "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n"
    io.open(path, "w", encoding="utf-8", newline="\n").write(text)


def forecast_rows():
    out = []
    for p in sorted(FORECAST_DIR.glob("*.jsonl")):
        for r in load(p):
            r["_file"] = p
            out.append(r)
    return out


def is_open(r):
    st = str(r.get("status") or r.get("state") or "open").lower()
    return st in ("open", "running", "pending", "")


def has_check(r):
    return bool(r.get("checkBy") or r.get("check_by") or r.get("due"))


def judge_of(r):
    j = r.get("judge")
    if j:
        return str(j)
    if r.get("by") == "human":
        return "him"
    return ""


def scan(args):
    buckets = []
    for name, path in LEDGERS:
        for r in load(path):
            buckets.append((name, path, r))
    for r in forecast_rows():
        buckets.append(("forecast", r.get("_file"), r))

    total = len(buckets)
    no_judge = [b for b in buckets if not judge_of(b[2])]
    no_check = [b for b in buckets if not has_check(b[2])]
    overdue = []
    t = dt.datetime.now(CST)
    for b in buckets:
        if not is_open(b[2]):
            continue
        raw = b[2].get("checkBy") or b[2].get("check_by") or b[2].get("due")
        if not raw:
            continue
        try:
            if dt.datetime.fromisoformat(str(raw).replace("Z", "+00:00")) < t:
                overdue.append(b)
        except ValueError:
            continue

    print(f"条目 {total}｜缺判据来源 {len(no_judge)}｜缺判期 {len(no_check)}｜过期未判 {len(overdue)}")
    if args.verbose:
        for label, rows in (("缺判据来源", no_judge), ("缺判期", no_check), ("过期未判", overdue)):
            for name, path, r in rows[:10]:
                text = str(r.get("claim") or r.get("prediction") or r.get("picked") or "")[:60]
                print(f"  [{label}] {name} {r.get('id') or ''} {text}")
    return 0


def find_row(rows, rid):
    for r in rows:
        if str(r.get("id")) == rid:
            return r
    return None


def cmd_backfill(args):
    """给老条目补 judge：daily 的预测能靠文件/日志核，算 data；
    think 的判断要靠人点头，算 him；forecast 看有没有外部数据点。"""
    changed = 0
    for name, path in LEDGERS:
        rows = load(path)
        for r in rows:
            if judge_of(r):
                continue
            r["judge"] = "data" if name == "daily" else "him"
            if not r.get("checkBy") and not r.get("check_by"):
                r["checkBy"] = r.get("checkBy") or ""
            changed += 1
        if changed:
            save(path, rows)
    for p in sorted(FORECAST_DIR.glob("*.jsonl")):
        rows = load(p)
        for r in rows:
            if judge_of(r):
                continue
            r["judge"] = "him"
            changed += 1
        save(p, rows)
    print(f"补了 {changed} 条")


def cmd_due(args):
    t = dt.datetime.now(CST)
    rows = []
    for name, path in LEDGERS:
        for r in load(path):
            rows.append((name, r))
    for r in forecast_rows():
        rows.append(("forecast", r))
    rows += [("claim", r) for r in load(LOOP / "claim" / "claims.jsonl")]
    due = []
    for name, r in rows:
        if not is_open(r):
            continue
        raw = r.get("checkBy") or r.get("check_by") or r.get("due")
        if not raw:
            continue
        try:
            if dt.datetime.fromisoformat(str(raw).replace("Z", "+00:00")) < t:
                due.append((name, r))
        except ValueError:
            continue
    print(f"到期待判 {len(due)} 条")
    for name, r in due:
        text = str(r.get("claim") or r.get("prediction") or r.get("picked") or "")[:70]
        print(f"  [{name}|{judge_of(r) or '未标'}] {r.get('id') or ''} {raw_of(r)}")
        print(f"      {text}")
    return 0


def raw_of(r):
    return r.get("checkBy") or r.get("check_by") or r.get("due")


def cmd_sync(args):
    """把「结果行」贴回原条目：daily.jsonl 里有 {"ref":"day5","result":"hit"}，
    原条目却还挂着 open —— 这是 2026-12-08 发现的账实不符，扫出来才算清。"""
    path = LOOP / "daily.jsonl"
    rows = load(path)
    results = {}
    for r in rows:
        ref = str(r.get("ref") or "")
        if ref and r.get("result"):
            results[ref] = r
    n = 0
    for r in rows:
        day = r.get("day")
        if day is None:
            continue
        key = f"day{day}"
        res = results.get(key)
        if not res or not is_open(r):
            continue
        r["status"] = "settled"
        r["verdict"] = res.get("result")
        r["evidence"] = res.get("note", "")
        r["judgedAt"] = res.get("at") or now()
        n += 1
    if n:
        save(path, rows)
    print(f"贴回 {n} 条")


def cmd_ask(args):
    """把要他点头的判断攒成一页，别一条一条去烦他。"""
    rows = []
    for name, path in LEDGERS:
        for r in load(path):
            rows.append((name, r))
    for r in forecast_rows():
        rows.append(("forecast", r))
    rows += [("claim", r) for r in load(LOOP / "claim" / "claims.jsonl")]
    pending = []
    for name, r in rows:
        if not is_open(r) or judge_of(r) != "him":
            continue
        text = str(r.get("claim") or r.get("prediction") or r.get("picked") or "").strip()
        if not text:
            continue
        # 跳过自测条目：f001/f003 这类是 forecast 自己的冒烟测试，不是真判断
        if text.startswith("测试") or "能自己写链" in text:
            continue
        pending.append((name, r, text))
    limit = max(1, int(args.limit or 5))
    print(f"要他判的 {len(pending)} 条，先给 {min(limit, len(pending))} 条")
    for name, r, text in pending[:limit]:
        print(f"  [{name}] {r.get('id') or ''} 判期 {raw_of(r) or '无'}")
        print(f"      {text[:90]}")
        print(f"      → claim.py judge --id {r.get('id') or '<id>'} --verdict hit|miss --evidence '...'")
    return 0


def cmd_judge(args):
    # 2026-12-13：加 observe / trial 两种「还没到能判的时候」。
    #   observe 判据不够、先看一段（记一次复查日）；trial 已经试错过 N 次、按次数证明而非时间证明。
    # 两者都留着 open，不结案，但把 verdict 和 evidence 记下来，stats 里单独数。
    if args.verdict not in ("hit", "miss", "void", "observe", "trial"):
        print("verdict 只能是 hit/miss/void/observe/trial", file=sys.stderr)
        return 2
    staying = args.verdict in ("observe", "trial")
    # daily 的预测行没有 id 字段（2026-12-08 发现）：允许 --id day8 / daily-day8，按 day 字段定位。
    m = re.fullmatch(r"(?:daily-)?day(\d+)", str(args.id or "").strip())
    if m:
        p = LOOP / "daily.jsonl"
        rows = load(p)
        day = m.group(1)
        for r in rows:
            if str(r.get("day")) == day and str(r.get("status") or "open") == "open":
                r["judgedAt"] = now()
                if staying:
                    r["lastVerdict"] = args.verdict
                    r["note"] = args.evidence or ""
                else:
                    r["result"] = args.verdict
                    r["note"] = args.evidence or ""
                    r["status"] = "settled"
                save(p, rows)
                print(json.dumps({"ok": True, "id": args.id, "file": str(p), "day": day,
                                  "staysOpen": staying}, ensure_ascii=False))
                return 0
        print("没有这个 id", file=sys.stderr)
        return 1
    targets = [LOOP / "claim" / "claims.jsonl", LOOP / "daily.jsonl", LOOP / "think" / "thinking.jsonl"]
    for p in sorted(FORECAST_DIR.glob("*.jsonl")):
        targets.append(p)
    for p in targets:
        rows = load(p)
        r = find_row(rows, args.id)
        if not r:
            continue
        r["verdict"] = args.verdict
        r["evidence"] = args.evidence or ""
        r["judgedAt"] = now()
        if staying:
            r["lastVerdict"] = args.verdict
        else:
            r["status"] = "settled"
            r["state"] = "settled"
        save(p, rows)
        print(json.dumps({"ok": True, "id": args.id, "file": str(p), "staysOpen": staying}, ensure_ascii=False))
        return 0
    print("没有这个 id", file=sys.stderr)
    return 1


def cmd_add(args):
    judge = args.judge
    if judge not in JUDGES:
        print(f"judge 只能是 {JUDGES}", file=sys.stderr)
        return 2
    path = LOOP / "claim" / "claims.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    rid = "c-" + dt.datetime.now(CST).strftime("%Y%m%d%H%M%S")
    row = {
        "id": rid,
        "at": now(),
        "claim": args.claim,
        "judge": judge,
        "checkBy": args.check_by,
        "how": args.how or "",
        "status": "open",
    }
    with io.open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(json.dumps({"ok": True, "id": rid, "path": str(path)}, ensure_ascii=False))


def cmd_set(args):
    path = LOOP / "claim" / "claims.jsonl"
    rows = load(path)
    r = find_row(rows, args.id)
    if not r:
        print("没有这个 id", file=sys.stderr)
        return 1
    if args.judge:
        r["judge"] = args.judge
    if args.check_by:
        r["checkBy"] = args.check_by
    if args.how:
        r["how"] = args.how
    r["updated"] = now()
    save(path, rows)
    print(json.dumps({"ok": True, "id": args.id}, ensure_ascii=False))


def is_due(r, t=None):
    """判期是否已到（只认 ISO 时间，坏格式算没到）。"""
    raw = r.get("checkBy") or r.get("check_by") or r.get("due")
    if not raw:
        return False
    try:
        return dt.datetime.fromisoformat(str(raw).replace("Z", "+00:00")) < (t or dt.datetime.now(CST))
    except ValueError:
        return False


def check_of(r):
    """从 how 里取可跑的判据：cmd:<命令行> 或 path:<路径>。取不到返回 None。"""
    h = str(r.get("how") or "").strip()
    if h.startswith("cmd:"):
        return ("cmd", h[4:].strip())
    if h.startswith("path:"):
        return ("path", h[5:].strip())
    return None


def cmd_autojudge(args):
    """第三种方案（2026-12-08）：data 类先自己判，判不了的才谈第三方。

    命令跑退出码（0 算 hit），路径看存不存在。每跑一条都记证据，
    判不动的进 need 列表——那就是「真正需要第三方」的量。
    """
    t = dt.datetime.now(CST)
    targets = list(LEDGERS) + [("claim", LOOP / "claim" / "claims.jsonl")]
    judged, waiting, need = [], [], []
    for name, path in targets:
        rows = load(path)
        changed = False
        for r in rows:
            if not is_open(r) or not is_due(r, t):
                continue
            j = judge_of(r) or ""
            chk = check_of(r)
            if j != "data" or not chk:
                why = "没有 cmd:/path: 可跑" if j == "data" else f"judge={j or '未标'}"
                need.append({
                    "id": r.get("id"), "file": name, "judge": j or "未标", "why": why,
                    "claim": str(r.get("claim") or r.get("prediction") or r.get("picked") or "")[:60],
                })
                continue
            kind, val = chk
            if kind == "path":
                p = pathlib.Path(val)
                ok, evidence = p.exists(), f"path exists={p.exists()}: {val}"
            else:
                # 2026-12-08：PATH 上的 python 是 WindowsApps 占位，直接跑 exit 9009。
                # 判据里写 python 的一律换成本进程的解释器，别人写判据也不用记绝对路径。
                cmd = val
                if cmd.lower().startswith("python "):
                    cmd = sys.executable + cmd[6:]
                try:
                    pr = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=180)
                    ok = pr.returncode == 0
                    out = (pr.stdout or pr.stderr or "").strip().splitlines()
                    evidence = f"exit {pr.returncode}: {(out[-1][:120] if out else '')}"
                except Exception as e:  # 命令本身跑不起来，不是判断错
                    waiting.append({"id": r.get("id"), "file": name, "why": f"命令跑不动: {e}"})
                    continue
                if pr.returncode in (9009, 127):  # 找不到命令：环境问题，不判
                    waiting.append({"id": r.get("id"), "file": name,
                                    "why": f"命令不存在(exit {pr.returncode}): {val[:80]}"})
                    continue
            judged.append({"id": r.get("id"), "file": name,
                           "verdict": "hit" if ok else "miss", "evidence": evidence})
            if not args.dry:
                r["verdict"] = "hit" if ok else "miss"
                r["evidence"] = evidence
                r["judgedAt"] = now()
                r["status"] = "settled"
                r["state"] = "settled"
                changed = True
        if changed:
            save(path, rows)
    if not args.dry:
        log = LOOP / "claim" / "autojudge.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        with io.open(log, "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps({
                "at": now(), "judged": len(judged), "waiting": len(waiting),
                "need_third_party": len(need),
            }, ensure_ascii=False) + "\n")
    print(json.dumps({
        "ok": True, "dry": bool(args.dry),
        "judged": judged, "waiting": waiting,
        "need_third_party": len(need), "need": need[:10],
    }, ensure_ascii=False, indent=1))
    return 0


def cmd_stats(args):
    rows = []
    for name, path in LEDGERS:
        rows += load(path)
    rows += forecast_rows()
    rows += load(LOOP / "claim" / "claims.jsonl")
    counts = {}
    for r in rows:
        j = judge_of(r) or "未标"
        counts[j] = counts.get(j, 0) + 1
    print(json.dumps(counts, ensure_ascii=False, indent=1))
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["scan", "add", "set", "stats", "backfill", "due", "judge", "sync", "ask", "autojudge"])
    ap.add_argument("--claim")
    ap.add_argument("--judge")
    ap.add_argument("--check-by", dest="check_by")
    ap.add_argument("--how")
    ap.add_argument("--id")
    ap.add_argument("--verdict")
    ap.add_argument("--evidence")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()
    if a.cmd == "scan":
        return scan(a)
    if a.cmd == "add":
        if not a.claim or not a.judge or not a.check_by:
            print("add 需要 --claim --judge --check-by", file=sys.stderr)
            return 2
        return cmd_add(a)
    if a.cmd == "set":
        return cmd_set(a)
    if a.cmd == "backfill":
        return cmd_backfill(a)
    if a.cmd == "due":
        return cmd_due(a)
    if a.cmd == "judge":
        return cmd_judge(a)
    if a.cmd == "sync":
        return cmd_sync(a)
    if a.cmd == "ask":
        return cmd_ask(a)
    if a.cmd == "autojudge":
        return cmd_autojudge(a)
    return cmd_stats(a)


if __name__ == "__main__":
    sys.exit(main())
