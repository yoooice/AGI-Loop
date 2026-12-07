# AGI-LOOP

把 AI 助手拆成七个可插拔的层（目标、听觉、视觉、表达、情绪、执行、反射），用一个每 5 分钟跑一次的节拍器驱动，再用一页面板把每一层正在发生什么摊开给你看。

不是「让 AI 有感情」的玩具。它做的事只有三件：记账、按周期干活、越线时报一声。所有状态都是纯文本，人能直接读、直接改。

![主页](shots/home.png)

> 完整手册见 [使用说明书.md](使用说明书.md)：七层职责、装配、调度、HTTP 接口、插件开发、排障。

---

## 一、它由三部分组成

| 部分 | 位置 | 作用 |
|---|---|---|
| **内核** | `loop/`（数据根下的 `loop/`） | 七层任务的实现与账本。`run.py` 是唯一入口，按各自周期分派 |
| **面板** | `prototype/app.html` + `serve.mjs` | 两页界面（主页、装配），读内核的落盘文件，也能改装配状态 |
| **DSH 插件** | `plugin/` | 把面板挂进 DSH 左侧栏一级入口，并保证本地面板服务活着 |

三者可以分开用：只看界面不需要内核；只用内核不需要界面；装进 DSH 才需要插件。

## 二、界面

### 主页

只回答一个问题：**现在什么情况**。中央是立绘，右上是时钟，页签只有「主页 / 装配」。

### 装配页

左栏是 AGI-Core 总开关和七个插槽，右栏是选中插槽的插件与数据。

![装配](shots/assemble.png)

**灯的含义**

| 颜色 | 含义 |
|---|---|
| 绿 | 这一层装了至少一个插件 |
| 红 | 空槽 |
| 黄 | 扫到了疑似插件，还没确认（点插件卡右上「确认」才进链路） |
| 灰 | 离线预览：没连上内核（`file://` 直接打开时就是这样） |

**加插件**：点插槽 → 右栏出现插件链 → 点末尾的 `+` → 只有一个候选就直接装，多个就列出来让你选。装好的插件卡点「断开」可以卸。

**AGI-Core 开关**有两种模式：

- **开**：七层联动。`modules.json` 里 `on=false` 的层，它名下的任务会被跳过。
- **关**：各层独立跑，不按装配图过滤（插槽在界面上置灰锁定，内核照常各自执行）。

## 三、三种用法

### 1. 只看界面（不需要任何依赖）

双击 `prototype/app.html`，或把 `dist/agiloop-web/index.html` 发给别人。这种模式下数据区显示「读不到」，槽位灯是灰的——它不会假装连着内核。

### 2. 本地接内核

```bash
node serve.mjs --port 5942
# 打开 http://127.0.0.1:5942/agiloop/
```

`serve.mjs` 会读数据根下的 `loop/`，提供实时值与装配开关。

环境变量（都有默认值）：

| 变量 | 默认 | 说明 |
|---|---|---|
| `AGILOOP_ROOT` | 项目目录 | 面板与素材所在目录 |
| `AGILOOP_BASE` | 数据根 | 内核账本所在目录（`loop/` 的父目录） |
| `AGILOOP_PORT` | `5942` | 监听端口 |
| `AGILOOP_PY` | DSH 运行时里的 python | 跑 `dashboard/build_app.py --check` 用 |

### 3. 装进 DSH（左侧栏入口）

1. 把 `plugin/` 整个目录拷进 DSH profile：

   ```bat
   xcopy /e /i plugin "%USERPROFILE%\.dsh\profiles\desktop\node_modules\dsh-agiloop"
   ```

   或者直接跑 `plugin\deploy.cmd`（它把四个文件拷到同名目录）。

2. 确认 profile 的 `package.json` 里 `dsh.profile.bundles` 含 `dsh-agiloop`。

3. 让配置生效：改一下 `%USERPROFILE%\.dsh\profiles\desktop\cordis.patch.yml` 的内容（例如追加一行注释），DSH 会在几秒内重载；浏览器半（左侧栏那一条）需要刷新页面，必要时重启客户端。

