# -*- coding: utf-8 -*-
# plugin: reflex
# layer: tail
# name: 反射

"""冻结反射层：一次前向，零思考。

两种实现走同一个接口：
  rules —— 手工编译的 if-then（跳过思考的通道）
  net   —— 训练后编译的权重（同一条通道，只是函数更复杂）

置信度是泛用的：只记「成功率」和「样本量」两个数，
门槛 CONF_MIN=0.9 且 SAMPLE_MIN=30，与具体任务无关。
换场景只换「预期」怎么定义，不换阈值。

用法：
    fro = load("brotato_dir")
    act = fro.act(obs)            # obs: (n, dim) -> (n,) 动作
    fro.record(hit_mask)          # 批量记账，自动落盘
    if fro.ready():
        fro.promote(candidate_act, reason)   # 达标才换，旧版留档
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import time
from pathlib import Path

import numpy as np

CONF_MIN = 0.9
SAMPLE_MIN = 30
MARGIN = 0.02          # 新版本必须比旧版本高这么多才换

ROOT = Path(__file__).resolve().parent
FROZEN = ROOT / "frozen"
HISTORY = FROZEN / "_history"


# ---------- 载荷 ----------

class _NetPayload:
    def __init__(self, path: Path):
        d = np.load(path)
        self.W1, self.b1 = d["W1"], d["b1"]
        self.W2, self.b2 = d["W2"], d["b2"]

    def act(self, obs):
        h = np.tanh(np.asarray(obs, dtype=np.float32) @ self.W1 + self.b1)
        logits = h @ self.W2 + self.b2
        return logits.argmax(axis=1).astype(np.int64)


class _RulesPayload:
    def __init__(self, path: Path):
        spec = importlib.util.spec_from_file_location(f"reflex_rules_{path.stem}", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.mod = mod

    def act(self, obs):
        return np.asarray(self.mod.act(obs)).astype(np.int64)


# ---------- 冻结层 ----------

class Frozen:
    def __init__(self, name: str, meta: dict):
        self.name = name
        self.meta = meta
        self.path = FROZEN / meta["payload"]
        if meta["kind"] == "net":
            self.payload = _NetPayload(self.path)
        elif meta["kind"] == "rules":
            self.payload = _RulesPayload(self.path)
        else:
            raise ValueError(f"未知 kind: {meta['kind']}")

    # 一次前向
    def act(self, obs):
        return self.payload.act(obs)

    # 记账：ok 是 (n,) 的布尔
    def record(self, ok):
        ok = np.asarray(ok).astype(bool)
        self.meta["hits"] = int(self.meta.get("hits", 0) + ok.sum())
        self.meta["misses"] = int(self.meta.get("misses", 0) + (~ok).sum())
        self.meta["samples"] = self.meta["hits"] + self.meta["misses"]
        self.meta["confidence"] = round(self.meta["hits"] / max(1, self.meta["samples"]), 4)
        self.meta["updated"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        self.save()
        return self.stat()

    def stat(self):
        return {
            "name": self.name,
            "kind": self.meta["kind"],
            "version": self.meta["version"],
            "confidence": self.meta.get("confidence", 0.0),
            "samples": self.meta.get("samples", 0),
            "ready": self.ready(),
        }

    def ready(self):
        return (self.meta.get("confidence", 0.0) >= CONF_MIN
                and self.meta.get("samples", 0) >= SAMPLE_MIN
                and not self.meta.get("promoted", False))

    def save(self):
        (FROZEN / f"{self.name}.json").write_text(
            json.dumps(self.meta, ensure_ascii=False, indent=2), encoding="utf-8")

    def __repr__(self):
        m = self.stat()
        return f"<Frozen {m['name']} {m['kind']} v{m['version']} conf={m['confidence']} n={m['samples']}>"


def load(name: str) -> Frozen:
    meta = json.loads((FROZEN / f"{name}.json").read_text(encoding="utf-8"))
    return Frozen(name, meta)


def promote(name: str, payload_src: Path, kind: str, reason: str) -> dict:
    """把一个候选载荷提升为冻结层。旧版本进 _history，不删。

    只有当前层 ready()（置信度与样本都达标）才允许换；
    否则拒绝并说明缺什么——这是「训练层达标才替换」的那道闸。
    """
    cur = load(name)
    if not cur.ready():
        return {"ok": False, "why": "当前层未达标",
                "need": {"confidence": CONF_MIN, "samples": SAMPLE_MIN},
                "have": cur.stat()}

    HISTORY.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%S")
    old_payload = FROZEN / cur.meta["payload"]
    shutil.copy2(old_payload, HISTORY / f"{name}.v{cur.meta['version']}.{old_payload.suffix}")
    shutil.copy2(FROZEN / f"{name}.json", HISTORY / f"{name}.v{cur.meta['version']}.json")

    dst = FROZEN / payload_src.name
    if dst.resolve() != payload_src.resolve():
        shutil.copy2(payload_src, dst)
    meta = {
        "name": name, "kind": kind, "version": cur.meta["version"] + 1,
        "payload": dst.name, "confidence": 0.0, "hits": 0, "misses": 0, "samples": 0,
        "promoted": False, "promoted_from": cur.meta["version"], "reason": reason,
        "updated": time.strftime("%Y-%m-%dT%H:%M:%S"), "stamp": stamp,
    }
    (FROZEN / f"{name}.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2),
                                         encoding="utf-8")
    return {"ok": True, "from": cur.meta["version"], "to": meta["version"],
            "archived": str(HISTORY / f"{name}.v{cur.meta['version']}.json")}
