#!/usr/bin/env python3
"""loop 的统一入口：一条计划任务跑完所有周期性工作。

以前是四条独立任务（DSH Pulse / DSH Mood Sync / DSH Wake Brief / 22:00 自检），
跑的顺序靠时间差碰运气，mood 的衰减甚至被两条任务各推一次。这里按固定顺序、各自间隔跑：

  1. pulse         每  5 分钟  感知 → 事件 → 情绪 → 起念 → 出闸（顺带每天采一次 metrics）
  2. brief         每 10 分钟  回来定场三行
  3. goal-sync     每 30 分钟  目标到期 → goal-flag
  4. forecast-sync 每 60 分钟  押注过期 → forecast-flag
  5. plan-check    每 60 分钟  期限检查 → deadlines.json 的 done

mood 的推进已经合并进 pulse（pulse 每轮都会 advance），不再单独跑 mood/sync.py。

用法：
  run.py --tick      按间隔跑该跑的（计划任务调这个）
  run.py --all       全部跑一遍，不看间隔
  run.py --status    每项上次跑的时间与结果
  run.py --dry       只打印这轮会跑什么，不执行
"""
import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import BASE  # noqa: E402
STATE = BASE / "loop" / "run.state.json"
LOG = BASE / "loop" / "run.log.jsonl"
PY = sys.executable

# (name, script, args, every_minutes, 所属层)
TASKS = [
    ("pulse",         "loop/pulse/pulse.py",        ["--once"], 5,  "heart"),
    ("brief",         "loop/wake/brief.py",         [],         10, "ear"),
    ("goal-sync",     "loop/goal/goal.py",          ["--sync"], 30, "brain"),
    ("forecast-sync", "loop/forecast/forecast.py",  ["sync"],   60, "eye"),
    ("plan-check",    "loop/plan/plan_check.py",    [],         60, "hand"),
    # 2026-12-07 补：落差账本自己长草，没人挖就一直是旧条目。每周一次够了。
    ("gaps-mine",     "loop/gaps/gaps.py",          ["mine", "--days", "7"], 10080, "brain"),
    # 2026-12-09 补：自由行动选择器，每 5 分钟按 mood+欠账重排一次，写 choice-line.json 给 cue 用
    ("choice",        "loop/choice/choice.py",      ["tick"],   5,  "brain"),
    # 2026-12-14 补：行动闭环（投递开单→回执/过期结单）与学习回灌（成败汇总→choice/purpose 调权）
    ("act",           "loop/act/act.py",           ["tick"],   15, "hand"),
    ("learn",         "loop/learn/learn.py",       [],         60, "brain"),
]

MODULES = BASE / "loop" / "modules.json"

# 任务 → 它属于哪个可安装插件（modules.json 的 modules[layer].plugins 里存的就是这些 id）
TASK_PLUGIN = {
    "pulse": "pulse",
    "brief": "brief",
    "goal-sync": "goal-sync",
    "forecast-sync": "forecast",
    "plan-check": "plan-check",
    "gaps-mine": "gaps",
    "choice": "choice",
    "act": "act",
    "learn": "learn",
}


def installed_plugins():
    """扫 loop/ 下的插件头（# plugin / # layer），再对照 modules.json 的 plugins 列表。

    2026-12-07 增：装配页里把一个插件从插槽卸下来，它对应的任务就该停——
    光看层的 on 不够，一层能挂多个插件。
    """
    try:
        store = json.loads(MODULES.read_text(encoding="utf-8"))
        mods = store.get("modules") or {}
    except Exception:
        return None
    got = {}
    for layer, mod in mods.items():
        if layer == "core":
            continue
        got[layer] = set(mod.get("plugins") or [])
    return got


def modules_on():
    """装配页的插槽状态。文件不在或坏了就返回 None，表示不拦。

    2026-12-07 增：core 是总开关。它关着时返回 None —— 不拦任何层，
    各子系统按自己的节奏单独跑（默认模式），只是不再按七层装配图联动。
    2026-12-07 改：原「core 关 → 返回空集，全部跳过」→ 现「返回 None，
    独立模式照常跑」，因为主人要的是关掉 AGI 链路，不是关掉所有任务。
    """
    try:
        store = json.loads(MODULES.read_text(encoding="utf-8"))
        mods = store.get("modules") or {}
        core = mods.get("core")
        if core is not None and not core.get("on"):
            return None
        return {k for k, v in mods.items() if v.get("on")}
    except Exception:
        return None


def now():
    return time.time()