装好后左侧栏出现「AGI-LOOP」，点开就是面板；宿主半会自动确保 5942 端口的面板服务在跑，没跑就拉起来。

## 四、内核怎么跑

仓库自带一个可以直接跑的最小内核骨架：`loop/run.py`（分派）+ `loop/modules.json`（装配状态）+ `loop/plugins.json`（登记表）+ 一个示例插件 `loop/pulse/ping.py`。装上就有一条从调度到面板的完整链路，其余任务按第五节的写法往 `loop/<层>/` 里加。

```bash
python loop/run.py --dry      # 看这一轮会跑什么
python loop/run.py --all      # 立刻跑一遍
python loop/run.py --status   # 每个任务上次跑的时间
```

调度靠系统计划任务（Windows）或 cron：每 5 分钟执行一次 `python loop/run.py --tick`，它按各自周期决定这一轮跑哪些任务。

| 任务 | 周期 | 所属层 | 做什么 |
|---|---|---|---|
| `pulse` | 5 分钟 | heart | 读新事件 → 改情绪数值 → 越阈写 flag |
| `brief` | 10 分钟 | ear | 写一份「你不在时发生了什么」 |
| `goal-sync` | 30 分钟 | brain | 把到期目标转成提醒 |
| `forecast-sync` | 60 分钟 | eye | 把过期押注转成提醒 |
| `plan-check` | 60 分钟 | hand | 报逾期计划 |
| `gaps-mine` | 7 天 | brain | 从最近的记录里挖「做不到的事」候选 |

上表是这类系统的典型任务，**不是仓库自带的**；自带的只有 `ping`。自己加任务，就是往 `run.py` 的 `TASKS` 表里加一行。

`--dry` 输出 `{"would_run": [...], "off": [...]}`：`off` 是被 AGI-Core 关掉的层、或没登记进 `plugins.json` 的任务。

## 五、插件怎么写

面板不认「装在哪个目录」，只认**声明**。一个内核脚本要在面板里成为可装插件，在文件头加四行注释：

```python
#!/usr/bin/env python3
# plugin: mood
# layer: heart
# name: 情绪
# dims: bored,curious,worry,happy,affection
```

| 字段 | 必填 | 说明 |
|---|---|---|
| `plugin` | 是 | 插件 id，唯一 |
| `layer` | 是 | 归到哪一层：`brain` / `ear` / `eye` / `mouth` / `heart` / `hand` / `tail` |
| `name` | 否 | 面板显示名，缺省用文件名 |
| `dims` | 否 | 这个插件产出哪些数值维度，情绪层按它渲染 |

其它约定：

- 有 `package.json` 的插件也可以写 `agiloop.layer` 字段，效果一样。
- 三样都没有的脚本会被「推断」归层，面板显示**黄灯 + 待确认**；点确认才写进登记表。
- 未登记的插件只算「可用」，不参与调度。扫描到不等于接上。
- 登记表是数据根下的 `loop/plugins.json`，长这样：

```json
{ "heart": { "pulse": { "ok": "header", "confirmed": true } } }
```

`run.py` 只跑「登记表里 `confirmed: true` 且层已装配」的插件任务。

## 六、HTTP 接口

