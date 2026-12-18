"""Cross-platform YGOPro deck parser and banlist/legality validator.

Works on both Windows and Linux Python 3.12+ using only the standard library
(``sqlite3``) so it can run on Windows host CLIs, in WSL2, or copied standalone
into isolated contestant workspaces.
"""
from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Mapping, Sequence
import json
import os
from pathlib import Path
import sqlite3
import sys
from typing import Any


TYPE_FUSION = 0x40
TYPE_SYNCHRO = 0x2000
TYPE_TOKEN = 0x4000
TYPE_XYZ = 0x800000
TYPE_LINK = 0x4000000
TYPES_EXTRA_DECK = TYPE_FUSION | TYPE_SYNCHRO | TYPE_XYZ | TYPE_LINK  # 0x4802040

DECK_MIN_SIZE = 40
DECK_MAX_SIZE = 60
EXTRA_MAX_SIZE = 15
SIDE_MAX_SIZE = 15
MAX_COPIES = 3

_CARD_ARTWORK_VERSIONS_OFFSET = 20
_EXTRA_SETCODE: dict[int, tuple[int, ...]] = {
    8512558: (0x8F, 0x54, 0x59, 0x82, 0x13A),
    55088578: (0x8F, 0x54, 0x59, 0x82, 0x13A),
}
_SELECT_CARDS_SQL = (
    "SELECT datas.id, datas.ot, datas.alias, datas.setcode, datas.type, "
    "datas.atk, datas.def, datas.level, datas.race, datas.attribute, datas.category, "
    "texts.name, texts.desc, "
    "texts.str1, texts.str2, texts.str3, texts.str4, texts.str5, texts.str6, "
    "texts.str7, texts.str8, texts.str9, texts.str10, texts.str11, texts.str12, "
    "texts.str13, texts.str14, texts.str15, texts.str16 "
    "FROM datas INNER JOIN texts ON datas.id = texts.id"
)

_CARDS_CACHE: dict[Path, dict[int, dict[str, Any]]] = {}
_LFLIST_CACHE: dict[tuple[Path, str | None], tuple[str, dict[int, int]]] = {}


def _candidate_asset_dirs() -> list[Path]:
    dirs: list[Path] = []
    env_dir = os.environ.get("CRICKETARENA_MYCARD")
    if env_dir:
        dirs.append(Path(env_dir))

    here = Path(__file__).resolve().parent
    # Isolated workspace layout (rules/{cards.cdb, lflist.conf})
    dirs.append(here / "rules")

    linux_dir = Path.home() / ".local/share/cricketarena-mycard/current"
    win_cache = here.parent / ".cache/mycard"
    cwd_cache = Path.cwd() / ".cache/mycard"

    if sys.platform == "linux":
        dirs.extend([linux_dir, win_cache, cwd_cache])
    else:
        dirs.extend([win_cache, cwd_cache, linux_dir])
    return dirs


def find_mycard_file(filename: str) -> Path:
    """Auto-discover ``cards.cdb`` or ``lflist.conf`` across Windows/WSL2/workspace paths."""
    env_map = {
        "cards.cdb": os.environ.get("CRICKETARENA_YGO_CARDS_DB"),
        "lflist.conf": os.environ.get("CRICKETARENA_YGO_LFLIST"),
    }
    override = env_map.get(filename)
    if override:
        p = Path(override)
        if p.is_file():
            return p

    checked: list[Path] = []
    for base in _candidate_asset_dirs():
        candidate = base / filename
        checked.append(candidate)
        if candidate.is_file():
            return candidate
    searched = ", ".join(str(p) for p in checked)
    raise FileNotFoundError(f"{filename} not found; searched: {searched}")


