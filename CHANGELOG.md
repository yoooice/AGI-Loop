# 更新记录

## v0.4.0 — 2026-12-14

把面板源码与完整 loop 模块合到一个可分享仓库。

- 新增：`kernel/` 升级为完整七层模块（pulse、mood、brief、goal、gaps、forecast、plan、purpose、think、choice、sign、reflex、act、learn、selfchange、rules、perceive 等），不再只是 ping 示例
- 新增：`init_loop.py` 递归复制完整内核，生成空账本、默认情绪状态与 `memory/rules.json` 闸门模板；cues 示例仍写到 `--memcore`（默认 `~/.dsh/memcore`）
- 新增：面板模块化入口对齐：`serve.mjs`、`prototype/app.html`、`plugin/` 更新到与完整内核配套的版本；`plugin/package.json` 版本 0.4.0
- 路径可移植：内核默认数据根改为 `loop/` 的上一级，清理了个人盘符与个人目录硬编码；个性化路径走 `loop/loop.config.json`
- 边界：不包含任何个人账本、个人路径配置、API key、立绘素材或截图；`kernel/` 只含代码、配置与说明
- 校验：`python init_loop.py --root <临时目录> --memcore <临时目录>` → `run.py --status/--dry/--all` 全过（退出码 0）

## v0.3.0 — 2026-12-10

把「规则」和「我们的数据」分开：规则进包，数据只给假样例。

- 新增 `rules/` 四份：`gates.md`（三档自主权）、`loop-kernel.md`（七层与账本格式）、`cues.md`（四类注入线索）、`choice.md`（动作表与打分）
- 新增 `examples/` 五份假数据，结构真实、内容是编的
- 新增 `init_loop.py`：复制内核、生成空账本、写入 `cues.json`
- 内核示例从 `loop/` 移到 `kernel/`，首次运行由 `init_loop.py` 生成 `loop/`
- README 首段说明 `<!-- SHARE-OFF -->` 标记：带标记的段落是自用参数，默认关闭，启用与否由读的人判断
- 校验：`init_loop.py` → `run.py --status` → `run.py --tick` 退出码均 0，`loop/pulse/events.jsonl` 落一行
## v0.2.0 — 2026-12-07

补上内核骨架，让「拷下来能跑」成立。

- 新增 `loop/run.py`：按周期分派插件，支持 `--tick` / `--all` / `--dry` / `--status`
- 新增 `loop/modules.json`（七层 + AGI-Core 装配状态）与 `loop/plugins.json`（插件登记表）
- 新增示例插件 `loop/pulse/ping.py`：一条从调度到面板都能验证的最小链路
- 调度规则：插件须在 `plugins.json` 里 `confirmed`；AGI-Core 打开时还要求所属层 `on=true`
- 文档：README 与使用说明书补「跑内核」章节、任务表与加任务的写法

## v0.1.0 — 2026-12-07

首个公开版本（先行插件包）。

- DSH 插件：左侧栏一级入口「AGI-LOOP」，主面板内嵌本地面板服务
- 面板：主页与装配页；装配页有 AGI-Core 总开关、七个插槽、插件链、按层定制的数据区
- 服务：`serve.mjs` 内嵌七层快照、装配读写、插件发现与登记、按层记录流
- 插件约定：脚本头 `# plugin:` / `# layer:` / `# name:` / `# dims:`，推断归层需人工确认
- 分享版：`pack_web.mjs` 剔除立绘，`verify_web.mjs` 做脱敏与完整性检查
