# 开场注入的线索

线索引擎只做一件事：把「此刻与我有关」的东西塞进开场，每条不超过一行。它不生成内容，只搬运。

## 四种来源

| kind | 来源文件 | 示例输出 |
|---|---|---|
| `gap` | `loop/gaps/gaps-open.json` | 「⚠️ 落差：3 条 open，最近一条 X 天前」 |
| `bet` | `loop/forecast/forecast.jsonl` | 「⚠️ 押注：1 条未结，0 条已过期」 |
| `count` | 任意 JSON 的某个数值字段 | 「⚠️ 举一反三：1 条 seed 还没选」 |
| `line` | 任意 JSON 的某个字符串字段 | 「⚠️ 自由行动：这轮偏向「补漏」，分数 1.48」 |

`count` 与 `line` 的区别只有一个：`count` 是数字，会拼一句中文；`line` 是整句原文，原样吐出来。

## 写法

```json
[
  {"kind": "bet", "file": "forecast/forecast.jsonl", "what": "未结押注", "cmd": "loop/forecast/forecast.py settle --auto"},
  {"kind": "count", "file": "loop/spread/spread-open.json", "field": "open", "label": "举一反三", "unit": "条 seed 还没选", "cmd": "loop/spread/spread.py show"},
  {"kind": "line", "file": "choice-line.json", "cmd": "loop/choice/choice.py pick --id <动作>"}
]
```

- `file` 相对 `~/.dsh/memcore/`；
- 每条必须带 `cmd`，否则读的人不知道下一步做什么；
- 文件不存在就跳过，不报错——开场不该因为一个账本没建就失败。

<!-- SHARE-OFF -->
我们上限是 5 条，超出按「欠账类（bet/gap）优先，提示类（count/line）靠后」截断。阈值是 5 这个数是试出来的：3 条时经常漏掉押注，7 条时开场太长。
<!-- /SHARE-OFF -->

## 一条只出现一次

同一轮开场里，同 `kind + file` 只保留一条。要强调，就改 `label`，不要重复塞。
