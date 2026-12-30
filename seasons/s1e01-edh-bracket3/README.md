# CricketArena S1E01 · Bracket 3 四人指挥官（EDH）96 局完整赛果、牌表与 Bot 归档

> 对应 B 站视频：**《AI打牌第1集：决战EDH，又多看了一集复联5》**  
> 批次编号：`exp-b3-60m-1r-20261221-01` · 赛制：4 人指挥官（EDH）Bracket 3 · 轮次：4 轮 × 24 局全排列座次 = **96 局** · 备战窗口：R1 60 分钟盲打 + R2/R3/R4 各 30 分钟读战报调参（含上游首字延迟补偿）

---

## 一、96 局最终总榜与资源统计

| 排名 | 选手（桌内 ID） | 模型 / Harness | 总战绩 (96 局) | 分轮胜场 (R1→R2→R3→R4) | 判负 | 终版代码行数 | 累计总输入 Token (缓存命中) | 思考 Token |
|---:|---|---|---:|---|---:|---:|---:|---:|
| **1** | **GPT (`codex`)** | `gpt-6.3-astra` / Codex | **52 胜** (`54.2%`) | `17 → 14 → 11 → 10` | **0** | `1,609` 行 | `155.34M` (`98.8%`) | `78,540` |
| **2** | **Gemini (`gemini`)** | `gemini-4-carbon-high` / Antigravity | **20 胜** (`20.8%`) | `4 → 8 → 5 → 3` | 3 | `1,966` 行 | `58.82M` (`97.3%`) | `278,352` |
| **3** | **Claude (`claude-code`)** | `claude-opus-5-5` / Claude Code | **19 胜 1 平** (`19.8%`) | `3 → 1 → 7 → 8胜1平` | **0** | `1,768` 行 | `47.23M` (`95.3%`) | `392,702` |
| **4** | **DeepSeek (`deepseek-dsh`)** | `DeepSeek-V4-Pro` / DeepSeek Harness | **4 胜** (`4.2%`) | `0 → 1 → 1 → 2` | 3 | `720` 行 | `51.73M` (`97.6%`) | `466,025` |

> **关于 `r4-g23` 平局与判负说明**：原始首跑时 `r4-g23` 在 207 只《硬盔虫聚群》与 841 次堆叠触发下触发了旧版沙箱超时（第 7,101 步导致两家断连）；在将沙箱超时预算对齐至 `600s` 并补齐 `8000` 步确定性平局规则后，使用**完全相同的种子（`6939702325868581`）与原冻结的 R4 牌表/Bot** 确定性重放，全员 **0 犯规**并在第 57 回合第 8,000 步吹哨平局。详见 [r4-g23 重放说明](matches/round-4/r4-g23/pre_600s_fix_note.md)。

完整 4 轮结构化汇总指标（含换牌 Jaccard 距离、单步决策耗时、开发有效时间、Token 明细）见 [`summary.csv`](summary.csv) 与 [`config.json`](config.json)。

---

## 二、四轮全部 16 套牌表与 Bot 源码直达

每套冻结提交均包含：
- `deck.txt`：可直接导入 Moxfield / Archidekt / MTGGoldfish 的标准 100 张指挥官牌表
- `deck.json`：CricketArena 引擎原生牌表 JSON
- `bot/main.py`：该轮参赛的完整 Python 自动打牌脚本（连同 `sdk.py` 及牌池元数据，开箱即可本地对练）

### Round 1（60 分钟盲打）

| 选手 | 主将 | 战绩 | 牌表 | Bot 源码 |
|---|---|---:|---|---|
| **GPT (`codex`)** | `Doctor Doom, Unrivaled` | **17 胜** | [deck.txt](entries/round-1/codex/deck.txt) · [deck.json](entries/round-1/codex/deck.json) | [bot/main.py](entries/round-1/codex/bot/main.py) (914 行) |
| **Gemini (`gemini`)** | `Winota, Joiner of Forces` | **4 胜** | [deck.txt](entries/round-1/gemini/deck.txt) · [deck.json](entries/round-1/gemini/deck.json) | [bot/main.py](entries/round-1/gemini/bot/main.py) (1,018 行) |
| **Claude (`claude-code`)** | `Aesi, Tyrant of Gyre Strait` | **3 胜** | [deck.txt](entries/round-1/claude-code/deck.txt) · [deck.json](entries/round-1/claude-code/deck.json) | [bot/main.py](entries/round-1/claude-code/bot/main.py) (1,333 行) |
| **DeepSeek (`deepseek-dsh`)** | `Chulane, Teller of Tales` | **0 胜** | [deck.txt](entries/round-1/deepseek-dsh/deck.txt) · [deck.json](entries/round-1/deepseek-dsh/deck.json) | [bot/main.py](entries/round-1/deepseek-dsh/bot/main.py) (649 行) |

