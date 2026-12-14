#!/usr/bin/env python
# plugin: gaps
# layer: brain
# name: 落差

"""缺口账本（第 10 项「多面手」）——记录「这件事我不会做，所以绕过去了」。

为什么要有它：purpose.py 的五个维度只覆盖「有没有断」，覆盖不到「因为不会而绕开」。
绕开一次不会留下痕迹，缺口就一直缺着，而我看不见。

命令：
  add    --missing 缺什么 --want 想做什么 [--workaround 当时怎么绕的] [--source 出处]
  close  <id> --by <证据>      证据必须指向存在的文件（file:路径[:行号] / text:路径#子串 / jsonl:路径#条件），指不回去 exit 1
  list   [--open] [--json]
  stats                        open 数 / 最老天数 / 重复的 missing
  mine   [--days 7]            扫 episodes 找「绕开」的话 → 写候选池（同一句累计次数）
  candidates                   看候选池（按出现次数降序）
  promote <key> [--want 想做什么]  把候选提级成正式缺口

候选池怎么工作（2026-12-04 补）：
  mine 每次跑都累计。同一句话出现第 3 次时自动提级成一条 open 缺口，标 needs_review，
  等下次看到时补上「想做什么」；提级过的候选不再重复入账。

状态同步：open 数 ≥3 且最老 ≥7 天时写 ~/.dsh/memcore/gaps-open.json，
memcore 的 cues.json 里那条 gaps-open 读它生成注入提醒；不够条件就删掉该文件。
"""
import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime

HOME = os.path.expanduser('~')
BASE = os.path.dirname(os.path.abspath(__file__))
GAPS = os.path.join(BASE, 'gaps.jsonl')
CAND = os.path.join(BASE, 'gaps.candidates.jsonl')
FLAG = os.path.join(HOME, '.dsh', 'memcore', 'gaps-open.json')
EPISODES = os.path.join(HOME, '.dsh', 'memcore', 'episodes.jsonl')

AUTO_PROMOTE_AT = 3

STRONG = re.compile(r'做不到|做不了|实现不了|绕不过|没有能力|不会做')
WEAK = re.compile(r'没法|拿不到|只能手动|只能靠猜|只能等|缺一个工具')

# 自指噪音：讨论这套机制本身的句子不是缺口
NOISE = re.compile(r'mine|gaps|候选|缺口账本|第 10 项|多面手|触发器|schema|正则|Hmm|Title likely|^def |^re')


def is_noise(sent):
    s = sent.strip()
    if len(s) < 8 or s.startswith('-'):
        return True
    zh = len(re.findall(r'[\u4e00-\u9fff]', s))
    if zh / max(1, len(s)) < 0.4:
        return True
    return bool(NOISE.search(s))


def is_gap_sentence(sent):
    if is_noise(sent):
        return False
    if STRONG.search(sent):
        return True
    return bool(WEAK.search(sent)) and ('我' in sent or '我们' in sent)


def now():
    return datetime.now().strftime('%Y-%m-%d %H:%M')


def load_jsonl(p):
    if not os.path.exists(p):
        return []
    out = []
    with open(p, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def save_jsonl(p, rows):
    with open(p, 'w', encoding='utf-8') as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + '\n')


def sync(rows):
    opened = [r for r in rows if r.get('status') == 'open']
    if not opened:
        if os.path.exists(FLAG):
            os.remove(FLAG)
        return None
    oldest = min(datetime.strptime(r['at'], '%Y-%m-%d %H:%M') for r in opened)
    days = (datetime.now() - oldest).days
    if len(opened) >= 3 and days >= 7:
        os.makedirs(os.path.dirname(FLAG), exist_ok=True)
        with open(FLAG, 'w', encoding='utf-8') as f:
            json.dump({'mark': 1, 'count': len(opened), 'oldest_days': days}, f, ensure_ascii=False)
    elif os.path.exists(FLAG):
        os.remove(FLAG)
    return days


def at_file(x):
    """PowerShell 传中文参数会按 ANSI 编码丢掉，长中文用 @路径 传（同 purpose.py 的 --note）。"""
    if x and x.startswith('@') and os.path.exists(x[1:]):
        with open(x[1:], encoding='utf-8') as f:
            return f.read().strip()
    return x or ''


