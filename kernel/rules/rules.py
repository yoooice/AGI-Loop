#!/usr/bin/env python
"""规律表：把「判过的判断」变成「下次还能用的做法」。

一条规则必须有四样，缺一样就不算规则，只是感想：
  rule     做什么（动词开头，具体到能照做）
  when     什么时候适用（条件，不能写「需要时」）
  source   从哪条判过的账来（claim id / 事件 id），没来源的不收
  counter  反例或失效条件（什么情况下这条会错）

用法：
  rules.py add --rule "..." --when "..." --source claim:c-2026... --counter "..."
  rules.py match --text "当前要做的事"
  rules.py list [--all]
  rules.py stats
"""
import argparse
import datetime as dt
import io
import json
import pathlib
import sys

CST = dt.timezone(dt.timedelta(hours=8))
LOOP = pathlib.Path(__file__).resolve().parents[1]
RULES = LOOP / "rules" / "rules.jsonl"
CLAIMS = LOOP / "claim" / "claims.jsonl"
STALE_DAYS = 45


def now():
    return dt.datetime.now(CST).isoformat(timespec="seconds")


def load(path):
    if not path.exists():
        return []
    out = []
    for line in io.open(path, encoding="utf-8-sig"):
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return out


def save(rows):
    RULES.parent.mkdir(parents=True, exist_ok=True)
    io.open(RULES, "w", encoding="utf-8", newline="\n").write(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n"
    )


def bigrams(text):
    return {text[i:i + 2] for i in range(len(text) - 1)} - {"，。", "  ", "（）"}


def score(rule, text):
    a, b = bigrams(rule.get("when", "") + rule.get("rule", "")), bigrams(text)
    if not a or not b:
        return 0
    return len(a & b) / max(1, len(a)) * 100


def cmd_add(args):
    if not (args.rule and args.when and args.source):
        print("add 需要 --rule --when --source（来源必填，没判过的不收）", file=sys.stderr)
        return 2
    rows = load(RULES)
    # 同一秒连加三条会撞 id；补序号
    rid = "r-" + dt.datetime.now(CST).strftime("%Y%m%d%H%M%S") + f"-{len(rows) + 1}"
    row = {
        "id": rid,
        "at": now(),
        "rule": args.rule,
        "when": args.when,
        "source": args.source,
        "counter": args.counter or "",
        "hits": 0,
        "lastUsed": "",
        "status": "active",
    }
    rows.append(row)
    save(rows)
    print(json.dumps({"ok": True, "id": rid, "total": len(rows)}, ensure_ascii=False))


def cmd_list(args):
    rows = load(RULES)
    if not args.all:
        rows = [r for r in rows if r.get("status", "active") == "active"]
    for r in rows:
        print(f"{r['id']} [{r.get('status','active')}] {r['rule']}")
        print(f"    何时：{r['when']}")
        if r.get("counter"):
            print(f"    反例：{r['counter']}")
        print(f"    来源：{r['source']}｜用过 {r.get('hits',0)} 次")
    print(f"共 {len(rows)} 条")
    return 0


def cmd_match(args):
    rows = [r for r in load(RULES) if r.get("status", "active") == "active"]
    scored = sorted(((score(r, args.text), r) for r in rows), key=lambda x: -x[0])
    scored = [(s, r) for s, r in scored if s > 0][:5]
    if not scored:
        print("没有对得上的规则。")
        return 0
    for s, r in scored:
        print(f"{s:5.1f}  {r['id']}  {r['rule']}")
        print(f"       何时：{r['when']}" + (f"｜反例：{r['counter']}" if r.get("counter") else ""))
    return 0


def cmd_touch(args):
    rows = load(RULES)
    for r in rows:
        if r["id"] == args.id:
            r["hits"] = int(r.get("hits", 0)) + 1
            r["lastUsed"] = now()
    save(rows)
    print("ok")


def cmd_stats(args):
    rows = load(RULES)
    t = dt.datetime.now(CST)
    active = [r for r in rows if r.get("status", "active") == "active"]
    stale = []
    for r in active:
        last = r.get("lastUsed") or r.get("at")
        try:
            age = (t - dt.datetime.fromisoformat(last)).days
        except (TypeError, ValueError):
            age = 999
        if age > STALE_DAYS:
            stale.append((age, r))
    no_counter = [r for r in active if not r.get("counter")]
    print(f"规则 {len(rows)} 条｜active {len(active)}｜超过 {STALE_DAYS} 天没用 {len(stale)}｜没写反例 {len(no_counter)}")
    for age, r in stale[:5]:
        print(f"  闲置 {age} 天：{r['id']} {r['rule'][:40]}")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["add", "list", "match", "stats", "touch"])
    ap.add_argument("--rule")
    ap.add_argument("--when")
    ap.add_argument("--source")
    ap.add_argument("--counter")
    ap.add_argument("--text")
    ap.add_argument("--id")
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()
    if a.cmd == "add":
        return cmd_add(a)
    if a.cmd == "list":
        return cmd_list(a)
    if a.cmd == "match":
        return cmd_match(a)
    if a.cmd == "touch":
        return cmd_touch(a)
    return cmd_stats(a)


if __name__ == "__main__":
    sys.exit(main())
