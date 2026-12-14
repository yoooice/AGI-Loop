#!/usr/bin/env python
"""扫环境：每天一次，机械地看四样东西，不调模型。

  1. 计划任务：DSH* 里谁被禁用、谁该跑没跑、上次结果不是 0
  2. 进程：python / pythonw 有没有在跑（只数个数，不认是谁）
  3. 端口：本地面板该开的开没开
  4. 写盘：关键目录最近 24 小时有没有落下东西

输出两段：给人看的一行一条，和 --json 的结构化结果。
有问题的行以 `!` 开头。全部正常时只打一行 `ok`。
"""
import csv
import io
import json
import os
import socket
import subprocess
import sys
import time
from datetime import datetime

TASK_PREFIX = "DSH"
# 有意关掉的：语音唤醒 2026-12-11 起停用（未完工不常开），不再每天报它禁用
TASK_KNOWN_OFF = {"DSH Voice Wake"}
PORTS = [("agiloop-panel", 5942)]
_WORK = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WATCH_DIRS = [
    ("loop", os.path.join(_WORK, "loop")),
    ("memory", os.path.join(_WORK, "memory")),
    ("memcore", os.path.expanduser("~/.dsh/memcore")),
]
DAY = 86400


def run(cmd):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="ignore", timeout=30)
        return p.returncode, p.stdout, p.stderr
    except Exception as e:  # noqa: BLE001
        return 1, "", str(e)


def parse_time(s):
    s = (s or "").strip()
    for fmt in ("%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def scan_tasks():
    code, out, err = run(["schtasks", "/query", "/fo", "csv", "/v"])
    if code != 0:
        return [{"name": "?", "problem": f"schtasks 失败: {err[:80]}"}]
    rows = list(csv.reader(io.StringIO(out)))
    if not rows:
        return []
    header = [h.strip() for h in rows[0]]
    idx = {name: i for i, name in enumerate(header)}

    def cell(row, *names):
        for n in names:
            for key, i in idx.items():
                if n in key and i < len(row):
                    return row[i].strip()
        return ""

    bad = []
    now = datetime.now()
    for row in rows[1:]:
        name = cell(row, "TaskName", "任务名")
        if not name.upper().startswith(TASK_PREFIX.upper()):
            continue
        if name.split("\\")[-1] in TASK_KNOWN_OFF:
            continue
        status = cell(row, "Status", "状态")
        nxt = parse_time(cell(row, "Next Run Time", "下次运行时间"))
        last = parse_time(cell(row, "Last Run Time", "上次运行时间"))
        result = cell(row, "Last Result", "上次结果")
        if "disabled" in status.lower() or "禁用" in status:
            bad.append({"name": name, "problem": "已禁用"})
            continue
        if nxt is None and last is not None:
            bad.append({"name": name, "problem": "没有下次运行时间"})
        if result not in ("", "0", "267009", "267011", "267014"):
            bad.append({"name": name, "problem": f"上次结果 {result}"})
        if last is None and now.hour >= 12:
            bad.append({"name": name, "problem": "从没跑过"})
    return bad


def scan_procs():
    code, out, _ = run(["tasklist", "/fo", "csv", "/nh"])
    if code != 0:
        return {"python": None, "note": "tasklist 失败"}
    count = 0
    for line in out.splitlines():
        if "python" in line.lower():
            count += 1
    return {"python": count}


def scan_ports():
    out = []
    for name, port in PORTS:
        s = socket.socket()
        s.settimeout(0.8)
        try:
            s.connect(("127.0.0.1", port))
            out.append({"name": name, "port": port, "open": True})
        except OSError:
            out.append({"name": name, "port": port, "open": False})
        finally:
            s.close()
    return out


def wake_alive():
    """语音唤醒有没有在跑。voice 目录只在命中关键词时才写文件，
    平时安静是正常的，不能拿「24 小时没写盘」判它死了。"""
    code, out, _ = run([
        "powershell", "-NoProfile", "-Command",
        "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | "
        "Where-Object { $_.CommandLine -like '*wake_word.py*' } | Measure-Object | "
        "Select-Object -ExpandProperty Count",
    ])
    return code == 0 and out.strip().isdigit() and int(out.strip()) > 0


def scan_dirs():
    alive = wake_alive()
    out = []
    now = time.time()
    for name, path in WATCH_DIRS:
        if not os.path.isdir(path):
            out.append({"name": name, "path": path, "problem": "目录不存在"})
            continue
        newest = 0.0
        for root, _dirs, files in os.walk(path):
            if root.count(os.sep) - path.count(os.sep) > 2:
                continue
            for f in files:
                try:
                    m = os.path.getmtime(os.path.join(root, f))
                except OSError:
                    continue
                newest = max(newest, m)
        age_h = round((now - newest) / 3600, 1) if newest else None
        quiet_ok = name == "voice" and alive
        out.append({"name": name, "hours_since_write": age_h, "quiet_ok": quiet_ok,
                    "problem": None if quiet_ok or (age_h is not None and age_h < 24) else "24 小时没写盘"})
    return out


def _prev_since(path):
    """读上一次的 scan.jsonl，把「这条什么时候第一次出现」接下去。"""
    prev = {}
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                for x in rec.get("findings", []):
                    if x.get("key") and x.get("since"):
                        prev[x["key"]] = x["since"]
    except OSError:
        pass
    return prev


def log_run(res):
    """每天一行，给方向 D3/D4 取值用：异常有几条、哪类、各自从什么时候开始。

    2026-12-11 改：每条发现带稳定的 key（kind:name）和 since（第一次出现的时间），
    跨天沿用；下次再出现同一个 key 就能算出「活了多久才被发现」。
    """
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "scan.jsonl")
    prev = _prev_since(path)
    findings = []
    for t in res["tasks"]:
        findings.append({"kind": "task", "name": t["name"], "problem": t["problem"]})
    for p in res["ports"]:
        if not p["open"]:
            findings.append({"kind": "port", "name": f"{p['name']}:{p['port']}", "problem": "没开"})
    for d in res["dirs"]:
        if d.get("problem"):
            findings.append({"kind": "dir", "name": d["name"], "problem": d["problem"]})
    if res["procs"].get("python") == 0:
        findings.append({"kind": "proc", "name": "python", "problem": "没有 python 在跑"})
    for x in findings:
        x["key"] = f"{x['kind']}:{x['name']}"
        x["since"] = prev.get(x["key"]) or res["at"]
    rec = {
        "at": res["at"],
        "problems": res["problems"],
        "findings": findings,
        "python": res["procs"].get("python"),
    }
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError:
        pass


