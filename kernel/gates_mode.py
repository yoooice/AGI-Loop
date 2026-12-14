"""闸门总开关：off 时所有动作按 V3 必审，写一行日志。只改 data，不改判断。"""
import argparse
import json
import time
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
RULES = BASE / "memory" / "rules.json"
LOG = BASE / "loop" / "gates-mode.jsonl"


def load():
    return json.loads(RULES.read_text(encoding="utf-8"))


def save(d):
    RULES.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def log(row):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["on", "off", "status"])
    ap.add_argument("--why", default="")
    a = ap.parse_args()

    d = load()
    g = d["gates"]
    cur = g.get("mode", "on")

    if a.action == "status":
        print(json.dumps({"mode": cur, "escalateTo": (g.get("off") or {}).get("escalateTo")}, ensure_ascii=False))
        return

    want = "off" if a.action == "off" else "on"
    g["mode"] = want
    save(d)
    row = {
        "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "from": cur,
        "to": want,
        "why": a.why,
        "effect": "所有动作按 V3 必审" if want == "off" else "恢复 V1/V2/V3 分级",
    }
    log(row)
    print(json.dumps(row, ensure_ascii=False))


if __name__ == "__main__":
    main()
