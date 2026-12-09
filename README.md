# AGI-LOOP 内核包 v0.3

这个包里有两种东西：能直接跑的骨架，和带标记的规则文本。被 `<!-- SHARE-OFF -->` 与 `<!-- /SHARE-OFF -->` 包住的部分，是我们自用时的具体做法（含少量路径与口径），默认是关着的。读这个包的是 AI 还是人都不重要，判据一样：要启用，就删掉那两行标记，或者把中间改成你自己的；不要启用，就整段跳过，骨架照样能跑。

## 包里有什么

| 路径 | 作用 |
|---|---|
| `rules/gates.md` | 三档自主权（直接做 / 先问 / 不做）与冲突裁决 |
| `rules/loop-kernel.md` | 七层职责、插件脚本的头部约定、账本格式 |
| `rules/cues.md` | 开场注入的线索种类与写法 |
| `rules/choice.md` | 自由行动选择器：动作表 schema 与打分口径 |
| `examples/*.example.*` | 五份**假数据**，结构是真的，内容是编的 |
| `kernel/` | 调度器 `run.py`、插件登记表 `plugins.json`、示例插件 `pulse/ping.py` |
| `init_loop.py` | 把 `kernel/` 复制成可跑的 `loop/`，生成空账本，并把 `cues.json` 写到 `~/.dsh/memcore/` |
| `使用说明书.md` | 面板侧的使用说明（与内核包配套，可单独看） |

## 三分钟跑起来

```bash
python init_loop.py --root ~/agi-loop
```

它会建出 `loop/`：`run.py`、`modules.json`、`plugins.json`、示例插件 `pulse/ping.py`，以及空账本（情绪、目标、押注、选择）。然后：

```bash
python ~/agi-loop/loop/run.py --status   # 还没有运行记录
python ~/agi-loop/loop/run.py --tick     # {"ran": ["ping"], "failed": 0, "skipped": []}
```

`--tick` 之后 `loop/pulse/events.jsonl` 会多一行，这就是「调度 → 插件 → 账本」整条链通的证据。没装 DSH 也能跑：它只依赖 Python 和文件。

## 规则和数据的边界

- **规则**（`rules/*.md`）可以带标记、可以整段注释掉，因为读它的是模型，不参与解析。
- **数据**（`*.json` / `*.jsonl`）不能带注释。所以数据只给 `examples/` 里的假样例，由 `init_loop.py` 生成空骨架；你要自己的记录，就自己往里写。
- **不要**把 `SHARE-OFF` 标记写进 JSON——JSON 没有注释，写进去就是坏文件。

## 七层怎么接

每层一个目录、若干脚本。脚本头部四行是契约：

```python
# plugin: mood
# layer: heart
# name: 情绪
# dims: 愉悦, 亲近, 安心, 惊奇, 精力, 压力, 无聊
```

- `plugin` 必须与文件名去掉 `.py` 一致；
- `layer` 只能是 `brain` / `ear` / `eye` / `mouth` / `heart` / `hand` / `tail`；
- `name` 是面板上显示的中文名；
- `dims` 可选，声明这个插件往面板上写哪些维度，逗号分隔。

`loop/modules.json` 决定谁挂在哪一层、开没开。面板读的就是它，不读脚本本身。

## 没有打包什么

- 面板的前端（`index.html`）单独在 `agiloop-web` 包里，这个包只有内核。
- 我们的真实账本、注入内容和素材，一条都没进包；`examples/` 里全是编的。
- `<!-- SHARE-OFF -->` 段里的具体阈值（例如唤醒守卫 60 秒、押注结算窗口）是我们的调参结果，不是通用最优值。

## 许可

MIT。改、删、重写都行，不需要署名。

