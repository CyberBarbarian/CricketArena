# 独弈客户端回放兼容性调查与参数化流水线

2026-12-15 起，CricketArena 本地调查与离线回放/渲染流水线。目标是让独弈（Solo Arcanum 0.4.6）原生规则程序与多人牌桌预览渲染器回放任意 CricketArena 指挥官对局轨迹（2 人或 4 人）。

## 参数化 CLI 工作流

三条脚本均支持 `argparse` 命令行参数；**不传参数时默认保持与原版第一轮第一局（`.arena/showcase/round-1/r1-g1/trace.jsonl` → `.arena/solo-r1-g1/`）完全兼容**。

1. **生成并校验 `.atrec`（`tools/solo_replay.py`）**
   - 参数：
     - `--trace <path>`：输入 `trace.jsonl`（默认 `.arena/showcase/round-1/r1-g1/trace.jsonl`）。
     - `--out <dir>`：输出目录，写入 `<game_id>.atrec` 与 `validation.json`（默认 `.arena/solo-<game_id>`，默认示例轨迹对应 `.arena/solo-r1-g1`）。
     - `--runtime <dir>`：独弈运行时目录（默认 `%LOCALAPPDATA%\Solo Arcanum\runtime`）。
     - `--cache <dir>`：隔离卡库与补丁覆盖目录（默认 `.cache/solo/library`）。
     - `--card-source <dir>`：可选额外卡牌脚本来源（可重复；默认按序搜索 `.cache/sa-engine/cards` 与 `.cache/arcane`）。
   - 行为：
     - 从 `trace.jsonl` 首行动态读取 `game.id`、`game.seats`、`decks` 与 `game.seed`，反推比赛种子并按 SplitMix64 规则计算先手选择席位（`chooseFirst`），自动处理 4 席混战（`ffa`）与 2 席单挑（`duel`）以及各席主将对象编号重映射。
     - 先用独弈原装卡库执行 `--atrec-probe`。若原装卡库缺失牌表脚本或脚本版本与平台锁定卡库存在差异，则自动将缺失/更新脚本从 CricketArena 锁定卡库复制到 `--cache` 隔离覆盖目录（**绝不修改独弈安装目录**），并把补卡清单写入 `validation.json` 的 `patched_cards` / `patched_tokens` 字段。
     - 通过 `--atrec-samples` 逐条核对每一步决策的 `(turn, seat)` 序列以及终局胜者。

2. **恢复原生局面帧（`tools/solo_frames.py`）**
   - 参数：
     - `--trace <path>`：输入 `trace.jsonl`（默认同上）。
     - `--out <dir>`：包含 `<game_id>.atrec` 与 `validation.json` 的目录（默认 `.arena/solo-<game_id>`）。
     - `--workers <int>`：并行 `--standby` 恢复线程数（默认 `2`）。
     - `--runtime <dir>` / `--cache <dir>`：可选运行时与隔离缓存路径。
   - 行为：
     - 动态读取 `<out>/<game_id>.atrec` 与 `<out>/validation.json`，校验 SHA-256，使用原生 `--standby` 的 `resumeJournal` + `pause` + `resync` 逐点恢复局面（支持 4 席 `freeForAll` 与 2 席 `duel`）。若 AI 在暂停前行动，逐项核对行动者与动作，否则丢弃该帧。
     - 输出 `<out>/<game_id>-frames.atrec` 与 `<out>/frames.json`（记录动态 `game_id`、`seats`、`commanders`、`frame_steps`、`turns`、`winners` 等元数据）。包中含有手牌与本地路径等私有数据，不宜直接公开。