def load_state():
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except Exception:
        return {"tasks": {}}


def save_state(st):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")


def due(st, every_min):
    last = float(st.get("last") or 0)
    return (now() - last) >= every_min * 60


def run_one(name, script, args, timeout=300):
    path = BASE / script
    if not path.exists():
        return {"name": name, "ok": False, "error": "脚本不存在", "ms": 0}
    t0 = now()
    try:
        # 2026-12-07 改：子进程默认按 GBK 写 stdout，run.log 里中文一直是乱码。
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
        p = subprocess.run([PY, str(path)] + list(args),
                           capture_output=True, timeout=timeout,
                           encoding="utf-8", errors="replace", env=env)
        ms = int((now() - t0) * 1000)
        ok = p.returncode == 0
        out = (p.stdout or "").strip().splitlines()
        tail = out[-1][:300] if out else ""
        err = (p.stderr or "").strip()[-300:] if not ok else ""
        return {"name": name, "ok": ok, "ms": ms, "rc": p.returncode,
                "tail": tail, "err": err}
    except subprocess.TimeoutExpired:
        return {"name": name, "ok": False, "ms": int((now() - t0) * 1000),
                "error": "超时 %ds" % timeout}
    except Exception as exc:
        return {"name": name, "ok": False, "ms": int((now() - t0) * 1000),
                "error": str(exc)[:200]}


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--tick", action="store_true", help="按间隔跑该跑的（默认）")
    ap.add_argument("--all", action="store_true", help="全部跑一遍")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--dry", action="store_true")
    args = ap.parse_args(argv[1:])

    st = load_state()
    tasks_state = st.setdefault("tasks", {})

    if args.status:
        print("%-16s %-20s %s" % ("任务", "上次", "结果"))
        ons = modules_on()
        plugs = installed_plugins()
        for name, _s, _a, every, mod in TASKS:
            rec = tasks_state.get(name) or {}
            last = rec.get("last")
            when = datetime.fromtimestamp(last).strftime("%m-%d %H:%M") if last else "从未"
            ok = "ok" if rec.get("ok") else ("fail" if rec else "-")
            gate = "" if ons is None or mod in ons else "  [层已关，跳过]"
            pid = TASK_PLUGIN.get(name)
            if plugs is not None and pid and pid not in plugs.get(mod, set()):
                gate += "  [插件未装，跳过]"
            print("%-16s %-20s %s (每 %d 分钟)%s" % (name, when, ok, every, gate))
        return 0

    ons = modules_on()
    plugs = installed_plugins()
    plan = []
    off = []
    for name, script, targs, every, mod in TASKS:
        if ons is not None and mod not in ons:
            off.append(name)
            continue
        pid = TASK_PLUGIN.get(name)
        if plugs is not None and pid and pid not in plugs.get(mod, set()):
            off.append(name)
            continue
        rec = tasks_state.setdefault(name, {})
        if args.all or due(rec, every):
            plan.append((name, script, targs))

    if args.dry:
        print(json.dumps({"would_run": [p[0] for p in plan], "off": off}, ensure_ascii=False))
        return 0

    results = []
    if not plan:
        # 没有到期任务也要留一行：否则外部看不出「这个任务今天跑没跑」
        try:
            with open(LOG, "a", encoding="utf-8") as f:
                f.write(json.dumps({"at": datetime.now().astimezone().isoformat(timespec="seconds"),
                                    "name": "tick", "ok": True, "ms": 0,
                                    "tail": "没有到期的任务"}, ensure_ascii=False) + "\n")
        except OSError:
            pass

    for name, script, targs in plan:
        r = run_one(name, script, targs)
        results.append(r)
        rec = tasks_state.setdefault(name, {})
        rec["last"] = now()
        rec["at"] = datetime.now().astimezone().isoformat(timespec="seconds")
        rec["ok"] = r["ok"]
        rec["ms"] = r["ms"]
        save_state(st)          # 每项跑完就存，中途崩了也知道跑到哪
        try:
            with open(LOG, "a", encoding="utf-8") as f:
                f.write(json.dumps({"at": datetime.now().astimezone().isoformat(timespec="seconds"),
                                    **r}, ensure_ascii=False) + "\n")
        except OSError:
            pass

    print(json.dumps({"ran": [r["name"] for r in results],
                      "failed": [r["name"] for r in results if not r["ok"]],
                      "off": off,
                      "skipped": [t[0] for t in TASKS if t[0] not in [r["name"] for r in results]]},
                     ensure_ascii=False))
    return 0 if all(r["ok"] for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
