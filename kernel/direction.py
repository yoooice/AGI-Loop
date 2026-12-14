#!/usr/bin/env python
"""方向层：x0 → latest → y。

规则（2026-12-11 主人改的）：比较的对象是「最新一次观测」，不是最初的 x。
  · x0      = 起点（写下这条方向时是多少）
  · latest  = 最近一次量到的值（每次观测覆盖）
  · y       = 这一轮要到的值，必须比 latest 更好（按 better 判）
所以 y 是移动的：latest 追上 y 之后，就要重新定一个更好的 y，否则这条方向算「到站待重定」。

用法：
  python direction.py show
  python direction.py sample --id D4 --value 3 --note "视觉神经 3 天没人发现"
  python direction.py check          # 检查不变量：y 比 latest 好；latest 有日期
"""
import argparse
import json
import os
from datetime import date

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "direction.json")


def load():
    return json.load(open(PATH, encoding="utf-8"))


def save(d):
    d["updated"] = date.today().isoformat()
    json.dump(d, open(PATH, "w", encoding="utf-8"), ensure_ascii=False, indent=2)


def better(a, b, mode):
    """a 是否比 b 更好。"""
    return a < b if mode == "lower" else a > b


def of(d, did):
    for x in d["directions"]:
        if x["id"] == did:
            return x
    raise SystemExit(f"没有这条方向：{did}")


def show(d):
    for x in d["directions"]:
        if "y" not in x:
            print(f"{x['id']}  （还没定 y）{x['to'][:40]}")
            continue
        mode = x.get("better", "higher")
        arrow = "↓" if mode == "lower" else "↑"
        flag = "✓ 已到" if not better(x["y"], x.get("latest", x.get("x0", 0)), mode) else "…在走"
        print(
            f"{x['id']}  x0={x.get('x0')} → latest={x.get('latest')} → y={x['y']} "
            f"{arrow}{x.get('unit','')}   {flag}"
        )


def sample(d, did, value, note):
    x = of(d, did)
    mode = x.get("better", "higher")
    x.setdefault("x0", x.get("latest", value))
    old = x.get("latest")
    x["latest"] = value
    x["latestAt"] = date.today().isoformat()
    if note:
        x.setdefault("samples", []).append({"at": x["latestAt"], "value": value, "note": note})
    worse = old is not None and better(old, value, mode)
    save(d)
    print(f"{did}: latest {old} → {value}（y={x['y']}，{mode}）")
    if worse:
        print("⚠️ 这次比上次更差；方向还在，但要写清为什么退回去了")
    if not better(x["y"], value, mode):
        print("⚠️ latest 已经追上 y；按规则该重定一个更好的 y（direction.json 里改）")


def check(d):
    bad = 0
    for x in d["directions"]:
        if "y" not in x:
            continue
        mode = x.get("better", "higher")
        if "latest" not in x:
            print(f"✗ {x['id']}：没有 latest")
            bad += 1
            continue
        if not better(x["y"], x["latest"], mode):
            print(f"✗ {x['id']}：y={x['y']} 不比 latest={x['latest']} 更好（{mode}）")
            bad += 1
        if not x.get("latestAt"):
            print(f"✗ {x['id']}：latest 没有日期")
            bad += 1
    print("方向不变量全过" if not bad else f"{bad} 处不合格")
    return 0 if not bad else 1


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("show")
    sub.add_parser("check")
    s = sub.add_parser("sample")
    s.add_argument("--id", required=True)
    s.add_argument("--value", type=float, required=True)
    s.add_argument("--note", default="")
    a = ap.parse_args()
    d = load()
    if a.cmd == "show":
        show(d)
    elif a.cmd == "check":
        raise SystemExit(check(d))
    else:
        sample(d, a.id, a.value, a.note)


if __name__ == "__main__":
    main()
