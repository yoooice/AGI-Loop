# loop 状态契约 v1

2026-12-06 建。实验证能力框架之前的地基：`loop/` 下所有账本、谁写、谁读、状态怎么变。

**改字段、加账本、改 flag 格式，先改这里再改代码。** 这是唯一的地方，不是文档之一。

## 一、账本（loop/ 下的持久数据）

按「谁写」分组。一行只写确信的事实；字段细节以脚本为准，本表只钉归属与状态。

### mood/ —— 情绪状态

| 文件 | 写者 | 读者 | 状态 |
|---|---|---|---|
| `mood/mood.json` | `mood/mood.py`（`save()`）、`pulse/pulse.py`（`bump()` 后调 save） | `mood/mood.py`、`pulse/pulse.py`、`memcore/index.js`（只读 `line`） | 13 维数值 + `tiers` + `line`；`enabled` 决定哪些维参与出闸 |

### goal/ —— 目标

| 文件 | 写者 | 读者 | 状态 |
|---|---|---|---|
| `goal/goals.jsonl` | `goal/goal.py` | `goal/goal.py`、`pulse/pulse.py` | `status`: active / waiting / done / rejected |
| `goal/auto-state.json` | `goal/goal.py`（`--auto` / `--sync`） | `goal/goal.py` | 每日一掷（06:00 日界线）：`day` / `result` / `roll` / `goal` |

### forecast/ —— 押注

| 文件 | 写者 | 读者 | 状态 |
|---|---|---|---|
| `forecast/forecast.jsonl` | `forecast/forecast.py` | `forecast/forecast.py`、`pulse/pulse.py` | `verdict`: open / hit / miss / void；`self_test: true` 的记录不进命中率 |

### gaps/ —— 能力缺口

| 文件 | 写者 | 读者 | 状态 |
|---|---|---|---|
| `gaps/gaps.jsonl` | `gaps/gaps.py` | `gaps/gaps.py`、`pulse/pulse.py`、`goal/goal.py`、`exp/metrics.py`、`wake/brief.py` | `status`: open / closed |
| `gaps/gaps.candidates.jsonl` | `gaps/gaps.py`（`mine`） | `gaps/gaps.py` | 候选池，`count` 到 3 自动提级成 open |

### purpose/ —— 目的向量

| 文件 | 写者 | 读者 | 状态 |
|---|---|---|---|
| `purpose/ideal.json` | 人（手写） | `purpose/purpose.py` | 五维目标值 |
| `purpose/purpose.jsonl` | `purpose/purpose.py` | `purpose/purpose.py` | 每轮推荐记录 |
| `purpose/state.json` | `purpose/purpose.py` | `purpose/purpose.py` | **当前快照，与 purpose.jsonl 末行重复**（待清理，见 §五） |
| `purpose/feedback.jsonl` | `purpose/purpose.py`（`--did`） | `purpose/purpose.py`、`sign/sign.py` | `result`: ok / fail |

### sign/ —— 管家核验

| 文件 | 写者 | 读者 | 状态 |
|---|---|---|---|
| `sign/sign.jsonl` | `sign/sign.py` | `sign/sign.py` | 哈希链账本；`verdict`: pass / fail；`tamper` 记「账本被截短过」的告警；条数记在 `sign/sign.jsonl.count` |

### think/ —— 主动思考

| 文件 | 写者 | 读者 | 状态 |
|---|---|---|---|
| `think/thinking.jsonl` | `think/think.py` | `think/think.py` | `state`: draft / settled；`self`: hold / weak / solid；`human`: kill / hmm / go |

### perceive/ —— 按需图片理解与屏幕变化感知（2026-12-14 建）

