#!/usr/bin/env python3
"""出口路由：越阈的信号该发到哪。

在电脑前（键鼠空闲 < 5 分钟）→ 回 gui，让 memcore 用 followup 推到当前会话。
不在 → 直接发 QQ 私聊主动消息。

凭据从 profile 的 cordis.patch.yml 里读，不写死在代码里。
用法：
  route.py --decide                  # 只判断，不动手
  route.py --push "文本"              # 不在就发 QQ，在就只回 gui
  route.py --push "文本" --force-qq   # 强制走 QQ（测试用）
"""
import ctypes
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

PATCH = Path.home() / ".dsh" / "profiles" / "desktop" / "cordis.patch.yml"
AWAY_MS = 5 * 60 * 1000          # 空闲超过 5 分钟算「不在电脑前」
TOKEN_CACHE = Path.home() / ".dsh" / "memcore" / "qq-token.json"


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]


def idle_ms():
    li = LASTINPUTINFO()
    li.cbSize = ctypes.sizeof(LASTINPUTINFO)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(li)):
        return 0
    return max(0, ctypes.windll.kernel32.GetTickCount() - li.dwTime)


def creds():
    try:
        t = PATCH.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return None
    i = t.find("im-qqbot")
    if i < 0:
        return None
    seg = t[i:i + 1200]
    app = re.search(r'appId:\s*"?([0-9A-Za-z]+)"?', seg)
    sec = re.search(r'appSecret:\s*"?([0-9A-Za-z]+)"?', seg)
    allow = re.search(r'c2cAllow:\s*\n\s*-\s*([0-9A-Fa-f]+)', seg)
    if not (app and sec and allow):
        return None
    return {"appId": app.group(1), "secret": sec.group(1), "openid": allow.group(1)}


def token(c):
    if TOKEN_CACHE.exists():
        try:
            d = json.loads(TOKEN_CACHE.read_text(encoding="utf-8"))
            if d.get("exp", 0) > time.time() + 60:
                return d["token"]
        except Exception:
            pass
    body = json.dumps({"appId": c["appId"], "clientSecret": c["secret"]}).encode()
    req = urllib.request.Request(
        "https://bots.qq.com/app/getAppAccessToken", data=body,
        headers={"Content-Type": "application/json"})
    r = json.loads(urllib.request.urlopen(req, timeout=15).read().decode())
    tk = r.get("access_token")
    exp = time.time() + int(r.get("expires_in") or 0) - 120
    if tk:
        TOKEN_CACHE.parent.mkdir(parents=True, exist_ok=True)
        TOKEN_CACHE.write_text(json.dumps({"token": tk, "exp": exp}), encoding="utf-8")
    return tk


def push_qq(c, text):
    tk = token(c)
    if not tk:
        return {"ok": False, "err": "no token"}
    body = json.dumps({"content": text[:1800], "msg_type": 0}).encode()
    req = urllib.request.Request(
        "https://api.sgroup.qq.com/v2/users/%s/messages" % c["openid"], data=body,
        headers={"Authorization": "QQBot " + tk, "Content-Type": "application/json"})
    try:
        r = urllib.request.urlopen(req, timeout=15)
        return {"ok": r.status == 200, "code": r.status}
    except urllib.error.HTTPError as e:
        return {"ok": False, "code": e.code, "err": e.read().decode()[:160]}
    except Exception as e:
        return {"ok": False, "err": str(e)[:120]}


def main():
    args = sys.argv[1:]
    text = None
    force = "--force-qq" in args
    for i, a in enumerate(args):
        if a == "--push" and i + 1 < len(args):
            text = args[i + 1]
    idle = idle_ms()
    away = force or idle >= AWAY_MS
    if text is None:
        print(json.dumps({"ch": "qq" if away else "gui", "idle_min": round(idle / 60000.0, 1)}))
        return
    if not away:
        print(json.dumps({"ch": "gui", "idle_min": round(idle / 60000.0, 1)}))
        return
    c = creds()
    if not c:
        print(json.dumps({"ch": "qq", "ok": False, "err": "no creds"}))
        return
    r = push_qq(c, text)
    r.update({"ch": "qq", "idle_min": round(idle / 60000.0, 1)})
    print(json.dumps(r, ensure_ascii=False))


if __name__ == "__main__":
    main()