def _load_cards_standalone(path: Path) -> dict[int, dict[str, Any]]:
    uri = path.resolve().as_uri() + "?mode=ro"
    cards: dict[int, dict[str, Any]] = {}
    con = sqlite3.connect(uri, uri=True)
    try:
        for row in con.execute(_SELECT_CARDS_SQL):
            code = int(row[0]) & 0xFFFFFFFF
            ot = int(row[1] or 0)
            alias = int(row[2] or 0) & 0xFFFFFFFF
            sc_val = int(row[3] or 0) & 0xFFFFFFFFFFFFFFFF
            sc_list: list[int] = []
            while sc_val:
                part = sc_val & 0xFFFF
                if part:
                    sc_list.append(part)
                sc_val >>= 16
            ctype = int(row[4] or 0) & 0xFFFFFFFF
            attack = int(row[5] or 0)
            raw_def = int(row[6] or 0)
            if ctype & TYPE_LINK:
                link_marker = raw_def & 0xFFFFFFFF
                defense = 0
            else:
                link_marker = 0
                defense = raw_def
            raw_level = int(row[7] or 0) & 0xFFFFFFFF
            level = raw_level & 0xFF
            lscale = (raw_level >> 24) & 0xFF
            rscale = (raw_level >> 16) & 0xFF
            race = int(row[8] or 0) & 0xFFFFFFFF
            attribute = int(row[9] or 0) & 0xFFFFFFFF
            category = int(row[10] or 0) & 0xFFFFFFFF
            name = row[11] if row[11] is not None else ""
            desc = row[12] if row[12] is not None else ""
            strings = tuple(s if s is not None else "" for s in row[13:29])

            rule_code = 0
            is_alt = bool(
                alias
                and (alias < code + _CARD_ARTWORK_VERSIONS_OFFSET)
                and (code < alias + _CARD_ARTWORK_VERSIONS_OFFSET)
            )
            if code == 5405695:
                rule_code = alias
                alias = 0
            elif alias and not (ctype & TYPE_TOKEN) and not is_alt:
                rule_code = alias
                alias = 0

            cards[code] = {
                "code": code,
                "ot": ot,
                "alias": alias,
                "rule_code": rule_code,
                "setcode": tuple(sc_list),
                "type": ctype,
                "attack": attack,
                "defense": defense,
                "link_marker": link_marker,
                "level": level,
                "lscale": lscale,
                "rscale": rscale,
                "race": race,
                "attribute": attribute,
                "category": category,
                "name": name,
                "desc": desc,
                "strings": strings,
            }
    finally:
        con.close()

    for cd in cards.values():
        if cd["rule_code"] or not cd["alias"] or (cd["type"] & TYPE_TOKEN):
            continue
        base = cards.get(cd["alias"])
        if base is not None:
            cd["rule_code"] = base["rule_code"]

    for code, extra_sc in _EXTRA_SETCODE.items():
        if code in cards:
            cards[code]["setcode"] = extra_sc

    return cards


def load_cards(db_path: Path | str | None = None) -> dict[int, dict[str, Any]]:
    """Load cards.cdb (cached per resolved path)."""
    path = Path(db_path) if db_path is not None else find_mycard_file("cards.cdb")
    resolved = path.resolve()
    cached = _CARDS_CACHE.get(resolved)
    if cached is not None:
        return cached
    if not resolved.is_file():
        raise FileNotFoundError(f"cards.cdb not found: {resolved}")

    loaded: dict[int, dict[str, Any]] | None = None
    try:
        from ygo.native import load_cards as _native_load_cards  # type: ignore[import-not-found]
        loaded = _native_load_cards(resolved)
    except Exception:
        try:
            import native as _native_mod  # type: ignore[import-not-found]
            if hasattr(_native_mod, "load_cards"):
                loaded = _native_mod.load_cards(resolved)
        except Exception:
            loaded = None

    if loaded is None:
        loaded = _load_cards_standalone(resolved)

    _CARDS_CACHE[resolved] = loaded
    return loaded


def load_lflist(
    path: Path | str | None = None,
    name: str | None = None,
) -> tuple[str, dict[int, int]]:
    """Parse ``lflist.conf`` matching ``gframe/deck_manager.cpp`` (``LoadLFListSingle``).

    Returns ``(table_header, {duel_code: max_copies})`` where ``table_header`` keeps its
    leading ``!`` (defaulting to the first ``!`` table, e.g. ``"!2026.10"``).
    """
    conf_path = Path(path) if path is not None else find_mycard_file("lflist.conf")
    resolved = conf_path.resolve()
    cache_key = (resolved, name)
    cached = _LFLIST_CACHE.get(cache_key)
    if cached is not None:
        return cached[0], dict(cached[1])

    if not resolved.is_file():
        raise FileNotFoundError(f"lflist.conf not found: {resolved}")

    tables: list[tuple[str, dict[int, int]]] = []
    current_content: dict[int, int] | None = None

    for raw_line in resolved.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("!"):
            current_content = {}
            tables.append((line, current_content))
            continue
        if current_content is None:
            continue
        # Match DeckManager::LoadLFListSingle: "<code_u32> <count_0_to_2> [comment]"
        parts = line.split()
        if len(parts) < 2:
            continue
        if not parts[0].isascii() or not parts[0].isdecimal():
            continue
        code = int(parts[0], 10)
        if not 0 <= code <= 0xFFFFFFFF:
            continue
        try:
            limit = int(parts[1], 10)
        except ValueError:
            continue
        if 0 <= limit <= 2:
            current_content[code] = limit

    if not tables:
        raise ValueError(f"No banlist tables found in {resolved}")

    selected: tuple[str, dict[int, int]] | None = None
    if name is None:
        selected = tables[0]
    else:
        wanted = name.strip()
        wanted_bare = wanted.lstrip("!")
        for header, content in tables:
            if header == wanted or header.lstrip("!") == wanted_bare:
                selected = (header, content)
                break
        if selected is None:
            available = ", ".join(h for h, _ in tables[:8])
            raise KeyError(f"Banlist {name!r} not found in {resolved} (starts with: {available})")

    _LFLIST_CACHE[cache_key] = (selected[0], dict(selected[1]))
    return selected[0], dict(selected[1])


