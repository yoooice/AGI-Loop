#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# plugin: goal-sync
# layer: brain
# name: 目标同步

"""目标账本 —— 假设 → 归属 → 置信度 → 反馈

抄 surfcore 的 goal hypothesis（purpose-engine.js:1043 GOAL_OWNERS、:1213 makeGoal、
:1245 hypothesesForEvent、:1455 applyGoalFeedback），不抄那 110 KB 的引擎，只抄四件事：

  1. 目标是假设不是结论：status 从 hypothesis 开始，要过 active / confirmed / rejected / expired
  2. 目标有归属：self / owner / member / media。同一件事，归属不同置信度不同
     （群友说想玩先记成群友的，重复出现才升成我的；主人说想玩不等于我想玩）
  3. 置信度从证据累加：0.15 + 0.22×自我相关 + 0.2×重复 + 立场 + 0.1×可信 + 0.08×驱动
  4. 反馈改状态：主人回了 → confirmed，否定 → rejected，沉默 24h → 降置信度

另有一个 surfcore 没有的入口：--mine。我明确想要的东西不需要等重复出现，
直接以 active 入场、置信度 0.7。欲望是动力，但得写下来才算数。

用法:
  goal.py --mine "想搞清楚长视频的分镜怎么排" [--domain create] [--value 0.8]
  goal.py --from-episodes [--days 3]
  goal.py --auto [--p 0.3]           概率自动生成目标（每天掷一次，默认 30%）
  goal.py --list [--all]
  goal.py --confirm <id> [--note "..."]  /  --reject <id> [--note "..."]
  goal.py --tick
  goal.py --stats
"""
import argparse
import datetime
import json
import hashlib
import random
import re
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
DB = HERE / "goals.jsonl"
EPISODES = Path.home() / ".dsh" / "memcore" / "episodes.jsonl"
FLAG = Path.home() / ".dsh" / "memcore" / "goal-flag.json"
RULES = Path(__file__).resolve().parents[2] / "memory" / "rules.json"

OWNERS = ("self", "owner", "member", "media")
OWNER_LABELS = {"self": "我", "owner": "主人", "member": "群友", "media": "看到的"}
STATUSES = ("hypothesis", "active", "confirmed", "rejected", "done", "expired")
DOMAINS = ("learn", "create", "share", "connect", "care", "play", "install", "identity", "consume")

DOMAIN_WORDS = {
    "learn": ("学", "搞懂", "弄明白", "研究", "为什么", "原理", "怎么"),
    "create": ("做", "写", "画", "出片", "建", "搭", "改"),
    "share": ("说", "聊", "告诉", "分享", "讲"),
    "connect": ("一起", "陪", "聊天", "见面"),
    "care": ("怎么样", "还好", "担心", "答应", "早点", "休息"),
    "play": ("玩", "游戏", "Brotato", "局"),
    "install": ("装", "插件", "工具", "下载", "升级"),
    "identity": ("我是", "关系", "AI", "人机", "记忆", "人格", "算不算"),
    "consume": ("看", "读", "听", "视频", "书"),
}

STANCE_BONUS = {"want": 0.10, "praise": 0.08, "question": 0.03}
WANT_RE = re.compile(r"我(?:想|打算|准备|希望|计划)")
NEG_RE = re.compile(r"不想|没想|没打算|不准备|不希望|没计划")
QUESTION_RE = re.compile(r"[?？]|吗|怎么|为什么|是不是|哪个|什么|哪里|多少|多久")
# 指令/追问不是目标：这些句式是他在派活或问进度，不是他想要什么
SKIP_RE = re.compile(r"^(下一个|下一步|接下来|继续|然后|那|所以|好|行|可以|开始|先|再)|"
                     r"(哪个|什么|怎么|多少|多久|哪里|要不要|能不能|有没有|是不是)[^。！]{0,8}[?？]")
DAY = 24 * 3600 * 1000
AUTO_STATE = HERE / "auto-state.json"
AUTO_P = 0.30          # 每天（06:00 日界）掷一次骰子，命中概率 30%


def now_ms():
    return int(time.time() * 1000)


def clamp(x, lo=0.0, hi=1.0):
    return max(lo, min(hi, float(x)))


