#!/usr/bin/env python
# plugin: plan-check
# layer: hand
# name: 计划检查

"""第 7 项：带时间戳的计划检查。

读 loop/plan/deadlines.json，对照 memory/outline.md 叶子状态，输出三档：

  未到期         不报（--all 时才列）
  今天到期       报
  逾期 N 天      报（叶子还是「在跑/等/欠着」时才算，已「停」的自动标 done）

只报不改：outline.md 归主人（rules.json 的 G2），这里只动 deadlines.json 的 done 字段。

用法：
  plan_check.py          给人看的几行
  plan_check.py --json   给 21:00 自检塞进回报用
  plan_check.py --all    连未到期的一起列
"""
import argparse
import json
import os
import sys
from datetime import date, datetime

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(BASE))
OUTLINE = os.path.join(ROOT, 'memory', 'outline.md')
DEADLINES = os.path.join(BASE, 'deadlines.json')

STOPPED = ('停', '已完成', 'closed', 'done')


def leaf_status(name):
    """在 outline.md 里按叶子名字找状态；找不到返回 None。"""
    if not os.path.exists(OUTLINE):
        return None
    with open(OUTLINE, encoding='utf-8') as f:
        for line in f:
            s = line.strip()
            if not s.startswith('- '):
                continue
            parts = s[2:].split(' — ')
            if len(parts) >= 2 and parts[0].strip() == name:
                return parts[1].strip()
    return None


def is_stopped(st):
    return any(st.startswith(x) for x in STOPPED)


def check(today=None):
    today = today or date.today()
    with open(DEADLINES, encoding='utf-8-sig') as f:
        data = json.load(f)
    rows = data.get('items', [])

    out = {'overdue': [], 'due_today': [], 'later': [], 'auto_done': [], 'missing': []}
    changed = False
    for r in rows:
        if r.get('done'):
            continue
        st = leaf_status(r['item'])
        if st is None:
            out['missing'].append({'id': r['id'], 'item': r['item']})
            continue
        if is_stopped(st):
            r['done'] = today.isoformat()
            out['auto_done'].append({'id': r['id'], 'item': r['item'], 'status': st})
            changed = True
            continue
        due = datetime.strptime(r['due'], '%Y-%m-%d').date()
        rec = {'id': r['id'], 'item': r['item'], 'due': r['due'], 'status': st, 'note': r.get('note', '')}
        if due < today:
            rec['days'] = (today - due).days
            out['overdue'].append(rec)
        elif due == today:
            out['due_today'].append(rec)
        else:
            out['later'].append(rec)

    if changed:
        with open(DEADLINES, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write('\n')
    return out


def lines(out, show_all=False):
    res = []
    for r in out['overdue']:
        res.append(f"逾期 {r['days']} 天：{r['item']}（{r['id']}，due {r['due']}，现在「{r['status']}」）")
    for r in out['due_today']:
        res.append(f"今天到期：{r['item']}（{r['id']}）")
    if show_all:
        for r in out['later']:
            res.append(f"  {r['due']}  {r['item']}（{r['id']}）")
    for r in out['missing']:
        res.append(f"! outline 里找不到叶子「{r['item']}」（{r['id']}），deadlines 配置错了")
    for r in out['auto_done']:
        res.append(f"已停，自动标 done：{r['item']}（{r['id']}）")
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--all', action='store_true')
    a = ap.parse_args()
    out = check()
    if a.json:
        out['summary'] = f"到期 {len(out['due_today'])} 件、逾期 {len(out['overdue'])} 件"
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 0
    rows = lines(out, a.all)
    if not rows:
        print('计划无到期')
    for r in rows:
        print(r)
    return 0


if __name__ == '__main__':
    sys.exit(main())