def duel_code(card: Mapping[str, Any]) -> int:
    """Return the effective duel/deck-limit card code (``card_data::get_duel_code``)."""
    return int(card.get("rule_code") or card.get("alias") or card["code"])


def parse_ydk(source: Path | str) -> dict[str, list[int]]:
    """Parse a ``.ydk`` file path or raw YDK text into ``{main, extra, side}`` lists."""
    if isinstance(source, Path):
        text = source.read_text(encoding="utf-8-sig")
        label = str(source)
    elif isinstance(source, str):
        if "\n" not in source and "\r" not in source:
            maybe_path = Path(source)
            if maybe_path.is_file():
                text = maybe_path.read_text(encoding="utf-8-sig")
                label = str(maybe_path)
            elif source.strip().lower().endswith(".ydk"):
                raise FileNotFoundError(f"Deck file not found: {source}")
            else:
                text = source
                label = "<string>"
        else:
            text = source
            label = "<string>"
    else:
        raise TypeError(f"parse_ydk expects Path or str, got {type(source).__name__}")

    zones: dict[str, list[int]] = {"main": [], "extra": [], "side": []}
    header_map = {"#main": "main", "#extra": "extra", "!side": "side"}
    current = "main"

    for lineno, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue
        low = line.lower()
        if low in header_map:
            current = header_map[low]
            continue
        if line.startswith("#"):
            continue
        if not line.isascii() or not line.isdecimal():
            raise ValueError(f"{label}:{lineno}: invalid card ID {line!r}")
        code = int(line, 10)
        if not 0 < code <= 0xFFFFFFFF:
            raise ValueError(f"{label}:{lineno}: card ID out of range {code}")
        zones[current].append(code)

    return zones


def _resolve_lflist(
    lflist: tuple[str, Mapping[int, int]] | Mapping[int, int] | Path | str | None,
    enforce_banlist: bool,
) -> tuple[str | None, Mapping[int, int]]:
    if not enforce_banlist:
        return (None, {})
    if lflist is None:
        return load_lflist()
    if isinstance(lflist, tuple) and len(lflist) == 2 and isinstance(lflist[0], str):
        return (lflist[0], lflist[1])
    if isinstance(lflist, Mapping):
        return ("custom", lflist)
    if isinstance(lflist, Path):
        return load_lflist(path=lflist)
    if isinstance(lflist, str):
        p = Path(lflist)
        if p.is_file():
            return load_lflist(path=p)
        return load_lflist(name=lflist)
    raise TypeError(f"Unsupported lflist argument: {type(lflist).__name__}")


