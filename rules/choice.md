# 自由行动选择器（choice）

情绪是状态，选动作是把状态变成行动的那一步。这个插件只做一件事：**每轮从动作表里挑一个，并写下为什么。**

## 动作表 `choice/actions.json`

```json
[
  {"id": "fill-gap", "name": "补漏", "mode": "make",
   "mood": {"worry": 1.2, "curious": 0.8},
   "debt": {"gaps": 0.5, "forecast": 0.3},
   "cost": 0.2}
]
```

| 字段 | 含义 |
|---|---|
| `id` | 唯一，命令行 `--id` 用的就是它 |
| `name` | 面板上显示的名字 |
| `mode` | `make`（创造）/ `consume`（消耗）/ `rest`（休息） |
| `mood` | 这一动作被哪些情绪驱动，权重可正可负 |
| `debt` | 哪些欠账会抬高它（`gaps` / `forecast` / `spread` / `sign`） |
| `cost` | 固定减分，代表「做这件事本身的成本」 |

## 打分

```
score = Σ(mood 里的每个维度 × 当前值 ÷ 100) + Σ(debt 里的每项 × 欠账条数) − cost
```

取最高的那个。并列时按 `mode` 优先级：`make` > `consume` > `rest`。

<!-- SHARE-OFF -->
我们给欠账的权重是 gaps 0.5、forecast 0.3、spread 0.4、sign 0.1；`rest` 的 cost 给到 0.8，是为了让它别在一整天的开头就选休息。这几组数改了四五轮，只对这台机器成立。
<!-- /SHARE-OFF -->

## 输出

`tick` 写两份东西：

- `loop/choice/choice.json`：`{at, pick, score, why, all: [...]}`，全量候选分数留着，方便事后看「为什么没选那个」；
- `~/.dsh/memcore/choice-line.json`：`{"line": "⚠️ 自由行动：这轮偏向「补漏」，分数 1.48（wonder=52、spread=1）"}`，给开场注入用。

## 三条约束

1. `pick --id <动作>` 是人的否决权，写进去之后下一轮 tick 必须尊重它，不许立刻改选。
2. `why` 必须能指回具体的数字或账本条目；写「感觉该做了」不算。
3. 动作表可以随时加，但 `id` 一旦用过就不再改语义——历史记录靠它对齐。
