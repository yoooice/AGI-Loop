# -*- coding: utf-8 -*-
# plugin: sign
# layer: mouth
# name: 签字

"""管家：按证据判一条自述成立不成立。不调模型，只查文件、行号与日志。

用法：
  python sign.py claim "今天核了 8765 的中芯" --evidence "file:memory/quote-panel.md:120" --must "中芯"
  python sign.py claim "purpose 结算写了 feedback" --evidence "jsonl:loop/purpose/feedback.jsonl#dim=browse"
  python sign.py claim "认识页有 8 页" --evidence "text:memory/认识/目录.md#裁决权"
  python sign.py verify          # 重算整条链，查有没有被改过
  python sign.py list 5          # 最近 5 条

判据只有一条：这条自述能不能指到**现在确实存在**的证据。
判不了「做得好不好」，那件事归人。
"""
import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from config import BASE as ROOT  # noqa: E402
SIGN = os.environ.get("SIGN_PATH") or os.path.join(ROOT, "loop", "sign", "sign.jsonl")
GENESIS = "genesis"
MTIME_SLACK = 5  # 秒：证据文件的 mtime 必须早于提交时刻（留一点抖动余量）


def now_iso():
    return datetime.now().astimezone().replace(microsecond=0).isoformat()


def read_text(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


def parse_evidence(ev):
    """返回 dict(kind, path, line, key, value)。kind ∈ file|jsonl|text。"""
    if ev.startswith("jsonl:"):
        rest = ev[len("jsonl:"):]
        if "#" not in rest:
            raise ValueError("jsonl 证据要写成 jsonl:路径#字段=值")
        path, kv = rest.rsplit("#", 1)
        if "=" not in kv:
            raise ValueError("jsonl 的锚点要写成 字段=值")
        key, value = kv.split("=", 1)
        return {"kind": "jsonl", "path": path, "line": None, "key": key, "value": value}
    if ev.startswith("text:"):
        rest = ev[len("text:"):]
        if "#" not in rest:
            raise ValueError("text 证据要写成 text:路径#必须出现的子串")
        path, sub = rest.rsplit("#", 1)
        return {"kind": "text", "path": path, "line": None, "key": None, "value": sub}
    rest = ev[len("file:"):] if ev.startswith("file:") else ev
    m = re.match(r"^(.*):(\d+)$", rest)
    if m:
        return {"kind": "file", "path": m.group(1), "line": int(m.group(2)), "key": None, "value": None}
    return {"kind": "file", "path": rest, "line": None, "key": None, "value": None}


def judge(claim, ev, must):
    """按证据类型逐条判。返回 (ok, steps, rule)。steps 是给人看的判定过程。"""
    steps = []
    try:
        e = parse_evidence(ev)
    except ValueError as exc:
        return False, [f"X 证据格式不对：{exc}"], "R0"
    path = e["path"]
    if not os.path.exists(path):
        return False, [f"X 证据文件不存在：{path}"], "R1"
    steps.append(f"OK 文件存在：{path}")

    # R5：证据必须早于这次自述，防用「刚写出来的东西」当「做过的事」
    age = datetime.now().timestamp() - os.path.getmtime(path)
    if age < -MTIME_SLACK:
        return False, steps + [f"X 证据文件的修改时间在未来（{age:.0f}s），不算既有证据"], "R5"
    steps.append(f"OK 文件改于 {age / 60:.0f} 分钟前")

    body = read_text(path)

    if e["kind"] == "file" and e["line"] is not None:
        lines = body.splitlines()
        if not (1 <= e["line"] <= len(lines)):
            return False, steps + [f"X 行号 {e['line']} 超界（文件 {len(lines)} 行）"], "R2"
        target = lines[e["line"] - 1].strip()
        if not target:
            return False, steps + [f"X 第 {e['line']} 行是空的"], "R2"
        steps.append(f"OK 第 {e['line']} 行有内容：{target[:60]}")
        scope = target
        rule = "R2"
    elif e["kind"] == "jsonl":
        hit = None
        for ln in body.splitlines():
            ln = ln.strip()
            if not ln:
                continue
            try:
                obj = json.loads(ln)
            except json.JSONDecodeError:
                continue
            if str(obj.get(e["key"])) == str(e["value"]):
                hit = obj
                break
        if hit is None:
            return False, steps + [f"X 没有一行满足 {e['key']}={e['value']}"], "R4"
        steps.append(f"OK 命中一条：at={hit.get('at')} {e['key']}={e['value']}")
        scope = json.dumps(hit, ensure_ascii=False)
        rule = "R4"
    elif e["kind"] == "text":
        if e["value"] not in body:
            return False, steps + [f"X 文件里没有「{e['value']}」"], "R3"
        steps.append(f"OK 文件里有「{e['value']}」")
        scope = body
        rule = "R3"
    else:
        scope = body
        rule = "R1"

    if must:
        words = [w.strip() for w in must.split(",") if w.strip()]
        missing = [w for w in words if w not in scope]
        if missing:
            return False, steps + [f"X 证据范围内找不到：{'、'.join(missing)}"], rule + "+M"
        steps.append(f"OK 关键词都在：{'、'.join(words)}")

    return True, steps, rule


def chain_hash(prev, rec):
    raw = "|".join([
        prev,
        rec["at"],
        rec["claim"],
        rec["evidence"],
        str(rec["verdict"]),
        rec["rule"],
    ])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def count_file():
    return SIGN + ".count"


def line_count():
    if not os.path.exists(SIGN):
        return 0
    with open(SIGN, encoding="utf-8") as f:
        return sum(1 for x in f if x.strip())


def read_count():
    """上次记账后记下的条数。没有就返回 None。"""
    p = count_file()
    if not os.path.exists(p):
        return None
    try:
        return json.loads(read_text(p)).get("lines")
    except (json.JSONDecodeError, ValueError):
        return None


def write_count(n):
    with open(count_file(), "w", encoding="utf-8") as f:
        json.dump({"lines": n, "at": now_iso()}, f, ensure_ascii=False)


def last_hash():
    if not os.path.exists(SIGN):
        return GENESIS
    prev = GENESIS
    with open(SIGN, encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if ln:
                prev = json.loads(ln).get("hash", prev)
    return prev


def pending_path():
    home = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    return os.path.join(home, ".dsh", "memcore", "sign-pending.jsonl")


def load_pending():
    p = pending_path()
    if not os.path.exists(p):
        return []
    out = []
    with open(p, encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            try:
                out.append(json.loads(ln))
            except Exception:
                pass
    return out


def drop_pending(text):
    p = pending_path()
    left = [r for r in load_pending() if r.get("t") != text]
    with open(p, "w", encoding="utf-8") as f:
        for r in left:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def cmd_claim(args):
    if getattr(args, "pending", False):
        rows = load_pending()
        if not rows:
            print("没有待签的自述（队列为空）")
            return 1
        args.text = str(rows[-1].get("t") or "").strip()
        if not args.text:
            print("队列最后一条是空的")
            return 1
        print(f"从队列取：{args.text}")
    n_before = line_count()
    prev_count = read_count()
    shrink = prev_count is not None and n_before < prev_count

    ok, steps, rule = judge(args.text, args.evidence, args.must)
    rec = {
        "at": now_iso(),
        "claim": args.text,
        "evidence": args.evidence,
        "must": args.must or "",
        "rule": rule,
        "verdict": "pass" if ok else "fail",
        "steps": steps,
        "tamper": f"账本比上次少 {prev_count - n_before} 条" if shrink else "",
    }
    prev = last_hash()
    rec["prev"] = prev
    rec["hash"] = chain_hash(prev, rec)
    os.makedirs(os.path.dirname(SIGN), exist_ok=True)
    with open(SIGN, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    write_count(n_before + 1)
    if getattr(args, "pending", False):
        try:
            drop_pending(args.text)
        except Exception as e:
            print(f"! 队列清理失败（不影响记录）：{e}")

    if shrink:
        print(f"! 账本被截短过：上次记 {prev_count} 条，记账前只有 {n_before} 条（这次已入账）")
    print(("PASS  " if ok else "FAIL  ") + args.text)
    for s in steps:
        print("  " + s)
    print(f"  规则 {rule} · 签名 {rec['hash']}（链接 {prev}）")
    return 0 if ok else 2


def cmd_verify(args):
    if not os.path.exists(SIGN):
        print("还没有任何签名记录")
        return 0
    prev = GENESIS
    n = bad = 0
    with open(SIGN, encoding="utf-8") as f:
        for i, ln in enumerate(f, 1):
            ln = ln.strip()
            if not ln:
                continue
            n += 1
            rec = json.loads(ln)
            want = chain_hash(prev, rec)
            if rec.get("prev") != prev:
                print(f"X 第 {i} 条的 prev 不等于上一条的 hash（断链）")
                bad += 1
            if rec.get("hash") != want:
                print(f"X 第 {i} 条内容被改过：存的 {rec.get('hash')} · 重算 {want}")
                bad += 1
            prev = rec.get("hash", prev)
    # 账本被整条截尾（只删最后几条）时链本身是完好的，只能靠条数比对发现
    prev_count = read_count()
    if prev_count is not None and n < prev_count:
        print(f"X 账本被截短：上次记到 {prev_count} 条，现在只有 {n} 条")
        bad += 1
    print(f"共 {n} 条，问题 {bad} 条" + ("（链完好）" if bad == 0 else ""))
    return 0 if bad == 0 else 1


def cmd_list(args):
    if not os.path.exists(SIGN):
        print("还没有任何签名记录")
        return 0
    with open(SIGN, encoding="utf-8") as f:
        rows = [json.loads(x) for x in f if x.strip()]
    for r in rows[-args.n:]:
        mark = "PASS" if r["verdict"] == "pass" else "FAIL"
        print(f"{r['at']}  {mark}  {r['claim']}  [{r['rule']}] {r['hash']}")
    return 0


def main():
    ap = argparse.ArgumentParser(description="管家：按证据判自述")
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("claim", help="提交一条自述，让它判")
    c.add_argument("text", nargs="?", help="自述原话；配合 --pending 时可省略")
    c.add_argument("--pending", action="store_true", help="从 ~/.dsh/memcore/sign-pending.jsonl 取最近一条待签自述")
    c.add_argument("--evidence", required=True, help="file:路径[:行号] | jsonl:路径#字段=值 | text:路径#子串")
    c.add_argument("--must", default="", help="证据范围里必须出现的词，逗号分隔")
    c.set_defaults(func=cmd_claim)

    v = sub.add_parser("verify", help="重算整条链")
    v.set_defaults(func=cmd_verify)

    l = sub.add_parser("list", help="最近几条")
    l.add_argument("n", nargs="?", type=int, default=5)
    l.set_defaults(func=cmd_list)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
