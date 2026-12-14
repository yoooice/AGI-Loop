#!/usr/bin/env python
"""自改账本：允许改自己的脚本，但每一次都必须能被复验、能退回。

规矩（写在代码里，不靠自觉）：
  1. 只许改 loop/ 下的 .py / .json / .jsonl；别处一律拒绝。
  2. 改前先 begin：存快照 + 记 sha256，拿到 id。
  3. 改完跑 verify：命令退出码必须为 0，否则自动 revert 回快照。
  4. 只有 verify 过了才能 commit；commit 记 unified diff 进 journal。
  5. revert 任何时候都能用，且不依赖“我记得改了什么”。

用法：
  selfchange.py begin --file loop\\rules\\rules.py --why "加 --json"
  selfchange.py verify --id sc-... --cmd "python rules.py list"
  selfchange.py commit --id sc-...
  selfchange.py revert --id sc-...
  selfchange.py list
"""
import argparse
import datetime as dt
import difflib
import hashlib
import io
import json
import pathlib
import shutil
import subprocess
import sys

CST = dt.timezone(dt.timedelta(hours=8))
LOOP = pathlib.Path(__file__).resolve().parents[1]
STORE = LOOP / "selfchange"
SNAPS = STORE / "snapshots"
JOURNAL = STORE / "journal.jsonl"
ALLOWED_SUFFIX = {".py", ".json", ".jsonl", ".md", ".txt"}


def now():
    return dt.datetime.now(CST).isoformat(timespec="seconds")


def sha(p: pathlib.Path):
    return hashlib.sha256(p.read_bytes()).hexdigest()[:16] if p.exists() else ""


def load_journal():
    if not JOURNAL.exists():
        return []
    rows = []
    for line in io.open(JOURNAL, encoding="utf-8-sig"):
        line = line.strip()
        if line:
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def save_journal(rows):
    JOURNAL.parent.mkdir(parents=True, exist_ok=True)
    io.open(JOURNAL, "w", encoding="utf-8", newline="\n").write(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n"
    )


def inside_loop(p: pathlib.Path):
    try:
        p.resolve().relative_to(LOOP.resolve())
        return True
    except ValueError:
        return False


def cmd_begin(a):
    p = pathlib.Path(a.file)
    if not p.is_absolute():
        p = (LOOP / a.file)
    if not inside_loop(p):
        print(f"拒绝：{p} 不在 {LOOP} 下", file=sys.stderr)
        return 2
    if p.suffix.lower() not in ALLOWED_SUFFIX:
        print(f"拒绝：只许改 {sorted(ALLOWED_SUFFIX)}", file=sys.stderr)
        return 2
    if not p.exists():
        print(f"拒绝：{p} 不存在（新建文件不在自改范围内）", file=sys.stderr)
        return 2
    rows = load_journal()
    sid = "sc-" + dt.datetime.now(CST).strftime("%Y%m%d%H%M%S") + f"-{len(rows) + 1}"
    SNAPS.mkdir(parents=True, exist_ok=True)
    snap = SNAPS / f"{sid}{p.suffix}"
    shutil.copy2(p, snap)
    rows.append({
        "id": sid, "at": now(), "file": str(p), "why": a.why or "",
        "before": sha(p), "snapshot": str(snap), "status": "open",
        "verify": None, "after": None,
    })
    save_journal(rows)
    print(json.dumps({"ok": True, "id": sid, "file": str(p), "before": sha(p)}, ensure_ascii=False))
    return 0


def find(rows, sid):
    for r in rows:
        if r["id"] == sid:
            return r
    return None


def cmd_verify(a):
    rows = load_journal()
    r = find(rows, a.id)
    if not r:
        print(f"没有 {a.id}", file=sys.stderr)
        return 2
    p = pathlib.Path(r["file"])
    before = p.read_text(encoding="utf-8", errors="ignore") if p.exists() else ""
    proc = subprocess.run(a.cmd, shell=True, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", cwd=str(LOOP))
    ok = proc.returncode == 0
    tail = ((proc.stdout or "") + (proc.stderr or "")).strip().splitlines()[-3:]
    r["verify"] = {"cmd": a.cmd, "ok": ok, "code": proc.returncode, "tail": tail, "at": now()}
    if not ok:
        shutil.copy2(r["snapshot"], p)
        r["status"] = "reverted"
        r["after"] = sha(p)
        save_journal(rows)
        print(json.dumps({"ok": False, "reverted": True, "code": proc.returncode, "tail": tail},
                         ensure_ascii=False))
        return 1
    r["after"] = sha(p)
    save_journal(rows)
    print(json.dumps({"ok": True, "code": 0, "after": sha(p), "tail": tail}, ensure_ascii=False))
    return 0


def cmd_commit(a):
    rows = load_journal()
    r = find(rows, a.id)
    if not r:
        print(f"没有 {a.id}", file=sys.stderr)
        return 2
    if not (r.get("verify") or {}).get("ok"):
        print("拒绝：verify 没通过（或还没跑），不能 commit", file=sys.stderr)
        return 2
    p = pathlib.Path(r["file"])
    old = io.open(r["snapshot"], encoding="utf-8", errors="ignore").read().splitlines()
    new = p.read_text(encoding="utf-8", errors="ignore").splitlines() if p.exists() else []
    diff = list(difflib.unified_diff(old, new, fromfile="before", tofile="after", lineterm="", n=2))
    r["status"] = "committed"
    r["committedAt"] = now()
    r["diff"] = "\n".join(diff[:200])
    r["lines"] = {"removed": sum(1 for x in diff if x.startswith("-") and not x.startswith("---")),
                  "added": sum(1 for x in diff if x.startswith("+") and not x.startswith("+++"))}
    save_journal(rows)
    print(json.dumps({"ok": True, "id": a.id, "lines": r["lines"]}, ensure_ascii=False))
    return 0


def cmd_revert(a):
    rows = load_journal()
    r = find(rows, a.id)
    if not r:
        print(f"没有 {a.id}", file=sys.stderr)
        return 2
    p = pathlib.Path(r["file"])
    shutil.copy2(r["snapshot"], p)
    r["status"] = "reverted"
    r["revertedAt"] = now()
    r["after"] = sha(p)
    save_journal(rows)
    print(json.dumps({"ok": True, "reverted": str(p), "restored": r["after"]}, ensure_ascii=False))
    return 0


def cmd_list(a):
    rows = load_journal()
    for r in rows[-15:]:
        v = r.get("verify") or {}
        flag = "ok" if v.get("ok") else ("fail" if v else "-")
        print(f"{r['id']} [{r['status']}] {pathlib.Path(r['file']).name} verify={flag} why={r.get('why','')[:30]}")
    print(f"共 {len(rows)} 条")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["begin", "verify", "commit", "revert", "list"])
    ap.add_argument("--file")
    ap.add_argument("--why")
    ap.add_argument("--id")
    ap.add_argument("--cmd")
    a = ap.parse_args()
    if a.action == "begin":
        return cmd_begin(a)
    if a.action == "verify":
        return cmd_verify(a)
    if a.action == "commit":
        return cmd_commit(a)
    if a.action == "revert":
        return cmd_revert(a)
    return cmd_list(a)


if __name__ == "__main__":
    sys.exit(main())


