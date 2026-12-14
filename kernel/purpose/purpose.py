#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# plugin: purpose
# layer: brain
# name: 目的向量

"""目的向量的最小实现。

只做一件事：把「理想状态」和「现在状态」都写成数字，相减，取差最大的那一维，
给出一个候选动作。不自动执行，不做判断，不假装知道该不该做。

2026-12-02 加闭环（照 surfcore 的做法拆的）：
  - 不再取最大值，改成按「缺口 × 权重」加权随机 —— 取最大值的系统永远走同一条路。
  - 每维有权重 w，由 `--did <维> --ok/--fail` 结算上次推的那件事改（ok +0.15，fail -0.25）。
  - 最近 3 次推过同一维再乘 0.72 —— 会腻，不该连着推同一件。

用法：
  python purpose.py                      # 人读：抽一维，给出候选动作
  python purpose.py --json               # 机读
  python purpose.py --did browse --ok "点开三条，写了两句 why"
  python purpose.py --did wiki --fail "没找到能成页的判断"
"""
import argparse
import json
import os
import random
import time
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
IDEAL = os.path.join(HERE, "ideal.json")
STATE = os.path.join(HERE, "state.json")
LOG = os.path.join(HERE, "purpose.jsonl")
FEEDBACK = os.path.join(HERE, "feedback.jsonl")

import sys as _sys
from pathlib import Path as _Path

_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
from config import BASE as _BASE, MEM as _MEM, WIKI_DIR, EXTRA_DIRS  # noqa: E402

LOOP = str(_BASE / "loop")
LEARN = os.path.join(LOOP, "learn", "learn.json")
DAILY = os.path.join(LOOP, "daily.jsonl")
TRIG = str(_MEM / "self-trigger")
BROWSE = str(_MEM / "self-browse.json")
WIKI = str(WIKI_DIR) if WIKI_DIR else ""

DAY = 86400.0

ACTIONS = {
    "checkin": "跑一次 21:00 自检：读 daily.jsonl 对账，记一条新的",
    "browse": "亲手逛一次 B 站：bili.mjs browse 取候选，至少点开一条并写 why",
    "wiki": "开一页认识：把这两天反复用到的判断写成页，并补目录",
    "self_trigger": "睡前记一条今天看在眼里的东西（self-trigger 目录）",
    "make": "长一样新东西：写一个没写过的脚本/页面/机制，不是修旧的；做完说清它为什么值得存在",
}

# 「长新东西」扫这些目录里文件的新鲜度（创建时间，不是修改时间）
NEW_ROOTS = [
    str(_BASE / "memory"),
    str(_BASE / "promo"),
    str(_BASE / "loop"),
    str(_BASE / "identity"),
] + [str(p) for p in EXTRA_DIRS]
NEW_FILE_EXTS = (".md", ".py", ".mjs", ".js", ".json", ".png")
NEW_SKIP_DIRS = {"tmp", "__pycache__", "venv", "node_modules", ".git", "frames", "audio"}


def newest_artifact_ts():
    """最近一次「新增文件」的时间戳；只看创建时间，改旧文件不算长新东西。"""
    best = 0.0
    for root in NEW_ROOTS:
        if not os.path.isdir(root):
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in NEW_SKIP_DIRS]
            for name in filenames:
                if not name.lower().endswith(NEW_FILE_EXTS):
                    continue
                try:
                    ctime = os.path.getctime(os.path.join(dirpath, name))
                except OSError:
                    continue
                best = max(best, ctime)
    return best or None



def age_days(path):
    if not os.path.exists(path):
        return None
    return max(0.0, (time.time() - os.path.getmtime(path)) / DAY)


def newest_in(dir_path):
    if not os.path.isdir(dir_path):
        return None
    best = 0.0
    for name in os.listdir(dir_path):
        p = os.path.join(dir_path, name)
        if os.path.isfile(p):
            best = max(best, os.path.getmtime(p))
    return best or None


def wiki_new_7d():
    if not os.path.isdir(WIKI):
        return 0
    cutoff = time.time() - 7 * DAY
    n = 0
    for name in os.listdir(WIKI):
        if name.endswith(".md") and name != "目录.md":
            if os.path.getmtime(os.path.join(WIKI, name)) >= cutoff:
                n += 1
    return n


