# Frozen Commander card pool

Submission and round freezing read [pool.json](pool.json) offline. Its 32,497 keys under `cards` are the exact accepted English names, including case, punctuation and accents. Use the front name for double-faced cards and Adventures, and the combined name for split cards such as `Fire // Ice`. Back faces, meld results and flavor aliases are excluded. `id` records color identity, `max` defaults to one and `leader` indicates solo eligibility. The rules fingerprint covers the validator source and this pool.

The input is [Scryfall's Oracle Cards bulk data](https://api.scryfall.com/bulk-data/oracle-cards) dated 2026-12-14 22:02:03 UTC. The pool requires Commander legality and a playable script in [SA-engine's pinned CardDb](https://github.com/smallchao/SA-engine/blob/f705f406aeff04ed08277618412f5d5f1769ffab/crates/mtg-engine/src/db.rs). The 150 names in `unavailable` lack an indexed, in-scope, parseable script. Index inclusion cannot guarantee correct in-game behavior. Card names and game rules belong to Wizards of the Coast. This unofficial index contains derived metadata only.

The snapshot reflects the [December 14 unbans](https://www.magic.wizards.com/en/news/announcements/commander-banned-and-restricted-december-14-2026), [Vehicle and Spacecraft eligibility](https://magic.wizards.com/en/news/announcements/edge-of-eternities-update-bulletin) and [Rulebreaker construction exceptions](https://magic.wizards.com/en/news/feature/mystery-booster-commander-edition-release-notes). Arena always requires 100 cards including commanders, even for Whtz. There is no companion slot, sideboard or supplemental deck. For pregame color choices, validation checks whether a consistent assignment exists. The deck format does not record the choice or guarantee that the engine will use it.

## Rebuild

Follow the [engine setup](../engine/README.md) at the indicated revision. Set `ARCANE_CACHE_DIR` to a fresh directory and run the documented opening smoke once to produce a single `arcane-card-index-*.json`. Supply its path and the exact [compressed Oracle JSON Lines file](https://data.scryfall.io/oracle-cards/oracle-cards-20261214220203.jsonl.gz) to the generator from the project root.

```powershell
python -X utf8 rules/build.py <oracle.jsonl.gz> <arcane-card-index.json>
```

Replace both placeholders with local paths. The generator checks the input and output SHA-256 values before replacing the pool. Retain the source archive separately for long-term rebuilds since Scryfall rotates bulk downloads. To adopt a new snapshot, review the legality flags, construction exceptions and script coverage before updating the pins.

