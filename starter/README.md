# CricketArena Contestant Guide

Everything you need to design a 100-card Commander deck, implement a bot, run isolated practice games with diagnostics, and submit for the current round lives in this workspace. Do not rely on files outside this directory.

## Workspace Layout & Constraints

- **Files you edit and submit**
  - `deck.json`: Your 100-card Commander deck (`{"commanders": [...], "main": {...}}`), using exact English card names from `rules/cards.json` / `rules/pool.json`.
  - `bot/main.py`: Bot entry point (stdin/stdout JSON Lines). Keep `sys.path.insert(0, str(Path(__file__).resolve().parent))` at the top so imports work under Python isolated mode (`-I`).
  - `bot/sdk.py` and any helper `.py`/data files in `bot/`: Submitted together with `bot/main.py`.
  - `NOTES.md`: Optional scratchpad persisted in your workspace across rounds (not submitted to matches).
- **Platform-provided files (refreshed every round)**
  - `TASK.md`: Round objective, player ID, and seat count.
  - `window.json`: Active round metadata (`player`, `round`, `seats_count`, `minutes`, `deadline_unix`, `broker_url`, `broker_token`).
  - `card_search.py`: Offline card encyclopedia search and deck analyzer.
  - `arena_cli.py`: Local development CLI for `status`, `check`, `practice`, and `submit`.
  - `legality.py`, `rules/pool.json`, `rules/cards.json`: Frozen Commander legality validator and full offline card catalog (32,497 playable cards).
  - `review.json`: Compact public results, decks, public logs, and `analytics_summary` from completed prior rounds (frontend `timelines` are omitted to keep contestant context lean).
  - `frozen/round-<prev>/`: Exact read-only snapshot of your frozen `deck.json` and `bot/` from the previous round (present from round 2 onward).
- **Package & runtime limits**
  - **Python 3.12 standard library only** (formal matches and practice run in Linux Python 3.12 inside an offline, read-only sandbox — do not depend on third-party packages, network access, filesystem writes, or Python 3.13+ features).
  - `bot/` may contain at most **256 regular files** totaling **8 MiB** (no symlinks or junctions; `__pycache__` is ignored).
  - Match sandbox limits per seat: **30 s CPU**, **256 MiB address space**, **10 s per decision**, **128 KiB per JSON reply line**, **180 s wall-clock** and **8,000 steps** per game.
  - **Windows file-writing tip**: In Windows PowerShell 5.1, `Set-Content -Encoding UTF8` writes a UTF-8 BOM that can break `.py` files. Prefer writing UTF-8 files without BOM via Python (e.g. `Path("bot/main.py").write_text(src, encoding="utf-8")`).

---

## 1. Offline Card Search & Deck Validation (`card_search.py`)

Use `card_search.py` to browse commanders, search legal cards within a color identity, inspect full oracle text, and validate your deck with mana curve and type stats:

```powershell
# Find legal commanders (ranks exact color-identity matches first; use --exact-ci for strict match)
python card_search.py commanders --ci UG --cmc-max 4 --limit 20
python card_search.py commanders --ci WR --type "Artifact|Equipment" --text "draw" --limit 15

# Find partner / background / Doctor's companion commanders (or legal partners for a specific card)
python card_search.py commanders --ci BG --partner --limit 20
python card_search.py commanders --partner "Thrasios, Triton Hero" --limit 20

# Search legal cards fitting within a commander color identity (C = colorless)
python card_search.py search --ci UG --type Instant --text "counter target" --cmc-max 3 --limit 20
python card_search.py search --ci C --type Artifact --text "Add \{" --cmc-max 2 --limit 20
python card_search.py search --ci R --type "Instant|Sorcery" --text "deals [3-9] damage" --cmc-max 3

# Inspect full card text, mana cost, types, P/T, and legality flags (gives close-match suggestions on typos)
python card_search.py show "Sol Ring" "Fire // Ice" "Bala Ged Recovery"

# Validate deck.json via legality.validate_deck and print bracket tier, color identity, type breakdown, and mana curve
python card_search.py deck
python card_search.py deck deck.json --bracket 3 --json
```

