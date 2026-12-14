"""运行位置与外部依赖的唯一来源。

优先级：环境变量 > loop.config.json > 默认。

默认约定：这个项目目录本身就是 BASE（账本目录、memory、脚本都在这下面）。
本机额外要看的目录（工作区的 memory/、promo/ 之类）写进 loop.config.json 的
extraDirs，别写死在代码里——那是这台机器的事，不是这套机制的事。
"""
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEFAULT_BASE = ROOT.parent if ROOT.name == "loop" else ROOT


def _load() -> dict:
    p = ROOT / "loop.config.json"
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


CFG = _load()

BASE = Path(os.environ.get("LOOP_BASE") or CFG.get("base") or DEFAULT_BASE)
HOME = Path(os.path.expanduser("~"))
DSH = Path(os.environ.get("DSH_HOME") or CFG.get("dshHome") or (HOME / ".dsh"))
MEM = DSH / "memcore"

# 本机专属：其它要扫的目录、认识页目录。开源默认空。
EXTRA_DIRS = [Path(p) for p in (CFG.get("extraDirs") or [])]
WIKI_DIR = Path(CFG["wikiDir"]) if CFG.get("wikiDir") else None
# 本机专属：一个可选的 HTTP 接口（回来定场想报「盘」时读它），开源默认没有。
QUOTE_URL = CFG.get("quoteUrl") or os.environ.get("LOOP_QUOTE_URL")

# DSH 自带的 python（跑子进程用）。找不到就退回当前解释器。
_DSH_PY = DSH / "dsh-runtimes" / "dsh-primary-runtime" / "dependencies" / "python" / "python.exe"
PY = str(_DSH_PY) if _DSH_PY.exists() else os.sys.executable
PYW = str(_DSH_PY.with_name("pythonw.exe")) if _DSH_PY.with_name("pythonw.exe").exists() else PY


def ensure_dirs():
    """账本目录不在就建，避免第一次跑到处报 FileNotFoundError。"""
    for d in ("pulse", "goal", "forecast", "gaps", "plan", "mood", "exp",
              "think", "sign", "reflex", "wake", "route", "purpose", "perceive",
              "choice", "act", "learn", "claim", "rules", "spread", "predict",
              "selfchange", "extra"):
        (BASE / "loop" / d).mkdir(parents=True, exist_ok=True)
    MEM.mkdir(parents=True, exist_ok=True)
