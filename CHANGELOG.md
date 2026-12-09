# 更新记录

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