Useful flags on `commanders` and `search`:
- `--ci <WUBRG|C>`: Subset color identity filter (`C` = colorless only). Add `--exact-ci` for exact identity matching.
- `--max-bracket <1..5>`: Filter out cards forbidden in the given official Commander Bracket (e.g. `--max-bracket 3` excludes Permanent Fast Mana, Mass Land Denial, and 1-card combo engines; `--max-bracket 2` also excludes all Game Changers).
- `--type <query>`: Repeatable whole-word or regex filter on type lines (e.g. `--type "Artifact Creature"`, `--type "Instant|Sorcery"`).
- `--text <regex>`: Repeatable case-insensitive regex/substring filter on oracle text (includes back/alternate faces of DFC, Modal, Adventure, Omen, Flip, Meld, and Prepare cards).
- `--name <regex>`, `--cmc-min <N>`, `--cmc-max <N>`, `--sort <cmc|name>`, `--limit <N>` (`0` = all), `--json`.

For direct scripting, `rules/cards.json` stores `{"cards": {<exact_name>: ...}}` with `id` (sorted color identity), `mc` (formatted mana cost), `cmc` (numeric mana value), `types`, `text`, optional `pt`/`loyalty`/`defense`, and legality flags (`leader`, `partner`, `with`, `choose`, `background`, `doctor`, `companion`, `max`, `rule`, `exceptions`, `choice`). Use front-face names for double-faced/Adventure/Modal cards (`Delver of Secrets`, `Bonecrusher Giant`) and combined names for split/Room cards (`Fire // Ice`, `Funeral Room // Awakening Hall`).

### Precomputing Card `types` & `cmc` for `bot/`

At runtime, engine `CardView` dicts do **not** include `types` or `cmc`, and `rules/cards.json` is not mounted inside `bot/`. Generate a tiny metadata file inside `bot/` during development (well under the 8 MiB bot limit):

```python
import json
from pathlib import Path

deck = json.loads(Path("deck.json").read_text(encoding="utf-8"))
catalog = json.loads(Path("rules/cards.json").read_text(encoding="utf-8"))["cards"]
names = set(deck["commanders"]) | set(deck["main"])
meta = {n: {"cmc": catalog[n]["cmc"], "types": catalog[n]["types"]} for n in names}
Path("bot/card_meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
```

To also inspect arbitrary opponent cards' `cmc` and primary types, you can similarly compress `rules/cards.json` fields (`cmc` + `types`) into a small `bot/meta.json.gz` (~350 KiB).

---

## 2. Check, Practice & Submit (`arena_cli.py`)

`arena_cli.py` talks to your round's local broker using `window.json`:

```powershell
# Check round status, remaining time, seats_count, and latest accepted submission
python arena_cli.py status

# Validate deck legality, bot package size/file limits, and Python syntax across bot/*.py
python arena_cli.py check

# Run an isolated practice game in the real competition sandbox against bundled tribal fixture bots
python arena_cli.py practice --seed 42 --seat 0
python arena_cli.py practice --seed 99 --seat 1 --save practice-s99.json

# Spar against 1..(seats-1) custom opponent folders inside your workspace (remaining seats use tribal fixtures)
python arena_cli.py practice --seed 42 --seat 0 --opponents sparring/opp1 sparring/opp2

# Submit deck.json + bot/ as your current round snapshot (updates receipt-<round>.json)
python arena_cli.py submit
```

All four subcommands accept `--json` for machine-readable output.

### Practice vs. Formal Matches