3. **离屏预览渲染 MP4（`tools/solo_render.py`）**
   - 前置：从本机 VS 2022 Build Tools 和 Windows SDK 运行 `./tools/build_solo_capture.ps1 -Surface` 构建 `.cache/solo/surface.exe`（需先将 `Microsoft.Web.WebView2 1.0.2903.40` NuGet 包展开到 `.cache/solo/webview2`）；Python 依赖 `brotli`、`numpy` 和 `imageio-ffmpeg`。
   - 参数：
     - `--out <dir>`：包含 `<game_id>-frames.atrec` 与 `frames.json` 的目录（默认 `.arena/solo-r1-g1`）。
     - `--output-mp4 <path>`：输出视频路径（默认 `<out>/<game_id>-solo.mp4`）。
     - `--check`：仅渲染最多 4 张抽样预览图 `preview-*.jpg` 到 `--out`，不编码完整视频。
     - `--fps <int>`：输出帧率（默认 `25`）。
   - 行为：
     - 从 `frames.json` / `validation.json`（或 `.atrec` 头部的牌表名称）动态读取各席位名称，不再硬编码示例席位名。
     - 通过离屏 WebView2 表面调用客户端预览接口并经 `ffmpeg` 叠加回合与各席生命字幕，输出后做全帧黑屏/报错面板对比度校验。

### 示例：渲染 Bracket 3 锦标赛对局 `r1-g21`

在 Windows PowerShell 5.1 中运行（仓库根目录）：

```powershell
$env:PYTHONUTF8 = '1'

# 1. 转换轨迹并做原生规则引擎全量校验（自动检测并隔离补充缺失/差异脚本）
python tools/solo_replay.py `
  --trace .arena/exp-b3-60m30m-20261219-01/round-1/r1-g21/trace.jsonl `
  --out .arena/solo-exp-b3-r1-g21

# 2. 恢复原生局面帧，生成 r1-g21-frames.atrec 与 frames.json
python tools/solo_frames.py `
  --trace .arena/exp-b3-60m30m-20261219-01/round-1/r1-g21/trace.jsonl `
  --out .arena/solo-exp-b3-r1-g21 `
  --workers 4

# 3a. 可选：先抽样渲染检查图（输出 preview-0..3.jpg 到 --out）
python tools/solo_render.py --out .arena/solo-exp-b3-r1-g21 --check

# 3b. 离屏渲染完整 MP4（默认输出 .arena/solo-exp-b3-r1-g21/r1-g21-solo.mp4）
python tools/solo_render.py `
  --out .arena/solo-exp-b3-r1-g21 `
  --output-mp4 .arena/solo-exp-b3-r1-g21/r1-g21-solo.mp4 `
  --fps 25
```

> 离线单元测试（无需安装独弈客户端）：`python -m unittest test_solo_pipeline -v`

---

## 第一轮第一局的离屏成片（历史基线记录）

Windows 0.4.6 的规则程序接受 `--standby`。四人局的启动消息需要 `command=start_match` 和 `localMode=freeForAll`；原来的 `type=start` 与 `localMode=ffa` 虽能通过日志分析工具，直接用于本地续局却不能正确建立四人桌。

1. 从仓库根目录运行 `python tools/solo_replay.py`，还原动作日志，保留原装与隔离补卡两次检查结果。
2. 运行 `python tools/solo_frames.py`，输出 `.arena/solo-r1-g1/r1-g1-frames.atrec` 和 `frames.json`。
3. 构建离屏渲染表面 `./tools/build_solo_capture.ps1 -Surface`。
4. 运行 `python tools/solo_render.py`，输出 `.arena/solo-r1-g1/r1-g1-solo.mp4`（可加 `--check` 只渲染抽样检查图）。窗口使用独立 WebView2 配置，在可视范围外渲染，只取该渲染表面的图像，不抓取显示器，无需操作输入设备。

视频使用原版多人桌的聚焦视角，战斗时优先显示攻守双方。顶部叠加平台回合、各席名称和生命。平台回合按每位牌手的回合累加，原版桌面另有自己的轮次计数。原始记录没有思考时长，视频使用编排后的节奏，未录音。没有安装额外卡图包，牌面由本机资源决定。

此链路复用客户端渲染器，不依赖大厅的「回放」按钮。大厅能否识别该文件、拖动进度或导出 MP4 仍未验证。下方为前期记录。

## 第一次后台实测

