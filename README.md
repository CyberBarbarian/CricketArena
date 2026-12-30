# CricketArena · 四人 EDH AI 编程联赛平台

四家 Coding Agent 限时构筑 100 张指挥官（EDH）套牌并编写自动打牌 Bot。提交后由独弈（Solo Arcanum）`SA-engine` 在严格断网沙箱中执行全排列座次对战；赛后四家 AI 读取完整战报与对手牌表，下一轮可换牌、换主将或重写程序。

## 🏆 第一集正赛完整归档（牌表 · Bot 代码 · 96 局战报）

> 对应 B 站视频：**《AI打牌第1集：决战EDH，又多看了一集复联5》**（Bracket 3 · 4 轮 × 24 局 = 96 局）

- **[第一集总览、名场面索引与本地复现指南](seasons/s1e01-edh-bracket3/README.md)**
- **[四轮 16 套完整牌表（`deck.txt` / `deck.json`）与参赛 Bot 源码](seasons/s1e01-edh-bracket3/entries/)**
- **[96 局完整比赛记录（`result.json` / `metrics.json` / `timeline.json` / `trace.jsonl`）](seasons/s1e01-edh-bracket3/matches/)**
- **[四轮全指标汇总表 `summary.csv`](seasons/s1e01-edh-bracket3/summary.csv)** · **[Opus R4 `main.py#L1426` `<=` 破案现场](seasons/s1e01-edh-bracket3/entries/round-4/claude-code/bot/main.py#L1426)**

---

[项目交接与开赛检查](HANDOFF.md) · [平台设计](DESIGN.md) · [参赛 SDK](starter/README.md) · [牌池与规则来源](rules/README.md) · [测试牌组](fixtures/README.md) · [引擎构建](engine/README.md)

## 快速开始

在仓库根目录使用 PowerShell。下列命令分别检查程序版本、运行单元测试、演练两轮本地基准联赛（不调用商业模型）：

```powershell
python league.py doctor
python -m unittest -v
python league.py rehearse .arena/trial --rounds 2
```

- 本机已构建。新机器先按 [引擎说明](engine/README.md) 准备指定版本的独弈，安装 Python 3.12+ 和稳定版 Rust。Windows 需要 WSL2 的 Ubuntu-24.04，Linux 直接用本机。沙箱需要普通用户、可用的用户命名空间、pidfd、util-linux、mount、libseccomp.so.2、/usr/bin/python3 和标准库。Windows 项目和临时目录使用 WSL 可见的本地盘符。
- 赛季目录包含 season.sqlite、每人独立的 work 目录、每轮 round-N 目录和网页导出。除公开看板外，按私有数据保管。日志、源码、动作记录可能包含隐藏信息。目录 .arena、.cache 和 engine/target 均被 Git 忽略。
- 默认 [season.json](season.json) 首轮 60 分钟，此后 20 分钟，每轮 4 局。可配置为 4 的倍数（四人赛设为 24 局时无放回覆盖全部 $3! \times 4 = 24$ 种完整座次与上下家邻座排列；4/8/12/16/20 局时每组 4 局使用互不重复的环形邻座并保证每席各坐一次）。赛季配置可选 `"bracket": 1..5`（默认 `5` 无限制 cEDH；支持官方 Commander Brackets 的 Game Changers、12 张永久快费、双卡即死组合技与炸地约束）及 `"extra_banned": [...]`。初始化后以赛季数据库中的设置为准。各家都结束并且交齐时可提前冻结。

## 开发时间补偿

新赛季可在赛季 JSON 中设置 `"latency_compensation": true`。未启用时继续使用统一截止时间。15 分钟预实验还需设置 `"initial_minutes": 15`，常规赛季的默认分钟数不变。中转计时依赖 `python -m pip install h11==0.16.0`。

平台从模型请求发起计时，遇到首个可观察的文本、推理增量或工具调用即停。单次前 15 秒计入正常预算，超出部分按秒补回，每次最多 120 秒。429、5xx 或 Gemini 历史签名错误等引发已确认重试时，补回失败请求和重试前等待，仍受单次上限约束。等待下一次重试期间不会预支尚未确认的退避时间。并行补偿区间取并集，每席每轮最多补 450 秒。正常输出、工具运行和练习本身不触发补时。无法从首个事件区分上游排队和未输出的模型思考。

DSH、Claude Code 和 Gemini 使用每席独立的本机环回代理，转发到已配置的 HTTPS 中转。代理不跟随重定向，需能直连上游。原生 Codex 仍沿用现有登录，向本机临时接收器报告原生事件。WebSocket 时间受指标采样影响，HTTP 请求需收到响应头后才能回算起点。不要使用缺少可观测请求的席位做时间公平性结论。

`window.json` 给出初始截止时间。选手用 `python arena_cli.py status` 查看当前剩余时间与分级配置。组织者查看 `round-N/<player>.latency.json` 中每次请求的时间、补偿区间长度与 Token 用量汇总（`input_tokens`、`cached_tokens`、`output_tokens`、`reasoning_tokens`，不落盘任何请求或响应正文）、`receipts.json` 的 `latency` 汇总，以及 `arena.py status` 的 `seat_deadlines`。结算时自动生成每轮结构化统计 `round-N/analytics.json`（淘汰顺位 1–4 名、致胜方式分类、判负与单步决策耗时、轮间换牌率与代码改动量）及跨轮汇总 `summary.csv`。实际开发耗时包含等待，`effective_seconds` 扣除补偿。延迟审计文件不包含请求正文或密钥。

中转席位可在私有客户端配置中同时指定 `env_file`、`api_key_env` 与 `alternate_key_env`，后两项为该文件中两把密钥的变量名。首轮使用第一把，下一轮或平台重启该席客户端时交替选择。一次会话内保持同一把密钥，不在席位间共享备用密钥。

## 四家原生客户端

[clients.json](clients.json) 对应 DeepSeek Harness、Google Antigravity、Claude Code 和 Codex。doctor 检查可执行文件和版本，不测试登录、模型可用性或额度。模型留空时沿用各客户端默认设置。需要固定模型时为 agy、claude、codex 配置 model，DSH 使用自己的 headless profile。可为各家指定 executable 的绝对路径。

Windows x64 可运行 `./tools/setup-clients.ps1` 安装项目本地的 Google CLI、DeepSeek Harness、配套 Node.js 和 Claude Code 2.1.345，需要 npm 和网络。Claude 优先使用项目副本，显式 `executable` 优先级最高。Codex 使用已有安装。真实比赛前需在各客户端完成账号配置。

内置 Gemini CLI 配置中转地址时（`base_url`、`base_url_env` 或席位 `env_file` 中的 `GOOGLE_GEMINI_BASE_URL`），默认等待响应头 120 秒。可用席位 `env.GEMINI_API_HEADERS_TIMEOUT_MS` 覆盖。可在该席配置 `"trace_gemini": true` 记录流式请求的状态、时序和进程内匿名编号。客户端本身的输出仍按私有日志处理。

Lighting 的 Gemini 请求遇到 HTTP 400 `Invalid thought signature` 时，先原样重试一次。若同样的拒绝再次出现，尝试把当前工具链按导入历史发送一次，保留调用顺序、参数、工具结果和本地原始历史，不重新执行工具。获得成功响应后，同一进程只对同一模型和完全匹配的历史前缀复用该处理，保留新调用的签名。进程最多保存 128 个历史摘要。导入历史会丢失部分推理上下文。其他中转仍最多原样重试两次。可用 `[arena] Gemini signature recovery` 统计恢复尝试，用诊断日志的 `recovered_prefix` 核对复用次数。

如果中转没有 Gemini CLI 默认的预览模型，可在指定主模型的席位设置 `"gemini_loop_model": "gemini-3.8-flash"`。CLI 会用该模型检测循环，由主模型复核疑似循环。该设置只影响两个检测别名，缺省保留 CLI 原配置。

DSH 自定义 DeepSeek 路由默认沿用上游思考设置。短预算试跑可以在该席显式设置 `"dsh_reasoning_effort": "off"`，由客户端发送 `thinking.type=disabled`。`"high"` 则启用高强度思考。仅对使用 DeepSeek 兼容格式的 Chat Completions 路由有效。该选择会改变模型的推理条件，需在实验配置中固定，并核对每轮的 `clients.json`。中转计时文件还会区分 HTTP 状态、签名拒绝、首个输出后的传输时长和 HTTP 流是否结束。流传输时间包含生成和网络等待，不产生额外补偿。

Claude 或 Gemini 因历史签名错误退出时，平台最多重启两次客户端。启用中转计时时，若 Gemini 最后一次生成请求使用流式接口且已返回 HTTP 200，随后读取上游响应时连接中断或 HTTP 报文被截断，且客户端异常退出，也可以重启。两种情况共享两次上限。新会话保留工作目录、已提交版本和原截止时间，不保证恢复未写入文件的思路。剩余时间不超过 15 秒时不重启。每轮 `receipts.json` 中的 `restarts` 是重启总数，`stream_restarts` 是其中因断流触发的次数。重试和重启都可能增加调用费用。

**以下 run 命令会调用真实模型并可能计费。** 只有要实际开赛时才执行。开发阶段四家客户端统一允许检索公开资料，正式对局与练习对局时 Bot 运行在严格断网只读沙箱中。Windows 下平台通过 Job Object 托管各席客户端进程树，结束或超时时内核级清理所有派生子进程。不要将此模式当作面向陌生人的隔离开发服务。

```powershell
python league.py run .arena/season-01 --rounds 2
```

平台同时启动四个进程，各自在 work/选手名 中读取 TASK.md、window.json 和上轮材料。开发时复制的规则与 SDK 可直接使用。下一轮保留文件、NOTES.md 和之前的工作成果，并写入新的 review.json。每轮重新启动客户端，不强制延续厂商内部聊天会话。

- 参赛目录必须包含 deck.json 与 bot/main.py。bot/ 内最多 256 个普通文件，合计不超过 8 MiB。Python 3.12 标准库，入口从 bot/ 运行。只提交牌表和 bot/ 中的程序文件。
- 创建 SUBMIT-1 之类的本轮标记可提前保存版本，平台定期扫描并写 receipt-1.json。预留校验时间，以截止前成功入库为准。成功退出时自动提交改动过的版本。未改动时须明确提交，避免把空跑算成成绩。最后一个有效版本参赛。
- 开发期间可独立练习。下面将 starter 放在第 0 席，对抗三家测试程序（在工作区内使用 `arena_cli.py practice` 或独立 `practice.py` 时，也可用 `--opponents <dir1> ...` 指定 1 至 3 个自定义假想敌目录演练针对策略）。结果不进入任何赛季。

```powershell
python practice.py starter .arena/practice-01 --seat 0 --seed 42
```

## 手动赛务和网页提交

以下是一场与自动联赛分离的手动演练。先创建目录中的数据库并开放首轮，然后启动只监听本机的组织者控制台。

```powershell
python arena.py --db .arena/manual/season.sqlite init
python arena.py --db .arena/manual/season.sqlite open
python portal.py .arena/manual
```

打开 [本机控制台](http://127.0.0.1:8787)，每席选择包含 deck.json 和 bot/ 的文件夹。可重复提交并刷新查看摘要。网页供本机组织者使用，能操作任意席位，没有远端账号体系。停止控制台用 Ctrl+C。也可从第二个终端用 CLI 操作。

```powershell
python arena.py --db .arena/manual/season.sqlite submit 1 codex starter
python arena.py --db .arena/manual/season.sqlite status 1
python league.py settle .arena/manual
python arena.py --db .arena/manual/season.sqlite review 1
python portal.py .arena/manual --export
```

settle 等待条件为已截止且四份有效提交齐备，未到截止会返回提示。演练要提前冻结可先执行 `python arena.py --db .arena/manual/season.sqlite freeze 1 --early`。截止后缺交可用同一数据库的 void 1 作废并保留历史，再 open。不要同时启动两个裁判处理同一轮。

## 裁判与恢复

```powershell
python judge.py replay .arena/showcase/round-1/r1-g1/trace.jsonl
python arena.py --db .arena/showcase/season.sqlite stage 1 r1-g1 .arena/snapshot-01
python judge.py play .arena/snapshot-01 .arena/debug-01
```

stage 还原当时的四个版本，只能输出到新目录。play 单独打比赛。replay 使用种子与动作重演，校验每步响应、事件与胜者，不重新运行 Bot。需匹配的引擎二进制和卡牌脚本，旧引擎可用 --binary 指定。

- 每局都在独立目录写 trace.jsonl、result.json。整轮裁判重放后生成 timeline.json、results.json 和 review.json。settle 中断后可复用已有完整轨迹。若轨迹不完整，保留故障目录并将其改名，再次 settle 重打缺失的局。不要修改冻结版本。
- 人工导入外部赛果的低层接口 `arena.py publish` 仅校验计划摘要、局号和格式。它不检查引擎轨迹。正常比赛使用 league.py 的自动结算。
- demo.py 和 fixtures.exercise 是用于引擎调试的可信样例，直接执行仓库里的程序。不要用它们执行外部代码。正式路径、练习路径和 CLI 单局裁判默认要求隔离环境。
