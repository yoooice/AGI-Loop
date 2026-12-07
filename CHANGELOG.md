# 更新记录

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
