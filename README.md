# AGI-LOOP 内核与面板包 v0.4.0

一套可拆开读、可自己改的助手运行骨架：七层账本 + 每 5 分钟跑一次的调度器 + 一个看这些账本的本地面板。所有状态都是纯文本文件；面板只读文件，不做隐式修改。

## 包里有什么

| 路径 | 作用 |
|---|---|
| `kernel/` | 完整 loop 源码：调度器 `run.py`、配置 `config.py`、七层模块（brain / ear / eye / mouth / heart / hand / tail）+ AGI-Core |
| `init_loop.py` | 把 `kernel/` 安装成可运行的 `loop/`，生成默认状态与空账本，并把示例 cues 写到 `~/.dsh/memcore/cues.json` |
| `serve.mjs` + `prototype/app.html` | 本地面板与 HTTP 接口（默认 5942） |
| `plugin/` | 可选的 DSH 左侧栏插件 `dsh-agiloop` |
| `rules/` | 四份规则文本：闸门、内核约定、线索、选择器（供模型读，不参与程序解析） |
| `examples/` | 骨架阶段的示例数据与 `cues.example.json`；内容是编的，结构是真的 |
| `使用说明书.md` | 安装、面板、接口、数据文件与排障 |
| `shots/` | 面板截图 |

`kernel/` 里的模块包括：心跳/情绪 `pulse`、`mood`、`brief`、`goal`、`gaps`、`forecast`、`plan`、`purpose`、`think`、`choice`、`sign`、`reflex`、`act`、`learn`、`selfchange`、`rules`、`perceive`（按需看图/屏幕变化）等；**不包含任何个人账本**（`*.jsonl` 实际记录）、个人路径配置、立绘素材或截图。

## 三分钟跑起来

```bash
python init_loop.py --root ~/agi-loop
python ~/agi-loop/loop/run.py --status
python ~/agi-loop/loop/run.py --dry
python ~/agi-loop/loop/run.py --all
```

`--all` 会把九类任务各跑一次：`pulse brief goal-sync forecast-sync plan-check gaps-mine choice act learn`。首次安装没有 episodes 时 `gaps-mine` 会直接跳过；其余任务应当成功（空账本上多为 no-op）。

目录约定：

- `--root` 是账本与数据根，`<root>/loop/` 放运行文件，`<root>/memory/rules.json` 放闸门规则模板；
- `loop/loop.config.json` 可覆盖路径：`base`、`dshHome`、`wikiDir`、`quoteUrl`、`extraDirs`；
- 默认 `dshHome` 是 `~/.dsh`；`PERCEIVE` 等需要 DSH 记忆文件的任务在没有 DSH 时自动跳过。

按周期跑（Windows）：

```powershell
schtasks /Create /TN "AGI-Loop Kernel" /SC MINUTE /MO 5 /F ^
  /TR "python %USERPROFILE%\AGI-Loop\loop\run.py --tick"
```

Linux / macOS：

```cron
*/5 * * * * cd ~/AGI-Loop && python3 loop/run.py --tick
```

## 面板

```bash
node serve.mjs --port 5942
# 打开 http://127.0.0.1:5942/agiloop/
```

环境变量：

| 变量 | 默认 | 用途 |
|---|---|---|
| `AGILOOP_ROOT` | 项目目录 | 面板与素材位置 |
| `AGILOOP_BASE` | 数据根（含 `loop/` 的目录） | 账本目录 |
| `AGILOOP_PORT` | `5942` | 监听端口 |
| `AGILOOP_PY` | DSH 运行时 python；找不到用系统 python | 面板里启动检查脚本 |

只看界面、不起服务：直接双击 `prototype/app.html`。没有后端时数据区显示「读不到」，槽位灯为灰，这是预期行为。

## 七层与插件约定

每层一个目录、若干脚本，脚本头部四行是契约：

```python
# plugin: mood
# layer: heart
# name: 情绪
# dims: joy, closeness, calm, wonder, energy, stress, bored
```

- `plugin` 与文件名对得上；
- `layer` 只能是 `brain` / `ear` / `eye` / `mouth` / `heart` / `hand` / `tail`；
- `loop/modules.json` 决定谁挂在哪层、开不开；`loop/plugins.json` 是登记表（`confirmed` 才参与调度）；
- 子任务由 `run.py` 顶部的 `TASKS` 分派，插件缺位或层关闭时自动跳过。

## 路径与配置

- 内核不写死盘符：`config.py` 的 `BASE` 默认是 `loop/` 的上一级（或环境变量 `LOOP_BASE`）；`DSH_HOME` 默认 `~/.dsh`。
- 个别模块仍会直接用 `Path.home() / ".dsh"`（情绪 flag、记忆读取等）；不用 DSH 时这些文件缺失会按空处理。
- 需要私人扩展目录时改 `loop/loop.config.json` 的 `extraDirs` / `wikiDir`；把本机路径留在自己机器上，不要提交进仓库。
- `perceive` 的图片理解需要 `DEEPSEEK_API_KEY`（环境变量或 `~/.dsh/.credentials.yaml`），不配就只用屏幕变化触发和取帧，不调用模型。

## 规则和数据的边界

- 规则（`rules/*.md`）是文字，给模型或人读，不参与解析。
- 账本（`*.json` / `*.jsonl`）是数据，不能带注释；示例只放在 `examples/`。
- 自我修改模块（`selfchange`）默认在 sandbox 快照内改动并跑检查，失败会退回；它不是系统级权限控制。
- 面板的 HTTP 接口没有鉴权，只应监听 `127.0.0.1`。

## 许可

MIT。改、删、重写都行，不需要署名。