def gid(owner, domain, obj, intent):
    return "g-" + hashlib.md5(f"{owner}|{domain}|{obj}|{intent}".encode("utf-8")).hexdigest()[:8]


def norm(s, n=32):
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s[:n]


def guess_domain(text):
    for d, words in DOMAIN_WORDS.items():
        if any(w in text for w in words):
            return d
    return "share"


def guess_object(text):
    """粗提对象：去掉语气词后的前 16 字。第一版够用，准不准看 --list 的输出。"""
    t = re.sub(r"^[我想想要打算准备希望计划一下的]+", "", str(text or "").strip())
    return norm(t or text, 16)


def scan_gates(text):
    """定目标时也扫一遍闸门（2026-12-12，seed s-20261209-2329-19）。

    只读 memory/rules.json 的 gates.levels，按 keywords 命中最高的那一级记在目标上；
    不写回规则、不拦人。判不准照样记，做的时候再按当时的判据定。
    """
    try:
        d = json.loads(RULES.read_text(encoding="utf-8"))
    except Exception:
        return None
    best = None
    best_n = -1
    for g in (d.get("gates") or {}).get("levels") or []:
        hits = [k for k in (g.get("keywords") or []) if k and k in text]
        if not hits:
            continue
        n = int(re.sub(r"\D", "", str(g.get("id", "G0"))) or 0)
        if n > best_n:
            best_n = n
            best = {"id": g.get("id"), "tier": g.get("tier"), "hits": hits[:4]}
    return best


def stance_of(text):
    if WANT_RE.search(text):
        return "want"
    if QUESTION_RE.search(text):
        return "question"
    return "mention"


def confidence(self_rel, sightings, stance, credibility, drive=0.0):
    persist = min(1.0, max(0.0, (sightings - 1) / 3.0))
    return clamp(0.15 + 0.22 * self_rel + 0.2 * persist
                 + STANCE_BONUS.get(stance, 0.0) + 0.1 * credibility + 0.08 * drive)


# ── 存储：追加式 JSONL，同 id 后者覆盖前者（留历史）───────────────────────
def load_all():
    """返回 {id: record}，按写入顺序后者覆盖。"""
    out = {}
    if not DB.exists():
        return out
    for line in DB.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if rec.get("id"):
            out[rec["id"]] = rec
    return out


def append(rec):
    DB.parent.mkdir(parents=True, exist_ok=True)
    with DB.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def save(rec):
    rec["updated"] = now_ms()
    append(rec)
    return rec


def merge(rec):
    """同 owner+domain+object 的合并：sightings+1、置信度重算、更新 last_seen。"""
    allg = load_all()
    key = (rec["owner"], rec["domain"], rec["object"].lower())
    for g in allg.values():
        if (g["owner"], g["domain"], g["object"].lower()) == key and g["status"] not in ("rejected", "expired", "done"):
            g["sightings"] = int(g.get("sightings", 1)) + 1
            g["last_seen"] = rec["last_seen"]
            g["confidence"] = confidence(g.get("self_rel", 0.3), g["sightings"],
                                         g.get("stance", "mention"), g.get("cred", 0.5))
            if g["status"] == "hypothesis" and g["confidence"] >= 0.5:
                g["status"] = "active"
            g.setdefault("gate", rec.get("gate"))
            return save(g)
    return save(rec)


# ── 写 ────────────────────────────────────────────────────────────────
def add_mine(text, domain=None, value=0.8):
    """欲望入口：我明确想要的直接 active 入场，不等重复出现。"""
    domain = domain or guess_domain(text)
    obj = guess_object(text)
    rec = {
        "id": gid("self", domain, obj, text),
        "owner": "self", "domain": domain, "object": obj, "intent": norm(text, 120),
        "status": "active", "confidence": 0.7, "value": clamp(value), "urgency": 0.5, "risk": 0.05,
        "self_rel": 1.0, "cred": 1.0, "stance": "want", "sightings": 1, "attempts": 0,
        "source": "mine", "evidence": [],
        "created": now_ms(), "last_seen": now_ms(),
        "expires_at": now_ms() + 30 * DAY, "last_feedback": 0,
        "gate": scan_gates(text),
    }
    return save(rec)


