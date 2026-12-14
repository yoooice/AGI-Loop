#!/usr/bin/env python3
# plugin: pulse
# layer: heart
# name: 心跳

"""脉搏：把感知、记忆、状态、起念、出闸串成一条链。

以前每个模块各读各的文件：think 读素材池、mood 读时间差、gaps 读缺口。
这个脚本每轮让数据真的走一圈：

  感知（episodes 新消息 / wakes.jsonl / 键鼠空闲）
    -> 事件（events.jsonl，带 kind 与 payload）
    -> 状态（mood.json：他说话降无聊、被否定涨生气）
    -> 起念（mood.candidates 越阈）
    -> 出闸（写 mood-flag.json，memcore 轮询后推 GUI 或 QQ）

用法：
  pulse.py --once            跑一轮
  pulse.py --status          看链上各部分当前的值
  pulse.py --sim 90          假装待机 90 分钟做一次（不改真实状态，只看会怎样）
"""
import argparse
import importlib.util
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import BASE, MEM  # noqa: E402
DIR = BASE / "loop" / "pulse"
MOOD_PY = BASE / "loop" / "mood" / "mood.py"
EPISODES = MEM / "episodes.jsonl"
WAKES = BASE / "voice" / "wakes.jsonl"
EVENTS = DIR / "events.jsonl"
CURSOR = DIR / "cursor.json"
METRICS_PY = BASE / "loop" / "exp" / "metrics.py"
METRICS_LOG = BASE / "loop" / "exp" / "metrics.jsonl"
LEDGERS = {
    "gaps": BASE / "loop" / "gaps" / "gaps.jsonl",
    "goal": BASE / "loop" / "goal" / "goals.jsonl",
    "forecast": BASE / "loop" / "forecast" / "forecast.jsonl",
}
FIRE_HOURS = 24                   # 同一条账目 24 小时内只报一次
GAP_STALE_DAYS = 3                # 缺口开不满这个天数不报，免得天天吵

AWAY_MS = 5 * 60 * 1000           # 键鼠空闲超过 5 分钟算「不在」
REJECT_WORDS = ["不对", "错了", "不行", "怎么会", "幻觉", "没用", "不好", "差劲", "离谱"]
PRAISE_WORDS = ["谢谢", "厉害", "不错", "很好", "太棒", "真棒", "聪明", "漂亮", "牛"]
# 确认不是表扬：是「这个判断我认了」。只在短句里认，长句里出现「可以」多半是条件句。
CONFIRM_WORDS = ["可以", "行", "好", "嗯", "对", "收到", "没问题", "继续", "就这样", "好嘞", "ok", "OK"]
CONFIRM_EXACT = {"可以", "行", "好", "嗯", "对", "收到", "没问题", "继续", "就这样", "好嘞",
                 "ok", "好的", "行吧", "可以的", "行的", "对的", "嗯嗯"}
MAX_NEW = 12                      # 一轮最多处理这么多条新消息，防回放


def now():
    return time.time()


