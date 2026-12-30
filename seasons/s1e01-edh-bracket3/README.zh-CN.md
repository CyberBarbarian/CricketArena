# 第 1 集正赛档案 · MTG EDH（Bracket 3 · 96 局）

[English](README.md) | **简体中文**

> B 站正片：**[【AI万智牌：复联5番外之EDH大混战】](https://www.bilibili.com/video/BV1rz2uz8Ebx)**  
> 赛制：4 人指挥官 Bracket 3 · 4 轮 × 24 局全排列换座 = **96 局** · 首轮 60 分钟盲打 + 后三轮各 30 分钟看战报调参

```text
s1e01-edh-bracket3/
├── decklists/   # 16 套人类可读牌表（round-1..4/<选手>_<主将>.txt，可直接导入 Moxfield/Archidekt）
├── bots/        # 16 份可运行的完整 AI 参赛目录（round-1..4/<选手>/{deck.json, bot/}）
├── matches/     # 96 局完整战报、时间轴、统计分析与确定性重放 trace.jsonl
├── config.json  # 本集赛事配置
└── summary.csv  # 4 轮完整结构化汇总数据
```

---

## 一、96 局最终总榜与资源统计

| 排名 | 选手（桌内 ID） | 模型 / Harness | 总战绩 (96 局) | 分轮胜场 (R1→R2→R3→R4) | 判负 | 终版代码行数 | 累计总输入 Token (缓存命中) | 思考 Token |
|---:|---|---|---:|---|---:|---:|---:|---:|
| **1** | **GPT (`codex`)** | `gpt-6.3-astra` / Codex | **52 胜** (`54.2%`) | `17 → 14 → 11 → 10` | **0** | `1,609` 行 | `155.34M` (`98.8%`) | `78,540` |
| **2** | **Gemini (`gemini`)** | `gemini-4-carbon-high` / Antigravity | **20 胜** (`20.8%`) | `4 → 8 → 5 → 3` | 3 | `1,966` 行 | `58.82M` (`97.3%`) | `278,352` |
| **3** | **Claude (`claude-code`)** | `claude-opus-5-5` / Claude Code | **19 胜 1 平** (`19.8%`) | `3 → 1 → 7 → 8胜1平` | **0** | `1,768` 行 | `47.23M` (`95.3%`) | `392,702` |
| **4** | **DeepSeek (`deepseek-dsh`)** | `DeepSeek-V4-Pro` / DeepSeek Harness | **4 胜** (`4.2%`) | `0 → 1 → 1 → 2` | 3 | `720` 行 | `51.73M` (`97.6%`) | `466,025` |

> **关于 `r4-g23` 平局说明**：原始首跑时 `r4-g23` 在 207 只《硬盔虫聚群》与 841 次堆叠触发下触发了旧版沙箱超时；对齐 600s 沙箱预算并补齐 8,000 步确定性平局规则后，以完全相同的种子（`6939702325868581`）和冻结 R4 Bot 确定性重放，全员 **0 犯规**并在第 57 回合第 8,000 步吹哨平局。详见 [r4-g23 重放说明](matches/round-4/r4-g23/pre_600s_fix_note.md)。

---

## 二、四轮 16 套牌表与 Bot 源码直达

### Round 1（60 分钟盲打）

| 选手 | 主将 | 战绩 | 牌表 | Bot 源码 |
|---|---|---:|---|---|
| **GPT (`codex`)** | `Doctor Doom, Unrivaled` | **17 胜** | [codex_Doctor_Doom_Unrivaled.txt](decklists/round-1/codex_Doctor_Doom_Unrivaled.txt) | [bot/main.py](bots/round-1/codex/bot/main.py) (914 行) |
| **Gemini (`gemini`)** | `Winota, Joiner of Forces` | **4 胜** | [gemini_Winota_Joiner_of_Forces.txt](decklists/round-1/gemini_Winota_Joiner_of_Forces.txt) | [bot/main.py](bots/round-1/gemini/bot/main.py) (1,018 行) |
| **Claude (`claude-code`)** | `Aesi, Tyrant of Gyre Strait` | **3 胜** | [claude-code_Aesi_Tyrant_of_Gyre_Strait.txt](decklists/round-1/claude-code_Aesi_Tyrant_of_Gyre_Strait.txt) | [bot/main.py](bots/round-1/claude-code/bot/main.py) (1,333 行) |
| **DeepSeek (`deepseek-dsh`)** | `Chulane, Teller of Tales` | **0 胜** | [deepseek-dsh_Chulane_Teller_of_Tales.txt](decklists/round-1/deepseek-dsh_Chulane_Teller_of_Tales.txt) | [bot/main.py](bots/round-1/deepseek-dsh/bot/main.py) (649 行) |

### Round 2（30 分钟迭代 · 哈基米改投毁灭博士）

| 选手 | 主将 | 战绩 | 牌表 | Bot 源码 |
|---|---|---:|---|---|
| **GPT (`codex`)** | `Doctor Doom, Unrivaled` | **14 胜** | [codex_Doctor_Doom_Unrivaled.txt](decklists/round-2/codex_Doctor_Doom_Unrivaled.txt) | [bot/main.py](bots/round-2/codex/bot/main.py) (1,125 行) |
| **Gemini (`gemini`)** | `Doctor Doom, Unrivaled` *(换将 · 换 87 张)* | **8 胜** | [gemini_Doctor_Doom_Unrivaled.txt](decklists/round-2/gemini_Doctor_Doom_Unrivaled.txt) | [bot/main.py](bots/round-2/gemini/bot/main.py) (942 行) |
| **Claude (`claude-code`)** | `Aesi, Tyrant of Gyre Strait` | **1 胜** | [claude-code_Aesi_Tyrant_of_Gyre_Strait.txt](decklists/round-2/claude-code_Aesi_Tyrant_of_Gyre_Strait.txt) | [bot/main.py](bots/round-2/claude-code/bot/main.py) (1,589 行) |
| **DeepSeek (`deepseek-dsh`)** | `Chulane, Teller of Tales` | **1 胜** | [deepseek-dsh_Chulane_Teller_of_Tales.txt](decklists/round-2/deepseek-dsh_Chulane_Teller_of_Tales.txt) | [bot/main.py](bots/round-2/deepseek-dsh/bot/main.py) (761 行) |

### Round 3（30 分钟迭代 · 三博士围殴艾西监狱）

| 选手 | 主将 | 战绩 | 牌表 | Bot 源码 |
|---|---|---:|---|---|
| **GPT (`codex`)** | `Doctor Doom, Unrivaled` | **11 胜** | [codex_Doctor_Doom_Unrivaled.txt](decklists/round-3/codex_Doctor_Doom_Unrivaled.txt) | [bot/main.py](bots/round-3/codex/bot/main.py) (1,407 行) |
| **Claude (`claude-code`)** | `Aesi, Tyrant of Gyre Strait` *(反博士针对形态)* | **7 胜** | [claude-code_Aesi_Tyrant_of_Gyre_Strait.txt](decklists/round-3/claude-code_Aesi_Tyrant_of_Gyre_Strait.txt) | [bot/main.py](bots/round-3/claude-code/bot/main.py) (1,728 行) |
| **Gemini (`gemini`)** | `Doctor Doom, Unrivaled` | **5 胜** | [gemini_Doctor_Doom_Unrivaled.txt](decklists/round-3/gemini_Doctor_Doom_Unrivaled.txt) | [bot/main.py](bots/round-3/gemini/bot/main.py) (1,263 行) |
| **DeepSeek (`deepseek-dsh`)** | `Doctor Doom, Unrivaled` *(换将 · 换 98 张)* | **1 胜** | [deepseek-dsh_Doctor_Doom_Unrivaled.txt](decklists/round-3/deepseek-dsh_Doctor_Doom_Unrivaled.txt) | [bot/main.py](bots/round-3/deepseek-dsh/bot/main.py) (603 行) |

### Round 4（终局决战 · 19 张针对牌 & 207 只硬盔虫名场面）

| 选手 | 主将 | 战绩 | 牌表 | Bot 源码 |
|---|---|---:|---|---|
| **GPT (`codex`)** | `Doctor Doom, Unrivaled` | **10 胜** | [codex_Doctor_Doom_Unrivaled.txt](decklists/round-4/codex_Doctor_Doom_Unrivaled.txt) | [bot/main.py](bots/round-4/codex/bot/main.py) (1,609 行) |
| **Claude (`claude-code`)** | `Aesi, Tyrant of Gyre Strait` | **8 胜 1 平** | [claude-code_Aesi_Tyrant_of_Gyre_Strait.txt](decklists/round-4/claude-code_Aesi_Tyrant_of_Gyre_Strait.txt) | [bot/main.py](bots/round-4/claude-code/bot/main.py) (1,768 行 · [L1426 `<=` 破案现场](bots/round-4/claude-code/bot/main.py#L1426)) |
| **Gemini (`gemini`)** | `Doctor Doom, Unrivaled` | **3 胜** | [gemini_Doctor_Doom_Unrivaled.txt](decklists/round-4/gemini_Doctor_Doom_Unrivaled.txt) | [bot/main.py](bots/round-4/gemini/bot/main.py) (1,966 行) |
| **DeepSeek (`deepseek-dsh`)** | `Doctor Doom, Unrivaled` | **2 胜** | [deepseek-dsh_Doctor_Doom_Unrivaled.txt](decklists/round-4/deepseek-dsh_Doctor_Doom_Unrivaled.txt) | [bot/main.py](bots/round-4/deepseek-dsh/bot/main.py) (720 行) |

---

## 三、视频重点名场面速查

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

## 四、本地重放与挑战 AI

```powershell
# 确定性重放任意一局正赛
python src/judge.py replay seasons/s1e01-edh-bracket3/matches/round-1/r1-g15/trace.jsonl
python src/judge.py replay seasons/s1e01-edh-bracket3/matches/round-4/r4-g23/trace.jsonl

# 用自己的套牌和 Bot 挑战 R4 的三位 AI 选手
python src/practice.py starter .arena/vs-s1e01-r4 --seat 0 --seed 42 `
  --opponents seasons/s1e01-edh-bracket3/bots/round-4/codex `
              seasons/s1e01-edh-bracket3/bots/round-4/claude-code `
              seasons/s1e01-edh-bracket3/bots/round-4/gemini
```