def main():
    res = {
        "at": datetime.now().isoformat(timespec="seconds"),
        "tasks": scan_tasks(),
        "procs": scan_procs(),
        "ports": scan_ports(),
        "dirs": scan_dirs(),
    }
    lines = []
    for t in res["tasks"]:
        lines.append(f"! 计划任务 {t['name']}：{t['problem']}")
    for p in res["ports"]:
        if not p["open"]:
            lines.append(f"! 端口 {p['name']}:{p['port']} 没开")
    for d in res["dirs"]:
        if d.get("problem"):
            lines.append(f"! 写盘 {d['name']}（{d['hours_since_write']}h）：{d['problem']}")
    py = res["procs"].get("python")
    if py == 0:
        lines.append("! 进程：没有 python 在跑（语音唤醒该有两个）")
    if os.environ.get("SCAN_FAKE"):
        lines.append("! 测试注入的假异常")
    res["problems"] = len(lines)
    log_run(res)
    if "--json" in sys.argv:
        print(json.dumps(res, ensure_ascii=False, indent=1))
        sys.exit(2 if res["problems"] else 0)
    if not lines:
        print(f"ok · 任务 {len([t for t in res['tasks']])} 项异常 0 · python {py} · 端口全开 · 目录都在写")
    else:
        for line in lines:
            print(line)
        print(f"共 {len(lines)} 处异常")
    # 2026-12-11：有问题就用 2 退出，自检不用读字
    sys.exit(2 if res["problems"] else 0)


if __name__ == "__main__":
    main()