def load_mood_module():
    spec = importlib.util.spec_from_file_location("moodmod", MOOD_PY)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def load_json(p, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return default


def load_cursor():
    return load_json(CURSOR, {"msg_t": 0, "wake_at": None, "was_away": False})


def save_cursor(c):
    CURSOR.parent.mkdir(parents=True, exist_ok=True)
    CURSOR.write_text(json.dumps(c, ensure_ascii=False, indent=2), encoding="utf-8")


def emit(events, kind, payload):
    rec = {"at": now(), "kind": kind, "payload": payload}
    events.append(rec)
    return rec


def new_messages(cursor):
    """episodes 尾部里，比游标新的 user 消息。"""
    out = []
    try:
        with EPISODES.open("rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 400_000))
            raw = f.read().decode("utf-8", errors="ignore")
    except Exception:
        return out
    for line in raw.split("\n"):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            e = json.loads(line)
        except Exception:
            continue
        if e.get("r") != "user":
            continue
        t = int(e.get("t") or 0)
        if t > int(cursor.get("msg_t") or 0):
            out.append({"t": t, "text": (e.get("x") or "")[:400]})
    out.sort(key=lambda x: x["t"])
    return out[-MAX_NEW:]


def new_wakes(cursor):
    last = cursor.get("wake_at")
    out = []
    try:
        for line in WAKES.read_text(encoding="utf-8", errors="ignore").split("\n"):
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                e = json.loads(line)
            except Exception:
                continue
            at = e.get("at")
            if at and (last is None or at > last):
                out.append(at)
    except Exception:
        pass
    return out


def classify(text):
    t = (text or "").strip()
    if any(w in t for w in REJECT_WORDS):
        return "reject"
    core = t.strip("，。！？,.!?~～ 　")
    low = core.lower()
    if low in CONFIRM_EXACT or (len(core) <= 6 and low.startswith(tuple(w.lower() for w in CONFIRM_WORDS))
                                and not any(c in core for c in "，,。；;但")):
        return "confirm"
    if any(w in core for w in PRAISE_WORDS):
        return "praise"
    return "neutral"


def idle_ms():
    import ctypes
    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
    try:
        li = LASTINPUTINFO()
        li.cbSize = ctypes.sizeof(LASTINPUTINFO)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(li)):
            return 0
        return int(ctypes.windll.kernel32.GetTickCount() - li.dwTime)
    except Exception:
        return 0


def fg_window():
    """前台窗口的标题与进程名。拿不到就返回空串。"""
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    k = ctypes.windll.kernel32
    try:
        hwnd = u.GetForegroundWindow()
        if not hwnd:
            return "", ""
        n = u.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 2)
        u.GetWindowTextW(hwnd, buf, n + 2)
        pid = wintypes.DWORD()
        u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        # 只有 PROCESS_QUERY_LIMITED_INFORMATION(0x1000) 也够 QueryFullProcessImageNameW
        h = k.OpenProcess(0x1000, False, pid.value)
        exe = ""
        if h:
            try:
                size = wintypes.DWORD(1024)
                pbuf = ctypes.create_unicode_buffer(1024)
                if k.QueryFullProcessImageNameW(h, 0, pbuf, ctypes.byref(size)):
                    exe = pbuf.value
            finally:
                k.CloseHandle(h)
        return buf.value or "", exe or ""
    except Exception:
        return "", ""


MEDIA_TITLE_WORDS = (
    "bilibili", "哔哩哔哩", "YouTube", "腾讯视频", "爱奇艺", "优酷", "芒果TV", "Netflix",
    "VLC", "mpv", "PotPlayer", "播放器", "网易云音乐", "QQ音乐", "酷狗", "电影", "剧集",
)
MEDIA_EXES = ("vlc.exe", "mpv.exe", "potplayermini64.exe", "potplayer.exe", "bilibili.exe",
              "qqmusic.exe", "cloudmusic.exe", "kugou.exe", "wmplayer.exe")


def media_playing():
    """前台是不是播放器。返回 (bool, 说明)。

    只认能证明的：标题命中播放器词，或进程是已知播放器。
    不把「全屏 + 没键鼠输入」当播放器——IDE 最大化也会命中，误判代价更大。
    """
    title, exe = fg_window()
    low = title.lower()
    base = exe.rsplit("\\", 1)[-1].lower() if exe else ""
    for w in MEDIA_TITLE_WORDS:
        if w.lower() in low and base not in ("code.exe", "explorer.exe"):
            return True, f"前台是「{title[:40]}」"
    if base in MEDIA_EXES:
        return True, f"前台播放器 {base}"
    return False, ""


def read_jsonl(p):
    out = []
    try:
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except Exception:
                    pass
    except Exception:
        pass
    return out


def parse_dt(s):
    if s is None or s == "":
        return None
    if isinstance(s, (int, float)):
        v = float(s)
        return v / 1000.0 if v > 1e11 else v     # 毫秒或秒
    t = str(s).replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(t).timestamp()
    except Exception:
        return None


def latest_by_id(rows):
    """同一个 id 有多条时取最后一条。"""
    d = {}
    for r in rows:
        if r.get("id"):
            d[r["id"]] = r
    return list(d.values())


def _fresh(fired, key, t_now):
    last = fired.get(key)
    if last and t_now - last < FIRE_HOURS * 3600:
        return False
    fired[key] = t_now
    return True


