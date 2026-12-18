# 编写你的游戏王（Yu-Gi-Oh!）Bot

复制整个 `ygo/starter/` 目录作为参赛起点：

- `deck.ydk`：参赛卡组（`#main` 40–60 张，`#extra` 0–15 张，默认遵守 `!2026.10` 禁限表）。示例为 40 主卡 + 10 额外卡的**零件 R4 超量/连接**合法卡组。
- `bot/main.py`：在 `decide(p: sdk.Prompt)` 中编写你的决策逻辑。
- `bot/sdk.py`：仅依赖 Python 3.12 标准库的自包含 SDK，随 `bot/` 一起运行在只读沙箱 `/bot` 中。请保留 `main.py` 顶部的 `sys.path.insert(0, str(Path(__file__).resolve().parent))`，确保隔离模式（`python3 -I`）下能正常导入同目录模块。

## 进程接口（JSONL，protocol v1）

裁判程序 `ygo/judge.py` 以子进程（默认 Linux 沙箱，禁网络、禁写盘、只读 `/bot`、单步超时 10 秒）运行 `main.py`：

- `stdin`：每行一个 UTF-8 JSON 决策请求。
- `stdout`：每行一个 JSON 回复 `{"action": <reply>}`。
- 读到 EOF 正常退出。`sdk.run(decide)` 自动完成读写、包装与刷新。

> **违规判负（Forfeit）**：若 Bot 单步超时、进程崩溃/提前 EOF、输出非法 JSON、返回越界/不合法回复或触发引擎 `MSG_RETRY`，裁判将直接判定该席位弃权负，并把故障详情记录在 `result.json` 与 `public_log.json` 中。

## 请求字段（`Prompt` 属性）

`sdk.Prompt(request)` 提供以下常用字段与方法：

| 属性 / 方法 | 说明 |
| --- | --- |
| `p.seat` / `p.player` / `p.opponent` | 平台席位 `1`/`2`，原生玩家索引 `0`/`1` 及对手索引 `1 - player` |
| `p.step` / `p.turn` / `p.turn_player` | 当前决策步数、回合数、当前回合玩家（`0`/`1`） |
| `p.phase` / `p.phase_name` | 当前阶段位标志与名称（`main1`、`battle_step`、`main2` 等） |
| `p.lp` / `p.my_lp` / `p.opp_lp` | 双方生命值 `[lp0, lp1]` |
| `p.select_hint` / `p.last_hint` | 当前选择提示码（如 `HINTMSG_DESTROY=502`、`HINTMSG_ATOHAND=506`） |
| `p.current_chain` | 当前连锁列表（按连锁序号排列，含 `code`、`controller`、`description`、`targets`、`negated`） |
| `p.zones` / `p.me` / `p.opp` | 严格隐藏对手不可见信息的盘面快照（`hand`、`monsters`、`spells`、`grave`、`banished`、`extra`、`deck_count`） |
| `p.prompt` / `p.msg` | 当前原生决策消息对象及消息名 |
| `p.options` / `p.pool` | 离散选项列表或结构化候选卡池 |
| `p.recent_events` | 自上次决策以来本方可见的新增事件（对手盖牌/手牌已脱敏为 `code=0`） |
| `p.default_reply()` | 对任意 20 种决策消息返回保底合法回复 |

## 混合决策协议（Hybrid Decision Protocol）

本协议不进行 4096 截断式的组合预枚举，按消息类型分为**离散选择**与**结构化选择**：

### 1. 离散选择（`options` 列表）

适用于：`select_idlecmd`、`select_battlecmd`、`select_chain`、`select_effectyn`、`select_yesno`、`select_position`、`select_option`、`rock_paper_scissors`、`announce_number`。

- 读取 `p.options`（或用 `p.actions("attack")`、`p.find("end")` 筛选）。
- 返回 `sdk.pick(i)`（即 `{"index": i}`，裁判也兼容整数 `i` 或 `{"kind": "pick", "index": i}`）。

### 2. 结构化选择

| `p.msg` | 请求关键字段 | 合法回复（SDK 辅助函数） |
| --- | --- | --- |
| `select_card` | `pool`, `min`, `max`, `cancelable` | `sdk.pick_indices([i0, ...])` 或 `sdk.cancel()`（仅当 `cancelable=True`） |
| `select_tribute` | `pool`（含 `tribute` 权值）, `min`, `max`, `cancelable` | `sdk.pick_indices(sdk.solve_tribute(p.prompt))` 或 `sdk.cancel()` |
| `select_sum` | `at_least`, `goal`, `min`, `max`, `mandatory`, `pool`（含 `values`） | `sdk.pick_indices(sdk.solve_sum(p.prompt))`（`pool` 下标；精确匹配同调/仪式规则） |
| `select_unselect_card` | `select_pool`, `unselect_pool`, `min`, `max`, `finishable`, `cancelable` | `sdk.pick(i)`（`0..len(select)+len(unselect)-1`）、`sdk.finish()` 或 `sdk.cancel()` |
| `select_place` / `select_disfield` | `count`, `mask`, `selectable_zones` | `sdk.pick_zones(sdk.solve_zones(p.prompt))`（自动遵守额外怪兽区互锁）或 `sdk.cancel()`（仅当 `count==0`） |
| `select_counter` | `counter_type`, `count`, `pool`（含 `available`） | `sdk.pick_counters(sdk.solve_counters(p.prompt))` |
| `sort_card` | `pool` | `sdk.sort_order([i0, ...])` 或 `sdk.sort_auto()` |
| `announce_race` / `announce_attrib` | `count`, `available_mask`, `available_bits` | `sdk.declare_mask(m)` 或 `sdk.declare_bits([b0, ...])` |
| `announce_card` | `opcodes`, `declarable_codes` | `sdk.declare_card(code)`（从 `declarable_codes` 中挑选合法卡号） |

## 常用提示与调试

- **隐藏信息**：对手未公开的手牌、卡组、盖放怪兽/魔陷、里侧除外及里侧额外卡，在 `zones`、`prompt`、`recent_events` 中 `code` 均为 `0`。请勿假设可以读取对手盖牌。
- **卡密与效果描述 ID**：使用查卡工具可查看每张卡的 `str1..str16` 对应的 `description = (code << 4) + idx`，在 `select_idlecmd` / `select_chain` / `select_option` 中精准区分①②③效果。
- **沙箱限制**：运行在只读 `/bot` 中，不能访问卡库文件、网络或外部路径。若需要卡名/ATK 等静态策略表，可将你卡组相关的常量直接写入 `bot/` 内的 Python 模块中。