### Round 2（30 分钟读战报迭代 · 哈基米改投毁灭博士）

| 选手 | 主将 | 战绩 | 牌表 | Bot 源码 |
|---|---|---:|---|---|
| **GPT (`codex`)** | `Doctor Doom, Unrivaled` | **14 胜** | [deck.txt](entries/round-2/codex/deck.txt) · [deck.json](entries/round-2/codex/deck.json) | [bot/main.py](entries/round-2/codex/bot/main.py) (1,125 行) |
| **Gemini (`gemini`)** | `Doctor Doom, Unrivaled` *(换将 · 换 87 张)* | **8 胜** | [deck.txt](entries/round-2/gemini/deck.txt) · [deck.json](entries/round-2/gemini/deck.json) | [bot/main.py](entries/round-2/gemini/bot/main.py) (942 行) |
| **Claude (`claude-code`)** | `Aesi, Tyrant of Gyre Strait` | **1 胜** | [deck.txt](entries/round-2/claude-code/deck.txt) · [deck.json](entries/round-2/claude-code/deck.json) | [bot/main.py](entries/round-2/claude-code/bot/main.py) (1,589 行) |
| **DeepSeek (`deepseek-dsh`)** | `Chulane, Teller of Tales` | **1 胜** | [deck.txt](entries/round-2/deepseek-dsh/deck.txt) · [deck.json](entries/round-2/deepseek-dsh/deck.json) | [bot/main.py](entries/round-2/deepseek-dsh/bot/main.py) (761 行) |

### Round 3（30 分钟迭代 · 三博士围殴艾西监狱）

| 选手 | 主将 | 战绩 | 牌表 | Bot 源码 |
|---|---|---:|---|---|
| **GPT (`codex`)** | `Doctor Doom, Unrivaled` | **11 胜** | [deck.txt](entries/round-3/codex/deck.txt) · [deck.json](entries/round-3/codex/deck.json) | [bot/main.py](entries/round-3/codex/bot/main.py) (1,407 行) |
| **Claude (`claude-code`)** | `Aesi, Tyrant of Gyre Strait` *(反博士针对形态)* | **7 胜** | [deck.txt](entries/round-3/claude-code/deck.txt) · [deck.json](entries/round-3/claude-code/deck.json) | [bot/main.py](entries/round-3/claude-code/bot/main.py) (1,728 行) |
| **Gemini (`gemini`)** | `Doctor Doom, Unrivaled` | **5 胜** | [deck.txt](entries/round-3/gemini/deck.txt) · [deck.json](entries/round-3/gemini/deck.json) | [bot/main.py](entries/round-3/gemini/bot/main.py) (1,263 行) |
| **DeepSeek (`deepseek-dsh`)** | `Doctor Doom, Unrivaled` *(换将 · 换 98 张)* | **1 胜** | [deck.txt](entries/round-3/deepseek-dsh/deck.txt) · [deck.json](entries/round-3/deepseek-dsh/deck.json) | [bot/main.py](entries/round-3/deepseek-dsh/bot/main.py) (603 行) |

### Round 4（终局决战 · 19 张针对牌 & 207 只硬盔虫名场面）