| 文件 | 写者 | 读者 | 状态 |
|---|---|---|---|
| `perceive/events.jsonl` | `perceive/perceive.py`（单图/ask_image）；`perceive/screen_watch.py`（经 `perceive.understand` 后追加）；`perceive/video_storyboard.py`（经 `perceive.ask_image` 后追加） | `memcore/index.js` 的 `perceiveLine()`（每轮注入 `source=screen|video` 的最近未读事件，去重状态 `~/.dsh/memcore/perceive.state.json`）；按需 `perceive.py --list` / `--show` | 每个 event：`id` / `at` / `source=image|screen|video` / `kind=image_understand|image_ask|screen_change|video_understand` / `input{path,sha256,bytes,width,height,sent_*}` / `question` / `model` / `summary` / `ocr_text` / `entities[]` / `actions[]` / `notable` / `confidence` / `raw_path`；screen 事件另有 `window{process,title,hwnd,pid}` 与 `change{diff,changed_pct,threshold_*}`；video 事件另有 `video`/`duration`/`shots`/`sheet`/`frames`。原图/截图不存字节，只留路径与 sha256。 |
| `perceive/config.json` | 人（手写） | `perceive/perceive.py` | endpoint / model / max_side / timeout / api_key_env；不含 key。key 读环境变量，再 config，再 `~/.dsh/.credentials.yaml`。 |
| `perceive/screen_config.json` | 人（手写） | `perceive/screen_watch.py` | 采样与触发策略：`interval_sec`（默认 2）/ `all_screens` / `diff_threshold`（1.5）/ `changed_pct_threshold`（3.0）/ `settle_sec`（1.5）/ `global_cooldown_sec`（30）/ `same_window_cooldown_sec`（120）/ `max_events_per_hour`（20）/ `retention_hours`（168）/ `whitelist_processes[]`（空=全部拒绝，`*`=全部允许）/ `deny_title_keywords[]` / `question`。 |
| `perceive/screen_watch.py` | 常驻脚本（计划任务 `DSH Screen Watch`，`--watch`） | — | 低分辨率差分检测（160×90 灰度，不落盘）→ 前台窗口白名单+标题黑名单 → 限频 → 存截图到 `screens/` → 调 `perceive.understand(source=screen, kind=screen_change)` → 追加 `events.jsonl`；日志 `screen.log.jsonl`；状态 `screen_state.json`（`last_trigger_at` / `window_last{key:ts}` / `hour_key` / `hour_count` / `last_event_id`）。 |
| `perceive/screens/*.png` | `perceive/screen_watch.py` | 人 / 账本路径引用 | 触发时的屏幕截图；超过 `retention_hours`（默认 7 天）自动清理。 |

### pulse/ —— 链路事件与游标

| 文件 | 写者 | 读者 | 状态 |
|---|---|---|---|
| `pulse/events.jsonl` | `pulse/pulse.py` | `pulse/pulse.py`（复盘） | `kind`: contact / reject / praise / voice_wake / away / back / gap_stale / goal_due / forecast_overdue / ledger_hit / ledger_miss |
| `pulse/cursor.json` | `pulse/pulse.py` | `pulse/pulse.py` | 游标：`msg_t` / `wake_at` / `was_away` / `fired`；`feedback_at` **只在样本 ≥3 时才写**（2026-12-06 核过，现在真实样本 0 条，所以文件里还没有这个键） |

### plan/、daily、metrics —— 计划与度量

| 文件 | 写者 | 读者 | 状态 |
|---|---|---|---|
| `plan/deadlines.json` | `plan/plan.py`（`--sync`） | `plan/plan.py`、`exp/metrics.py`、`wake/brief.py` | `items[].status`: pending / done / overdue |
| `daily.jsonl` | `daily.py`（自检） | `exp/metrics.py`、`purpose/purpose.py` | `checkBy` 到期、`status` 结算 |
| `exp/metrics.jsonl` | `exp/metrics.py` | `exp/metrics.py` | 每天一条采样 |

### reflex/ —— 冻结层（资产不是账）

| 文件 | 说明 |
|---|---|
| `reflex/frozen/<name>.json` | 冻结层元数据：`kind` / `version` / `confidence` / `samples` |
| `reflex/frozen/<name>.npz` 或 `.py` | 载荷：网络权重或 `act(obs)` 规则函数 |
| `reflex/frozen/_history/` | 被替换下来的旧版本，只增不删 |

## 二、写读规则

1. **一个账本只有一个写者。** `pulse` 能改 `mood.json`，因为它调用 `mood` 的 `save()`，不是自己拼 JSON。
2. **追加式账本不改历史。** `goals` / `forecast` / `thinking` / `sign` 的状态变更一律追加新记录，同 id 后者覆盖前者。
3. **跨模块通信只走 flag 文件**（第三节），不直接读别人的账本。这是为了让「谁在读我」可枚举。
4. **`self_test: true` 的记录不参与任何命中率计算。** 测试污染过一次命中率，现在是硬约束。

## 三、flag 文件（跨模块协议，放在 `~/.dsh/memcore/`）