面板用的就是这些，也可以自己接：

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/agiloop/` | 面板页面 |
| GET | `/agiloop/assets/<file>` | 立绘素材 |
| GET | `/api/agiloop/state` | 七层实时快照（`build_app.py --check`，15 秒缓存） |
| GET | `/api/agiloop/modules` | `modules.json` 原样 |
| GET | `/api/agiloop/slots` | 七个槽位 + 插件列表 + 待确认项 |
| GET | `/api/agiloop/plugins?layer=` | 某层可装插件（只给已确认的） |
| POST | `/api/agiloop/confirm` | `{layer, plugin}` 确认一个推断出来的插件 |
| POST | `/api/agiloop/install` | `{layer, plugin}` 装 |
| POST | `/api/agiloop/unplug` | `{layer, plugin}` 卸 |
| POST | `/api/agiloop/toggle` | `{id, on}` 开关某一层或 AGI-Core |
| GET | `/api/agiloop/layer?id=` | 某一层的面板数据（按层定制） |
| GET | `/api/agiloop/heart` | 情绪层：按插件 `dims` 分组的实时值 |
| GET | `/api/agiloop/mood` | `mood.json` 全量（13 维） |
| GET | `/api/agiloop/slot?id=` | 某一层的记录流 + 近 7 天趋势 |

## 七、目录

```text
agi-loop/
├── loop/                 内核骨架（可放到独立数据根，用 AGILOOP_BASE 指）
│   ├── run.py            唯一入口：--tick / --all / --dry / --status
│   ├── modules.json      装配状态（面板写，内核读）
│   ├── plugins.json      插件登记表（confirmed 过才进调度）
│   ├── pulse/
│   │   └── ping.py       最小示例插件：往 pulse/events.jsonl 写一行
│   └── （你按层新建 brain/ ear/ eye/ … 目录放自己的插件）
├── prototype/
│   ├── app.html          面板（单文件，零依赖）
│   ├── assets/           立绘与素材
│   └── shots/            截图
├── serve.mjs             本地面板服务
├── plugin/               DSH 插件（宿主半 index.js + 浏览器半 client.js）
├── pack_web.mjs          打分享包（剔除立绘）
├── verify_web.mjs        分享包脱敏与完整性检查
├── dist/agiloop-web/     分享包产物
└── 使用说明书.md          操作手册（界面、接口、排障）
```

`loop/` 是骨架不是成品：`run.py` 的分派表里只有 `ping` 一条，其余任务按第五节的写法自己加。真实跑起来的例子见 `使用说明书.md` 的「跑内核」。

## 八、分享版

```bash
node pack_web.mjs     # 生成 dist/agiloop-web/（index.html + README.txt，约 72 KB）
node verify_web.mjs   # 脱敏与完整性检查，全过 exit 0
```

分享包会剔除 `assets/hero-*.png`，页面探测不到立绘就自动切到线条背景 + `HERO SLOT` 预留位；不接后端时槽位灯变灰、数据区写「读不到」。包里没有任何本机路径、端口、会话 id。

## 九、排障

| 现象 | 原因 / 处理 |
|---|---|
| 打开是线条背景、没有立绘 | `assets/hero-*.png` 不在。放回去即可 |
| 数据区全部「读不到」 | 用 `file://` 打开了。起 `node serve.mjs` 再用 `http://127.0.0.1:5942/agiloop/` |
| 插槽灯灰 | 同上，离线预览模式 |
| `+` 搜不到插件 | 脚本头没写 `# plugin:` / `# layer:`，或写了但没确认（黄灯） |
| 装了插件但内核不跑 | `loop/plugins.json` 里没登记，或这一层 `on=false`，或 AGI-Core 关着而任务属于被关的层 |
| 端口被占 | `node serve.mjs --port 5950`，并用 `AGILOOP_PORT` 告诉插件 |
| 日志里中文是乱码 | 子进程按 GBK 输出。设 `PYTHONIOENCODING=utf-8`、`PYTHONUTF8=1` |
| 改了插件没生效 | 插件装的是拷贝：跑一次 `plugin\deploy.cmd`，再刷新页面 |
| DSH 里看不到左侧栏入口 | profile 的 `bundles` 没加 `dsh-agiloop`，或没重载 `cordis.patch.yml` |

## 十、边界

- **规则和裁判是同一个人写的**。它能保证「查得到」，不保证「判得对」。
- **大部分账本靠手填**。能从对话里自动抽的只有事件（联系、否定、表扬、唤醒），抽不出「愿望」。
- **只在 Windows 上验证过**（计划任务 + DSH 宿主）。cron 那条路是照文档写的，没实测。
- **分享版没有后端**，是纯静态界面；要实时数据必须在本机起 `serve.mjs`。

## License

MIT
