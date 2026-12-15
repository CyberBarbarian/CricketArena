# CricketArena · 四人 EDH 编程联赛

另有独立的 [游戏王 1v1 本地练习环境](ygo/README.md)，可用自己的 YDK 牌表和 Python Bot 对局。下文命令仅适用于 EDH。

四家 Coding Agent 限时构筑套牌并编写 Bot。提交后由独弈 SA-engine 执行对局。赛后读取战报，下一轮可换牌、换主将或重写程序。

[项目交接与开赛检查](HANDOFF.md) · [平台设计](DESIGN.md) · [参赛 SDK](starter/README.md) · [牌池与规则来源](rules/README.md) · [测试牌组](fixtures/README.md) · [引擎构建](engine/README.md)

## 先看成品

本机可直接打开 [两轮演练看板](.arena/showcase/CricketArena.html)。它是一个独立的 HTML 文件，包含排名、两个轮次、八局时间轴、牌表及改动。复制这个文件即可离线查看。演练用四套本地牌表和同一个基准程序，未调用商业模型。

在仓库根目录使用 PowerShell。下列命令分别检查程序版本、测试平台、重新演练。使用新的目录名可以保留旧赛季。同一目录会在上次完成的轮次后追加。

```powershell
python league.py doctor
python -m unittest -v
python league.py rehearse .arena/trial --rounds 2
```

- 本机已构建。新机器先按 [引擎说明](engine/README.md) 准备指定版本的独弈，安装 Python 3.12+ 和稳定版 Rust。Windows 需要 WSL2 的 Ubuntu-24.04，Linux 直接用本机。沙箱需要普通用户、可用的用户命名空间、pidfd、util-linux、mount、libseccomp.so.2、/usr/bin/python3 和标准库。Windows 项目和临时目录使用 WSL 可见的本地盘符。
- 赛季目录包含 season.sqlite、每人独立的 work 目录、每轮 round-N 目录和网页导出。除公开看板外，按私有数据保管。日志、源码、动作记录可能包含隐藏信息。目录 .arena、.cache 和 engine/target 均被 Git 忽略。
- 默认 [season.json](season.json) 首轮 60 分钟，此后 20 分钟，每轮 4 局。可配置为 4 的倍数。初始化后以赛季数据库中的设置为准。各家都结束并且交齐时可提前冻结。

## 四家原生客户端

[clients.json](clients.json) 对应 DeepSeek Harness、Google Antigravity、Claude Code 和 Codex。doctor 检查可执行文件和版本，不测试登录、模型可用性或额度。模型留空时沿用各客户端默认设置。需要固定模型时为 agy、claude、codex 配置 model，DSH 使用自己的 headless profile。可为各家指定 executable 的绝对路径。

本机在 .cache/clients 中放置了 Google CLI、DeepSeek Harness 和与其匹配的 Node.js。Windows x64 可运行 `./tools/setup-clients.ps1` 重新准备这些本地依赖，需要 npm 和网络。Claude Code 和 Codex 使用已有安装。真实比赛前需在各客户端完成账号配置。

**以下 run 命令会调用真实模型并可能计费。** 只有要实际开赛时才执行。开发阶段允许查公开资料，各客户端的联网与工具权限仍受本机设置限制。不要将此模式当作面向陌生人的隔离开发服务。

```powershell
python league.py run .arena/season-01 --rounds 2
```

平台同时启动四个进程，各自在 work/选手名 中读取 TASK.md、window.json 和上轮材料。开发时复制的规则与 SDK 可直接使用。下一轮保留文件、NOTES.md 和之前的工作成果，并写入新的 review.json。每轮重新启动客户端，不强制延续厂商内部聊天会话。

- 参赛目录必须包含 deck.json 与 bot/main.py。bot/ 内最多 256 个普通文件，合计不超过 8 MiB。Python 3.12 标准库，入口从 bot/ 运行。只提交牌表和 bot/ 中的程序文件。
- 创建 SUBMIT-1 之类的本轮标记可提前保存版本，平台定期扫描并写 receipt-1.json。预留校验时间，以截止前成功入库为准。成功退出时自动提交改动过的版本。未改动时须明确提交，避免把空跑算成成绩。最后一个有效版本参赛。
- 开发期间可独立练习。下面将 starter 放在第 0 席，对抗三家测试程序。结果不进入任何赛季。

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
