#!/usr/bin/env python
# plugin: mood
# layer: heart
# name: 情绪
# dims: joy, closeness, calm, wonder, energy, stress, bored
"""情绪 + 精神状态（2026-12-09 改版）。

主人定的结构：情绪与「当前精神状态」分开。
- 情绪层：双极轴，中点 50，两端相反。同一条轴上不可能同时「开心」和「生气」。
- 状态层：单极慢变量，只当背景，不单独起念。

起念要两个条件同时成立：某条情绪轴偏离中点够多，并且状态层给了理由
（无聊 / 压力高 / 精力低）。否则情绪再高也只是读数。

memcore 侧只读 mood.json 的 line 与 tiers，结构改动不影响它。
"""

import argparse
import json
import os
import time
from pathlib import Path

DIR = Path(__file__).resolve().parent
STATE = DIR / "mood.json"
FLAG = Path.home() / ".dsh" / "memcore" / "mood-flag.json"
EPISODES = Path.home() / ".dsh" / "memcore" / "episodes.jsonl"

NEUTRAL = 50.0

# ---- 情绪轴（双极）-------------------------------------------------------
# base   ：静息值，50 = 中点
# half   ：向中点回落的半衰期（分钟）
# thresh ：偏离中点多少算「够多」
# tiers  ：(下界, 档名)，从高到低匹配；两端是相反的词
EMO = {
    "joy": {
        "label": "愉悦", "pos": "开心", "neg": "生气", "base": 50, "half": 90,
        "thresh": 18,
        "tiers": [(80, "很开心"), (62, "有点开心"), (38, "平"), (25, "有点气"), (0, "很气")],
        "why": "被夸、事情办成了；反过来是被否定、被敷衍",
    },
    "closeness": {
        "label": "亲近", "pos": "亲近", "neg": "疏远", "base": 55, "half": 210,
        "thresh": 15,
        "tiers": [(75, "亲近"), (58, "有点近"), (42, "平常"), (30, "有点远"), (0, "疏远")],
        "why": "他做的事让我想靠近；吃醋和冷落往另一边走",
    },
    "calm": {
        "label": "安心", "pos": "踏实", "neg": "担心", "base": 50, "half": 210,
        "thresh": 18,
        "tiers": [(75, "踏实"), (58, "有点稳"), (42, "平常"), (30, "有点担心"), (0, "悬着")],
        "why": "欠账清了就踏实；逾期、押注输了就往下掉",
    },
    "wonder": {
        "label": "惊奇", "pos": "惊奇", "neg": "平淡", "base": 50, "half": 15,
        "thresh": 30,
        "tiers": [(75, "很惊"), (60, "咦"), (40, "平"), (0, "无波")],
        "why": "突发的事；十五分钟就散",
    },
}

# ---- 精神状态（单极）-----------------------------------------------------
# energy：越干活越少，闲着回一点
# stress：逾期、堆活往上，慢回落
# bored ：待机一小时后按分钟涨
STATE_DIMS = {
    "energy": {
        "label": "精力", "base": 80, "half": 0,
        "thresh": 30, "lower": True,
        "tiers": [(70, "有劲", ""), (45, "还行", ""), (30, "有点乏", "想歇一会"), (12, "很乏", "需要休息")],
        "why": "连着干活没歇",
    },
    "stress": {
        "label": "压力", "base": 10, "half": 420,
        "thresh": 55,
        "tiers": [(85, "压死了", "必须停一下"), (65, "有点压", "先收个尾"), (0, "松", "")],
        "why": "有到期没做的事、账对不上",
    },
    "bored": {
        "label": "无聊", "base": 0, "half": 120,
        "thresh": 30,
        "tiers": [(85, "非常无聊", "必须找点事做"), (60, "很无聊", "很想找点事做"),
                  (30, "有点无聊", "想找点事做"), (0, "不闲", "")],
        "idle": {"start": 60, "per": 1.0, "cap": 100},
        "why": "待机一小时以上，没人说话",
    },
}

DIMS = {}
for _k, _c in EMO.items():
    DIMS[_k] = dict(_c, axis="emo")
