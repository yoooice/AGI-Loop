# 安装与卸载

这套东西只有一个入口、一条计划任务。

## 依赖

只依赖 DSH 运行时自带的 Python：

```
%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe
```

没有虚拟环境、没有 pip 包、没有 npm 依赖。memcore 那侧另算（它是 DSH 插件）。

## 安装

```powershell
& "$env:USERPROFILE\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe" loop\setup.py install
```

做的事：

1. 建计划任务 `DSH Loop`，每 5 分钟跑一次 `pythonw.exe loop\run.py --tick`
2. 如果存在旧的三条（`DSH Pulse` / `DSH Mood Sync` / `DSH Wake Brief`），把它们停用

重复跑不会建出第二条，也不报错。

## 自检

```powershell
python loop\setup.py check     # 任务在不在、上次跑得怎么样
python loop\run.py --status    # 每一项分别什么时候跑过
python loop\run.py --all       # 立刻全跑一遍（不看间隔）
```

`check` 会打印任务状态、每项上次运行、以及最近三条日志。

## 卸载

```powershell
python loop\setup.py uninstall
```

只删计划任务，**不删账本**。账本留在 `loop\<模块>\` 下，重装后接着用。

要彻底清干净，手工删 `loop\` 整个目录。`%USERPROFILE%\.dsh\memcore\` 下残留的 `*-flag.json` 没人读，无害。

## 加一个周期任务

只改一处：`loop\run.py` 的 `TASKS`，加一行 `(名字, 脚本相对路径, 参数, 间隔分钟)`。不要动 Windows 任务计划。

改完顺手在 `loop\CONTRACT.md` 的调度表里补一行。

## 出问题先看哪

| 现象 | 先看 |
|---|---|
| 不知道任务跑没跑 | `loop\run.log.jsonl` 最后几行；`tick` 那条说明跑了但当期没活干 |
| 某项一直没跑 | `loop\run.state.json` 里那项的 `last` 是不是在涨 |
| 某项跑失败 | `run.log.jsonl` 里 `ok: false` 那条的 `err` 字段 |
| 情绪不推 | `%USERPROFILE%\.dsh\memcore\mood-flag.json` 有没有；`wake.log.jsonl` 的 `kind: mood-qq` |
| 押注提醒不来 | `%USERPROFILE%\.dsh\memcore\forecast-flag.json`；`forecast.py list --open` |
