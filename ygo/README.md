# CricketArena · 游戏王（MyCard YGOPro 原生内核）1v1 对战与 Mirror 评测平台

> **交接导航**：最新进度、实验记录与下一阶段平台基建清单见 [HANDOFF-20261216.md](HANDOFF-20261216.md)（早期迁移背景保留于 [HANDOFF-20261215.md](HANDOFF-20261215.md)）。

基于 **MyCard YGOPro 原生 `libocgcore.so` + Lua 5.4.8 + 中文卡库（15,250 张卡 / 13,716 张卡效果脚本）+ `!2026.10` 禁限表**，纯 **Python 3.12+ 标准库**运行（零第三方 pip 依赖；已彻底退役旧 `ygo-agent` / Gym / NumPy 依赖，旧 `.cache/ygo` 仅保留作历史对照）。

参赛 Bot 通过 JSONL 混合决策协议运行在 **WSL2 Linux 命名空间 + `libseccomp` 只读沙箱**中（无网络、无写盘、严格隐藏对手手牌/盖牌信息、单步超时/非法动作/单回合单席死循环自动归责判负），并输出可 100% 确定性重放校验且被 YGOPro / MyCard 客户端直接识别的标准 `.yrp` 录像文件（兼容历史 `.yrp2`）。

---

## 快速开始（Windows PowerShell）

在仓库根目录 `C:\WorkSpace\CricketArena` 执行：

```powershell
# 1. 环境自检（检查 Windows 缓存、WSL2 libocgcore.so、卡库、Lua 脚本与 Linux 沙箱）
python ygo/arena.py doctor

# 2. 查看可用牌组及 !2026.10 禁限表合规状态
python ygo/arena.py decks
python ygo/arena.py check-deck starter

# 3. 查卡、字段检索、查看效果提示串与 Lua 脚本
python ygo/arena.py card 码丽丝 --legal-only --limit 5
python ygo/arena.py card show 65681983 --lua
python ygo/arena.py card banlist --tier limited --limit 20

# 4. 运行沙箱 1v1 对局（默认双方使用 starter 牌组与 Bot，种子 42）
python ygo/arena.py duel --seed 42
python ygo/arena.py duel --deck1 starter --bot1 starter --deck2 starter --bot2 battle --seed 42 --out .arena/ygo-mycard/demo-42

# 5. 验证 .yrp / .yrp2 录像确定性重放
python ygo/arena.py replay .arena/ygo-mycard/demo-42/replay.yrp
```

> 历史回归牌组（`.cache/ygo/decks/*.ydk`）因包含 `!2026.10` 禁限变动卡或 Side 中的衍生物，仅用于引擎回归测试；如需调试旧牌表可显式加 `--no-banlist`（或 `--no-shuffle` 固定起手）。

---

## 卡牌与字段查询工具（`ygo/cards_tool.py`）

专为 Coding Agent 与选手从零构筑卡组和编写 Bot 设计，纯标准库 + `sqlite3`，在 Windows、WSL2 和隔离工作区均可直接运行：

```powershell
# 按关键词、字段、类型、种族、属性、等级、攻守及 !2026.10 合法性检索
python ygo/cards_tool.py search 码丽丝 --legal-only --limit 10
python ygo/cards_tool.py search --setcode 巳剑 --type ritual --legal-only
python ygo/cards_tool.py search --type monster,tuner --race dragon --level 1 --legal-only

# 查看单卡完整信息、rule_code/alias、全部 str1..str16 对应的 description=(code<<4)+idx 及 Lua 脚本
python ygo/cards_tool.py show 20938824 --lua

# 查看 !2026.10 禁限表与字段目录
python ygo/cards_tool.py banlist --tier forbidden --limit 20
python ygo/cards_tool.py archetypes 码丽丝
```

---

## 参赛模板与 Bot 开发（`ygo/starter/`）

详见 [参赛 Bot 开发文档](starter/README.md)：

