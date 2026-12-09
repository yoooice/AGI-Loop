# 七层与账本

## 七层

| 层 | id | 它管什么 | 写什么账本 |
|---|---|---|---|
| 记忆 | `brain` | 目标、落差、思考、目的向量、这一轮选什么 | `goal/goals.json`、`goal/thinking.jsonl`、`gaps/gaps-open.json`、`purpose/*.json`、`choice/choice.json` |
| 听觉 | `ear` | 听到什么、谁在说 | `pulse/events.jsonl`、`wakes.jsonl` |
| 视觉 | `eye` | 屏幕上看得到什么、押注结算 | `forecast/forecast.jsonl`、`forecast-flag.json` |
| 表达 | `mouth` | 输出、自述、签字 | `sign/*.jsonl` |
| 情绪 | `heart` | 八维状态量 | `mood/mood.json` |
| 执行 | `hand` | 排期、deadline | `schedule/*.json` |
| 拓展 | `tail` | 冻结的动作、反射 | `reflex/frozen/` |

三件事分开：**层**是分类，**插件**是脚本，**账本**是文件。面板只读账本和 `modules.json`，不读脚本。

## 插件头

每个 `loop/<layer>/<name>.py` 前四行：

```python
# plugin: <name>     与文件名一致
# layer:  <layer>    七选一
# name:   <中文名>   面板显示用
# dims:   a, b, c    可选；往面板写哪些维度
```

`dims` 里的名字会被面板拿去对账本里的键；对不上就显示「非数值」。维度可以带方向，写成 `愉悦+ 生气-` 表示双极轴，正端在前。

<!-- SHARE-OFF -->
我们自用的情绪八维是：愉悦（生气）、亲近（疏远）、安心（担心）、惊奇（平淡）四条双极，精力、压力、无聊三条单极，加一个 `beat`（探针心跳，不参与显示）。这是调出来的，不是标准答案。
<!-- /SHARE-OFF -->

## 账本格式

- `*.json` 是单个对象，读的时候整份读、整份写；写之前先写 `*.tmp` 再替换。
- `*.jsonl` 是追加日志，一行一条，不回头改；要改就追加一条 `{"type":"rewrite", ...}`。
- 所有时间用 ISO 8601 带时区，例如 `2026-12-10T00:30:00+08:00`。
- 账本坏了不许静默修：解析失败就留一份 `<name>.bad-<时间戳>` 再重建，并写一行到 `loop/incident.log`。

## `modules.json` 与 `plugins.json`

`modules.json` 管「哪一层的哪些任务跑不跑」：

```json
{
  "updated": "2026-12-10T00:30:00.000Z",
  "modules": {
    "heart": {"name": "情绪", "on": true,  "tasks": ["ping"]},
    "brain": {"name": "记忆", "on": false, "tasks": ["goal-sync"]}
  }
}
```

- `on` 是这一层的总开关；关掉后该层任务不跑。
- `tasks` 里的名字必须是 `run.py` 的 `TASKS` 里登记过的，否则该任务被记成 `unknown`，不崩。
- 改这里不需要改 `run.py`；只有新增一个**任务类型**时，才要往 `TASKS` 里加一行。

`plugins.json` 管「每个插件叫什么、属于哪层、脚本在哪」：

```json
{"plugins": [
  {"id": "ping", "layer": "heart", "name": "心跳探针",
   "entry": "loop/pulse/ping.py", "source": "header", "confirmed": true}
]}
```

`confirmed:false` 表示这条是按文件名/头部推断出来的，面板上黄灯；确认后写回 `true`。插件之间不许互相 import，只通过账本交换。