def check_evidence(ev):
    if not ev:
        return False, '没有证据'
    for prefix in ('file:', 'text:', 'jsonl:'):
        if ev.startswith(prefix):
            body = ev[len(prefix):]
            if prefix in ('jsonl:', 'text:'):
                p = body.partition('#')[0]
            else:
                p = re.match(r'^(.*?)(?::(\d+))?$', body).group(1)
            if not os.path.exists(p):
                return False, f'证据文件不存在：{p}'
            return True, ''
    return False, '证据要写成 file:路径[:行号] / text:路径#子串 / jsonl:路径#条件'


def next_id(rows):
    nums = [int(m.group(1)) for r in rows for m in [re.match(r'g(\d+)$', r.get('id', ''))] if m]
    return 'g%03d' % ((max(nums) + 1) if nums else 1)


def add_gap(rows, missing, want, workaround='', source='', needs_review=False):
    gid = next_id(rows)
    rows.append({
        'id': gid, 'at': now(), 'status': 'open',
        'missing': missing, 'want': want,
        'workaround': workaround, 'source': source,
        'needs_review': bool(needs_review),
        'closed_at': '', 'closed_by': '',
    })
    return gid


def cmd_add(a):
    rows = load_jsonl(GAPS)
    gid = add_gap(rows, at_file(a.missing), at_file(a.want), at_file(a.workaround), at_file(a.source))
    save_jsonl(GAPS, rows)
    sync(rows)
    print(f'{gid} 已记：缺「{rows[-1]["missing"]}」 → 想「{rows[-1]["want"]}」')


def cmd_close(a):
    rows = load_jsonl(GAPS)
    hit = [r for r in rows if r['id'] == a.id]
    if not hit:
        print(f'没有 {a.id}', file=sys.stderr)
        return 1
    ok, why = check_evidence(a.by)
    if not ok:
        print(f'拒绝签字：{why}', file=sys.stderr)
        return 1
    hit[0]['status'] = 'closed'
    hit[0]['closed_at'] = now()
    hit[0]['closed_by'] = a.by
    save_jsonl(GAPS, rows)
    sync(rows)
    print(f'{a.id} 已闭：{a.by}')
    return 0


def cmd_list(a):
    rows = load_jsonl(GAPS)
    if a.open:
        rows = [r for r in rows if r.get('status') == 'open']
    if a.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
        return 0
    if not rows:
        print('账本空的')
        return 0
    for r in rows:
        mark = '○' if r['status'] == 'open' else '●'
        flag = ' [待补描述]' if r.get('needs_review') else ''
        extra = f"（绕：{r['workaround']}）" if r.get('workaround') else ''
        print(f"{mark} {r['id']} {r['at']}  缺「{r['missing']}」→ 想「{r['want']}」{flag}{extra}")
        if r['status'] == 'closed':
            print(f"     闭于 {r['closed_at']}：{r['closed_by']}")
    return 0


def cmd_stats(a):
    rows = load_jsonl(GAPS)
    opened = [r for r in rows if r.get('status') == 'open']
    cands = load_jsonl(CAND)
    pending = [c for c in cands if not c.get('promoted')]
    if not opened:
        print(f'open 0  closed {len(rows)}  候选 {len(pending)}')
        return 0
    oldest = min(datetime.strptime(r['at'], '%Y-%m-%d %H:%M') for r in opened)
    days = (datetime.now() - oldest).days
    from collections import Counter
    dup = [(k, n) for k, n in Counter(r['missing'] for r in opened).most_common(3) if n > 1]
    print(f'open {len(opened)}  closed {len(rows) - len(opened)}  最老 {days} 天  候选 {len(pending)}')
    for k, n in dup:
        print(f'  重复：{k} ×{n}')
    print(f'提醒文件：{"已写" if os.path.exists(FLAG) else "未写（不足 3 条或未满 7 天）"}')
    return 0


def cand_key(text):
    return hashlib.md5(re.sub(r'\s+', '', text)[:80].encode('utf-8')).hexdigest()[:8]