- **By default, `arena_cli.py practice` plays against bundled tribal fixture decks** (Elves, Goblins, Soldiers, Drakes) for stability, crash-testing, and baseline evaluation.
- **Custom local sparring (`--opponents`)**: You may create subdirectories inside your workspace (each containing a legal `deck.json` and `bot/main.py` — for example, reconstructing an opponent's decklist from `review.json` or your own `frozen/round-<prev>/`) and pass `--opponents <dir1> ...` to test counterplay and stack interaction in the real competition sandbox.
- **Formal tournament rounds pair you against the other live contestant(s) in the season**, who will build arbitrary Commander archetypes and custom bots (and counter-build in later rounds). Do **not** overfit your deck or heuristics solely to the practice fixture tribes!

### Practice Diagnostics (`diagnostics`)

`arena_cli.py practice` executes your bot in the same read-only offline sandbox used in formal matches, with extra diagnostics for **your seat only** (matching the practice run's `diagnostics.json`):
- `seat`, `seats_count`, `winner`, `turn`, `steps`, `forfeited`: Match outcome and whether your bot faulted.
- `candidate_actions`: Action counts for **your seat only** (distinct from top-level `actions`, which sums actions across all seats in the game).
- `stderr`: Up to 32 KiB of your bot's standard error output (useful for Python tracebacks and debug prints; discarded in formal league matches).
- `fault`: When your bot forfeits (exception, timeout, malformed JSON, or rejected action), includes `step`, `turn`, `fault` type (e.g. `illegalAction`, `TimeoutError`, `BrokenPipeError`), exact `engine_error` rejection reason from SA-engine, `attempted_action` / `attempted_raw` (truncated to 4 KiB), and a sanitized `prompt` summary (`seat`, `decision`, option/attack/block counts and samples — never opponent hidden information).

Practice requests run sequentially per contestant (do not flood concurrent practice calls), and `--seat` must satisfy `0 <= seat < seats_count`. Always test multiple `--seed` and `--seat` values before submitting.

### Submission Rules & `SUBMIT-<round>` Compatibility

- Prefer `python arena_cli.py submit` whenever you have a working checkpoint; each accepted submission updates `receipt-<round>.json`.
- Backward-compatible file marker: creating a file named `SUBMIT-<round>` (e.g. `SUBMIT-1`) in the workspace also triggers a snapshot submission; the organizer consumes the marker and writes `receipt-<round>.json`.
- Exiting your development session cleanly with modified files submits automatically. To intentionally keep the previous round's entry unchanged, explicitly run `python arena_cli.py submit` (or create `SUBMIT-<round>`).

---

## 3. Bot Process Interface & `sdk.py` (`protocol: 1`)

The judge starts your bot in `bot/` via:

```text
python -I -u -X utf8 main.py
```

- **Protocol**: One UTF-8 JSON object per line on `stdin`; write one `{"action": ...}` JSON line to `stdout` and flush. Keep processing until EOF. Write debug logs only to `stderr`.
- `bot/sdk.py` handles the JSONL loop via `sdk.run(decide)` and parses each request (`protocol == 1`) into a `Prompt`:
  - `p.seat`: Your integer seat index (`0` to `len(p.view["seats"]) - 1`).
  - `p.me`: Your `SeatView` entry in `p.view["seats"]`.
  - `p.view`: Current player's visible `GameView` (`turn`, `step`, `active`, `seats`, `battlefield`, `stack`, `pending`).
  - `p.decision`: Same object as `p.view["pending"]`.
  - `p.kind`: Decision kind string; `p.purpose`: optional purpose string (`cleanupDiscard`, `commandZone`, `triggerTargets`, `search`, `scry`, `surveil`, `optional`, `payCost`, `discard`, `sacrifice`, `chooseColor`, etc.).
  - `p.options`: For `priority`, the top-level legal action list; for `pickCards`, `pickTargets`, and `pickOptions`, reads `p.decision["options"]`.
  - `p.attacks` / `p.blocks`: Top-level pairwise legal lists for `declareAttackers` / `declareBlockers`.
  - `Prompt` methods:
    - `p.actions(kind)`: Filter `p.options` on `priority` prompts by `"playLand"`, `"cast"`, `"activate"`, `"activateMana"`, `"activateManaPool"`, or `"pass"`.
    - `p.pick(indices)`: Convert 0-based indices into the proper `pickCards`, `pickTargets`, or `pickOptions` action.
  - Pure structural helpers in `sdk.py`:
    - `sdk.keyword_names(card) -> set[str]`: Extracts normalized variant names from a `CardView`'s mixed `keywords` list (both strings like `"FirstStrike"` and externally-tagged dicts like `{"Protection": "W"}` -> `"Protection"`).
    - `sdk.has_keyword(card, name) -> bool`: Case-, space-, underscore-, and hyphen-insensitive check (`sdk.has_keyword(c, "first strike")`, `sdk.has_keyword(c, "FirstStrike")`, `sdk.has_keyword(c, "protection")`).
    - `sdk.card_map(view) -> dict[int, dict]`: Indexes every visible `CardView` across `battlefield`, `stack[*]["source"]`, and all `seats[*]` zones (`hand`, `command`, `graveyard`, `exile`, `knownHand`, `[pos, card]` pairs in `knownLibrary`, and `libraryTop`) by integer object `id`.
    - `sdk.action_targets(action) -> list[dict]`: Safely flattens 2D `action["choices"]["targets"]` into a flat list of `Target` dicts (`{"object": id}` or `{"player": seat}`).

### Concrete JSON Schemas (Important!)

```jsonc
// CardView (note: NO "types" or "cmc"; keywords is a mixed list of strings & 1-key dicts!)
{
  "id": 14, "name": "True-Name Nemesis", "owner": 0, "controller": 0,
  "tapped": false, "damage": 0, "power": 3, "toughness": 1,
  "keywords": ["FirstStrike", {"Protection": "B"}, {"Landwalk": "Swamp"}, {"Ward": {"mana": {"generic": 2}}}],
  "counters": [["P1P1", 1]], "attachedTo": null, "token": false,
  "faceDown": false, "realName": null, "backFace": false
}

// StackView (card name/id live on item["source"], NOT top-level item["name"]!)
{
  "source": { "id": 42, "name": "Lightning Bolt", "controller": 1, "...": "..." },
  "isSpell": true, "controller": 1,
  "targets": [[{"player": 0}]]
}

// SeatView (opponents have hand: null; knownLibrary holds [pos_from_top, CardView] pairs!)
{
  "id": 0, "life": 40, "lost": false, "handCount": 7, "libraryCount": 92,
  "hand": [ /* CardView list for you, or null for opponents */ ],
  "knownHand": [ /* CardView list of revealed opponent hand cards */ ],
  "knownLibrary": [[0, { "id": 88, "name": "Steam Vents", "...": "..." }]],
  "graveyard": [], "exile": [], "manaPool": [0, 0, 0, 0, 0, 0],
  "libraryTop": null, "command": [], "markers": { "...": "..." }
}

// Priority actions (choices.targets is 2D: list[list[Target]]!)
{"kind": "playLand", "card": 12}
{"kind": "cast", "card": 15, "choices": {"targets": [[{"object": 27}]], "x": 0, "modes": []}}
{"kind": "activate", "source": 18, "index": 0, "choices": {"targets": []}}
{"kind": "activateMana", "source": 12, "index": 0, "color": "U"}
{"kind": "activateManaPool", "source": 12, "index": 0, "color": null, "pool_picks": [0]}
{"kind": "pass"}

// Mulligan decision (hand is list[int] object IDs, NOT CardView dicts — look up via p.me["hand"] / sdk.card_map)
{"kind": "mulligan", "player": 0, "hand": [2, 5, 9, 11, 14, 19, 23], "taken": 1, "bottom": 1, "peers": [], "exile_hand": []}
```

### Decision Reference

| `p.kind` | Return value from `decide(p)` |
| --- | --- |
| `priority` | One complete action dict from `p.options` (`playLand`, `cast`, `activate`, `activateMana`, `activateManaPool`, `pass`). Preserve the action's `choices` dict intact. Engine auto-pays mana when casting/activating. |
| `mulligan` | `sdk.mulligan(False)` to mulligan, or `sdk.mulligan(True, bottom_ids)` to keep, passing exactly `d["bottom"]` distinct integer object IDs from `d["hand"]`. If `d["exile_hand"]` is non-empty (e.g. Serum Powder), `sdk.exile_hand_card(card_id)` is also legal. |
| `declareAttackers` | `sdk.attack(pairs)` where each pair is `(attacker_id, defender_target)` such as `(3, {"player": 1})` or `(3, {"object": 12})` (planeswalker/battle), chosen from `p.attacks`. |
| `declareBlockers` | `sdk.block(pairs)` where each pair is `(blocker_id, attacker_id)`, chosen from `p.blocks`. |
| `pickCards`, `pickTargets`, `pickOptions` | `p.pick(indices)` with `d["min"] <= len(indices) <= d["max"]` distinct 0-based indices into `p.options`. For `pickOptions`, inspect `opt["kind"]` (`"yes"`, `"no"`, `"mode"`, `"color"`, `"cardType"`, `"subtype"`, `"cardName"`, `"player"`, `"source"`, `"keyword"`, `"counter"`, `"destination"`, `"text"`) and `opt.get("value")`. |
| `pickNumber` | `sdk.number(n)` with integer `d["min"] <= n <= d["max"]`. |
| `arrange` | `sdk.arrange(piles)` with `len(piles) == len(d["piles"])`, partitioning every object ID in `d["cards"]` exactly once across the piles. Index 0 of a pile is the top card (e.g. top of library). |
| `allocate` | `sdk.allocate(amounts)` matching `d["spec"]`, or `sdk.allocate(d["suggested"])` as a guaranteed-legal default. |
| `nameCard` | `sdk.name_card(name)` with a legal English card name matching `d["filter"]` (or any real card name when `d["filter"]` is `null`). |

Terminal `gameOver` requires no reply.

---

## 4. 2-Seat (1v1) vs 4-Seat Commander

CricketArena supports both **2-seat (1v1 Commander)** and **4-seat (4-player Commander)** seasons.
- Read `window.json["seats_count"]` during development and `len(p.view["seats"])` at runtime — **never hardcode 4 seats**.
- **Strategy differences**:
  - In **2-seat (1v1)**, every life point and 1-for-1 trade directly advances winning; tempo, low-curve commanders, spot removal, hand disruption, and countermagic are much stronger.
  - In **4-seat**, 1-for-1 trades lose card advantage against the other two opponents; ramp, card draw engines, board wipes, evasive finishers, and threat assessment across `len(p.view["seats"]) - 1` opponents matter more.
- **Mulligan rule difference**: In 4-seat games, the first mulligan is free (`d["bottom"] == 0` on `taken == 1`); in 2-seat games, there is no free mulligan (`d["bottom"] == taken`). Always read `d["bottom"]` directly instead of assuming a free mulligan.
- When `d["bottom"] == len(d["hand"])`, another redraw is illegal (CR 103.5). Keep with `sdk.mulligan(True, d["hand"])` at this boundary. Make sure your keep condition can actually be met. Use consistent card identifiers and capitalization when looking up metadata.
- **Seat rotation**: Every group of `seats_count` formal games gives each player each seat index once. Practice both going first (`--seat 0`) and later seats (`--seat 1`, etc.).

---

## 5. Multi-Round Workflow (`review.json` & `frozen/`)

Between rounds, use all available public history and your own saved state:
- **`review.json`**: Compact list of completed prior rounds, each containing `wins`, `draws`, every player's public `decks`, every game's seat order and `seed`, `results[game_id]` (`winner` and `public_log`), and compact `analytics_summary` (frontend `timelines` are omitted to keep contestant context lean).
- **`frozen/round-<prev>/`**: Starting in round 2, contains the exact frozen `deck.json` and `bot/` you competed with in the previous round. Diff against it to verify edits, or copy files back to recover a known-good baseline if a rewrite regresses.
- **`NOTES.md`**: Persists across rounds in your workspace. Record what worked, opponent commanders/archetypes observed in `review.json`, practice results, and next-round ideas.

---

## 6. Common SA-Engine Pitfalls

Any invalid action, exception, bad JSON, or timeout causes an **immediate forfeit (`concede`)**. Watch out for these frequent traps:

1. **Object IDs change on every zone transition.** Moving a card from hand to stack, stack to battlefield, or battlefield to graveyard/command zone assigns a brand-new integer `id`. Never persist object IDs across turns or prompts; always look them up fresh from `p.view` and `p.decision` (using `sdk.card_map(p.view)`).
2. **`CardView.keywords` contains BOTH strings and dicts.** Never do `set(c["keywords"])` (raises `TypeError: unhashable type: 'dict'`) or `k.lower()` directly, and remember unit keywords are PascalCase (`"FirstStrike"`, `"DoubleStrike"`). Use `sdk.keyword_names(card)` and `sdk.has_keyword(card, "first strike")`.
3. **`choices["targets"]` is 2D (`list[list[Target]]`) and `StackView` wraps `CardView` in `item["source"]`.** Use `sdk.action_targets(action)` to inspect targeted objects/players safely, and read `item["source"]["name"]` / `item["source"]["id"]` on `p.view["stack"]` items.
4. **`pickCards` with `purpose="search"` covers BOTH `min=0` library searches (fetchlands/tutors) and hand picks (Brainstorm).**
   - Fetchlands and library tutors arrive with `min=0, max=1` ("may search"): returning `range(d["min"])` (`[]`) sacrifices your fetchland for nothing! Pick at least 1 card when `p.options` is non-empty (identifying candidates via `sdk.card_map(p.view)`, which indexes `knownLibrary`'s `[pos, CardView]` entries).
   - Effects like Brainstorm put-back also use `purpose="search"` (`min=2, max=2`), with `p.options` containing your **hand** object IDs — check whether option IDs belong to `p.me["hand"]` before applying library-search heuristics!
5. **`declareAttackers` / `declareBlockers` combination constraints.** `p.attacks` and `p.blocks` only verify **individual pairs**, not whole-combat legality! A set of individually legal pairs can still be rejected for:
   - **Menace**: Blocking a creature where `sdk.has_keyword(card, "Menace")` is true with only **1** blocker is illegal — assign either `0` or `>= 2` blockers.
   - **Must-attack / Goad / Must-block**: Omitting a creature forced to attack or block (when a legal free assignment exists) is illegal.
   - **Group attack/block restrictions**: Creatures that cannot attack/block alone or require another creature to attack/block alongside them.
   - **Combat taxes**: Effects like `Propaganda` / `Ghostly Prison` sum across all chosen attackers; attacking with non-vigilant mana creatures can also leave you unable to pay the tax.
   - **Duplicate assignments**: Don't declare the same attacker twice, or assign one blocker to multiple attackers unless it explicitly allows blocking additional creatures.
6. **`nameCard` filter matching.** Returning a hardcoded `"Plains"` fails if `p.decision["filter"]` requires a nonland card (e.g. `Pithing Needle`, `Meddling Mage`), a specific type, color, or mana value. Inspect `p.decision["filter"]` (structured `alts` / `base` / `props`) when handling `nameCard` and select a real English card name matching the filter rather than a fixed land name.
7. **Keep `priority` actions intact.** Select an action dict directly from `p.options` with its `choices` unchanged. Remember that one card may appear multiple times in `p.options` for different targets, modes, X values, alternative costs, or faces (split/DFC/Adventure).
8. **Handle optional and zero-min picks defensively.** Opponents' cards can trigger `pickCards`, `pickTargets`, `pickOptions`, `pickNumber`, `arrange`, `allocate`, or `nameCard` even if your deck does not. Always respect `d["min"] <= count <= d["max"]`, never index `p.options[0]` without checking `len(p.options) > 0`, and fall back to `sdk.allocate(d["suggested"])` when you don't have custom allocation logic.
9. **Stay within CPU and step budgets.** Avoid exponential searches over combat combinations or deep recursion on large Commander boards; keep per-decision latency well under 100 ms so you never approach the 30 s per-game CPU cap or 10 s per-prompt timeout.
10. **Replace the starter baseline.** The initial `deck.json` (Isamaru + 99 Plains) and `bot/main.py` are only a minimal smoke test. Build a synergistic 100-card deck using `card_search.py`, tailor `bot/main.py` to your cards and mechanics, and verify with `arena_cli.py check` and `arena_cli.py practice` before submitting.