def add_hypothesis(owner, domain, obj, intent, self_rel, cred, stance, evidence, ttl_days=7):
    conf = confidence(self_rel, 1, stance, cred)
    rec = {
        "id": gid(owner, domain, obj, intent),
        "owner": owner, "domain": domain, "object": obj, "intent": norm(intent, 120),
        "status": "hypothesis", "confidence": conf, "value": clamp(0.3 + 0.2 * self_rel),
        "urgency": clamp(0.15 + (0.35 if owner == "owner" else 0.0)),
        "risk": 0.1, "self_rel": self_rel, "cred": cred, "stance": stance,
        "sightings": 1, "attempts": 0, "source": "episodes", "evidence": evidence[-3:],
        "created": now_ms(), "last_seen": now_ms(),
        "expires_at": now_ms() + ttl_days * DAY, "last_feedback": 0,
        "gate": scan_gates(intent),
    }
    return merge(rec)


def from_episodes(days=3, limit=40):
    """从最近 N 天的 user 消息里提取「想/要/打算」句式，生成假设。"""
    if not EPISODES.exists():
        return [], "episodes.jsonl 不存在"
    cutoff = now_ms() - days * DAY
    msgs = []
    for line in EPISODES.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        ms = rec.get("ms") or [rec]
        for m in ms:
            if not isinstance(m, dict) or m.get("r") != "user":
                continue
            at = m.get("t") or rec.get("at") or 0
            try:
                at = int(at)
            except (TypeError, ValueError):
                continue
            if at < cutoff:
                continue
            text = str(m.get("x") or "").strip()
            if len(text) < 6 or len(text) > 300:
                continue
            msgs.append({"at": at, "text": text})
    msgs.sort(key=lambda x: x["at"])
    made = []
    for m in msgs[-limit:]:
        text = m["text"]
        # 去掉引用块的 > 前缀和「他说」标记，只留正文
        text = re.sub(r"^[\s>]+", "", text)
        text = re.sub(r"\[Quoted message begins\].*?\[Quoted message ends\]", "", text, flags=re.S).strip()
        if not text or SKIP_RE.search(text):
            continue          # 指令、追问、寒暄，不是目标
        if not WANT_RE.search(text) or NEG_RE.search(text):
            continue          # 不是第一人称的愿望，或是否定句
        if len(text) < 10:
            continue          # 太短，多半是应答
        stance = stance_of(text)
        if stance == "question":
            continue          # 问句是他在求信息，不是他在要什么
        domain = guess_domain(text)
        obj = guess_object(text)
        # 他说「我想」是他的目标；说「你可以/你应该」才可能是我的
        if re.search(r"(你)[^。！？]{0,6}(可以|应该|要不要|去)", text):
            owner, self_rel = "self", 0.8
        else:
            owner, self_rel = "owner", 0.35
        made.append(add_hypothesis(owner, domain, obj, text, self_rel, 0.9 if owner == "owner" else 0.6,
                                   stance, [{"text": norm(text, 120), "at": m["at"]}]))
    return made, f"扫了最近 {days} 天 {len(msgs)} 条他的消息，生成 {len(made)} 条假设"


def from_gaps():
    """能力缺口是真实的目标来源（比对话可靠）：open 的缺口直接转成 active 目标。"""
    p = HERE.parent / "gaps" / "gaps.jsonl"
    if not p.exists():
        return [], "gaps.jsonl 不存在"
    made, seen = [], set()
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            g = json.loads(line)
        except json.JSONDecodeError:
            continue
        if g.get("status") != "open" or g.get("id") in seen:
            continue
        seen.add(g.get("id"))
        intent = str(g.get("missing") or "").strip()
        if not intent:
            continue
        obj = guess_object(intent)
        rec = {
            "id": gid("self", guess_domain(intent), obj, intent),
            "owner": "self", "domain": guess_domain(intent), "object": obj,
            "intent": norm(intent, 120),
            "status": "active", "confidence": 0.55, "value": 0.7, "urgency": 0.4, "risk": 0.05,
            "self_rel": 1.0, "cred": 1.0, "stance": "want", "sightings": 1, "attempts": 0,
            "source": "gaps", "evidence": [{"text": norm(g.get("want") or "", 120)}],
            "created": now_ms(), "last_seen": now_ms(),
            "expires_at": now_ms() + 30 * DAY, "last_feedback": 0,
        }
        made.append(save(rec))
    return made, f"从 gaps 取到 {len(made)} 条 open 缺口"


