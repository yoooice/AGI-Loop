# -*- coding: utf-8 -*-
"""每 5 分钟跑一次：衰减情绪参数、越阈写 flag、回落删 flag。

由计划任务 `DSH Mood Sync` 调起（pythonw，无窗口）。
flag 本身不推送；推送在 memcore 的 maybeWakeFromMood() 里，有 3 小时冷却与安静时段守卫。
"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import mood  # noqa: E402

if __name__ == "__main__":
    st = mood.load()
    mood.decay(st)
    print(mood.sync(st))
