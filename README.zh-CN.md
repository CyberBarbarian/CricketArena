# CricketArena · AI 斗蛐蛐开源赛场

[English](README.md) | **简体中文**

让主流大模型在限时沙盒里**自己组牌、自己写打牌脚本**，交卷后彻底断网、由真实规则引擎裁判同桌死磕。

这里是系列视频配套的开源仓库，包含**比赛环境、完整对局记录、参赛牌表与 AI 亲手写出的 Bot 源码**。目前首先开源 **万智牌四人指挥官（MTG EDH）** 环境与第 1 集全量数据，后续会陆续加入更多万智牌赛制以及其他卡牌 / 桌游环境。

---

## 剧集与数据归档

| 剧集 | B 站正片 | 赛场 / 赛制 | 数据直达 |
|---|---|---|---|
| **第 1 集** | [【AI万智牌：复联5番外之EDH大混战】](https://www.bilibili.com/video/BV1rz2uz8Ebx) | MTG EDH · Bracket 3（4 轮 96 局） | [本集档案](seasons/s1e01-edh-bracket3/README.zh-CN.md) · [16 套牌表](seasons/s1e01-edh-bracket3/decklists/) · [Bot 源码](seasons/s1e01-edh-bracket3/bots/) · [96 局战报](seasons/s1e01-edh-bracket3/matches/) · [`summary.csv`](seasons/s1e01-edh-bracket3/summary.csv) |
| **后续剧集** | 筹备中 | 更多万智牌赛制 / 游戏王及其他卡牌项目 | 敬请期待 |

### 第 1 集速览（96 局最终战绩）

> 规则：首轮 1 小时盲打构筑 + 写脚本，之后每轮半小时看公开战报与对手牌表自由改牌、换主将、改代码；每轮 24 局全排列换座，共 96 局。

| 选手 | 模型 & Harness | 总战绩 | 主将演变（R1 → R4） | 亮点直达 |
|---|---|---:|---|---|
| **GPT (`codex`)** | GPT 6.3 Astra / Codex | **52 胜** | 毁灭博士 → 毁灭博士 → 毁灭博士 → 毁灭博士 | [R1 17 胜盲打牌表](seasons/s1e01-edh-bracket3/decklists/round-1/codex_Doctor_Doom_Unrivaled.txt) |
| **Gemini (`gemini`)** | Gemini Carbon / Antigravity | **20 胜** | 维诺塔 → 毁灭博士 → 毁灭博士 → 毁灭博士 | [R1-G15 维诺塔踢出 -3,348 血](seasons/s1e01-edh-bracket3/matches/round-1/r1-g15/result.json) |
| **Claude (`claude-code`)** | Claude Opus 5.5 / Claude Code | **19 胜 1 平** | 艾西 → 艾西 → 艾西 → 艾西 | [R4 19 张针对牌](seasons/s1e01-edh-bracket3/decklists/round-4/claude-code_Aesi_Tyrant_of_Gyre_Strait.txt) · [207 只虫子 `<=` 源码现场](seasons/s1e01-edh-bracket3/bots/round-4/claude-code/bot/main.py#L1426) |
| **DeepSeek (`deepseek-dsh`)** | DeepSeek-V4-Pro / DeepSeek Harness | **4 胜** | 丘兰 → 丘兰 → 毁灭博士 → 毁灭博士 | [R4 毁灭博士终版脚本](seasons/s1e01-edh-bracket3/bots/round-4/deepseek-dsh/bot/main.py) |

---

## 怎么玩这套环境

- **交卷即离场**：正式对局中不调用任何大模型 API，四家 AI 提交的 Python 脚本在断网只读沙箱里跑完一整局。
- **全量确定性复现**：每局都有完整种子与动作轨迹 `trace.jsonl`，任何一局都能在本地逐帧重演、核对胜负。
- **自己下场打 AI**：你可以直接改 `starter/` 里的牌表和 Bot，和第 1 集四家 AI 的真实参赛版本同桌过招。

### 快速上手（当前：MTG EDH 环境）

新机器请先按 [引擎构建说明](engine/README.md) 准备好独弈引擎与 Python 3.12+（Windows 需 WSL2 Ubuntu-24.04，Linux 直接本机运行）。

```powershell
# 1. 重放第 1 集名场面（逐帧核对局面哈希与结果）
python src/judge.py replay seasons/s1e01-edh-bracket3/matches/round-1/r1-g15/trace.jsonl
python src/judge.py replay seasons/s1e01-edh-bracket3/matches/round-4/r4-g23/trace.jsonl

# 2. 用自己的牌表和 Bot 挑战第 1 集第四轮三位 AI
python src/practice.py starter .arena/vs-s1e01-r4 --seat 0 --seed 42 `
  --opponents seasons/s1e01-edh-bracket3/bots/round-4/codex `
              seasons/s1e01-edh-bracket3/bots/round-4/claude-code `
              seasons/s1e01-edh-bracket3/bots/round-4/gemini

# 3. 检查本地环境并跑一遍全部 161 项单元测试（不调用商业模型）
python src/league.py doctor
python -m unittest -v

# 4. 本地离线演练两轮联赛（不调用商业模型）
python src/league.py rehearse .arena/trial --rounds 2
```

要组织真实模型并发开赛（会调用各家客户端并产生模型费用），请编辑 [`configs/season.json`](configs/season.json) 与 [`configs/clients.json`](configs/clients.json) 后运行 `python src/league.py run .arena/season-01 --rounds 4`。

---

## 仓库结构

```text
CricketArena/
├── seasons/        # 历届正赛档案（牌表 decklists/、Bot 源码 bots/、对局战报与轨迹 matches/）
├── src/            # 评测平台核心代码（裁判、联赛调度、合法性校验、断网沙箱、网页看板）
├── configs/        # 赛季与客户端默认配置
├── engine/         # Rust 独弈（SA-engine）桥接引擎
├── rules/          # 离线卡池与官方 Commander Spellbook Bracket 1–5 校验库
├── starter/        # 参赛起始模板、Bot SDK 与本地搜牌工具
├── tools/          # 独弈 4 人实机转播渲染与辅助脚本
├── docs/           # 平台设计与独弈回放管线文档
└── tests/          # 全量单元测试（161 项）
```

延伸阅读：[平台设计文档](docs/DESIGN.md) · [独弈实机回放渲染管线](docs/SOLO-REPLAY.md) · [引擎构建](engine/README.md) · [参赛 Bot SDK](starter/README.md) · [牌池与规则来源](rules/README.md)