- `ygo/starter/deck.ydk`：合规 `!2026.10` 零件 R4 超量/连接入门卡组（40 主卡 + 10 额外）。
- `ygo/starter/bot/sdk.py`：Python 3.12 标准库自包含 SDK（含混合决策协议封装、`solve_sum` / `solve_tribute` / `solve_zones` 精确求解器）。
- `ygo/starter/bot/main.py`：入门启发式 Bot。
- 基准测试 Bot：`ygo/bots/battle.py`、`ygo/bots/first.py`、`ygo/bots/uniform.py`。

每局输出目录包含：
- `result.json`：对局状态（`finished` / `error`）、胜者（席位 `1`/`2`）、胜因、回合数、步数、终局 LP 及违规判负（`fault`）诊断。
- `public_log.json`：不含对手未公开手牌/盖牌的赛后公开战报，可安全提供给下一轮复盘。
- `replay.yrp`：标准 YGOPro / MyCard `.yrp` 录像（`YRP2` 格式），可直接放入客户端 `replay/` 目录观看或通过 `python ygo/arena.py replay <path>` 验证（同时兼容 `.yrp2`）。
- `decisions.jsonl` / `seat1.ydk` / `seat2.ydk`：组织者侧完整留档（`decisions.jsonl` 仅供组织者排查，不公开给参赛席位）。

---

## DeepSeek API 1v1 Mirror 镜像评测（`ygo/mirror_deepseek.py`）

组织两名同模型镜像选手（`deepseek-a` vs `deepseek-b`），在严格隔离的各自工作区中通过 8 个结构化工具（`search_cards`、`inspect_card`、`read_workspace_file`、`write_workspace_file`、`edit_workspace_file`、`validate_my_deck`、`practice_duel`、`submit_entry`）完成**查卡 → 组牌 → 写 Bot → 沙箱练习调试 → 提交冻结 → 换先后手 1v1 正式赛 → 读取脱敏 `review.json` 复盘改牌**的完整多轮闭环。

### 1. 离线全流程演练（不调用付费 API）

```powershell
python ygo/mirror_deepseek.py --dry-run --rounds 2 --games-per-round 2 --out .arena/ygo-mirror/dry-run-test
```

### 2. 真实 DeepSeek / OpenAI 兼容中转站配置

支持官方 DeepSeek API 或任意 OpenAI 兼容代理/中转站（纯 `urllib.request`，自动规范化 `/`、`/v1`、`/v1/chat/completions`，自动重试 429/502/503/504，并兼容 `reasoning_content` 思考链路回传）。

在环境变量或 `.cache/deepseek.env`（被 Git 忽略，**严禁提交密钥**）中配置：

```dotenv
DEEPSEEK_API_KEY=sk-...
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-chat
```

（同样兼容 `OPENAI_API_KEY` / `OPENAI_BASE_URL` / `OPENAI_MODEL` 或命令行 `--base-url` / `--model` 覆盖。）

运行 2 轮镜像赛（每轮 2 局交换先后手）：

```powershell
python ygo/mirror_deepseek.py --rounds 2 --games-per-round 2 --max-turns 24 --out .arena/ygo-mirror/run-1
```

产出目录结构：
- `work/deepseek-a/`、`work/deepseek-b/`：各席位独立沙箱工作区（路径越界与组织者只读文件写入均被拦截）。
- `round-1/`、`round-2/`：每轮冻结提交快照 `submissions/`、练习对局 `practice/`、正式对局 `games/`（含 `replay.yrp2`）、各席遥测 `telemetry-<seat>.json` 与脱敏赛后复盘 `review.json`。
- `summary.json` 与 `REPORT.md`：总比分、每轮换牌/改代码差异、`.yrp2` 校验结果以及模型遇到的工具/规则摩擦点统计。

---

## 资产位置与依赖

- **Python 依赖**：仅需 Python 3.12+ 标准库（见 [requirements.txt](requirements.txt)）。
- **Windows 本地只读缓存**：`.cache/mycard/{cards.cdb,lflist.conf,client/strings.conf}`。
- **WSL2 (`Ubuntu-24.04`) 运行时**：`~/.local/share/cricketarena-mycard/current/{libocgcore.so,cards.cdb,lflist.conf,script/}`，沙箱依赖 `/usr/bin/unshare` 与 `libseccomp.so.2`。