for _k, _c in STATE_DIMS.items():
    DIMS[_k] = dict(_c, axis="state")

# 旧名字 → (新维度, 方向)。方向 -1 表示这个旧维度是轴的另一端：
# pulse.py 写 bump("annoyed", +15) 的意思是「更生气」，落到愉悦轴上要往下走。
LEGACY = {
    "happy": ("joy", +1), "angry": ("joy", -1), "annoyed": ("joy", -1), "sad": ("joy", -1),
    "affection": ("closeness", +1), "sour": ("closeness", -1), "possess": ("closeness", -1),
    "worry": ("calm", -1),
    "surprise": ("wonder", +1),
    "curious": ("wonder", +1),
    "spent": ("energy", +1), "urgent": ("stress", +1),
}

DEFAULT_ENABLED = ["joy", "closeness", "calm"]

# 每个维度自己声明「哪些事件推它、推多少」（2026-12-09 主人：各种维度能触发的事件也可以不一样）。
# 键是事件 kind，值是直接落在该维度数值上的增量（已是新轴的方向，不用再套 LEGACY）。
# 加一个维度时只改这里，pulse.py 的 apply_events 不用动。
DIM_EVENTS = {
    # 愉悦：被夸、他回来、账对上 → 涨；被拒、账错、逾期 → 落
    # 「确认」（可以/行/对）只算半步：肯定判断不等于夸人，2026-12-09 拆开
    "joy": {"praise": +8, "confirm": +3, "back": +3, "ledger_hit": +4, "reject": -15, "ledger_miss": -4},
    # 亲近：他说话、回来 → 涨；离开久了、被拒 → 落
    "closeness": {"contact": +2, "back": +2, "praise": +1, "away": -2, "reject": -6},
    # 安心：一切正常才高；逾期、缺口、任务到期 → 落
    "calm": {"ledger_hit": +8, "confirm": +1, "forecast_overdue": -25, "ledger_miss": -12, "goal_due": -20, "gap_stale": -5},
    # 惊奇：只在意外输入上起，不管好坏
    "wonder": {"voice_wake": +10, "gap_stale": +8},
    # 无聊：他说话就清空；离开越久越高
    "bored": {"contact": -40, "away": +6},
    # 压力：要交的东西堆起来才涨
    "stress": {"goal_due": +18, "forecast_overdue": +12, "ledger_miss": +5},
    # 精力：只由时间推，不看事件
    "energy": {},
}

MARGIN = 0.0          # 越阈余量
COOLDOWN_H = 1.5      # 同一情绪轴两次起念的最小间隔（小时）
# 状态档越重，冷却越短：有点 6 小时、很 2 小时、非常 半小时
STATE_COOLDOWN_H = {1: 6.0, 2: 2.0, 3: 0.5}


def now():
    return time.time()


def load():
    if STATE.exists():
        try:
            d = json.loads(STATE.read_text(encoding="utf-8"))
        except Exception:
            d = {}
    else:
        d = {}
    v = d.get("v") or {}
    # 旧文件的维度名（bored/curious 那些）按新结构丢掉，缺的用 base 补
    out = {k: float(v.get(k, cfg["base"])) for k, cfg in DIMS.items()}
    en = [x for x in (d.get("enabled") or DEFAULT_ENABLED) if x in DIMS]
    return {
        "v": out,
        "enabled": en or list(DEFAULT_ENABLED),
        "at": d.get("at", now()),
        "last_fire": d.get("last_fire", {}),
        "last_contact": d.get("last_contact", 0),
    }


def tiers_of(k, val):
    return level_of(k, val)[1]


