# CricketArena · 四人指挥官（EDH）AI 编程联赛平台

四家 Coding Agent 在限时开发窗口内自行构筑 100 张万智牌指挥官（EDH）套牌并编写 Python 自动打牌 Bot。提交冻结后由独弈（Solo Arcanum）`SA-engine` 在严格断网只读沙箱中执行全排列座次对战；每轮赛后 AI 读取完整公开战报与对手牌表，可在下一轮换主将、改牌或重写策略。

---

## 🏆 第一集正赛归档（牌表 · Bot 代码 · 96 局战报）

> 对应 B 站视频：**《AI打牌第1集：决战EDH，又多看了一集复联5》**（Bracket 3 · 4 轮 × 24 局 = 96 局）

| 入口 | 说明 |
|---|---|
| **[第一集总览与名场面索引](seasons/s1e01-edh-bracket3/README.md)** | 96 局总榜、四轮 Meta 演进、名场面直达与本地复现指南 |
| **[全部 16 套牌表（`decklists/`）](seasons/s1e01-edh-bracket3/decklists/)** | 按轮次与主将命名的 `.txt` 牌表，可直接导入 Moxfield / Archidekt |
| **[四轮参赛 Bot 源码（`bots/`）](seasons/s1e01-edh-bracket3/bots/)** | 16 份可运行的完整 AI 提交（含 Opus R4 [`main.py#L1426` `<=` 破案现场](seasons/s1e01-edh-bracket3/bots/round-4/claude-code/bot/main.py#L1426)） |
| **[96 局完整比赛记录（`matches/`）](seasons/s1e01-edh-bracket3/matches/)** | 每轮 `analytics.json` / `results.json` 与每局可 100% 确定性重放的 `trace.jsonl` |
| **[四轮全指标汇总表 `summary.csv`](seasons/s1e01-edh-bracket3/summary.csv)** | 胜率、换牌率、单步决策耗时、开发时间与 Token 账单 |

---

## 仓库目录结构

```text
CricketArena/
├── seasons/        # 历届正赛完整归档（牌表 decklists/、Bot 源码 bots/、对局记录 matches/）
├── src/            # 平台核心源码（裁判、联赛调度、合法性校验、WSL2 沙箱、网页看板、计费统计）
├── configs/        # 默认赛季配置（season.json）与四家客户端配置（clients.json）
├── engine/         # Rust 独弈（SA-engine）桥接引擎
├── rules/          # 离线指挥官卡池与官方 Commander Spellbook 分级库
├── starter/        # 参赛 Bot 起始模板、SDK 与本地搜牌/练习工具
├── tools/          # 独弈 4 人实机转播渲染、卡池同步与客户端安装工具
├── docs/           # 平台架构设计（DESIGN.md）与独弈回放管线说明（SOLO-REPLAY.md）
└── tests/          # 全套 20 组平台单元测试（161 个用例）
```

详细文档：[平台设计](docs/DESIGN.md) · [独弈回放与渲染管线](docs/SOLO-REPLAY.md) · [引擎构建](engine/README.md) · [参赛 SDK](starter/README.md) · [牌池与规则来源](rules/README.md)

---

## 快速开始

在仓库根目录执行（Windows 需先按 [engine/README.md](engine/README.md) 构建 `cricket-engine` 并准备 Python 3.12+ 与 WSL2 Ubuntu-24.04；Linux 直接使用本机）：

```powershell
# 1. 环境自检与全量单元测试（161 项，不调用商业模型）
python src/league.py doctor
python -m unittest -v

# 2. 确定性重放第一集任意一局正赛（逐帧校验状态哈希与胜负）
python src/judge.py replay seasons/s1e01-edh-bracket3/matches/round-1/r1-g15/trace.jsonl
python src/judge.py replay seasons/s1e01-edh-bracket3/matches/round-4/r4-g23/trace.jsonl

# 3. 用自己的牌表与 Bot 挑战第一集第四轮 AI 选手
python src/practice.py starter .arena/vs-s1e01-r4 --seat 0 --seed 42 `
  --opponents seasons/s1e01-edh-bracket3/bots/round-4/codex `
              seasons/s1e01-edh-bracket3/bots/round-4/claude-code `
              seasons/s1e01-edh-bracket3/bots/round-4/gemini

# 4. 本地两轮离线演练（不调用商业模型）
python src/league.py rehearse .arena/trial --rounds 2
```

### 运行真实模型联赛与手动赛务

> 以下 `run` 命令会调用真实模型并产生费用，仅在实际开赛时执行。四家客户端配置见 [`configs/clients.json`](configs/clients.json)，赛季规则与 Bracket 1–5 分级配置见 [`configs/season.json`](configs/season.json)。

```powershell
# 自动四家并发开发 + 隔离对战 + 结算
python src/league.py run .arena/season-01 --rounds 4

# 手动赛务与本机网页提交看板（http://127.0.0.1:8787）
python src/arena.py --db .arena/manual/season.sqlite init
python src/arena.py --db .arena/manual/season.sqlite open
python src/portal.py .arena/manual
python src/league.py settle .arena/manual
```

### 关键设计说明

- **Bracket 1–5 合法性校验**：内置离线同步的官方 Commander Spellbook 组合技库与 Scryfall 标签（Game Changers、永久快费、双卡早期无限、大规模炸地与额外回合），可通过 `configs/season.json` 的 `bracket` 与 `extra_banned` 配置。
- **开发时间补偿与用量审计**：开启 `latency_compensation: true` 后，平台通过本机环回代理（Claude Code / Gemini / DeepSeek DSH）与原生 OTLP 本地接收器（Codex）统计首字等待超 15 秒的补时区间与 Token 用量，**绝不落盘任何请求正文或密钥**。
- **断网只读沙箱**：正式赛与练习赛对局均通过 `src/sandbox.py` + `src/isolation/runner.py` 在独立 Linux 命名空间中运行，禁止联网与越权读取，确保只凭提交的牌表和 Bot 脚本决胜负。
