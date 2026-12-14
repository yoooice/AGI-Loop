#!/usr/bin/env python3
"""把 AGI-LOOP 分享包里的 kernel/ 安装成一个可运行的 loop/。

用法：
    python init_loop.py --root ~/agi-loop
    python init_loop.py --root ~/agi-loop --force

会做四件事：
1. 把 kernel/ 下的调度器、七个层级的模块与配置复制到 <root>/loop/；
2. 生成一份 paths 可改的 loop.config.json；
3. 生成空账本 / 默认状态（情绪、目标、押注、落差、行动单、学习……），
   已存在的不覆盖（--force 才覆盖）；
4. 把 cues 示例写到 --memcore（默认 ~/.dsh/memcore）/cues.json，已存在的不覆盖。
"""
import argparse
import json
import os
import shutil
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
KERNEL = os.path.join(HERE, "kernel")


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


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def seed_data(loop_dir):
    """空账本与默认状态；只写缺的文件。"""
    mood_line = ("情绪 愉悦 50（平） · 亲近 55（有点近） · 安心 50（平常） ｜ "
                 "状态 精力 80（有劲） · 压力 10（松） · 无聊 0（不闲）")
    mood = {
        "v": {"joy": 50, "closeness": 55, "calm": 50, "wonder": 50,
              "energy": 80, "stress": 10, "bored": 0},
        "enabled": ["joy", "closeness", "calm"],
        "at": __import__("time").time(),
        "last_fire": {},
        "last_contact": 0,
        "tiers": {"joy": "平", "closeness": "有点近", "calm": "平常",
                  "wonder": "平", "energy": "有劲", "stress": "松", "bored": "不闲"},
        "line": mood_line,
    }
    data = {
        # 调度器自己的账
        "run.state.json": {"tasks": {}},
        "run.log.jsonl": "",
        "ok.jsonl": "",
        "gates-mode.jsonl": "",
        "daily.jsonl": "",
        # 情绪
        "mood/mood.json": mood,
        # 目标 / 落差 / 押注
        "goal/goals.jsonl": "",
        "goal/goal-flag.json": {"overdue": 0},
        "gaps/gaps.jsonl": "",
        "gaps/gaps-open.json": {"open": 0, "items": []},
        "forecast/forecast.jsonl": "",
        "forecast/forecast-flag.json": {"overdue": 0},
        # 行动 / 选择 / 学习
        "choice/choice.json": {"at": None, "pick": None, "all": []},
        "act/act.jsonl": "",
        "act/act.json": {"open": 0, "tickets": {}, "order": []},
        "act/scan.json": {},
        "learn/learn.json": {"kinds": {}, "updated": now_iso()},
        # 签字与自述
        "sign/sign.jsonl": "",
        "claim/claims.jsonl": "",
        "claim/autojudge.jsonl": "",
        "selfchange/journal.jsonl": "",
        # 目的 / 出题 / 自增
        "purpose/purpose.jsonl": "",
        "purpose/feedback.jsonl": "",
        "think/thinking.jsonl": "",
        "spread/spread.jsonl": "",
        "plan/deadlines.json": {"items": []},
        "direction.json": {"updated": now_iso(), "directions": []},
        # 感知
        "perceive/events.jsonl": "",
        "perceive/screen_state.json": {},
        "perceive/screens": None,
        # 指标
        "exp/metrics.jsonl": "",
        "exp/scan.json": {},
    }
    return data


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True, help="loop/ 建在哪个目录下（账本数据根目录）")
    ap.add_argument("--memcore", default=os.path.expanduser("~/.dsh/memcore"),
                    help="DSH memcore 目录（只写 cues.json）")
    ap.add_argument("--force", action="store_true", help="覆盖已存在的文件（小心账本）")
    args = ap.parse_args()

    root = os.path.abspath(os.path.expanduser(args.root))
    loop_dir = os.path.join(root, "loop")
    created, skipped = [], []

    # 1) 复制整个 kernel（模块代码、配置、说明）
    for dirpath, dirnames, filenames in os.walk(KERNEL):
        dirnames[:] = sorted(d for d in dirnames if d != "__pycache__")
        rel_dir = os.path.relpath(dirpath, KERNEL)
        dest_dir = loop_dir if rel_dir == "." else os.path.join(loop_dir, rel_dir)
        os.makedirs(dest_dir, exist_ok=True)
        for fn in sorted(filenames):
            if fn.endswith(".pyc"):
                continue
            src = os.path.join(dirpath, fn)
            dst = os.path.join(dest_dir, fn)
            if os.path.exists(dst) and not args.force:
                skipped.append("loop/" + os.path.relpath(dst, loop_dir).replace("\\", "/"))
                continue
            shutil.copyfile(src, dst)
            if fn.endswith(".py"):
                try:
                    os.chmod(dst, 0o755)
                except OSError:
                    pass
            created.append("loop/" + os.path.relpath(dst, loop_dir).replace("\\", "/"))

    # 2) 配置模板（不覆盖已有配置）
    cfg = {
        "_comment": "路径覆盖。留空/删掉就用默认：base=<root>，dshHome=~/.dsh。",
        "base": None,
        "dshHome": None,
        "wikiDir": None,
        "quoteUrl": None,
        "extraDirs": [],
    }
    ok = write_json(os.path.join(loop_dir, "loop.config.json"), cfg, args.force)
    (created if ok else skipped).append("loop/loop.config.json")

    # 闸门规则模板（modules 里的 gates_mode.py 会读它）
    rules = {
        "gates": {
            "mode": "on",
            "off": {"escalateTo": "G4"},
            "levels": [
                {"id": "G0", "name": "只读", "keywords": ["看", "查", "读"]},
                {"id": "G1", "name": "写自己", "keywords": ["改", "写"]},
                {"id": "G2", "name": "写他的东西", "keywords": ["文件", "表格", "文档"]},
                {"id": "G3", "name": "对外", "keywords": ["发消息", "投稿", "发布"]},
                {"id": "G4", "name": "不可逆", "keywords": ["删", "覆盖", "删除"]},
            ],
        }
    }
    ok = write_json(os.path.join(root, "memory", "rules.json"), rules, args.force)
    (created if ok else skipped).append("memory/rules.json")

    # 3) 数据种子与空账本
    for rel, val in seed_data(loop_dir).items():
        path = os.path.join(loop_dir, rel)
        if val is None:
            os.makedirs(path, exist_ok=True)
            continue
        if isinstance(val, str):
            ok = write_text(path, val, args.force)
        else:
            ok = write_json(path, val, args.force)
        (created if ok else skipped).append("loop/" + rel)

    # 4) 给 DSH 的 cues 示例（memcore 不存在也建）
    memcore = os.path.abspath(os.path.expanduser(args.memcore))
    os.makedirs(memcore, exist_ok=True)
    cues_src = os.path.join(HERE, "examples", "cues.example.json")
    cues_dst = os.path.join(memcore, "cues.json")
    if os.path.exists(cues_src):
        with open(cues_src, encoding="utf-8") as fh:
            text = fh.read()
        ok = write_text(cues_dst, text, args.force)
        (created if ok else skipped).append(cues_dst)

    print(f"root={root}")
    print(f"created {len(created)}: " + (", ".join(created) or "-"))
    print(f"skipped {len(skipped)}: " + (", ".join(skipped) or "-"))
    print("\nnext:")
    print(f"  python {os.path.join(loop_dir, 'run.py')} --status")
    print(f"  python {os.path.join(loop_dir, 'run.py')} --tick")
    return 0


if __name__ == "__main__":
    sys.exit(main())