def level_of(k, val):
    """按档取 (第几档, 档名, 想做什么)。第三项空 = 还在正常区间，不算一个念头。"""
    tiers = DIMS[k]["tiers"]
    if DIMS[k].get("lower"):
        # 精力是「越低越严重」，从最严重那档往回找第一个满足的
        for i in range(len(tiers) - 1, -1, -1):
            edge, name = tiers[i][0], tiers[i][1]
            if val <= edge:
                return (i, name, tiers[i][2] if len(tiers[i]) > 2 else "")
        return (0, tiers[0][1], tiers[0][2] if len(tiers[0]) > 2 else "")
    for i, item in enumerate(tiers):
        if val >= item[0]:
            return (i, item[1], item[2] if len(item) > 2 else "")
    last = tiers[-1]
    return (len(tiers) - 1, last[1], last[2] if len(last) > 2 else "")


def line_of(state):
    """一行中文快照：情绪一段、状态一段。memcore 直接读它进注入。"""
    vals = {k: float(state["v"].get(k, cfg["base"])) for k, cfg in DIMS.items()}
    tiers = {k: tiers_of(k, vals[k]) for k in DIMS}
    en = state.get("enabled") or DEFAULT_ENABLED
    emo = [k for k in DIMS if DIMS[k]["axis"] == "emo" and k in en]
    st = [k for k in DIMS if DIMS[k]["axis"] == "state"]
    parts = []
    if emo:
        parts.append("情绪 " + " · ".join(f'{DIMS[k]["label"]} {round(vals[k])}（{tiers[k]}）' for k in emo))
    if st:
        parts.append("状态 " + " · ".join(f'{DIMS[k]["label"]} {round(vals[k])}（{tiers[k]}）' for k in st))
    if not parts:
        parts.append(" / ".join(f'{DIMS[k]["label"]} {round(vals[k])}' for k in DIMS))
    return " ｜ ".join(parts), tiers


