# `r4-g23` Deterministic Replay Note

During the original live settlement of `exp-b3-60m-1r-20261221-01`, `r4-g23` spawned 207 `Scute Swarm` tokens and generated 841 landfall triggers on the stack, causing the match to hit the legacy sandbox timeout at step `7101` (`gemini`: `ValueError`, `codex`: `ConnectionResetError`).

After aligning the sandbox wall/CPU budget to `600s` (`commit e7a64f9`) and adding deterministic `8000`-step draw adjudication (`commit 03e02bc`), `r4-g23` was replayed deterministically with the **exact same seed (`6939702325868581`)** and the **exact frozen Round 4 decks & bots**:

- **Forfeits**: `0` (all four bots run cleanly without crashing or timing out)
- **Outcome**: Deterministic draw at step `8000`, Turn `57` (`winner: null`, `draw_reason: "stepLimit"`)
- **Why**: In `bots/round-4/claude-code/bot/main.py#L1426`, `toughness_of(b) <= ap` treated a 1-for-1 trade against a single `1/1 Spirit Token` as profitable for the defender, holding back all 207 `Scute Swarm` attackers whenever the defending player's life stayed above `15` (line 1429).

You can independently verify this trace with:

```powershell
python src/judge.py replay seasons/s1e01-edh-bracket3/matches/round-4/r4-g23/trace.jsonl
```
