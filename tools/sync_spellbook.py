"""Sync official Commander Spellbook & Scryfall Bracket data into rules/spellbook_brackets.json.gz.

Sources (matching SpaceCowMedia/commander-spellbook-backend):
1. Commander Spellbook bulk variants snapshot: https://json.commanderspellbook.com/variants.json.gz
2. Scryfall official card tags:
   - is:gamechanger
   - otag:mass-land-denial
   - otag:extra-turn
"""
from __future__ import annotations

import argparse
import gzip
import json
import time
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT / ".cache" / "spellbook"
VARIANTS_GZ = CACHE_DIR / "variants.json.gz"
OUTPUT_PATH = ROOT / "rules" / "spellbook_brackets.json.gz"
POOL_PATH = ROOT / "rules" / "pool.json"

HEADERS = {"User-Agent": "CricketArena/1.0", "Accept": "application/json"}
TAG_SEVERITY = {"R": 4, "S": 3, "P": 2, "O": 1}


def _fetch_scryfall_names(query: str) -> list[str]:
    names: list[str] = []
    url = "https://api.scryfall.com/cards/search?q=" + urllib.parse.quote(query)
    while url:
        req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=30) as resp:
            page = json.loads(resp.read().decode("utf-8"))
        for card in page.get("data") or []:
            name = card.get("name")
            if isinstance(name, str) and name:
                names.append(name)
        url = page.get("next_page") if page.get("has_more") else None
        if url:
            time.sleep(0.12)
    return names


def _resolve_pool_name(name: str, pool_cards: dict) -> str | None:
    if name in pool_cards:
        return name
    if " // " in name:
        front = name.split(" // ", 1)[0]
        if front in pool_cards:
            return front
    return None


def _ensure_variants_gz(refresh: bool = False) -> Path:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    if refresh or not VARIANTS_GZ.is_file() or VARIANTS_GZ.stat().st_size < 10_000_000:
        req = urllib.request.Request(
            "https://json.commanderspellbook.com/variants.json.gz",
            headers={"User-Agent": "CricketArena/1.0"},
        )
        tmp = VARIANTS_GZ.with_suffix(".tmp")
        with urllib.request.urlopen(req, timeout=180) as resp, tmp.open("wb") as out:
            while chunk := resp.read(1 << 20):
                out.write(chunk)
        tmp.replace(VARIANTS_GZ)
    return VARIANTS_GZ


def build_snapshot(*, refresh: bool = False, output: Path = OUTPUT_PATH) -> dict:
    pool = json.loads(POOL_PATH.read_text(encoding="utf-8"))
    pool_cards = pool["cards"]

    gz_path = _ensure_variants_gz(refresh=refresh)
    with gzip.open(gz_path, "rt", encoding="utf-8") as fp:
        raw = json.load(fp)

    raw_gc = _fetch_scryfall_names("is:gamechanger")
    raw_mld = _fetch_scryfall_names("otag:mass-land-denial")
    raw_et = _fetch_scryfall_names("otag:extra-turn")

    def _filter_pool(names: list[str]) -> list[str]:
        out = set()
        for n in names:
            rn = _resolve_pool_name(n, pool_cards)
            if rn is not None:
                out.add(rn)
        return sorted(out)

    game_changers = _filter_pool(raw_gc)
    mass_land_denial = _filter_pool(raw_mld)
    extra_turns = _filter_pool(raw_et)

    # Deduplicate Commander-legal OK variants without external templates, keeping strictest tag.
    # Key: (tuple(sorted_unique_cards), tuple(sorted_cmd_cards)) -> (severity, tag, variant_id)
    dedup: dict[tuple[tuple[str, ...], tuple[str, ...]], tuple[int, str, str]] = {}
    skipped_unresolved = 0
    skipped_templates = 0
    for v in raw.get("variants") or []:
        if v.get("status") != "OK" or v.get("spoiler"):
            continue
        if not (v.get("legalities") or {}).get("commander"):
            continue
        tag = v.get("bracketTag")
        if tag not in TAG_SEVERITY:
            continue
        if v.get("requires"):
            skipped_templates += 1
            continue
        uses = v.get("uses") or []
        if not uses:
            continue
        resolved_all: set[str] = set()
        resolved_cmd: set[str] = set()
        ok = True
        for u in uses:
            rn = _resolve_pool_name((u.get("card") or {}).get("name", ""), pool_cards)
            if rn is None:
                ok = False
                break
            resolved_all.add(rn)
            if u.get("mustBeCommander"):
                resolved_cmd.add(rn)
        if not ok or not resolved_all:
            skipped_unresolved += 1
            continue
        key = (tuple(sorted(resolved_all)), tuple(sorted(resolved_cmd)))
        sev = TAG_SEVERITY[tag]
        prev = dedup.get(key)
        vid = str(v.get("id") or "")
        if prev is None or sev > prev[0] or (sev == prev[0] and vid < prev[2]):
            dedup[key] = (sev, tag, vid)

    # Order cards inside each combo by global frequency (rarest first) for O(1) trigger-card indexing!
    freq: Counter[str] = Counter()
    for all_cards, _ in dedup:
        for c in all_cards:
            freq[c] += 1

    card_names = sorted(freq)
    name_to_idx = {name: i for i, name in enumerate(card_names)}

    combos_by_tag: dict[str, list] = {"R": [], "S": [], "P": [], "O": []}
    for (all_cards, cmd_cards), (_, tag, vid) in sorted(dedup.items(), key=lambda kv: (kv[1][1], kv[1][2], kv[0])):
        cmd_set = set(cmd_cards)
        ordered = sorted(all_cards, key=lambda c: (freq[c], c))
        idxs = [name_to_idx[c] for c in ordered]
        cmd_mask = 0
        for bit, c in enumerate(ordered):
            if c in cmd_set:
                cmd_mask |= 1 << bit
        combos_by_tag[tag].append([vid, idxs, cmd_mask])

    snapshot = {
        "version": 1,
        "source": "Commander Spellbook (variants.json.gz) + Scryfall official tags",
        "spellbook_timestamp": raw.get("timestamp"),
        "spellbook_version": raw.get("version"),
        "game_changers": game_changers,
        "mass_land_denial": mass_land_denial,
        "extra_turns": extra_turns,
        "cards": card_names,
        "combos": combos_by_tag,
        "stats": {
            "total_combos": sum(len(v) for v in combos_by_tag.values()),
            "by_tag": {k: len(v) for k, v in combos_by_tag.items()},
            "skipped_templates": skipped_templates,
            "skipped_unresolved": skipped_unresolved,
        },
    }

    output.parent.mkdir(parents=True, exist_ok=True)
    raw_bytes = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    # Deterministic gzip (mtime=0) so RULES_ID hash is 100% reproducible across runs!
    with output.open("wb") as raw_fp:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw_fp, compresslevel=9, mtime=0) as gz_fp:
            gz_fp.write(raw_bytes)
    return snapshot


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", action="store_true", help="Re-download variants.json.gz from Commander Spellbook")
    args = parser.parse_args()
    snap = build_snapshot(refresh=args.refresh)
    print(f"Wrote {OUTPUT_PATH} ({OUTPUT_PATH.stat().st_size:,} bytes)")
    print("Stats:", json.dumps(snap["stats"], ensure_ascii=False))
    print(f"Game Changers: {len(snap['game_changers'])}, MLD: {len(snap['mass_land_denial'])}, Extra Turns: {len(snap['extra_turns'])}")


if __name__ == "__main__":
    main()