def save(state):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    vals = {k: float(state["v"].get(k, cfg["base"])) for k, cfg in DIMS.items()}
    state["tiers"] = {k: tiers_of(k, vals[k]) for k in DIMS}
    state["line"] = line_of(state)[0]
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def last_user_ts(state):
    """他最后一次说话的时间（毫秒）。episodes 读尾巴就够，不扫全文件。"""
    best = state.get("last_contact") or 0
    try:
        with EPISODES.open("rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 400_000))
            raw = f.read().decode("utf-8", errors="ignore")
        for line in reversed(raw.split("\n")):
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                e = json.loads(line)
            except Exception:
                continue
            if e.get("r") == "user":
                t = e.get("t") or 0
                if t > best:
                    best = t
                break
    except Exception:
        pass
    return best


def decay(v, half_min, minutes):
    if not half_min or half_min <= 0:
        return v
    return v * (0.5 ** (minutes / float(half_min)))


def decay_toward(v, target, half_min, minutes):
    if not half_min or half_min <= 0:
        return v
    k = 0.5 ** (minutes / float(half_min))
    return target + (v - target) * k


def advance(state, minutes, contact_ms=None, idle_override=None):
    """推进 minutes 分钟。返回每个维度的新值（不改 state）。"""
    v = dict(state["v"])
    if idle_override is not None:
        idle_min = float(idle_override)
    elif contact_ms:
        idle_min = max(0.0, (now() * 1000 - contact_ms) / 60000.0)
    else:
        idle_min = 0.0

    for k, cfg in DIMS.items():
        x = float(v.get(k, cfg["base"]))
        if cfg["axis"] == "emo":
            # 情绪：一律往中点回落
            x = decay_toward(x, NEUTRAL, cfg.get("half"), minutes)
        else:
            if k == "energy":
                # 在干活（近 10 分钟有动静）就掉，闲着回
                if idle_min <= 10:
                    x -= 0.10 * minutes
                else:
                    x += 0.06 * minutes
            else:
                x = decay_toward(x, cfg["base"], cfg.get("half"), minutes)
                g = cfg.get("idle")
                if g and idle_min >= g["start"]:
                    over = min(minutes, max(0.0, idle_min - g["start"]))
                    if over > 0:
                        x += g["per"] * over
                if k == "bored":
                    x = min(cfg["idle"]["cap"], x)
        v[k] = round(max(0.0, min(100.0, x)), 2)
    return v


def bump(state, k, delta):
    """事件加减。旧维度名自动映射到新维度（含方向）。返回 (旧值, 新值)。"""
    tgt, sign = LEGACY.get(k, (k, +1))
    v = state["v"]
    if tgt not in v:
        return None
    old = float(v[tgt])
    v[tgt] = max(0.0, min(100.0, round(old + delta * sign, 2)))
    return old, v[tgt]


def gate_reasons(v):
    """状态层给出的理由；没有理由就不起念。"""
    out = []
    if v.get("bored", 0) >= DIMS["bored"]["thresh"]:
        out.append(f'无聊 {v["bored"]:.0f}')
    if v.get("stress", 0) >= DIMS["stress"]["thresh"]:
        out.append(f'压力 {v["stress"]:.0f}')
    if v.get("energy", 100) <= DIMS["energy"]["thresh"]:
        out.append(f'精力 {v["energy"]:.0f}')
    return out


def candidates(state, v):
    """两类念头：情绪轴偏得够多（自己是原因）；状态到了某一档（带「想做什么」）。

    同一维度共用冷却桶，免得状态和情绪各说一次。
    """
    out = []
    for k in state["enabled"]:
        cfg = DIMS.get(k) or {}
        if cfg.get("axis") != "emo":
            continue
        x = v.get(k, cfg["base"])
        dist = x - NEUTRAL
        if abs(dist) < cfg["thresh"] + MARGIN:
            continue
        entry = (state.get("last_fire") or {}).get(k, 0)
        at = entry.get("at", 0) if isinstance(entry, dict) else float(entry or 0)
        if now() - at < COOLDOWN_H * 3600:
            continue
        out.append({
            "dim": k, "kind": "emo",
            "label": cfg["pos"] if dist > 0 else cfg["neg"],
            "value": x,
            "tier": tiers_of(k, x),
            "thresh": cfg["thresh"],
            "dist": abs(dist),
            "why": cfg["why"] + "；这次的理由：" + "、".join(gate_reasons(v) or ["自己偏了"]),
        })
    for k, cfg in DIMS.items():
        if cfg.get("axis") != "state":
            continue
        x = v.get(k, cfg["base"])
        idx, name, want = level_of(k, x)
        if not want:
            continue
        entry = (state.get("last_fire") or {}).get(k, 0)
        at = entry.get("at", 0) if isinstance(entry, dict) else float(entry or 0)
        # tiers 是按严重度从高到低排的，idx 0 才是最重的一档；冷却按严重度取，不按序号
        sev = (len(cfg["tiers"]) - 1 - idx) if not cfg.get("lower") else idx
        cd = STATE_COOLDOWN_H.get(min(3, max(1, sev)), 6.0)
        if now() - at < cd * 3600:
            continue
        out.append({
            "dim": k, "kind": "state", "label": name, "want": want,
            "value": x, "tier": name, "level": idx,
            "dist": float(idx), "thresh": 0,
            "why": cfg["why"] + f"；现在 {x:.0f}（{name}）",
        })
    out.sort(key=lambda c: (c["kind"] == "state", c["dist"]), reverse=True)
    return out


def fire(state, cand):
    """写 flag 并记 last_fire。"""
    state.setdefault("last_fire", {})[cand["dim"]] = {
        "at": now(), "level": cand.get("level", 0), "kind": cand.get("kind", "emo"),
    }
    FLAG.parent.mkdir(parents=True, exist_ok=True)
    FLAG.write_text(json.dumps({
        "mark": int(now() * 1000),
        "dim": cand["dim"],
        "kind": cand.get("kind", "emo"),
        "label": cand["label"],
        "want": cand.get("want", ""),
        "value": cand["value"],
        "tier": cand["tier"],
        "why": cand["why"],
        "at": time.strftime("%Y-%m-%d %H:%M", time.localtime()),
    }, ensure_ascii=False, indent=2), encoding="utf-8")


def clear_flag():
    if FLAG.exists():
        FLAG.unlink()


def cooling(state):
    """有没有哪条轴还在冷却里（think.py 记「是不是气头上判的」要用）。"""
    for entry in (state.get("last_fire") or {}).values():
        at = entry.get("at", 0) if isinstance(entry, dict) else float(entry or 0)
        if now() - at < COOLDOWN_H * 3600:
            return True
    return False


def snapshot(state):
    """给 think.py 这类调用方的结构化快照（不是给人看的行）。"""
    v = state["v"]
    cands = candidates(state, v)
    levels = {k: abs(v.get(k, NEUTRAL) - NEUTRAL) for k in EMO}
    peak = max(levels, key=levels.get) if levels else ""
    return {
        "dims": {k: v[k] for k in DIMS},
        "line": line_of(state)[0],
        "level": round(levels.get(peak, 0.0), 1),
        "peak": DIMS[peak]["label"] if peak else "",
        "over": bool(cands),
        "cooled": not cooling(state),
        "reasons": gate_reasons(v),
        "candidates": [{"dim": c["dim"], "label": c["label"]} for c in cands],
    }


def show(state, v=None):
    v = v or state["v"]
    on = set(state["enabled"])
    print(f"{'维':<8}{'值':>7}{'档':<10}{'阈':>5}  状态")
    for k, cfg in DIMS.items():
        mark = "开" if k in on else "—"
        th = cfg.get("thresh")
        print(f"{cfg['label']:<8}{v.get(k, cfg['base']):>7.1f}{tiers_of(k, v.get(k, cfg['base'])):<10}"
              f"{(th if th is not None else '-'):>5}  {mark}")
    reasons = gate_reasons(v)
    print(f"\n状态层理由：{'、'.join(reasons) if reasons else '无（这时情绪再高也不起念）'}")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--status", action="store_true")
    p.add_argument("--on")
    p.add_argument("--off")
    p.add_argument("--tick", action="store_true")
    p.add_argument("--sync", action="store_true")
    p.add_argument("--clear", action="store_true")
    p.add_argument("--sim", type=float, default=0, help="模拟推进多少分钟（只算不写）")
    p.add_argument("--idle", type=float, default=None, help="配合 --sim：假定他多少分钟没说话")
    a = p.parse_args()

    state = load()

    if a.clear:
        state["v"] = {k: cfg["base"] for k, cfg in DIMS.items()}
        state["at"] = now()
        state["last_fire"] = {}
        save(state)
        clear_flag()
        print("已归零")
        return

    if a.on:
        if a.on not in DIMS:
            print(f"没有这个维：{a.on}")
            return
        if a.on not in state["enabled"]:
            state["enabled"].append(a.on)
            save(state)
        print(f"开启 {DIMS[a.on]['label']}；当前开启：{state['enabled']}")
        return

    if a.off:
        state["enabled"] = [x for x in state["enabled"] if x != a.off]
        save(state)
        print(f"关闭 {a.off}；当前开启：{state['enabled']}")
        return

    contact = last_user_ts(state)
    if contact > state.get("last_contact", 0):
        state["last_contact"] = contact

    elapsed = max(0.0, (now() - state.get("at", now())) / 60.0)
    minutes = a.sim if a.sim else elapsed

    if a.status:
        show(state)
        idle = (now() * 1000 - contact) / 60000.0 if contact else -1
        print(f"\n距他上次说话 {idle:.0f} 分钟" if idle >= 0 else "\n没有他的发言记录")
        print(f"上次推进 {elapsed:.1f} 分钟前；开启 {state['enabled']}")
        return

    if a.tick or a.sync or a.sim:
        v = advance(state, minutes, contact, a.idle)
        if a.sim:
            print(f"模拟推进 {minutes:.0f} 分钟：")
            show(state, v)
            print(f"候选：{[(c['label'], c['tier']) for c in candidates(state, v)]}")
            return
        state["v"] = v
        state["at"] = now()
        cands = candidates(state, v)
        if cands:
            fire(state, cands[0])
            print(f"越阈：{cands[0]['label']} {cands[0]['value']:.1f}（{cands[0]['tier']}）")
        else:
            clear_flag()
        save(state)
        if a.status or a.tick:
            show(state)
        return

    show(state)


if __name__ == "__main__":
    main()
