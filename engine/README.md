# Four-seat Commander adapter

From the CricketArena root in PowerShell with Git and stable Rust, fetch the pinned [SA-engine](https://github.com/smallchao/SA-engine/tree/f705f406aeff04ed08277618412f5d5f1769ffab) revision into an empty cache on first setup.

```powershell
$rev = 'f705f406aeff04ed08277618412f5d5f1769ffab'
git init .cache/sa-engine
if ($LASTEXITCODE) { throw 'init failed' }
git -C .cache/sa-engine fetch --depth 1 https://github.com/smallchao/SA-engine.git $rev
if ($LASTEXITCODE) { throw 'fetch failed' }
git -C .cache/sa-engine checkout --detach $rev
if ($LASTEXITCODE) { throw 'checkout failed' }
```

Build and run a single opening decision. Cargo.lock covers registry crates. Verify the local dependency separately each time you build.

```powershell
$head = git -C .cache/sa-engine rev-parse HEAD
if ($LASTEXITCODE -or $head -ne 'f705f406aeff04ed08277618412f5d5f1769ffab') { throw 'wrong SA-engine revision' }
git -C .cache/sa-engine diff --quiet HEAD
if ($LASTEXITCODE) { throw 'changed SA-engine checkout' }
cargo build --locked --release --manifest-path engine/Cargo.toml -j 3
if ($LASTEXITCODE) { throw 'build failed' }
$env:ARCANE_CACHE_DIR = "$PWD\.cache\arcane"
New-Item -ItemType Directory -Force -Path $env:ARCANE_CACHE_DIR | Out-Null
engine/target/release/cricket-engine.exe smoke engine/example.json 42
```

Keep the checkout in place for card scripts. The absolute path is embedded at build time. The first run can take tens of seconds while SA-engine indexes scripts. It caches the index in the system temporary directory by default. Set `ARCANE_CACHE_DIR` to an existing directory to redirect it (`judge.py` automatically points `ARCANE_CACHE_DIR` to `.cache/arcane` and prefers the `release` binary over `debug`).

Input is a UTF-8 JSON array in seat order, exactly four decks like [example.json](example.json). Each contains one or two commander names and positive main-deck counts totaling 100 cards including commanders. The adapter resolves scripts and checks counts. Format legality, commander eligibility, partner compatibility, color identity and ban lists require separate validation.

Seat 0 starts. The unsigned 64-bit seed feeds SA-engine's opening shuffle after sorting main-deck entries by name. The example uses four identical decks for a predictable opening. Expect four players at 40 life, seven cards in hand and 92 in library, with one accepted keep and seat 1 up next.

## Local JSON Lines session

```powershell
'{"kind":"mulligan","keep":true,"bottom":[]}' | engine/target/release/cricket-engine.exe serve engine/example.json 42
```

The engine sends the initial prompt immediately. Write one raw SA-engine Action per line for the current actor. Success produces the next prompt with incremented `steps`. An error line carries `error` and unchanged `steps`. Retry using the previous prompt. EOF closes the session. A terminal prompt has non-null `winners`.

Keep the full stream private to the trusted controller. Every prompt includes `events`, the raw SA-engine events from starting the game or accepting the last action. These can expose hidden card identities across seats. Keep the seed and raw events out of participant inputs. The adapter provides no sandbox or tournament supervision.

- `phase` is the current engine step, such as `main1`. `active` is the turn player. Route decisions by `actor`, which accounts for control of another player's turn. The actor's `view.pending` matches `decision`.
- At priority, `legal_actions` mirrors `view.legalActions`. It includes casts with automatic mana payment. SA-engine bounds its enumeration of choices such as target combinations. Submission checks the actual action.
- At attacker declaration, `attacks` contains candidate pairs `[attacker_id, defender_target]` passing `can_attack`. At blocker declaration, `blocks` contains pairs `[blocker_id, attacker_id]` passing `can_block`. Costs and constraints on the whole declaration can still make a selection illegal.
- The final prompt includes the last events, a null actor and a winners array (empty for a draw). The process exits without waiting for another action. Only `smoke` selects a default opening action.
- The controller can send `{"kind":"concede"}` for the current actor. The engine handles departure and cleanup of pending decisions. The isolated judge records the reason separately when it adjudicates a Bot fault.
