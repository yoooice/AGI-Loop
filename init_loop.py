#!/usr/bin/env python3
"""生成 AGI-LOOP 的可运行骨架。

用法：
    python init_loop.py --root ~/agi-loop
    python init_loop.py --root ~/agi-loop --force

会做三件事：
1. 把 kernel/ 下的调度器与示例插件复制到 <root>/loop/；
2. 生成空账本（情绪、目标、押注、选择……），已存在的不覆盖；
3. 把 cues.json 写到 --memcore（默认 ~/.dsh/memcore）。

复制完直接跑：python <root>/loop/run.py --tick
"""
import argparse
import json
import os
import shutil
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
KERNEL = os.path.join(HERE, "kernel")

MODULES = {
    "core":  {"name": "AGI-Core", "on": True,  "tasks": []},
    "brain": {"name": "记忆",     "on": False, "tasks": ["goal-sync"]},
    "ear":   {"name": "听觉神经", "on": False, "tasks": ["brief"]},
    "eye":   {"name": "视觉神经", "on": False, "tasks": ["forecast-sync"]},
    "mouth": {"name": "表达",     "on": False, "tasks": []},
    "heart": {"name": "情绪",     "on": True,  "tasks": ["ping"]},
    "hand":  {"name": "执行",     "on": False, "tasks": ["plan-check"]},
    "tail":  {"name": "拓展插槽", "on": False, "tasks": []},
}

DATA = {
    "mood/mood.json": {"at": None, "mood": {
        "pleasure": 50, "closeness": 50, "calm": 50, "wonder": 50,
        "energy": 60, "stress": 20, "boredom": 10, "beat": 0}},
    "goal/goals.json": [],
    "gaps/gaps-open.json": {"open": 0, "items": []},
    "forecast/forecast.jsonl": "",
    "forecast/forecast-flag.json": {"overdue": 0},
    "spread/spread-open.json": {"open": 0, "items": []},
    "choice/choice.json": {"at": None, "pick": None, "all": []},
    "sign/sign.jsonl": "",
    "incident.log": "",
}


def write_json(path, data, force):
    if os.path.exists(path) and not force:
        return False
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    os.replace(tmp, path)
    return True


def write_text(path, text, force):
    if os.path.exists(path) and not force:
        return False
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True, help="loop/ 建在哪个目录下")
    ap.add_argument("--memcore", default=os.path.expanduser("~/.dsh/memcore"))
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    root = os.path.abspath(os.path.expanduser(args.root))
    loop_dir = os.path.join(root, "loop")
    created, skipped = [], []

    # 1. 内核代码
    for name in ("run.py", "plugins.json"):
        src, dst = os.path.join(KERNEL, name), os.path.join(loop_dir, name)
        if os.path.exists(dst) and not args.force:
            skipped.append("loop/" + name)
            continue
        os.makedirs(loop_dir, exist_ok=True)
        shutil.copyfile(src, dst)
        created.append("loop/" + name)

    pulse_src = os.path.join(KERNEL, "pulse", "ping.py")
    pulse_dst = os.path.join(loop_dir, "pulse", "ping.py")
    if os.path.exists(pulse_dst) and not args.force:
        skipped.append("loop/pulse/ping.py")
    else:
        os.makedirs(os.path.dirname(pulse_dst), exist_ok=True)
        shutil.copyfile(pulse_src, pulse_dst)
        created.append("loop/pulse/ping.py")

    # 2. 模块表
    modules = {"updated": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
               "modules": MODULES}
    (created if write_json(os.path.join(loop_dir, "modules.json"), modules, args.force)
     else skipped).append("loop/modules.json")

    # 3. 空账本
    for rel, data in DATA.items():
        path = os.path.join(loop_dir, rel)
        ok = (write_text(path, data, args.force) if isinstance(data, str)
              else write_json(path, data, args.force))
        (created if ok else skipped).append("loop/" + rel)

    # 4. 开场线索
    memcore = os.path.abspath(os.path.expanduser(args.memcore))
    cues_src = os.path.join(HERE, "examples", "cues.example.json")
    cues_dst = os.path.join(memcore, "cues.json")
    if os.path.exists(cues_src):
        with open(cues_src, encoding="utf-8") as fh:
            ok = write_text(cues_dst, fh.read(), args.force)
        (created if ok else skipped).append(os.path.join(memcore, "cues.json"))

    print(f"root={root}")
    print(f"created {len(created)}: " + (", ".join(created) or "-"))
    print(f"skipped {len(skipped)}: " + (", ".join(skipped) or "-"))
    print("\nnext:")
    print(f"  python {os.path.join(loop_dir, 'run.py')} --status")
    print(f"  python {os.path.join(loop_dir, 'run.py')} --tick")
    return 0


if __name__ == "__main__":
    sys.exit(main())