Windows 0.4.6 的原生引擎能够重演第一轮第一局。原装卡库缺少 Odric, Master Tactician，直接使用会报 BadDeck。把 34,154 份原装脚本复制到独立目录，再从平台锁定的 sa-engine 加入该牌脚本后，原生工具完成对局。没有替换套牌里的牌，也没有改安装目录或写入回放库。

- gzip JSONL 包含四副牌、原生启动参数、选择先手和 1,289 条游戏动作。转换时反推比赛种子，并处理每席主将由首个对象变成最后一个对象的编号差异。时间戳统一置零，没有实际思考时长。
- `--atrec-samples` 提取的每个决定均与原局回合和行动席位相符。`--atrec-probe` 把分析区间设在终局之后，仍重演至 3 号席精灵获胜。没有逐帧比较隐藏状态。
- 客户端打开记录后通过 `match_record_frame` 按步请求状态。本文件只写入动作日志，尚未验证客户端能否据此重建画面、列入回放库或跳转。未操作桌面。

## 初期静态调查（安装前）

从[官网下载清单](https://samtg.app/releases.json)取得 [Windows x64 0.4.6 安装包](https://cargo.samtg.app/releases/0.4.6/Solo%20Arcanum_0.4.6_x64-setup.exe)。本地 SHA-256 为 `C2D4F031ABE80FD7D9BC695B5CC09EA409D24F60307757112F071B8E363C1EA3`。清单未提供此包的摘要，文件未签名。Bandizip 解出部分文件时报告长度与归档头不符。以下为可读取的界面资源、随包声明和提示文本所显示的功能，未安装、运行或修改客户端。安卓 0.4.11 下载件摘要与清单不一致，未用于结论。

## 可用部分

- 正式版的回放库资源 `replay-library-Dwq0-jmK.js` 提供人机、联机记录、保留数量、定位文件及播放操作，并含混战、指挥官等标签。默认自动记局。人机可查看手牌与牌库，联机客机仅有本方视角。四人全知回放能力尚待实测。
- 主界面资源 `index-gXpfkxxe.js` 分别描述自动记录和可选 MP4 录像。原生录屏是否能录制历史回放尚未验证。客户端提示聊天不会写入对局记录，节目字幕需另存。正式包还有独立的多人牌桌资源。
- 可见记录标识 `arcane-table-record`、文件头缺失提示、旧 Java 局不兼容提示，以及读取记录、按步取帧的操作名。它们提示需要客户端层的记录封装，不足以推出文件扩展名、结构或对外接口。回放库里未发现通用导入按钮。
- 随包 LICENSE.txt 第 2、4 节区分开源规则部分与客户端其他原创部分，说明对局记录保存在本机。优先做数据兼容，不分发原版 UI。原版[玩法页](https://samtg.app/modes)也说明支持好友旁观，可用于未来由客户端主持的局。

## 后续客户端验证参考

1. 从独弈「对局回放」选一局本地四人指挥官人机局，点「文件」定位记录，复制原记录包。无需 MP4、账号文件、诊断包或整份用户目录。保留原始文件名和版本号。
2. 对照 [engine/src/main.rs](engine/src/main.rs) 的四席顺序、0 号先手、牌表排序、种子、主将入区和起手流程。检查记录保存的是可重演的初始参数、引擎动作还是客户端专属帧。尤其注意对象编号和随机数序列可能随独弈版本变化。
3. [judge.py](judge.py) 保留了完整动作轨迹，位于 `.arena/<season>/round-*/r*-g*/trace.jsonl`。使用这些私有记录作为转换输入。网页 timeline.json 只含抽样公开信息，缺少牌序、手牌和逐步选择。
4. 先对一局在独立测试目录验证能否列出记录、加载、逐步前进、跳转和到达同一终局。对照首次调度、施法、阻挡、淘汰、胜者。若原版仅接受客户端专属状态且无法从轨迹还原，则保留现有引擎重放，另做观战视图。未完成上述验证前，不能宣称现有录像可直接导入。
