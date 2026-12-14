# -*- coding: utf-8 -*-
# plugin: perceive
# layer: ear
# name: 屏幕变化感知

"""屏幕变化触发：低分辨率差分发现变化 → 白名单 + 限频 → 截图 → 图片理解 → 事件账本。

MVP（2026-12-14）：只做「屏幕变化触发」这一步；不常驻监听音频、不改唤醒/ASR。
默认每 2 秒抓一次小图（不存盘），变化超过阈值且前台窗口在白名单里才保存截图并调模型。
原图不覆盖，截图落在 loop/perceive/screens/，账本事件在 loop/perceive/events.jsonl。
配置在同目录 screen_config.json；state 在 screen_state.json；运行日志在 screen.log.jsonl。

用法：
    python screen_watch.py --once        抓一帧看当前窗口/是否允许（调试）
    python screen_watch.py --status      看游标与最近触发
    python screen_watch.py --watch       常驻循环（计划任务用）
    python screen_watch.py --watch --duration 15   跑 15 秒测试
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import sys
import time
from ctypes import wintypes
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIG = HERE / "screen_config.json"
STATE = HERE / "screen_state.json"
LOG = HERE / "screen.log.jsonl"
SCREENS = HERE / "screens"

sys.path.insert(0, str(HERE))
from perceive import append_event, load_config as load_perceive_config, understand  # noqa: E402
from PIL import Image, ImageGrab  # noqa: E402

DEFAULTS = {
    "interval_sec": 2,
    "all_screens": True,
    "diff_threshold": 1.5,
    "changed_pct_threshold": 3.0,
    "settle_sec": 1.5,
    "global_cooldown_sec": 30,
    "same_window_cooldown_sec": 120,
    "max_events_per_hour": 20,
    "retention_hours": 168,
    "whitelist_processes": [],
    "deny_title_keywords": [],
    "question": "这是电脑屏幕截图。请用一句话说明屏幕上正在做什么（应用、主要窗口、关键文字），只陈述看到的内容。",
}

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                                wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL
kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.CreateMutexW.restype = wintypes.HANDLE


def load_screen_config() -> dict:
    cfg = dict(DEFAULTS)
    if CONFIG.exists():
        try:
            cfg.update(json.loads(CONFIG.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            pass
    return cfg


def load_state() -> dict:
    try:
        st = json.loads(STATE.read_text(encoding="utf-8"))
        return st if isinstance(st, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_state(st: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(STATE)


def log_event(rec: dict) -> None:
    rec = dict(rec)
    rec.setdefault("at", datetime.now().astimezone().isoformat(timespec="seconds"))
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError:
        pass


def foreground_info() -> dict:
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return {"hwnd": 0, "process": "", "title": "", "pid": 0}
    length = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    proc = ""
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if h:
        try:
            size = wintypes.DWORD(1024)
            pbuf = ctypes.create_unicode_buffer(1024)
            if kernel32.QueryFullProcessImageNameW(h, 0, pbuf, ctypes.byref(size)):
                proc = Path(pbuf.value).stem
        finally:
            kernel32.CloseHandle(h)
    return {"hwnd": int(hwnd), "process": proc, "title": buf.value, "pid": int(pid.value)}


def window_allowed(info: dict, cfg: dict) -> bool:
    proc = (info.get("process") or "").strip().lower()
    title = (info.get("title") or "").lower()
    whitelist = [str(x).strip().lower() for x in (cfg.get("whitelist_processes") or []) if str(x).strip()]
    if not proc:
        return False
    if not whitelist or ("*" not in whitelist and proc not in whitelist):
        return False
    for kw in cfg.get("deny_title_keywords") or []:
        kw = str(kw).strip().lower()
        if kw and kw in title:
            return False
    return True


def frame_signature(img):
    small = img.convert("L").resize((160, 90), resample=Image.Resampling.BILINEAR)
    return list(small.tobytes())


def compare(prev: list[int], cur: list[int]) -> dict:
    n = min(len(prev), len(cur))
    if not n:
        return {"diff": 0.0, "changed_pct": 0.0}
    total = 0
    changed = 0
    for i in range(n):
        d = abs(int(prev[i]) - int(cur[i]))
        total += d
        if d >= 12:
            changed += 1
    return {"diff": round(total / n, 2), "changed_pct": round(100.0 * changed / n, 1)}


def is_change(change: dict, cfg: dict) -> bool:
    return (change.get("diff", 0.0) >= float(cfg.get("diff_threshold", 1.5))
            or change.get("changed_pct", 0.0) >= float(cfg.get("changed_pct_threshold", 3.0)))


def window_key(info: dict) -> str:
    return f"{(info.get('process') or '').lower()}|{int(info.get('hwnd') or 0)}"


def check_limits(state: dict, now: float, key: str, cfg: dict) -> tuple[bool, str]:
    if now - float(state.get("last_trigger_at") or 0) < float(cfg.get("global_cooldown_sec", 30)):
        return False, "global_cooldown"
    window_last = state.get("window_last") or {}
    if now - float(window_last.get(key) or 0) < float(cfg.get("same_window_cooldown_sec", 120)):
        return False, "same_window_cooldown"
    hour_key = time.strftime("%Y-%m-%d-%H", time.localtime(now))
    if state.get("hour_key") != hour_key:
        state["hour_key"] = hour_key
        state["hour_count"] = 0
    if int(state.get("hour_count") or 0) >= int(cfg.get("max_events_per_hour", 20)):
        return False, "hour_cap"
    return True, ""


def cleanup_screens(cfg: dict) -> None:
    hours = float(cfg.get("retention_hours", 168))
    if hours <= 0 or not SCREENS.exists():
        return
    cutoff = time.time() - hours * 3600
    for p in SCREENS.glob("*.png"):
        try:
            if p.stat().st_mtime < cutoff:
                p.unlink()
        except OSError:
            pass


def grab_screen(cfg: dict):
    return ImageGrab.grab(all_screens=bool(cfg.get("all_screens", True)))


def trigger_capture(info: dict, img, change: dict, cfg: dict, pcfg: dict) -> tuple[dict | None, str]:
    """保存截图、调图片理解、写账本。返回 (event, reason)。会先检查限频并更新 state。"""
    st = load_state()
    key = window_key(info)
    now = time.time()
    ok, why = check_limits(st, now, key, cfg)
    if not ok:
        return None, why
    st["last_trigger_at"] = now
    st.setdefault("window_last", {})[key] = now
    st["hour_key"] = time.strftime("%Y-%m-%d-%H", time.localtime(now))
    st["hour_count"] = int(st.get("hour_count") or 0) + 1
    save_state(st)

    SCREENS.mkdir(parents=True, exist_ok=True)
    proc_safe = "".join(ch if (ch.isalnum() or ch in "-_") else "_" for ch in (info.get("process") or "screen"))[:30]
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(now))
    path = SCREENS / f"{stamp}-{proc_safe}.png"
    n = 1
    while path.exists():
        path = SCREENS / f"{stamp}-{proc_safe}-{n}.png"
        n += 1
    img.save(path, "PNG")

    try:
        ev = understand(
            path, cfg.get("question", ""), cfg=pcfg,
            source="screen", kind="screen_change",
            extra={
                "window": {
                    "process": info.get("process", ""),
                    "title": info.get("title", ""),
                    "hwnd": int(info.get("hwnd") or 0),
                    "pid": int(info.get("pid") or 0),
                },
                "change": {
                    "diff": change.get("diff"),
                    "changed_pct": change.get("changed_pct"),
                    "threshold_diff": cfg.get("diff_threshold"),
                    "threshold_changed_pct": cfg.get("changed_pct_threshold"),
                },
            },
        )
        append_event(ev)
        st = load_state()
        st["last_event_id"] = ev.get("id")
        st["last_trigger_at"] = time.time()
        save_state(st)
        return ev, ""
    except Exception as exc:  # noqa: BLE001
        log_event({"kind": "error", "reason": str(exc)[:300], "path": str(path)})
        return None, f"error: {exc}"


def watch_once(cfg: dict) -> dict:
    img = grab_screen(cfg)
    vals = frame_signature(img)
    info = foreground_info()
    return {
        "foreground": info,
        "allowed": window_allowed(info, cfg),
        "mean": round(sum(vals) / len(vals), 1) if vals else 0,
    }


def watch(cfg: dict, duration: float = 0.0, mutex_name: str = "Local\\DSHScreenWatch") -> int:
    mutex = kernel32.CreateMutexW(None, False, mutex_name)
    if not mutex:
        print("CreateMutex 失败", file=sys.stderr)
        return 1
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        log_event({"kind": "skip", "reason": "already_running"})
        return 0
    log_event({"kind": "start", "pid": os.getpid(), "duration": duration})
    cleanup_screens(cfg)
    pcfg = load_perceive_config()
    prev = None
    started = time.time()
    last_cleanup = started
    try:
        while True:
            if duration and time.time() - started >= duration:
                break
            t0 = time.time()
            try:
                img = grab_screen(cfg)
            except Exception as exc:  # noqa: BLE001
                log_event({"kind": "error", "reason": f"grab: {exc}"[:300]})
                time.sleep(max(0.5, float(cfg.get("interval_sec", 2))))
                continue
            vals = frame_signature(img)
            if prev is not None:
                change = compare(prev, vals)
                if is_change(change, cfg):
                    info = foreground_info()
                    if window_allowed(info, cfg):
                        key = window_key(info)
                        ok, why = check_limits(load_state(), time.time(), key, cfg)
                        if ok:
                            settle = float(cfg.get("settle_sec", 0) or 0)
                            if settle > 0:
                                time.sleep(settle)
                            img2 = grab_screen(cfg)
                            info2 = foreground_info()
                            if window_allowed(info2, cfg):
                                ev, reason = trigger_capture(info2, img2, change, cfg, pcfg)
                                if ev:
                                    log_event({"kind": "capture", "event": ev.get("id"),
                                               "summary": ev.get("summary"),
                                               "process": info2.get("process"),
                                               "title": info2.get("title"),
                                               "path": ev.get("raw_path")})
                                elif reason and not reason.startswith("same_window"):
                                    log_event({"kind": "skip", "reason": reason,
                                               "process": info2.get("process")})
                                vals = frame_signature(img2)
            prev = vals
            if time.time() - last_cleanup > 3600:
                cleanup_screens(cfg)
                last_cleanup = time.time()
            time.sleep(max(0.2, float(cfg.get("interval_sec", 2)) - (time.time() - t0)))
    finally:
        log_event({"kind": "stop", "pid": os.getpid()})
        try:
            kernel32.CloseHandle(mutex)
        except Exception:
            pass
    return 0


def print_status(cfg: dict) -> int:
    st = load_state()
    print(json.dumps({
        "config": {k: cfg.get(k) for k in ("interval_sec", "diff_threshold", "changed_pct_threshold",
                                           "global_cooldown_sec", "same_window_cooldown_sec",
                                           "max_events_per_hour", "whitelist_processes",
                                           "deny_title_keywords", "retention_hours")},
        "foreground": foreground_info(),
        "allowed": window_allowed(foreground_info(), cfg),
        "state": st,
        "screens_dir": str(SCREENS),
    }, ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass
    ap = argparse.ArgumentParser(description="屏幕变化触发：变化 → 白名单 → 截图 → 图片理解")
    ap.add_argument("--watch", action="store_true", help="常驻循环（默认每 2 秒采样）")
    ap.add_argument("--duration", type=float, default=0, help="--watch 跑多少秒后退出（0=不限）")
    ap.add_argument("--once", action="store_true", help="抓一帧看当前窗口与是否允许")
    ap.add_argument("--status", action="store_true", help="打印游标与当前窗口")
    args = ap.parse_args(argv)
    cfg = load_screen_config()
    if args.once:
        print(json.dumps(watch_once(cfg), ensure_ascii=False, indent=2))
        return 0
    if args.status:
        return print_status(cfg)
    if args.watch:
        return watch(cfg, args.duration)
    ap.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