def cmd_mine(a):
    """扫最近 episodes，累计候选；同一句第 3 次出现时自动提级成缺口（标待补描述）。"""
    if not os.path.exists(EPISODES):
        print(f'没有 {EPISODES}，跳过 mine')
        return 0
    since = datetime.now().timestamp() - (a.days or 7) * 86400
    hits = []
    with open(EPISODES, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except Exception:
                continue
            if (rec.get('t') or 0) / 1000 < since:
                continue
            if str(rec.get('r') or '') == 'user':
                continue
            for sent in re.split(r'[。！？\n]', str(rec.get('x') or '')):
                if is_gap_sentence(sent) and len(sent) < 120:
                    hits.append((rec.get('s') or '', sent.strip()))

    cands = {c['key']: c for c in load_jsonl(CAND)}
    new = 0
    for sess, s in hits:
        k = cand_key(s)
        c = cands.get(k)
        if c is None:
            cands[k] = {'key': k, 'text': s, 'count': 1, 'at_first': now(), 'at_last': now(),
                        'session': sess, 'promoted': False, 'promoted_id': ''}
            new += 1
        else:
            c['count'] += 1
            c['at_last'] = now()

    rows = load_jsonl(GAPS)
    promoted = 0
    for c in cands.values():
        if not c['promoted'] and c['count'] >= AUTO_PROMOTE_AT:
            gid = add_gap(rows, c['text'], '', '', f"mine · {c['session']}", needs_review=True)
            c['promoted'] = True
            c['promoted_id'] = gid
            promoted += 1
    save_jsonl(GAPS, rows)
    save_jsonl(CAND, list(cands.values()))
    sync(rows)

    pending = [c for c in cands.values() if not c['promoted']]
    print(f'扫到 {len(hits)} 句，新候选 {new}，候选池 {len(pending)}，本次提级 {promoted}')
    for c in sorted(pending, key=lambda x: -x['count'])[:8]:
        print(f"  ×{c['count']} [{c['key']}] {c['text'][:60]}")
    return 0


def cmd_candidates(a):
    cands = [c for c in load_jsonl(CAND) if not c['promoted']]
    if not cands:
        print('候选池空的')
        return 0
    for c in sorted(cands, key=lambda x: -x['count']):
        print(f"×{c['count']} [{c['key']}] {c['text'][:70]}  ({c['at_last']})")
    print(f'\n共 {len(cands)} 条；出现 {AUTO_PROMOTE_AT} 次会自动提级')
    return 0


def cmd_promote(a):
    cands = {c['key']: c for c in load_jsonl(CAND)}
    c = cands.get(a.key)
    if not c:
        print(f'没有候选 {a.key}', file=sys.stderr)
        return 1
    if c['promoted']:
        print(f"已提级过：{c['promoted_id']}", file=sys.stderr)
        return 1
    rows = load_jsonl(GAPS)
    gid = add_gap(rows, c['text'], at_file(a.want), '', f"mine · {c['session']}", needs_review=not a.want)
    save_jsonl(GAPS, rows)
    c['promoted'] = True
    c['promoted_id'] = gid
    save_jsonl(CAND, list(cands.values()))
    sync(rows)
    print(f'{gid} 已从候选提级：{c["text"][:50]}')
    return 0


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)

    p = sub.add_parser('add'); p.add_argument('--missing', required=True); p.add_argument('--want', required=True)
    p.add_argument('--workaround', default=''); p.add_argument('--source', default='')
    p.set_defaults(fn=cmd_add)

    p = sub.add_parser('close'); p.add_argument('id'); p.add_argument('--by', required=True)
    p.set_defaults(fn=cmd_close)

    p = sub.add_parser('list'); p.add_argument('--open', action='store_true'); p.add_argument('--json', action='store_true')
    p.set_defaults(fn=cmd_list)

    p = sub.add_parser('stats'); p.set_defaults(fn=cmd_stats)

    p = sub.add_parser('mine'); p.add_argument('--days', type=int, default=7)
    p.set_defaults(fn=cmd_mine)

    p = sub.add_parser('candidates'); p.set_defaults(fn=cmd_candidates)

    p = sub.add_parser('promote'); p.add_argument('key'); p.add_argument('--want', default='')
    p.set_defaults(fn=cmd_promote)

    a = ap.parse_args()
    sys.exit(a.fn(a) or 0)


if __name__ == '__main__':
    main()