def validate_deck(
    source: Path | str | Mapping[str, Sequence[int]],
    cards: Mapping[int, Mapping[str, Any]] | None = None,
    lflist: tuple[str, Mapping[int, int]] | Mapping[int, int] | Path | str | None = None,
    *,
    enforce_banlist: bool = True,
) -> dict[str, Any]:
    """Validate a YGOPro deck against Master Rule sizes, zone placement, copy limits, and banlist."""
    card_db = cards if cards is not None else load_cards()
    banlist_name, limits = _resolve_lflist(lflist, enforce_banlist)

    if isinstance(source, Mapping):
        main = [int(c) for c in source.get("main", ())]
        extra = [int(c) for c in source.get("extra", ())]
        side = [int(c) for c in source.get("side", ())]
    else:
        try:
            parsed = parse_ydk(source)
        except ValueError as exc:
            return {
                "valid": False,
                "errors": [str(exc)],
                "main": [],
                "extra": [],
                "side": [],
                "counts": {"main": 0, "extra": 0, "side": 0},
                "banlist": banlist_name,
                "enforce_banlist": enforce_banlist,
            }
        main = parsed["main"]
        extra = parsed["extra"]
        side = parsed["side"]

    errors: list[str] = []

    if not (DECK_MIN_SIZE <= len(main) <= DECK_MAX_SIZE):
        errors.append(
            f"Main Deck must contain {DECK_MIN_SIZE}-{DECK_MAX_SIZE} cards (got {len(main)})"
        )
    if len(extra) > EXTRA_MAX_SIZE:
        errors.append(
            f"Extra Deck must contain at most {EXTRA_MAX_SIZE} cards (got {len(extra)})"
        )
    if len(side) > SIDE_MAX_SIZE:
        errors.append(
            f"Side Deck must contain at most {SIDE_MAX_SIZE} cards (got {len(side)})"
        )

    duel_counts: Counter[int] = Counter()
    duel_examples: dict[int, str] = {}
    unknown_reported: set[tuple[str, int]] = set()
    token_reported: set[tuple[str, int]] = set()
    zone_reported: set[tuple[str, int]] = set()

    for zone_name, zone_cards in (("main", main), ("extra", extra), ("side", side)):
        for code in zone_cards:
            card = card_db.get(code)
            if card is None:
                if (zone_name, code) not in unknown_reported:
                    unknown_reported.add((zone_name, code))
                    errors.append(f"Unknown card ID {code} in {zone_name} deck")
                continue

            ctype = int(card["type"])
            cname = str(card.get("name") or code)
            if ctype & TYPE_TOKEN:
                if (zone_name, code) not in token_reported:
                    token_reported.add((zone_name, code))
                    errors.append(f"Token card {code} ({cname}) is not allowed in {zone_name} deck")
                continue

            is_extra_card = bool(ctype & TYPES_EXTRA_DECK)
            if zone_name == "main" and is_extra_card:
                if (zone_name, code) not in zone_reported:
                    zone_reported.add((zone_name, code))
                    errors.append(f"Extra Deck monster {code} ({cname}) cannot be in main deck")
            elif zone_name == "extra" and not is_extra_card:
                if (zone_name, code) not in zone_reported:
                    zone_reported.add((zone_name, code))
                    errors.append(f"Main Deck card {code} ({cname}) cannot be in extra deck")

            dcode = duel_code(card)
            duel_counts[dcode] += 1
            if dcode not in duel_examples:
                base_card = card_db.get(dcode)
                duel_examples[dcode] = str(base_card["name"]) if base_card else cname

    for dcode, count in sorted(duel_counts.items()):
        cname = duel_examples.get(dcode, str(dcode))
        if count > MAX_COPIES:
            errors.append(
                f"Too many copies of {cname} ({dcode}): {count} > {MAX_COPIES}"
            )
        if enforce_banlist and dcode in limits:
            allowed = int(limits[dcode])
            if count > allowed:
                status = {0: "Forbidden (0)", 1: "Limited (1)", 2: "Semi-Limited (2)"}.get(
                    allowed, f"Limit ({allowed})"
                )
                errors.append(
                    f"Banlist {banlist_name} violation for {cname} ({dcode}): "
                    f"have {count}, {status}"
                )

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "main": main,
        "extra": extra,
        "side": side,
        "counts": {"main": len(main), "extra": len(extra), "side": len(side)},
        "banlist": banlist_name,
        "enforce_banlist": enforce_banlist,
    }


def _main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate a YGOPro .ydk deck")
    parser.add_argument("deck", type=Path, help="Path to .ydk deck file")
    parser.add_argument("--no-banlist", action="store_true", help="Skip lflist banlist limits")
    parser.add_argument("--banlist", type=str, default=None, help="Banlist table name (default: first)")
    parser.add_argument("--json", action="store_true", help="Output JSON result")
    args = parser.parse_args(argv)

    result = validate_deck(
        args.deck,
        lflist=args.banlist,
        enforce_banlist=not args.no_banlist,
    )
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        status = "VALID" if result["valid"] else "INVALID"
        c = result["counts"]
        print(
            f"{status}: main={c['main']} extra={c['extra']} side={c['side']} "
            f"banlist={result['banlist'] or 'disabled'}"
        )
        for err in result["errors"]:
            print(f"  - {err}")
    return 0 if result["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(_main())
