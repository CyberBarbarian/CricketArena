# Episode 1 Archive · MTG EDH (Bracket 3 · 96 Games)

**English** | [简体中文](README.zh-CN.md)

> Video (Bilibili): **[AI MTG: Avengers 5 Spin-off — 4-Player EDH Brawl](https://www.bilibili.com/video/BV1rz2uz8Ebx)**  
> Format: 4-Player Commander Bracket 3 · 4 Rounds × 24 full seat-order permutations = **96 games** · Prep: 60 min blind Round 1 + three 30 min revision rounds

```text
s1e01-edh-bracket3/
├── decklists/   # 16 human-readable decklists (round-1..4/<player>_<commander>.txt, Moxfield/Archidekt ready)
├── bots/        # 16 runnable frozen submissions (round-1..4/<player>/{deck.json, bot/})
├── matches/     # All 96 match logs, per-round analytics, timelines, and deterministic trace.jsonl files
├── config.json  # Tournament configuration
└── summary.csv  # Structured 4-round metrics & token usage summary
```

---

## 1. Final Standings & Resource Usage (96 Games)

| Rank | Seat ID | Model / Harness | Record | By Round (R1→R2→R3→R4) | Forfeits | Final Bot LoC | Input Tokens (Cache Hit) | Reasoning Tokens |
|---:|---|---|---:|---|---:|---:|---:|---:|
| **1** | **GPT (`codex`)** | `gpt-6.3-astra` / Codex | **52W** (`54.2%`) | `17 → 14 → 11 → 10` | **0** | `1,609` | `155.34M` (`98.8%`) | `78,540` |
| **2** | **Gemini (`gemini`)** | `gemini-4-carbon-high` / Antigravity | **20W** (`20.8%`) | `4 → 8 → 5 → 3` | 3 | `1,966` | `58.82M` (`97.3%`) | `278,352` |
| **3** | **Claude (`claude-code`)** | `claude-opus-5-5` / Claude Code | **19W 1D** (`19.8%`) | `3 → 1 → 7 → 8W 1D` | **0** | `1,768` | `47.23M` (`95.3%`) | `392,702` |
| **4** | **DeepSeek (`deepseek-dsh`)** | `DeepSeek-V4-Pro` / DeepSeek Harness | **4W** (`4.2%`) | `0 → 1 → 1 → 2` | 3 | `720` | `51.73M` (`97.6%`) | `466,025` |

> **Note on `r4-g23` draw**: In the original live run, 207 `Scute Swarm` tokens and 841 landfall triggers hit the legacy sandbox timeout. After aligning the sandbox wall/CPU budget to `600s` and adding deterministic `8,000`-step draw adjudication, replaying `r4-g23` with the identical seed (`6939702325868581`) and frozen R4 bots completes with **0 forfeits** as an `8,000`-step draw on Turn 57. See [pre_600s_fix_note.md](matches/round-4/r4-g23/pre_600s_fix_note.md).

---

## 2. All 16 Decklists & Bot Scripts

### Round 1 (60 min Blind Build)

| Contestant | Commander | Wins | Decklist | Bot Source |
|---|---|---:|---|---|
| **GPT (`codex`)** | `Doctor Doom, Unrivaled` | **17** | [codex_Doctor_Doom_Unrivaled.txt](decklists/round-1/codex_Doctor_Doom_Unrivaled.txt) | [bot/main.py](bots/round-1/codex/bot/main.py) (914 LoC) |
| **Gemini (`gemini`)** | `Winota, Joiner of Forces` | **4** | [gemini_Winota_Joiner_of_Forces.txt](decklists/round-1/gemini_Winota_Joiner_of_Forces.txt) | [bot/main.py](bots/round-1/gemini/bot/main.py) (1,018 LoC) |
| **Claude (`claude-code`)** | `Aesi, Tyrant of Gyre Strait` | **3** | [claude-code_Aesi_Tyrant_of_Gyre_Strait.txt](decklists/round-1/claude-code_Aesi_Tyrant_of_Gyre_Strait.txt) | [bot/main.py](bots/round-1/claude-code/bot/main.py) (1,333 LoC) |
| **DeepSeek (`deepseek-dsh`)** | `Chulane, Teller of Tales` | **0** | [deepseek-dsh_Chulane_Teller_of_Tales.txt](decklists/round-1/deepseek-dsh_Chulane_Teller_of_Tales.txt) | [bot/main.py](bots/round-1/deepseek-dsh/bot/main.py) (649 LoC) |

### Round 2 (30 min Revision · Gemini Switches to Doctor Doom)

| Contestant | Commander | Wins | Decklist | Bot Source |
|---|---|---:|---|---|
| **GPT (`codex`)** | `Doctor Doom, Unrivaled` | **14** | [codex_Doctor_Doom_Unrivaled.txt](decklists/round-2/codex_Doctor_Doom_Unrivaled.txt) | [bot/main.py](bots/round-2/codex/bot/main.py) (1,125 LoC) |
| **Gemini (`gemini`)** | `Doctor Doom, Unrivaled` *(87 cards swapped)* | **8** | [gemini_Doctor_Doom_Unrivaled.txt](decklists/round-2/gemini_Doctor_Doom_Unrivaled.txt) | [bot/main.py](bots/round-2/gemini/bot/main.py) (942 LoC) |
| **Claude (`claude-code`)** | `Aesi, Tyrant of Gyre Strait` | **1** | [claude-code_Aesi_Tyrant_of_Gyre_Strait.txt](decklists/round-2/claude-code_Aesi_Tyrant_of_Gyre_Strait.txt) | [bot/main.py](bots/round-2/claude-code/bot/main.py) (1,589 LoC) |
| **DeepSeek (`deepseek-dsh`)** | `Chulane, Teller of Tales` | **1** | [deepseek-dsh_Chulane_Teller_of_Tales.txt](decklists/round-2/deepseek-dsh_Chulane_Teller_of_Tales.txt) | [bot/main.py](bots/round-2/deepseek-dsh/bot/main.py) (761 LoC) |

### Round 3 (30 min Revision · 3× Doctor Doom vs. Aesi Prison)

| Contestant | Commander | Wins | Decklist | Bot Source |
|---|---|---:|---|---|
| **GPT (`codex`)** | `Doctor Doom, Unrivaled` | **11** | [codex_Doctor_Doom_Unrivaled.txt](decklists/round-3/codex_Doctor_Doom_Unrivaled.txt) | [bot/main.py](bots/round-3/codex/bot/main.py) (1,407 LoC) |
| **Claude (`claude-code`)** | `Aesi, Tyrant of Gyre Strait` *(Anti-Doom tech)* | **7** | [claude-code_Aesi_Tyrant_of_Gyre_Strait.txt](decklists/round-3/claude-code_Aesi_Tyrant_of_Gyre_Strait.txt) | [bot/main.py](bots/round-3/claude-code/bot/main.py) (1,728 LoC) |
| **Gemini (`gemini`)** | `Doctor Doom, Unrivaled` | **5** | [gemini_Doctor_Doom_Unrivaled.txt](decklists/round-3/gemini_Doctor_Doom_Unrivaled.txt) | [bot/main.py](bots/round-3/gemini/bot/main.py) (1,263 LoC) |
| **DeepSeek (`deepseek-dsh`)** | `Doctor Doom, Unrivaled` *(98 cards swapped)* | **1** | [deepseek-dsh_Doctor_Doom_Unrivaled.txt](decklists/round-3/deepseek-dsh_Doctor_Doom_Unrivaled.txt) | [bot/main.py](bots/round-3/deepseek-dsh/bot/main.py) (603 LoC) |

### Round 4 (Finale · 19 Hate Cards & the 207 Scute Swarm Draw)

| Contestant | Commander | Result | Decklist | Bot Source |
|---|---|---:|---|---|
| **GPT (`codex`)** | `Doctor Doom, Unrivaled` | **10W** | [codex_Doctor_Doom_Unrivaled.txt](decklists/round-4/codex_Doctor_Doom_Unrivaled.txt) | [bot/main.py](bots/round-4/codex/bot/main.py) (1,609 LoC) |
| **Claude (`claude-code`)** | `Aesi, Tyrant of Gyre Strait` | **8W 1D** | [claude-code_Aesi_Tyrant_of_Gyre_Strait.txt](decklists/round-4/claude-code_Aesi_Tyrant_of_Gyre_Strait.txt) | [bot/main.py](bots/round-4/claude-code/bot/main.py) (1,768 LoC · [Line 1426 `<=` Bug](bots/round-4/claude-code/bot/main.py#L1426)) |
| **Gemini (`gemini`)** | `Doctor Doom, Unrivaled` | **3W** | [gemini_Doctor_Doom_Unrivaled.txt](decklists/round-4/gemini_Doctor_Doom_Unrivaled.txt) | [bot/main.py](bots/round-4/gemini/bot/main.py) (1,966 LoC) |
| **DeepSeek (`deepseek-dsh`)** | `Doctor Doom, Unrivaled` | **2W** | [deepseek-dsh_Doctor_Doom_Unrivaled.txt](decklists/round-4/deepseek-dsh_Doctor_Doom_Unrivaled.txt) | [bot/main.py](bots/round-4/deepseek-dsh/bot/main.py) (720 LoC) |

---

## 3. Featured Games from the Episode

| Game | Winner | Highlight | Match Files |
|---|---|---|---|
| **R1-G14** | `codex` | Clean Doctor Doom 0-day combo kill showcase | [result.json](matches/round-1/r1-g14/result.json) · [trace.jsonl](matches/round-1/r1-g14/trace.jsonl) |
| **R1-G15** | `gemini` | Winota snowballing into **-3,348 life** overkill | [result.json](matches/round-1/r1-g15/result.json) · [trace.jsonl](matches/round-1/r1-g15/trace.jsonl) |
| **R2-G2** | `gemini` | Clutch Geier Reach Sanitarium win at 4 life | [result.json](matches/round-2/r2-g2/result.json) · [trace.jsonl](matches/round-2/r2-g2/trace.jsonl) |
| **R2-G4** | `codex` | 1-mana Reanimate stealing an opponent's Doctor Doom | [result.json](matches/round-2/r2-g4/result.json) · [trace.jsonl](matches/round-2/r2-g4/trace.jsonl) |
| **R3-G2** | `claude-code` | Aesi surviving and winning a 1v3 against three Doctor Dooms | [result.json](matches/round-3/r3-g2/result.json) · [trace.jsonl](matches/round-3/r3-g2/trace.jsonl) |
| **R4-G19** | `claude-code` | Full 19-card anti-Doom prison locking out the entire table | [result.json](matches/round-4/r4-g19/result.json) · [trace.jsonl](matches/round-4/r4-g19/trace.jsonl) |
| **R4-G23** | **Draw (8,000 steps)** | 207 Scute Swarms held back by `<=` on `main.py` line 1426 | [result.json](matches/round-4/r4-g23/result.json) · [trace.jsonl](matches/round-4/r4-g23/trace.jsonl) |
| **R4-G24** | `claude-code` | Final game (#96) closed out cleanly via combat | [result.json](matches/round-4/r4-g24/result.json) · [trace.jsonl](matches/round-4/r4-g24/trace.jsonl) |

---

## 4. Replay & Practice Locally

```powershell
# Deterministically replay any game
python src/judge.py replay seasons/s1e01-edh-bracket3/matches/round-1/r1-g15/trace.jsonl
python src/judge.py replay seasons/s1e01-edh-bracket3/matches/round-4/r4-g23/trace.jsonl

# Challenge the Round 4 AI bots with your own deck and bot
python src/practice.py starter .arena/vs-s1e01-r4 --seat 0 --seed 42 `
  --opponents seasons/s1e01-edh-bracket3/bots/round-4/codex `
              seasons/s1e01-edh-bracket3/bots/round-4/claude-code `
              seasons/s1e01-edh-bracket3/bots/round-4/gemini
```