| flag | 写者 | 读者 | 作用 |
|---|---|---|---|
| `mood-flag.json` | `mood/mood.py`（`fire()`） | `memcore/index.js`（`maybeWakeFromMood`） | 情绪越阈 → 起一轮（不在电脑前直发 QQ） |
| `goal-flag.json` | `goal/goal.py`（`--sync`） | `memcore/index.js`（`maybeWakeFromGoal`） | 目标到期 → 起一轮 |
| `forecast-flag.json` | `forecast/forecast.py`（`sync`） | `memcore/index.js`（`buildCues` 的 `forecast` cue） | 过期押注进注入 |
| `forecast-open` / `mood` / `goal` cue | 见 `memcore/cues.json` | — | 全是 `kind: threshold`，读上面的 flag |
| `goal-wake.state.json` / `mood-wake.state.json` | `memcore/index.js` | `memcore/index.js` | 防重复推：`lastAt` / `lastMark` |
| `wake-brief.md` | `wake/brief.py`（计划任务每 10 分钟） | `memcore/index.js`（`wakeBrief()`） | 回来定场三行 |

**flag 文件的约定**：有内容才存在，没内容就删掉；带 `mark` 时间戳用于去重。

## 四、目录约定

```
loop/
  run.py                      唯一入口（计划任务 DSH Loop 每 5 分钟调 --tick）
  run.state.json              每项上次跑的时间与结果（run.py 自己写）
  run.log.jsonl               每项每次跑的记录（ok/fail/ms/tail）
  <module>/<module>.py        模块主体，CLI 入口
  <module>/<module>.jsonl     该模块的账本（追加式）
  <module>/<module>.json      该模块的单份状态（覆盖式）
  pulse/                      唯一跨模块的编排器
  perceive/                   按需图片理解（loop/perceive/perceive.py，事件账本 events.jsonl）+ 屏幕变化感知（screen_watch.py，计划任务 DSH Screen Watch）
  reflex/                     冻结层，与账本分开
```

**调度表在 `run.py` 的 `TASKS` 里**，不在计划任务里。计划任务只有一个，跑 `run.py --tick`；每项该不该跑由 `run.state.json` 里的上次时间与各自间隔决定。加一个周期任务只改 `TASKS`，不动 Windows 任务计划。

安装、卸载、自检走 `loop/setup.py`（`install` / `uninstall` / `check`），细节见 `loop/INSTALL.md`。卸载只删计划任务，账本一律不动。

| 任务 | 间隔 | 做什么 |
|---|---|---|
| `pulse` | 5 分钟 | 感知 → 事件 → 情绪 → 起念 → 出闸；顺带每天采一次 metrics |
| `brief` | 10 分钟 | 回来定场三行 |
| `goal-sync` | 30 分钟 | 概率自动生成候选目标（每天一次掷骰，默认 30%）→ 目标到期 → `goal-flag.json` |
| `forecast-sync` | 60 分钟 | 押注过期 → `forecast-flag.json` |
| `plan-check` | 60 分钟 | 期限检查，改 `deadlines.json` 的 done |

`mood/sync.py` 已退役：mood 的推进合并进 `pulse`（每轮 advance），不再单跑，避免两条任务各推一次衰减。

## 五、已清理与已定分工（2026-12-06）

1. ✅ `purpose/state.json` 与 `purpose/purpose.jsonl` 末行字段完全相同（8 个键一一对应）、全仓无任何读取方。已停写（`purpose.py` 里那段 `json.dump` 删掉），文件改名 `state.json.bak`。
2. ✅ `exp/metrics.jsonl` 原来只有 1 条——`metrics.py` 从来没有计划任务（全机只有 DSH Pulse 在跑）。已把每日采样挂进 `pulse.py` 的 `sample_metrics()`（按 `day` 判重，一天一次），实测从 1 条变 2 条。
3. **不合并，分工在**：`daily.jsonl` 的 `checkBy` 是「我要记得做某件事」的期限（22:00 自检里自己盯，过了就完），`forecast/` 是「押它会/不会发生」的判期（到点用探针判真假）。前者是提醒，后者是校准，两套时间戳各归各。
4. **不合并，粒度不同在**：`purpose/ideal.json` 的五维是「该多做什么」的**频次目标**（如 7 天逛一次 B 站），`pulse` 的 `gap_stale` 是「某个缺口开太久没人动」。一个是节奏，一个是堆积，不能用一个阈值管。

## 六、已知缺口

1. 没有统一入口：`pulse` / `mood/sync.py` / `goal --sync` / `plan --sync` 是四条独立计划任务，跑的顺序靠时间差。
2. `memcore/index.js` 里读 `loop/` 下文件的路径是硬编码（`MOOD_FILE` / `GOAL_FLAG` 等五个常量），换目录要改代码。
3. 没有任何模块检查「我写的字段是不是契约里的」——加字段不报错，只有读的时候才炸。
