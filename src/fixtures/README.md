# 四人统帅测试牌组

这四份手工编排的牌表各有 1 张主将、33 张基本地、4 张非基本地和 62 张其他牌。每套含 68 个不同英文牌名。它们用于测试对局流程，未做强度配平。

| 牌表 | 主将 | 策略 |
| --- | --- | --- |
| [elves](elves.json) | Marwyn, the Nurturer | 精灵加速，铺开场面后以群体强化结束战斗 |
| [goblins](goblins.json) | Krenko, Tin Street Kingpin | 鬼怪衍生物、进场伤害与直伤 |
| [soldiers](soldiers.json) | Darien, King of Kjeldor | 士兵增援、全场强化与单体去除 |
| [drakes](drakes.json) | Talrand, Sky Summoner | 过牌、回手、反击，辅以飞行衍生物 |

完成仓库的引擎和牌池准备后，在根目录运行以下命令。

```powershell
python -m fixtures.exercise
```

程序按上表顺序给四个座位各复制一份本地 `starter/bot`，固定使用种子 42，可用 `--seed` 更换。它直接启动可信代码，勿替换成不可信参赛程序。它不使用赛季数据库，不提交成绩。可用 `--out` 指定尚不存在的输出目录，默认写入 `.arena/fixtures-日期-时间/`。其中的 `trace.jsonl` 含隐藏信息，须保密。

输出 `replay_verified: true` 表示已按同一引擎和牌组快照重放至终局，逐步校验轨迹并核对胜者与公开日志。示例策略只使用部分可行动作，可能选错目标或违反复杂攻防约束。一次成功不能说明每张牌的规则或所有随机种子都通过验证。
