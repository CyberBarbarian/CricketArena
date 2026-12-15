"""Build deterministic offline card encyclopedia (rules/cards.json).

Merges Commander legality metadata from rules/pool.json with playable card
scripts in .cache/sa-engine/cards/cardsfolder/ so contestant agents can search
and inspect mana costs, mana values, type lines, power/toughness, and oracle
text offline without touching organizer files.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_POOL = Path(__file__).with_name("pool.json")
DEFAULT_CARDSFOLDER = ROOT / ".cache" / "sa-engine" / "cards" / "cardsfolder"
DEFAULT_OUTPUT = Path(__file__).with_name("cards.json")

_COLORS = frozenset("WUBRG")
_SINGLE_ONE_CMC = frozenset("WUBRGCS")
_SUPERTYPES = frozenset({"Basic", "Legendary", "Snow", "World"})
_CARD_TYPES = frozenset({
    "Artifact",
    "Battle",
    "Creature",
    "Enchantment",
    "Instant",
    "Kindred",
    "Land",
    "Planeswalker",
    "Sorcery",
    "Tribal",
})
_ALTERNATE_SPLIT_RE = re.compile(r"(?m)^\s*ALTERNATE\s*$")


def parse_mana_cost(raw: str) -> tuple[str, int]:
    """Parse a Forge/SA-engine ManaCost field into (MTG brace string, numeric CMC).

    Examples:
        "1 R" -> ("{1}{R}", 2)
        "2 U U" -> ("{2}{U}{U}", 4)
        "no cost" -> ("", 0)
        "0" -> ("{0}", 0)
        "X R" -> ("{X}{R}", 1)
        "2R" -> ("{2/R}", 2)
        "WU" -> ("{W/U}", 1)
        "WP" -> ("{W/P}", 1)
        "GWP" -> ("{G/W/P}", 1)
        "CW" -> ("{C/W}", 1)
    """
    text = raw.strip()
    if not text or text.lower() == "no cost":
        return "", 0
    symbols: list[str] = []
    cmc = 0
    for tok in text.split():
        compact = tok.replace("/", "")
        if compact.isdigit():
            symbols.append(f"{{{compact}}}")
            cmc += int(compact)
        elif compact in _SINGLE_ONE_CMC:
            symbols.append(f"{{{compact}}}")
            cmc += 1
        elif compact == "X":
            symbols.append("{X}")
        elif len(compact) == 2 and compact[0] == "2" and compact[1] in _COLORS:
            symbols.append(f"{{2/{compact[1]}}}")
            cmc += 2
        elif len(compact) == 2 and compact[0] == "C" and compact[1] in _COLORS:
            symbols.append(f"{{C/{compact[1]}}}")
            cmc += 1
        elif len(compact) == 2 and compact[1] == "P" and compact[0] in _COLORS:
            symbols.append(f"{{{compact[0]}/P}}")
            cmc += 1
        elif (
            len(compact) == 3
            and compact[2] == "P"
            and compact[0] in _COLORS
            and compact[1] in _COLORS
            and compact[0] != compact[1]
        ):
            symbols.append(f"{{{compact[0]}/{compact[1]}/P}}")
            cmc += 1
        elif (
            len(compact) == 2
            and compact[0] in _COLORS
            and compact[1] in _COLORS
            and compact[0] != compact[1]
        ):
            symbols.append(f"{{{compact[0]}/{compact[1]}}}")
            cmc += 1
        else:
            raise ValueError(f"unsupported mana cost token: {tok!r}")
    return "".join(symbols), cmc


def format_types(raw: str) -> str:
    """Format a Forge Types line into standard MTG 'Supertypes Types — Subtypes'."""
    main: list[str] = []
    subtypes: list[str] = []
    for word in raw.split():
        if word in _SUPERTYPES or word in _CARD_TYPES:
            main.append(word)
        else:
            subtypes.append(word)
    head = " ".join(main)
    if not subtypes:
        return head
    tail = " ".join(subtypes)
    return f"{head} — {tail}" if head else tail


def _unescape_oracle(raw: str) -> str:
    return raw.replace("\\n", "\n").strip()


def parse_face(section: str) -> dict:
    """Parse one face section of a Forge/SA-engine card script."""
    name = ""
    raw_mc = ""
    raw_types = ""
    pt: str | None = None
    loyalty: str | None = None
    defense: str | None = None
    oracle = ""
    for line in section.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        key, sep, val = stripped.partition(":")
        if not sep:
            continue
        val = val.strip()
        if key == "Name":
            name = val
        elif key == "ManaCost":
            raw_mc = val
        elif key == "Types":
            raw_types = val
        elif key == "PT":
            pt = val
        elif key == "Loyalty":
            loyalty = val
        elif key == "Defense":
            defense = val
        elif key == "Oracle":
            oracle = _unescape_oracle(val)
    mc, cmc = parse_mana_cost(raw_mc)
    face: dict = {
        "name": name,
        "mc": mc,
        "cmc": cmc,
        "types": format_types(raw_types),
        "text": oracle,
    }
    if pt is not None:
        face["pt"] = pt
    if loyalty is not None:
        face["loyalty"] = loyalty
    if defense is not None:
        face["defense"] = defense
    return face


def _format_back_summary(face: dict) -> str:
    parts: list[str] = []
    if face["mc"]:
        parts.append(face["mc"])
    if face["types"]:
        parts.append(face["types"])
    if "pt" in face:
        parts.append(face["pt"])
    if "loyalty" in face:
        parts.append(f"Loyalty {face['loyalty']}")
    if "defense" in face:
        parts.append(f"Defense {face['defense']}")
    header = f"// {face['name']} ({', '.join(parts)})" if parts else f"// {face['name']}"
    if face["text"]:
        return f"{header}\n{face['text']}"
    return header


def parse_script(script_text: str) -> tuple[str, dict] | None:
    """Parse a card script into (pool_card_name, script_fields).

    Consistent with rules/build.py:
    - Split cards (AlternateMode:Split) use "Left // Right" as key and combine
      both halves' mana cost, CMC, type line, and oracle text.
    - Other multi-faced cards (DoubleFaced, Modal, Adventure, Omen, Flip, Meld,
      Prepare) use the front face's name, mana cost, CMC, types, and PT, while
      appending the alternate face's summary and oracle text to `text`.
    """
    modes = [
        line.strip()[14:].strip()
        for line in script_text.splitlines()
        if line.strip().startswith("AlternateMode:")
    ]
    sections = [s for s in _ALTERNATE_SPLIT_RE.split(script_text) if s.strip()]
    faces = [parse_face(sec) for sec in sections]
    faces = [f for f in faces if f["name"]]
    if not faces:
        return None

    if "Split" in modes and len(faces) > 1:
        name = " // ".join(f["name"] for f in faces)
        mc = " // ".join(f["mc"] for f in faces)
        cmc = sum(f["cmc"] for f in faces)
        types = " // ".join(f["types"] for f in faces)
        chunks: list[str] = []
        for f in faces:
            head = f"{f['name']} ({f['mc']})" if f["mc"] else f["name"]
            chunks.append(f"{head}\n{f['text']}" if f["text"] else head)
        entry: dict = {
            "mc": mc,
            "cmc": cmc,
            "types": types,
            "text": "\n//\n".join(chunks),
        }
        return name, entry

    front = faces[0]
    text_parts: list[str] = []
    if front["text"]:
        text_parts.append(front["text"])
    for alt in faces[1:]:
        text_parts.append(_format_back_summary(alt))
    entry = {
        "mc": front["mc"],
        "cmc": front["cmc"],
        "types": front["types"],
        "text": "\n".join(text_parts),
    }
    if "pt" in front:
        entry["pt"] = front["pt"]
    if "loyalty" in front:
        entry["loyalty"] = front["loyalty"]
    if "defense" in front:
        entry["defense"] = front["defense"]
    return front["name"], entry


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def scan_cardsfolder(cardsfolder: Path) -> dict[str, dict]:
    """Scan all card scripts under cardsfolder in deterministic path order."""
    if not cardsfolder.is_dir():
        raise FileNotFoundError(f"cardsfolder not found: {cardsfolder}")
    rel_paths: list[tuple[str, Path]] = []
    for dirpath, _, filenames in os.walk(cardsfolder):
        dp = Path(dirpath)
        for fn in filenames:
            if fn.endswith(".txt"):
                full = dp / fn
                rel = full.relative_to(cardsfolder).as_posix()
                rel_paths.append((rel, full))
    rel_paths.sort(key=lambda item: item[0])
    paths = [p for _, p in rel_paths]

    workers = min(16, max(2, (os.cpu_count() or 4) * 2))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        texts = list(pool.map(_read_text, paths))

    scripts: dict[str, dict] = {}
    for text in texts:
        parsed = parse_script(text)
        if parsed is None:
            continue
        name, fields = parsed
        # Match SA-engine CardDb::index(): first sorted script file wins on duplicate.
        scripts.setdefault(name, fields)
    return scripts


def build_catalog(
    pool_path: Path = DEFAULT_POOL,
    cardsfolder: Path = DEFAULT_CARDSFOLDER,
) -> dict:
    """Merge pool.json legality metadata with SA-engine card script details."""
    pool = json.loads(pool_path.read_text(encoding="utf-8"))
    pool_cards = pool["cards"]
    scripts = scan_cardsfolder(cardsfolder)

    missing = [name for name in pool_cards if name not in scripts]
    if missing:
        sample = ", ".join(missing[:10])
        raise ValueError(f"{len(missing)} pool cards missing from cardsfolder: {sample}")

    merged: dict[str, dict] = {}
    for name in sorted(pool_cards):
        merged[name] = {**pool_cards[name], **scripts[name]}

    return {
        "engine": pool["engine"],
        "source": pool["source"],
        "cards": merged,
    }


def serialize_catalog(data: dict) -> bytes:
    """Encode catalog deterministically as compact UTF-8 JSON."""
    return json.dumps(
        data,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")


def write_catalog(data: dict, output: Path = DEFAULT_OUTPUT) -> bytes:
    """Serialize and write catalog to output path, returning encoded bytes."""
    encoded = serialize_catalog(data)
    output.write_bytes(encoded)
    return encoded


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pool", type=Path, default=DEFAULT_POOL)
    parser.add_argument("--cardsfolder", type=Path, default=DEFAULT_CARDSFOLDER)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify output file matches freshly generated catalog without overwriting.",
    )
    args = parser.parse_args(argv)

    data = build_catalog(args.pool, args.cardsfolder)
    encoded = serialize_catalog(data)
    digest = hashlib.sha256(encoded).hexdigest()

    if args.check:
        if not args.output.is_file():
            raise SystemExit(f"catalog missing: {args.output}")
        existing = args.output.read_bytes()
        if existing != encoded:
            raise SystemExit(f"catalog drift detected: {args.output} (expected sha256 {digest})")
        print(f"OK: {len(data['cards'])} cards, {len(encoded):,} bytes, sha256={digest}")
        return 0

    args.output.write_bytes(encoded)
    print(f"Wrote {args.output}: {len(data['cards'])} cards, {len(encoded):,} bytes, sha256={digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