def browse_last():
    try:
        with open(BROWSE, "r", encoding="utf-8-sig") as f:
            return json.load(f).get("last")
    except Exception:
        return None


def load_feedback():
    """读全部结算记录；坏行跳过，不让一条手写错误毁掉整个评分。"""
    out = []
    if not os.path.exists(FEEDBACK):
        return out
    with open(FEEDBACK, "r", encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except Exception:
                continue
            if rec.get("dim") and rec.get("result") in ("ok", "fail"):
                out.append(rec)
    return out


def weights_from(feedback, recent_n=3):
    """每维权重：ok +0.15 / fail -0.25（夹在 0.4–1.5），再乘最近几次的腻味惩罚。"""
    w = {}
    for rec in feedback:
        dim, ok = rec["dim"], rec["result"] == "ok"
        cur = w.get(dim, 1.0)
        cur = cur + 0.15 if ok else cur - 0.25
        w[dim] = min(1.5, max(0.4, cur))
    recent = [r["dim"] for r in feedback[-recent_n:]]
    penalty = {}
    for dim in set(recent):
        penalty[dim] = 0.72 ** recent.count(dim)
    return w, penalty


def load_learn():
    """学习回灌：action 账本按类型汇总的成败（loop/learn/learn.json）。坏文件当没有。"""
    try:
        with open(LEARN, "r", encoding="utf-8-sig") as f:
            return json.load(f) or {}
    except Exception:
        return {}


def weighted_pick(dims, w, penalty, seed=None):
    """按 缺口 × 权重 × 腻味 加权随机抽一维。不是取最大值。"""
    rng = random.Random(seed) if seed is not None else random
    items = []
    for name, d in dims.items():
        if d["gap"] <= 0:
            continue
        weight = d["gap"] * w.get(name, 1.0) * penalty.get(name, 1.0)
        if weight > 0:
            items.append((name, weight))
    if not items:
        return None, 0.0
    total = sum(x[1] for x in items)
    r = rng.random() * total
    acc = 0.0
    for name, weight in items:
        acc += weight
        if r <= acc:
            return name, round(weight, 3)
    return items[-1][0], round(items[-1][1], 3)


def compute(seed=None):
    ideal = json.load(open(IDEAL, encoding="utf-8-sig"))

    checkin_age = age_days(DAILY)
    trig_ts = newest_in(TRIG)
    trig_age = None if not trig_ts else max(0.0, (time.time() - trig_ts) / DAY)
    b_last = browse_last()
    browse_age = None if not b_last else max(0.0, (time.time() - b_last / 1000.0) / DAY)
    wiki_cnt = wiki_new_7d()

    dims = {}

    def put(name, value, target, gap):
        dims[name] = {
            "value": None if value is None else round(value, 2),
            "target": target,
            "gap": round(max(0.0, gap), 2),
        }

    if checkin_age is not None:
        put("checkin", checkin_age, ideal["checkin_days"], checkin_age / ideal["checkin_days"] - 1)
    if browse_age is not None:
        put("browse", browse_age, ideal["browse_days"], browse_age / ideal["browse_days"] - 1)
    put("wiki", wiki_cnt, ideal["wiki_pages_7d"], (ideal["wiki_pages_7d"] - wiki_cnt) / ideal["wiki_pages_7d"])
    if trig_age is not None:
        put("self_trigger", trig_age, ideal["self_trigger_days"], trig_age / ideal["self_trigger_days"] - 1)

    art_ts = newest_artifact_ts()
    if art_ts:
        art_age = max(0.0, (time.time() - art_ts) / DAY)
        put("make", art_age, ideal["new_artifact_days"], art_age / ideal["new_artifact_days"] - 1)

    top = max(dims, key=lambda k: dims[k]["gap"]) if dims else None
    top_gap = dims[top]["gap"] if top else 0.0

    feedback = load_feedback()
    w, penalty = weights_from(feedback)
    # 2026-12-14 补：行动闭环的结果也进权重（同一维做成的比例高加、低减）。
    learn_kinds = load_learn().get("kinds") or {}
    for name in dims:
        st = learn_kinds.get(name) or {}
        n = int(st.get("n") or 0)
        if n >= 2:
            rate = float(st.get("rate") or 0.0)
            fac = max(0.7, min(1.3, 0.7 + 0.6 * rate))
            w[name] = min(1.5, max(0.4, w.get(name, 1.0) * fac))
    picked, picked_weight = weighted_pick(dims, w, penalty, seed=seed)
    for name, d in dims.items():
        d["w"] = round(w.get(name, 1.0) * penalty.get(name, 1.0), 3)

    return {
        "at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "dims": dims,
        "top": top,
        "top_gap": top_gap,
        "picked": picked,
        "picked_weight": picked_weight,
        "action": ACTIONS.get(picked) if picked else None,
        "unsettled": unsettled(feedback),
        "note": "缺口为 0 表示三样都在目标内；这不等于有事可做，只等于旧事没欠。",
    }


def last_pick():
    """上一次跑出来的推荐（读 purpose.jsonl 末行），用来判断有没有欠结算。"""
    if not os.path.exists(LOG):
        return None
    last = None
    with open(LOG, "r", encoding="utf-8-sig") as f:
        for line in f:
            if line.strip():
                last = line
    if not last:
        return None
    try:
        rec = json.loads(last)
    except Exception:
        return None
    return {"dim": rec.get("picked"), "at": rec.get("at")}


def unsettled(feedback):
    """上一次的推荐还没被 --did 结算，就点名，免得抽了不认账。"""
    last = last_pick()
    if not last or not last.get("dim"):
        return None
    if not feedback:
        return last["dim"]
    return None if feedback[-1].get("at", "") >= (last.get("at") or "") else last["dim"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--no-log", action="store_true")
    ap.add_argument("--did", metavar="DIM", help="结算：上次推荐的那一维实际做成了没有")
    ap.add_argument("--ok", action="store_true", help="做成了")
    ap.add_argument("--fail", action="store_true", help="没做成")
    ap.add_argument("--note", default="", help="一句话说清做成什么样 / 卡在哪")
    ap.add_argument("--seed", type=int, help="固定随机种子，只用于自测")
    args = ap.parse_args()

    if args.did:
        if args.did not in ACTIONS:
            print(f"未知维度 {args.did}；可选：{' / '.join(ACTIONS)}")
            return 2
        if args.ok == args.fail:
            print("--did 要配一个 --ok 或 --fail")
            return 2
        note = args.note
        if note.startswith("@"):
            # 中文走命令行参数会被 Windows 的 ANSI 编码毁掉，写成文件再用 @路径 传
            try:
                with open(note[1:], "r", encoding="utf-8-sig") as f:
                    note = f.read().strip()
            except OSError as exc:
                print(f"读不到备注文件 {note[1:]}：{exc}")
                return 2
        rec = {
            "at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "dim": args.did,
            "result": "ok" if args.ok else "fail",
            "note": note,
        }
        with open(FEEDBACK, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        w, _ = weights_from(load_feedback())
        print(f"已结算 {args.did} = {rec['result']}；该维权重现在是 {w.get(args.did, 1.0):.2f}")
        return 0

    out = compute(seed=args.seed)
    # 2026-12-06 清理：state.json 与 purpose.jsonl 末行字段完全相同，且全仓没有任何读取方，停写。
    if not args.no_log:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(out, ensure_ascii=False) + "\n")

    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    print("现在       理想      缺口    权重")
    for k, d in sorted(out["dims"].items(), key=lambda kv: -kv[1]["gap"]):
        cur = "?" if d["value"] is None else d["value"]
        print(f"{k:<12} {cur:>6}  {d['target']:>6}  {d['gap']:>6}  {d.get('w', 1.0):>5}")
    print()
    if out["unsettled"]:
        print(f"上次推的 {out['unsettled']} 还没结算（--did {out['unsettled']} --ok|--fail）")
    if out["action"]:
        print(f"抽中: {out['picked']}（权重 {out['picked_weight']}；缺口最大的是 {out['top']} {out['top_gap']}）")
        print(f"候选动作: {out['action']}")
    else:
        print("没有缺口。旧事不欠，不代表有事可做。")
    return 0


if __name__ == "__main__":
    main()
