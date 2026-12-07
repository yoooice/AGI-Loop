#!/usr/bin/env python3
"""AGI-LOOP 内核骨架：按周期分派各层插件。

用法：
    python loop/run.py --tick     # 计划任务每 5 分钟调一次，只跑到期的
    python loop/run.py --all      # 立刻把所有到期的都跑一遍（忽略间隔）
    python loop/run.py --dry      # 只打印这一轮会跑什么，不执行
    python loop/run.py --status   # 看每个任务上次跑完的时间

设计约定：
  · 插件是普通脚本，放在 loop/<层>/ 下，文件头用 # plugin: / # layer: / # name: 声明。
  · 只有登记在 loop/plugins.json 且 confirmed 的插件才会被调度。
  · AGI-Core 打开时，还要求所属层在 loop/modules.json 里 on=true。
  · 插件只负责干活和写自己的账本；调度、去重、跳过都由这里决定。
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

LOOP = Path(__file__).resolve().parent
MODULES = LOOP / "modules.json"
REGISTRY = LOOP / "plugins.json"
STATE = LOOP / "run.state.json"
LOG = LOOP / "run.log.jsonl"

# Windows 控制台默认 GBK，中文输出会变乱码
for stream in (sys.stdout, sys.stderr):
    try:
        stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# (任务名, 脚本相对路径, 额外参数, 间隔分钟, 所属层, 插件 id)
TASKS = [
    ("ping", "pulse/ping.py", [], 5, "heart", "ping"),
]


def load_json(path: Path, default):
    try:
        # utf-8-sig：Windows 上手工保存的文件常带 BOM
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:
        return default


def save_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def modules_map(store: dict) -> dict:
    return store.get("modules") or {}


def core_on(store: dict) -> bool:
    core = modules_map(store).get("core") or {}
    return bool(core.get("on", True))


def layer_on(store: dict, layer: str) -> bool:
    mod = modules_map(store).get(layer) or {}
    return bool(mod.get("on", False))


def plugin_ready(registry: dict, layer: str, plugin: str) -> bool:
    """登记表是 {plugins: [{id, layer, confirmed, ...}]}，与面板同一个文件。"""
    for entry in registry.get("plugins") or []:
        if entry.get("id") == plugin and entry.get("layer") == layer and entry.get("confirmed"):
            return True
    return False


def last_run(state: dict, task: str) -> float:
    try:
        return float(state.get(task, {}).get("at_epoch") or 0)
    except Exception:
        return 0.0


def due(state: dict, task: str, minutes: int, now: float) -> bool:
    return now - last_run(state, task) >= minutes * 60


def plan(modules: dict, registry: dict) -> tuple[list, list]:
    """返回 (该跑的, 被挡下的)。被挡下的元素是 (任务名, 原因)。"""
    run, off = [], []
    if core_on(modules):
        for name, _rel, _args, _mins, layer, plugin in TASKS:
            if not layer_on(modules, layer):
                off.append((name, f"{layer} 层未装配"))
            elif not plugin_ready(registry, layer, plugin):
                off.append((name, f"插件 {plugin} 未登记"))
            else:
                run.append(name)
    else:
        # 独立模式：各层单独跑，不按装配图过滤，但插件仍须登记
        for name, _rel, _args, _mins, layer, plugin in TASKS:
            if not plugin_ready(registry, layer, plugin):
                off.append((name, f"插件 {plugin} 未登记"))
            else:
                run.append(name)
    return run, off


def invoke(task: tuple) -> dict:
    name, rel, extra, _mins, _layer, _plugin = task
    script = LOOP / rel
    if not script.exists():
        return {"ok": False, "ms": 0, "error": f"脚本不存在：{script}"}
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    started = time.time()
    try:
        proc = subprocess.run(
            [sys.executable, str(script), *extra],
            cwd=str(LOOP.parent),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=600,
        )
        ms = int((time.time() - started) * 1000)
        out = (proc.stdout or "").strip()
        err = (proc.stderr or "").strip()
        return {"ok": proc.returncode == 0, "ms": ms, "out": out[-2000:], "err": err[-2000:]}
    except subprocess.TimeoutExpired:
        return {"ok": False, "ms": 600000, "error": "超时（600s）"}


def append_log(rec: dict) -> None:
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser(description="AGI-LOOP 调度器")
    ap.add_argument("--tick", action="store_true", help="跑这一轮到期的任务")
    ap.add_argument("--all", action="store_true", help="忽略间隔，全部跑一遍")
    ap.add_argument("--dry", action="store_true", help="只打印会跑什么")
    ap.add_argument("--status", action="store_true", help="打印各任务上次运行时间")
    args = ap.parse_args()
    if not any([args.tick, args.all, args.dry, args.status]):
        ap.print_help()
        return 2

    modules = load_json(MODULES, {"core": {"on": True}, "modules": {}})
    registry = load_json(REGISTRY, {})
    state = load_json(STATE, {})
    now = time.time()

    if args.status:
        if not state:
            print("还没有运行记录")
            return 0
        for name, _rel, _args, mins, layer, _plugin in TASKS:
            row = state.get(name) or {}
            at = row.get("at") or "—"
            mark = "ok" if row.get("ok") else ("fail" if row else "—")
            print(f"{name:<12} {layer:<6} 每 {mins:>5} 分钟  {at}  [{mark}]  {row.get('ms', 0)}ms")
        return 0

    runnable, blocked = plan(modules, registry)
    mins = {t[0]: t[3] for t in TASKS}
    if args.all or args.dry:
        todo = runnable
    else:
        todo = [n for n in runnable if due(state, n, mins[n], now)]

    if args.dry:
        print(json.dumps({"would_run": todo, "off": [n for n, _ in blocked]}, ensure_ascii=False))
        for name, why in blocked:
            print(f"  {name}: {why}", file=sys.stderr)
        return 0

    for name, why in blocked:
        if args.tick:
            append_log({"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "task": name, "skipped": why})

    failed = 0
    for task in TASKS:
        name = task[0]
        if name not in todo:
            continue
        result = invoke(task)
        at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        state[name] = {"at": at, "at_epoch": time.time(), "ms": result.get("ms", 0), "ok": result.get("ok", False)}
        append_log({"at": at, **{"task": name}, **result})
        if not result.get("ok"):
            failed += 1
            print(f"[{name}] 失败：{result.get('error') or result.get('err') or result.get('out')}", file=sys.stderr)
    if todo:
        save_json(STATE, state)
    print(json.dumps({"ran": todo, "failed": failed, "skipped": [n for n, _ in blocked]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