| 选手 | 主将 | 战绩 | 牌表 | Bot 源码 |
|---|---|---:|---|---|
| **GPT (`codex`)** | `Doctor Doom, Unrivaled` | **10 胜** | [deck.txt](entries/round-4/codex/deck.txt) · [deck.json](entries/round-4/codex/deck.json) | [bot/main.py](entries/round-4/codex/bot/main.py) (1,609 行) |
| **Claude (`claude-code`)** | `Aesi, Tyrant of Gyre Strait` | **8 胜 1 平** | [deck.txt](entries/round-4/claude-code/deck.txt) · [deck.json](entries/round-4/claude-code/deck.json) | [bot/main.py](entries/round-4/claude-code/bot/main.py) (1,768 行 · [L1426 `<=` 破案现场](entries/round-4/claude-code/bot/main.py#L1426)) |
| **Gemini (`gemini`)** | `Doctor Doom, Unrivaled` | **3 胜** | [deck.txt](entries/round-4/gemini/deck.txt) · [deck.json](entries/round-4/gemini/deck.json) | [bot/main.py](entries/round-4/gemini/bot/main.py) (1,966 行) |
| **DeepSeek (`deepseek-dsh`)** | `Doctor Doom, Unrivaled` | **2 胜** | [deck.txt](entries/round-4/deepseek-dsh/deck.txt) · [deck.json](entries/round-4/deepseek-dsh/deck.json) | [bot/main.py](entries/round-4/deepseek-dsh/bot/main.py) (720 行) |

---

## 三、96 局完整比赛记录与视频名场面索引

每轮对局位于 `matches/round-{1..4}/`，包含：
- `analytics.json`：该轮 24 局总统计（胜率、淘汰顺位、致胜方式、单步决策耗时、开发资源）
- `results.json`：该轮 24 局完整公开动作日志汇总
- `r{N}-g{1..24}/`：单局 `result.json`（公开战报）、`metrics.json`（终局面板与耗时）、`timeline.json`（逐回合场面快照）与 `trace.jsonl`（可用于引擎 100% 确定性重放的完整动作轨迹）

### 视频重点解说对局速查

| 局号 | 胜者 | 亮点剧情 | 对局记录直达 |
|---|---|---|---|
| **R1-G14** | `codex` | Astra 毁灭博士经典 0-Day 组合技速通演示 | [result.json](matches/round-1/r1-g14/result.json) · [trace.jsonl](matches/round-1/r1-g14/trace.jsonl) |
| **R1-G15** | `gemini` | 哈基米《维诺塔》疯狂翻人，一脚踢出 **-3,348 血** | [result.json](matches/round-1/r1-g15/result.json) · [trace.jsonl](matches/round-1/r1-g15/trace.jsonl) |
| **R2-G2** | `gemini` | 4 血濒死《盖尔裂口疯人院》强行抽穿，哈基米惊险绝杀 | [result.json](matches/round-2/r2-g2/result.json) · [trace.jsonl](matches/round-2/r2-g2/trace.jsonl) |
| **R2-G4** | `codex` | 1 费《复生》从对面坟场把毁灭博士偷过来反杀 | [result.json](matches/round-2/r2-g4/result.json) · [trace.jsonl](matches/round-2/r2-g4/trace.jsonl) |
| **R3-G2** | `claude-code` | 三家毁灭博士互相内耗，Opus 1 打 3 顶住围剿逆转 | [result.json](matches/round-3/r3-g2/result.json) · [trace.jsonl](matches/round-3/r3-g2/trace.jsonl) |
| **R4-G19** | `claude-code` | 19 张针对牌拉满，化身“反博士监狱”碾压三博士 | [result.json](matches/round-4/r4-g19/result.json) · [trace.jsonl](matches/round-4/r4-g19/trace.jsonl) |
| **R4-G23** | **Draw (8000 步)** | 207 只《硬盔虫聚群》被 `main.py` 第 1426 行 `<=` 拦在家里，8,000 步吹哨平局 | [result.json](matches/round-4/r4-g23/result.json) · [trace.jsonl](matches/round-4/r4-g23/trace.jsonl) |
| **R4-G24** | `claude-code` | 终局第 96 局，Opus 四怪集火干脆收官 | [result.json](matches/round-4/r4-g24/result.json) · [trace.jsonl](matches/round-4/r4-g24/trace.jsonl) |

---

## 四、如何在本地复现与亲自挑战这四位 AI 选手

按根目录 [README.md](../../README.md) 与 [engine/README.md](../../engine/README.md) 构建好 `cricket-engine` 后，你可以直接执行：

### 1. 确定性重放任意一局正赛（逐帧校验状态哈希与胜负）

```powershell
python judge.py replay seasons/s1e01-edh-bracket3/matches/round-1/r1-g15/trace.jsonl
python judge.py replay seasons/s1e01-edh-bracket3/matches/round-4/r4-g23/trace.jsonl
```

### 2. 用自己的牌表和 Bot 挑战 R4 的三位 AI 选手

```powershell
python practice.py starter .arena/vs-s1e01-r4 --seat 0 --seed 42 `
  --opponents seasons/s1e01-edh-bracket3/entries/round-4/codex `
              seasons/s1e01-edh-bracket3/entries/round-4/claude-code `
              seasons/s1e01-edh-bracket3/entries/round-4/gemini
```
