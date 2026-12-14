# -*- coding: utf-8 -*-
# plugin: perceive
# layer: ear
# name: 图片理解

"""按需图片理解：一张图 → 视觉模型 → 结构化事件（追加到 perceive/events.jsonl）。

MVP（2026-12-14，主人说「开工」）：只做第一步「按需理解」的脚本通道。
不持续截图、不接屏幕差分、不自动触发——那些等下一步接。

用法：
    python perceive.py <图片路径> [--question "想问什么"]
    python perceive.py <图片> --no-append     # 只看结果，不写账本
    python perceive.py --list [N]            # 最近 N 条事件
    python perceive.py --show <id>

配置：
    config.json（同目录，可选）：endpoint / model / max_side / timeout
    API key 顺序：环境变量 DEEPSEEK_API_KEY → config.json 的 api_key
                  → ~/.dsh/.credentials.yaml 的 DEEPSEEK_API_KEY
原图不动，账本只存路径、哈希、摘要与置信度，不存图片字节。
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
STORE = HERE / "events.jsonl"
CONFIG = HERE / "config.json"

DEFAULTS = {
    "endpoint": "https://api.deepseek.com/chat/completions",
    "model": "deepseek-flash",
    "max_side": 1600,
    "max_tokens": 4096,
    "timeout": 120,
    "api_key_env": "DEEPSEEK_API_KEY",
}

SCHEMA_PROMPT = """你是一个图片理解器。读这张图，只输出一个 JSON 对象，不要任何解释或代码块。
字段：
- summary: 一句话说清图里发生了什么，不超过 60 字
- ocr_text: 图中所有文字，按从上到下顺序，保留换行；没有文字就空字符串
- entities: 图里出现的主要对象/人物/软件/地点，字符串数组，最多 8 个
- actions: 图里正在发生的动作，字符串数组，没有就空数组
- notable: 是否值得我主动记住（true/false），日常噪音为 false
- confidence: 0 到 1 的小数，表示你对 summary 的把握
不确定的内容宁可留空，不要编造。"""


def load_config() -> dict:
    cfg = dict(DEFAULTS)
    if CONFIG.exists():
        try:
            cfg.update(json.loads(CONFIG.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            pass
    return cfg


def _key_from_credentials() -> str | None:
    p = Path.home() / ".dsh" / ".credentials.yaml"
    if not p.exists():
        return None
    try:
        lines = p.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    ref = None
    records_at = None
    for i, line in enumerate(lines):
        m = re.match(r"\s*DEEPSEEK_API_KEY:\s*(.+?)\s*$", line)
        if m:
            ref = m.group(1).strip().strip('"').strip("'")
            break
    if not ref:
        return None
    if ref.startswith("sk-"):
        return ref
    # ref 指向 records 里的记录：找该记录块下的 secret（或 token）
    for i, line in enumerate(lines):
        if line.startswith("records:"):
            records_at = i
            break
    if records_at is None:
        return None
    in_block = False
    for line in lines[records_at + 1:]:
        if line and not line.startswith(" "):
            break
        m = re.match(r"^  (\S+):\s*$", line)
        if m:
            in_block = (m.group(1) == ref)
            continue
        if in_block:
            m = re.match(r"^\s+(?:secret|token):\s*(.+?)\s*$", line)
            if m:
                return m.group(1).strip().strip('"').strip("'")
    return None


def find_key(cfg: dict) -> str | None:
    env = os.environ.get(cfg.get("api_key_env") or "DEEPSEEK_API_KEY")
    if env:
        return env.strip()
    if cfg.get("api_key"):
        return str(cfg["api_key"]).strip()
    return _key_from_credentials()


def prepare_image(path: Path, max_side: int = 1600) -> dict:
    """读图、缩放到 max_side 以内、压成 data URI。返回发送元数据。"""
    from PIL import Image  # 延迟导入，--list/--show 不需要 Pillow

    raw = path.read_bytes()
    orig_sha = hashlib.sha256(raw).hexdigest()
    with Image.open(io.BytesIO(raw)) as im:
        width, height = im.size
        size = max(width, height)
        if size > max_side:
            ratio = max_side / size
            im = im.resize((max(1, round(width * ratio)), max(1, round(height * ratio))), Image.LANCZOS)
        if im.mode not in ("RGB", "RGBA"):
            im = im.convert("RGB")
        sent_width, sent_height = im.size
        buf = io.BytesIO()
        use_png = (im.mode == "RGBA") or (path.suffix.lower() == ".png" and len(raw) <= 1_500_000)
        if use_png:
            im.save(buf, format="PNG", optimize=True)
            mime = "image/png"
        else:
            if im.mode == "RGBA":
                im = im.convert("RGB")
            im.save(buf, format="JPEG", quality=88)
            mime = "image/jpeg"
        sent = buf.getvalue()
    return {
        "data_uri": f"data:{mime};base64," + base64.b64encode(sent).decode("ascii"),
        "sent_sha256": hashlib.sha256(sent).hexdigest(),
        "sent_bytes": len(sent),
        "mime": mime,
        "orig_sha256": orig_sha,
        "bytes": len(raw),
        "width": width,
        "height": height,
        "sent_width": sent_width,
        "sent_height": sent_height,
    }


def _extract_json(text: str) -> dict:
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.S)
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        try:
            obj = json.loads(text[start:end + 1])
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            pass
    return {"summary": text[:200], "ocr_text": "", "entities": [], "actions": [],
            "notable": False, "confidence": 0.0, "_parse_fallback": True}


def normalize(obj: dict) -> dict:
    def _strs(v, limit=8):
        if not isinstance(v, list):
            return []
        out = [str(x).strip() for x in v if str(x).strip()]
        return out[:limit]
    try:
        conf = float(obj.get("confidence", 0))
    except (TypeError, ValueError):
        conf = 0.0
    return {
        "summary": str(obj.get("summary", "")).strip()[:400],
        "ocr_text": str(obj.get("ocr_text", "")).strip()[:4000],
        "entities": _strs(obj.get("entities")),
        "actions": _strs(obj.get("actions")),
        "notable": bool(obj.get("notable", False)),
        "confidence": max(0.0, min(1.0, conf)),
    }


def understand(path: Path, question: str = "", cfg: dict | None = None,
               source: str = "image", kind: str = "image_understand",
               extra: dict | None = None) -> dict:
    cfg = cfg or load_config()
    key = find_key(cfg)
    if not key:
        raise RuntimeError("没找到 DEEPSEEK_API_KEY（环境变量 / config.json / ~/.dsh/.credentials.yaml）")
    info = prepare_image(path, int(cfg.get("max_side", 1600)))
    prompt = SCHEMA_PROMPT
    if question:
        prompt += f"\n另外回答这个问题，把答案放进 summary（仍不超过 60 字）：{question}"
    body = {
        "model": cfg.get("model", "deepseek-flash"),
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": info["data_uri"]}},
            ],
        }],
        "max_tokens": int(cfg.get("max_tokens", 4096)),
        "temperature": 0.2,
    }
    req = urllib.request.Request(
        cfg["endpoint"], data=json.dumps(body).encode("utf-8"),
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=int(cfg.get("timeout", 120))) as r:
            resp = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:500]
        raise RuntimeError(f"视觉模型请求失败 HTTP {e.code}: {detail}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(f"视觉模型连不上: {e.reason}") from e
    content = resp["choices"][0]["message"].get("content") or ""
    parsed = normalize(_extract_json(content))
    now = time.time()
    event = {
        "id": "p-" + time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + "-" + info["orig_sha256"][:6],
        "at": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(now)),
        "source": source,
        "kind": kind,
        "input": {
            "path": str(path.resolve()),
            "sha256": info["orig_sha256"],
            "bytes": info["bytes"],
            "width": info["width"],
            "height": info["height"],
            "sent_width": info["sent_width"],
            "sent_height": info["sent_height"],
            "sent_sha256": info["sent_sha256"],
            "sent_bytes": info["sent_bytes"],
            "mime": info["mime"],
        },
        "question": question,
        "model": cfg.get("model", "deepseek-flash"),
        "summary": parsed["summary"],
        "ocr_text": parsed["ocr_text"],
        "entities": parsed["entities"],
        "actions": parsed["actions"],
        "notable": parsed["notable"],
        "confidence": parsed["confidence"],
        "raw_path": str(path.resolve()),
    }
    if parsed.get("_parse_fallback"):
        event["parse_fallback"] = True
    for k, v in (extra or {}).items():
        event.setdefault(k, v)
    return event


def ask_image(path: Path, prompt: str, cfg: dict | None = None,
              source: str = "image", kind: str = "image_ask",
              extra: dict | None = None) -> dict:
    """自由文本问答：不要求 JSON schema，适合九宫格/复杂画面（reasoning 会变长）。"""
    cfg = cfg or load_config()
    key = find_key(cfg)
    if not key:
        raise RuntimeError("没找到 DEEPSEEK_API_KEY（环境变量 / config.json / ~/.dsh/.credentials.yaml）")
    info = prepare_image(path, int(cfg.get("max_side", 1600)))
    body = {
        "model": cfg.get("model", "deepseek-flash"),
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": info["data_uri"]}},
            ],
        }],
        "max_tokens": int(cfg.get("max_tokens", 4096)),
        "temperature": 0.2,
    }
    req = urllib.request.Request(
        cfg["endpoint"], data=json.dumps(body).encode("utf-8"),
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=int(cfg.get("timeout", 120))) as r:
            resp = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:500]
        raise RuntimeError(f"视觉模型请求失败 HTTP {e.code}: {detail}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(f"视觉模型连不上: {e.reason}") from e
    msg = resp["choices"][0]["message"]
    content = (msg.get("content") or "").strip()
    now = time.time()
    event = {
        "id": "p-" + time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + "-" + info["orig_sha256"][:6],
        "at": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(now)),
        "source": source,
        "kind": kind,
        "input": {
            "path": str(path.resolve()),
            "sha256": info["orig_sha256"],
            "bytes": info["bytes"],
            "width": info["width"],
            "height": info["height"],
            "sent_width": info["sent_width"],
            "sent_height": info["sent_height"],
            "sent_sha256": info["sent_sha256"],
            "sent_bytes": info["sent_bytes"],
            "mime": info["mime"],
        },
        "question": prompt,
        "model": cfg.get("model", "deepseek-flash"),
        "summary": content[:2000],
        "ocr_text": "",
        "entities": [],
        "actions": [],
        "notable": False,
        "confidence": 0.7 if content else 0.0,
        "raw_path": str(path.resolve()),
    }
    if not content and msg.get("reasoning_content"):
        event["reasoning_only"] = True
    for k, v in (extra or {}).items():
        event.setdefault(k, v)
    return event


def append_event(event: dict) -> None:
    STORE.parent.mkdir(parents=True, exist_ok=True)
    with STORE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(event, ensure_ascii=False) + "\n")


def load_events() -> list[dict]:
    if not STORE.exists():
        return []
    out = []
    for line in STORE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass
    ap = argparse.ArgumentParser(description="按需图片理解 → 结构化事件")
    ap.add_argument("image", nargs="?", help="图片路径")
    ap.add_argument("--question", "-q", default="", help="针对这张图想问的问题")
    ap.add_argument("--no-append", action="store_true", help="只看结果，不写 events.jsonl")
    ap.add_argument("--list", nargs="?", const=5, type=int, help="列最近 N 条事件")
    ap.add_argument("--show", help="显示某条事件全文")
    a = ap.parse_args()

    if a.list is not None:
        for e in load_events()[-a.list:]:
            print(json.dumps({k: e.get(k) for k in ("id", "at", "source", "kind", "summary", "notable", "confidence", "raw_path")},
                             ensure_ascii=False))
        return 0
    if a.show:
        for e in load_events():
            if e.get("id") == a.show:
                print(json.dumps(e, ensure_ascii=False, indent=2))
                return 0
        print(f"没有 {a.show}", file=sys.stderr)
        return 1
    if not a.image:
        ap.print_help()
        return 2
    p = Path(a.image)
    if not p.exists():
        print(f"图片不存在: {p}", file=sys.stderr)
        return 1
    try:
        ev = understand(p, a.question)
    except Exception as e:  # noqa: BLE001
        print(f"失败: {e}", file=sys.stderr)
        return 1
    if not a.no_append:
        append_event(ev)
    print(json.dumps(ev, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