def scan_ledgers(cursor, events):
    """三个账本 -> 事件。

    它们本来就是一件事：缺口是「我做不到」，目标是「我要它发生」，
    押注是「我猜它会怎样」——三条都是朝未来的判断，只是方向不同。
    """
    fired = cursor.setdefault("fired", {})
    t_now = now()

    for g in latest_by_id(read_jsonl(LEDGERS["gaps"])):
        if (g.get("state") or g.get("status")) != "open":
            continue
        born = parse_dt((g.get("at") or "").replace(" ", "T"))
        if born is None or (t_now - born) < GAP_STALE_DAYS * 86400:
            continue
        if _fresh(fired, "gap:" + str(g.get("id")), t_now):
            events.append({"kind": "gap_stale", "payload": {
                "id": g.get("id"),
                "text": (g.get("missing") or g.get("text") or "")[:80]}})

    for g in latest_by_id(read_jsonl(LEDGERS["goal"])):
        if g.get("status") not in ("active", "waiting"):
            continue
        exp = parse_dt(g.get("expires_at"))
        if exp is None or exp - t_now > 86400:
            continue
        if _fresh(fired, "goal:" + str(g.get("id")), t_now):
            events.append({"kind": "goal_due", "payload": {
                "id": g.get("id"),
                "title": (g.get("title") or g.get("goal") or "")[:80]}})

    for f in latest_by_id(read_jsonl(LEDGERS["forecast"])):
        if f.get("verdict") not in (None, "", "open"):
            continue
        cb = parse_dt(f.get("checkby"))
        if cb is None or cb >= t_now:
            continue
        if _fresh(fired, "forecast:" + str(f.get("id")), t_now):
            events.append({"kind": "forecast_overdue", "payload": {
                "id": f.get("id"), "claim": (f.get("claim") or "")[:80]}})


FEEDBACK_MIN = 3          # 已结算满这么多条才反馈，样本太少不如不判
FEEDBACK_WINDOW = 10      # 只看最近这么多条已结算的
FEEDBACK_GAP = 6 * 3600   # 一天最多反馈一次（按 6 点日界线）


def ledger_feedback(cursor, events):
    """结算结果回流：押错 -> 担心涨，押对 -> 松一点。

    这是「结果 -> 策略」唯一的入口。没有它，forecast 就只是记分板，
    押对押错都不改变下一次怎么押。
    """
    t_now = now()
    if t_now - (cursor.get("feedback_at") or 0) < FEEDBACK_GAP:
        return
    rows = latest_by_id(read_jsonl(LEDGERS["forecast"]))
    # 自测记录不算样本：它们验的是链路通不通，不是判断准不准
    done = [r for r in rows
            if r.get("verdict") in ("hit", "miss") and not r.get("self_test")]
    if len(done) < FEEDBACK_MIN:
        return
    done.sort(key=lambda r: r.get("settled_at") or "")
    done = done[-FEEDBACK_WINDOW:]
    hits = sum(1 for r in done if r.get("verdict") == "hit")
    rate = round(hits / len(done), 3)
    cursor["feedback_at"] = t_now
    if rate < 0.5:
        events.append({"kind": "ledger_miss", "payload": {
            "hits": hits, "n": len(done), "rate": rate}})
    elif rate > 0.8:
        events.append({"kind": "ledger_hit", "payload": {
            "hits": hits, "n": len(done), "rate": rate}})


def apply_events(state, events, mod):
    """事件 -> 状态。哪些事件推哪个维度、推多少，由 mood.DIM_EVENTS 声明。

    2026-12-09 主人：各种维度能触发的事件也可以不一样。表搬进 mood.py 后，
    加维度只改那张表，这里不再有一段 if/elif。
    """
    v = state["v"]
    log = []
    table = getattr(mod, "DIM_EVENTS", {}) or {}

    for ev in events:
        kind = ev["kind"]
        for dim, mapping in table.items():
            delta = mapping.get(kind)
            if not delta or dim not in v:
                continue
            old = v[dim]
            v[dim] = max(0.0, min(100.0, round(old + delta, 2)))
            log.append({"dim": dim, "from": old, "to": v[dim], "delta": delta})
    return log


def sample_metrics():
    """每天采一次度量。

    metrics.py 一直没有计划任务（2026-12-06 核过，全机只有 DSH Pulse 这条在跑），
    metrics.jsonl 里只有一条手跑的记录。补在这里：一天一次，不重复采。
    """
    today = datetime.now().strftime("%Y-%m-%d")
    try:
        rows = read_jsonl(METRICS_LOG)
        if rows and rows[-1].get("day") == today:
            return
    except Exception:
        pass
    try:
        subprocess.run([sys.executable, str(METRICS_PY), "sample"],
                       capture_output=True, timeout=180)
    except Exception:
        pass


