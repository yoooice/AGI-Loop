#!/usr/bin/env python
"""DSH Loop 的安装 / 卸载 / 自检。

    python loop/setup.py install    建计划任务 DSH Loop，停掉旧的三条
    python loop/setup.py uninstall  删计划任务（账本一律不动）
    python loop/setup.py check      看任务在不在、跑没跑起来

只碰 Windows 任务计划，不碰 loop/ 下的任何账本。卸载后数据仍在，重装接着用。
"""
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUN = HERE / "run.py"
STATE = HERE / "run.state.json"
LOG = HERE / "run.log.jsonl"

TASK = "DSH Loop"
LEGACY = ["DSH Pulse", "DSH Mood Sync", "DSH Wake Brief"]

PY = Path.home() / ".dsh" / "dsh-runtimes" / "dsh-primary-runtime" / "dependencies" / "python" / "python.exe"
if not PY.exists():
    PY = Path(sys.executable)
PYW = PY.with_name("pythonw.exe")


def sch(*args):
    r = subprocess.run(["schtasks", *args], capture_output=True, text=True, encoding="gbk",
                       errors="replace")
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def exists(name):
    code, _ = sch("/query", "/tn", name)
    return code == 0


def install():
    if not PY.exists():
        print(f"找不到 python：{PY}")
        return 1
    code, out = sch("/create", "/tn", TASK, "/tr", f'"{PYW}" "{RUN}" --tick',
                    "/sc", "minute", "/mo", "5", "/f")
    print(("建好 " if code == 0 else "建失败 ") + TASK)
    if code != 0:
        print(out.strip()[:400])
        return 1
    for name in LEGACY:
        if exists(name):
            sch("/change", "/tn", name, "/disable")
            print(f"停用旧任务 {name}")
    print(f"\n每 5 分钟跑一次。手动验一次：{PY} {RUN} --all")
    return 0


def uninstall():
    if exists(TASK):
        sch("/delete", "/tn", TASK, "/f")
        print(f"删掉 {TASK}")
    else:
        print(f"{TASK} 本来就不在")
    print("\n账本没动，还在：")
    for p in sorted(HERE.glob("*/*.jsonl")) + sorted(HERE.glob("*/*.json")):
        if p.name.endswith(".bak"):
            continue
        print(f"  {p.relative_to(HERE)}  {p.stat().st_size} 字节")
    print("\n要彻底清干净就手工删 loop/ 整个目录；~/.dsh/memcore/ 下的 *-flag.json 残留无害（没人读）")
    return 0


def check():
    print(f"任务 {TASK}：{'在' if exists(TASK) else '不在'}")
    if exists(TASK):
        _, out = sch("/query", "/tn", TASK, "/fo", "list", "/v")
        for line in out.splitlines():
            if any(k in line for k in ("Status", "状态", "Last Run", "上次运行", "Next Run", "下次运行",
                                       "Last Result", "上次结果")):
                print("  " + line.strip())
    print(f"\npythonw：{PYW}  {'存在' if PYW.exists() else '缺失'}")
    if STATE.exists():
        st = json.loads(STATE.read_text(encoding="utf-8")).get("tasks", {})
        print("\n各项上次运行：")
        for name, rec in st.items():
            print(f"  {name:<14} {'ok' if rec.get('ok') else 'fail'}  {rec.get('at') or rec.get('last', '-')}  {rec.get('ms', 0)}ms")
    else:
        print("\n还没有 run.state.json：一行都没跑过")
    if LOG.exists():
        lines = LOG.read_text(encoding="utf-8").strip().splitlines()[-3:]
        print("\n最近三条：")
        for line in lines:
            print("  " + line[:160])
    return 0


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else "check"
    fn = {"install": install, "uninstall": uninstall, "check": check}.get(action)
    if not fn:
        print(__doc__)
        sys.exit(2)
    sys.exit(fn())