def _latest_rows(path):
    """jsonl 里同 id 后写覆盖前写，返回 {id: 最新}。"""
    out = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if rec.get("id"):
            out[rec["id"]] = rec
    return out


def _day_key(t_ms):
    """06:00 为日界线：凌晨 0–6 点仍算前一天。"""
    d = datetime.datetime.fromtimestamp(t_ms / 1000.0)
    return (d - datetime.timedelta(hours=6)).strftime("%Y-%m-%d")


def _auto_state_load():
    try:
        return json.loads(AUTO_STATE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _auto_state_save(st):
    AUTO_STATE.parent.mkdir(parents=True, exist_ok=True)
    AUTO_STATE.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")


def auto_candidates():
    """概率自动生成目标的候选池：干净的能力缺口 + 押错的注。

    已有目标（含 rejected/expired/done）对应过的来源不再进池；
    needs_review 为 true 的缺口是自动挖矿还没人工确认的噪音，跳过。
    """
    allg = load_all()
    have_ids = set(allg.keys())
    have_fc = {
        (g.get("origin") or {}).get("id")
        for g in allg.values()
        if (g.get("origin") or {}).get("kind") == "forecast"
    }
    cands = []
    gaps = _latest_rows(HERE.parent / "gaps" / "gaps.jsonl")
    for g in gaps.values():
        if g.get("status") != "open" or g.get("needs_review") is True:
            continue
        raw = str(g.get("missing") or "").strip()
        if not raw:
            continue
        domain = guess_domain(raw)
        obj = guess_object(raw)
        cid = gid("self", domain, obj, raw)
        if cid in have_ids:
            continue
        want = str(g.get("want") or "").strip()
        cands.append({
            "id": cid, "owner": "self", "domain": domain, "object": obj,
            "intent": norm(raw, 120),
            "status": "active", "confidence": 0.55, "value": 0.7,
            "urgency": 0.4, "risk": 0.05, "self_rel": 1.0, "cred": 1.0,
            "stance": "want", "sightings": 1, "attempts": 0,
            "source": "auto", "origin": {"kind": "gap", "id": g.get("id")},
            "evidence": [{"text": norm(want or raw, 120), "ref": g.get("id"), "at": now_ms()}],
            "next": norm(want or ("先把「" + raw + "」做出最小可验证版本"), 120),
            "why": norm(f"缺口 {g.get('id')}：{raw}", 160),
            "effect": norm(f"缺口 {g.get('id')} 能标 closed：{want or raw}", 160),
            "created": now_ms(), "last_seen": now_ms(),
            "expires_at": now_ms() + 30 * DAY, "last_feedback": 0,
            "gate": scan_gates(raw), "weight": 2.0,
        })
    fc = _latest_rows(HERE.parent / "forecast" / "forecast.jsonl")
    for f in fc.values():
        if f.get("verdict") != "miss":
            continue
        fid = str(f.get("id") or "")
        claim = str(f.get("claim") or "").strip()
        if not fid or not claim or fid in have_fc:
            continue
        intent = norm(f"查证押注 {fid} 为什么错：{claim}", 120)
        obj = norm(claim, 16)
        cid = gid("self", "learn", obj, intent)
        if cid in have_ids:
            continue
        cands.append({
            "id": cid, "owner": "self", "domain": "learn", "object": obj,
            "intent": intent,
            "status": "active", "confidence": 0.55, "value": 0.65,
            "urgency": 0.4, "risk": 0.05, "self_rel": 1.0, "cred": 1.0,
            "stance": "want", "sightings": 1, "attempts": 0,
            "source": "auto", "origin": {"kind": "forecast", "id": fid},
            "evidence": [{"text": norm(claim, 120), "ref": fid, "at": now_ms()}],
            "next": norm(f"回看押注 {fid} 的 claim 和实际结果，写下错在哪；下次押前先查一遍", 120),
            "why": norm(f"押注 {fid} 判错：{claim}", 160),
            "effect": norm(f"在 memory/forecast-review.md 留下押注 {fid} 的复盘一行（错在哪 / 下次先查什么）", 160),
            "created": now_ms(), "last_seen": now_ms(),
            "expires_at": now_ms() + 30 * DAY, "last_feedback": 0,
            "gate": scan_gates(intent), "weight": 1.0,
        })
    return cands


def auto_generate(p=None, rng=None, now=None, force=False):
    """概率自动生成目标。

    每天（06:00 日界线）第一次调用掷一次骰子，默认 30% 命中；
    命中就从 auto_candidates() 里按权重随机取一条，写成 active 目标。
    一天最多生成一条；没命中或没有候选时不写账本，只记 auto-state.json。
    """
    now = int(now or now_ms())
    rng = rng or random
    p = AUTO_P if p is None else clamp(p)
    day = _day_key(now)
    st = _auto_state_load()
    if not force and st.get("day") == day:
        return None, f"今天已掷过（{day}：{st.get('result', '?')}）"
    cands = auto_candidates()
    if not cands:
        return None, "没有候选目标（缺口都已有目标/未确认，或没有新押错）"
    roll = rng.random()
    if not force and roll >= p:
        st.update({"day": day, "rolled_at": now, "p": p,
                   "roll": round(roll, 4), "result": "skip"})
        _auto_state_save(st)
        return None, f"掷骰 {roll:.3f} ≥ p={p}，这次不生成"
    weights = [max(0.01, float(c.get("weight") or 1.0)) for c in cands]
    pick = rng.choices(cands, weights=weights, k=1)[0]
    rec = {k: v for k, v in pick.items() if k != "weight"}
    rec["created"] = now
    rec["last_seen"] = now
    rec["expires_at"] = now + 30 * DAY
    save(rec)
    st.update({"day": day, "rolled_at": now, "p": p, "roll": round(roll, 4),
               "result": "generated", "goal": rec["id"], "intent": rec["intent"]})
    _auto_state_save(st)
    return rec, f"自动生成目标：{rec['id']}"


def settle(gid_, verdict, note=""):
    allg = load_all()
    g = allg.get(gid_)
    if not g:
        return None
    if verdict == "confirmed":
        g["status"] = "confirmed"
        g["confidence"] = clamp(g["confidence"] + 0.15, 0, 0.95)
        g["value"] = clamp(g["value"] + 0.05)
    elif verdict == "rejected":
        g["status"] = "rejected"
        g["confidence"] = clamp(g["confidence"] - 0.25, 0.05)
        g["value"] = clamp(g["value"] - 0.10, 0.05)
    g["last_feedback"] = now_ms()
    if note:
        g.setdefault("notes", []).append(norm(note, 120))
    return save(g)


def tick():
    """过期与沉默衰减。"""
    allg = load_all()
    changed = 0
    t = now_ms()
    for g in allg.values():
        if g["status"] in ("rejected", "done", "expired"):
            continue
        if g.get("expires_at") and t > g["expires_at"]:
            g["status"] = "expired"
            changed += 1
            save(g)
            continue
        last = max(int(g.get("last_feedback") or 0), int(g.get("last_seen") or 0))
        if g["status"] == "active" and int(g.get("attempts") or 0) >= 2 and t - last > DAY:
            g["confidence"] = clamp(g["confidence"] - 0.08, 0.05)
            g["last_feedback"] = t
            if g["confidence"] < 0.15:
                g["status"] = "expired"
            changed += 1
            save(g)
    return changed


def due_now(within_days=1):
    """到期待办：active 目标里 24 小时内要到期，或者三天没动过。"""
    allg = load_all()
    t = now_ms()
    out = []
    for g in allg.values():
        if g["status"] != "active":
            continue
        exp = int(g.get("expires_at") or 0)
        if exp and 0 <= exp - t <= within_days * DAY:
            out.append((g, "将到期"))
        elif not exp and int(g.get("attempts") or 0) == 0 \
                and t - int(g.get("created_at") or t) > 3 * DAY:
            out.append((g, "三天没动"))
    return out


def sync_flag():
    """写给 memcore 轮询的到期标记。没有到期就删掉，免得留个假信号。"""
    due = due_now()
    if not due:
        try:
            FLAG.unlink()
        except FileNotFoundError:
            pass
        return []
    rec = {
        "mark": 1,
        "count": len(due),
        "at": now_ms(),
        "items": [{"id": g["id"], "why": why, "intent": g["intent"][:60]}
                  for g, why in due],
    }
    FLAG.parent.mkdir(parents=True, exist_ok=True)
    FLAG.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
    return due


# ── 读 ────────────────────────────────────────────────────────────────
def fmt(g):
    flag = {"hypothesis": "?", "active": "·", "confirmed": "✓", "rejected": "✗",
            "expired": "~", "done": "="}.get(g["status"], " ")
    gate = g.get("gate") or {}
    tail = (f"  [{gate.get('id')}/{gate.get('tier') or '?'} {','.join(gate.get('hits') or [])}]"
            if gate.get("id") else "")
    return (f"{flag} {g['id']}  {g['confidence']:.2f}  {OWNER_LABELS.get(g['owner'], g['owner'])}"
            f"/{g['domain']}  {g['intent'][:40]}  (见过 {g.get('sightings', 1)} 次){tail}")


def cmd_list(show_all=False):
    allg = load_all()
    rows = [g for g in allg.values() if show_all or g["status"] not in ("rejected", "expired", "done")]
    rows.sort(key=lambda g: (-g["confidence"], -g["value"]))
    if not rows:
        print("账本空。先 --mine 或 --from-episodes。")
        return
    for g in rows:
        print(fmt(g))
    print(f"\n共 {len(rows)} 条")


def cmd_stats():
    allg = load_all()
    if not allg:
        print("账本空。")
        return
    by_status, by_owner = {}, {}
    for g in allg.values():
        by_status[g["status"]] = by_status.get(g["status"], 0) + 1
        by_owner[g["owner"]] = by_owner.get(g["owner"], 0) + 1
    settled = [g for g in allg.values() if g["status"] in ("confirmed", "rejected")]
    hit = sum(1 for g in settled if g["status"] == "confirmed")
    print(f"总数 {len(allg)}  状态 {by_status}  归属 {by_owner}")
    if settled:
        print(f"已结算 {len(settled)} 条，确认 {hit} 条，命中率 {hit / len(settled):.0%}")
    else:
        print("还没有结算过的目标")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mine", help="我明确想要的目标（直接 active 入场）")
    ap.add_argument("--domain", choices=DOMAINS)
    ap.add_argument("--value", type=float, default=0.8)
    ap.add_argument("--from-episodes", action="store_true")
    ap.add_argument("--from-gaps", action="store_true")
    ap.add_argument("--auto", action="store_true", help="概率自动生成一条目标（每天一次掷骰，默认 30%）")
    ap.add_argument("--p", type=float, default=None, help="--auto 本次命中的概率（0–1），便于手动验证")
    ap.add_argument("--days", type=int, default=3)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--confirm")
    ap.add_argument("--reject")
    ap.add_argument("--note", default="")
    ap.add_argument("--tick", action="store_true")
    ap.add_argument("--sync", action="store_true", help="把到期目标写成标记，给 memcore 轮询")
    ap.add_argument("--stats", action="store_true")
    a = ap.parse_args()

    if a.mine:
        g = add_mine(a.mine, a.domain, a.value)
        print(f"记下了：{fmt(g)}")
    elif a.from_episodes:
        made, msg = from_episodes(a.days)
        print(msg)
        for g in made[-10:]:
            print(fmt(g))
    elif a.from_gaps:
        made, msg = from_gaps()
        print(msg)
        for g in made:
            print(fmt(g))
    elif a.auto:
        g, msg = auto_generate(a.p)
        print(msg)
        if g:
            print(fmt(g))
    elif a.confirm or a.reject:
        gid_ = a.confirm or a.reject
        g = settle(gid_, "confirmed" if a.confirm else "rejected", a.note)
        print(fmt(g) if g else f"没有 {gid_}")
    elif a.tick:
        print(f"处理了 {tick()} 条")
    elif a.sync:
        auto_rec, _auto_msg = auto_generate()
        due = sync_flag()
        if not due:
            print("没有到期的目标，标记已清掉")
        else:
            for g, why in due:
                print(f"{why}  {fmt(g)}")
            print(f"\n已写 {FLAG}")
        if auto_rec:
            print("自动生成目标：" + fmt(auto_rec))
    elif a.stats:
        cmd_stats()
    else:
        cmd_list(a.all)


if __name__ == "__main__":
    main()