def run_once(sim_idle=None, dry=False):
    mood = load_mood_module()
    state = mood.load()
    cursor = load_cursor()
    if not dry:
        sample_metrics()
    if not cursor.get("msg_t"):
        cursor["msg_t"] = int(now() * 1000)   # 首次：只从此刻开始，不回放历史
    if not cursor.get("wake_at"):
        ws = new_wakes({"wake_at": None})
        cursor["wake_at"] = max(ws) if ws else "0"   # 首次：只记最新一条，不回放
    events = []

    # 0) 账本（三个朝未来的判断：缺口 / 目标 / 押注）
    scan_ledgers(cursor, events)
    ledger_feedback(cursor, events)   # 结算回流：押错担心涨、押对松一点

    # 1) 感知
    msgs = new_messages(cursor)
    wakes = new_wakes(cursor)
    away = (sim_idle is not None and sim_idle * 60_000 >= AWAY_MS) or (idle_ms() >= AWAY_MS)
    # 2026-12-09：看长视频的人不碰键鼠，不能算「离开」，也不能攒无聊。
    media_why = ""
    media = False
    if sim_idle is None:
        media, media_why = media_playing()
        if media and away:
            away = False

    for m in msgs:
        kind = classify(m["text"])
        emit(events, "contact", {"t": m["t"], "text": m["text"][:120]})
        if kind in ("reject", "praise", "confirm"):
            emit(events, kind, {"t": m["t"], "text": m["text"][:120]})
    for at in wakes:
        emit(events, "voice_wake", {"at": at})
    if away and not cursor.get("was_away"):
        emit(events, "away", {"idle_min": round((sim_idle or idle_ms() / 60000.0), 1)})
    if (not away) and cursor.get("was_away"):
        emit(events, "back", {"at": now()})

    # 2) 推进（先按时间衰/涨，再按事件改）
    minutes = max(0.0, (now() - float(state.get("at") or now())) / 60.0)
    if sim_idle is not None:
        v = mood.advance(state, sim_idle, idle_override=sim_idle)
    else:
        # 2026-12-09 修：定时跑时 advance 收不到 contact_ms，idle_min 恒为 0，
        # 「待机自增」（无聊）这条分支从来没执行过，bored 只衰不涨、整天停在 0。
        contact_ms = float(state.get("last_contact") or 0) or float(mood.last_user_ts(state) or 0)
        v = mood.advance(state, minutes, contact_ms=contact_ms,
                         idle_override=15.0 if media else None)
    state["v"] = v
    state["at"] = now()

    # 3) 事件改状态
    changes = apply_events(state, events, mood)
    if msgs:
        state["last_contact"] = max(m["t"] for m in msgs)

    # 4) 起念
    cands = mood.candidates(state, state["v"])
    fired = None
    if cands and not dry:
        fired = cands[0]
        mood.fire(state, fired)
    if not dry:
        mood.save(state)

    # 5) 游标
    if msgs:
        cursor["msg_t"] = max(m["t"] for m in msgs)
    if wakes:
        cursor["wake_at"] = max(wakes)
    cursor["was_away"] = bool(away)
    if not dry:
        save_cursor(cursor)
        if events:
            EVENTS.parent.mkdir(parents=True, exist_ok=True)
            with EVENTS.open("a", encoding="utf-8") as f:
                for e in events:
                    f.write(json.dumps(e, ensure_ascii=False) + "\n")

    return {
        "events": [{"kind": e["kind"], "payload": e["payload"]} for e in events],
        "minutes": round(minutes, 1),
        "sim_idle": sim_idle,
        "changes": changes,
        "state": {k: state["v"][k] for k in state.get("enabled", [])},
        "fire": fired,
        "away": away,
        "media": media_why,
        "dry": dry,
    }


def status():
    mood = load_mood_module()
    state = mood.load()
    cursor = load_cursor()
    return {
        "enabled": state.get("enabled"),
        "values": {k: state["v"][k] for k in state.get("enabled", [])},
        "last_contact": state.get("last_contact"),
        "idle_min": round(idle_ms() / 60000.0, 1),
        "away": idle_ms() >= AWAY_MS,
        "cursor": cursor,
        "events": sum(1 for _ in EVENTS.open(encoding="utf-8")) if EVENTS.exists() else 0,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--sim", type=float, default=None, help="假装待机多少分钟")
    ap.add_argument("--dry", action="store_true", help="不写状态、不写游标、不起念")
    a = ap.parse_args()
    if a.status:
        print(json.dumps(status(), ensure_ascii=False, indent=2))
        return
    print(json.dumps(run_once(sim_idle=a.sim, dry=a.dry), ensure_ascii=False))


if __name__ == "__main__":
    main()
