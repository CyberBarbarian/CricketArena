"""Parameterizable Solo Arcanum 0.4.6 replay converter & validator. No GUI or record import."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
TRACE = ROOT / ".arena/showcase/round-1/r1-g1/trace.jsonl"
OUT = ROOT / ".arena/solo-r1-g1"
RUNTIME = Path(os.environ.get("LOCALAPPDATA", "")) / "Solo Arcanum/runtime"
ENGINE = RUNTIME / "native/mtg-engine-sidecar.exe"
CACHE = ROOT / ".cache/solo/library"
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def match_seed(seed):
    # Undo the first SplitMix64 output, then undo the match domain separator.
    mod = 1 << 64
    gamma = 0x9E3779B97F4A7C15
    z = seed ^ (seed >> 31) ^ (seed >> 62)
    z = z * pow(0x94D049BB133111EB, -1, mod) % mod
    z ^= (z >> 27) ^ (z >> 54)
    z = z * pow(0xBF58476D1CE4E5B9, -1, mod) % mod
    return ((z ^ (z >> 30) ^ (z >> 60)) - gamma) % mod ^ gamma


def splitmix64_next(state):
    mod = 1 << 64
    state = (state + 0x9E3779B97F4A7C15) % mod
    z = state
    z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) % mod
    z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) % mod
    return state, z ^ (z >> 31)


def choose_first_seat(seed, seats):
    """Return the seat chosen by Solo Arcanum's opening SplitMix64 roll."""
    if seats <= 0:
        raise ValueError(f"invalid seat count: {seats}")
    u64_max = (1 << 64) - 1
    zone = u64_max - (u64_max % seats)
    state = seed
    while True:
        state, x = splitmix64_next(state)
        if x < zone:
            return x % seats


def card(i, seats=4, commanders_per_seat=None):
    """Remap initial object IDs from CricketEngine (commanders first) to Solo Arcanum (commanders last)."""
    limit = seats * 100
    if i >= limit:
        return i
    seat = i // 100
    offset = i % 100
    count = commanders_per_seat[seat] if commanders_per_seat is not None else 1
    if offset < count:
        return seat * 100 + (100 - count) + offset
    return i - count


def _remap_target(target, remap):
    if isinstance(target, dict) and "object" in target:
        out = target.copy()
        out["object"] = remap(out["object"])
        return out
    return target


def _remap_choices(choices, remap):
    if not isinstance(choices, dict):
        return choices
    out = choices.copy()
    if "targets" in out and out["targets"]:
        out["targets"] = [[_remap_target(t, remap) for t in group] for group in out["targets"]]
    for key in ("sacrifice", "discard", "tap", "splice", "convokeKeep", "tapToPay"):
        if key in out and out[key]:
            out[key] = [remap(x) for x in out[key]]
    if "costPicks" in out and out["costPicks"]:
        out["costPicks"] = [[remap(x) for x in group] for group in out["costPicks"]]
    if "delve" in out and out["delve"]:
        out["delve"] = [
            [remap(x) for x in item] if isinstance(item, list) else remap(item)
            for item in out["delve"]
        ]
    if "permit" in out and out["permit"] is not None:
        out["permit"] = remap(out["permit"])
    if "counterTakes" in out and out["counterTakes"]:
        out["counterTakes"] = [
            {**entry, "card": remap(entry["card"])} if isinstance(entry, dict) and "card" in entry else entry
            for entry in out["counterTakes"]
        ]
    return out


def action(raw, seats=4, commanders_per_seat=None):
    remap = lambda idx: card(idx, seats=seats, commanders_per_seat=commanders_per_seat)
    a = raw.copy()
    if "card" in a:
        a["card"] = remap(a["card"])
    if "source" in a:
        a["source"] = remap(a["source"])
    if "cards" in a:
        a["cards"] = [remap(x) for x in a["cards"]]
    if "piles" in a:
        a["piles"] = [[remap(x) for x in p] for p in a["piles"]]
    if "bottom" in a:
        a["bottom"] = [remap(x) for x in a["bottom"]]
    if "targets" in a:
        a["targets"] = [_remap_target(t, remap) for t in a["targets"]]
    if "attackers" in a:
        a["attackers"] = [[remap(atk), _remap_target(tgt, remap)] for atk, tgt in a["attackers"]]
    if "blocks" in a:
        a["blocks"] = [[remap(blk), remap(atk)] for blk, atk in a["blocks"]]
    if "choices" in a:
        a["choices"] = _remap_choices(a["choices"], remap)
    return a


def deck(name, d):
    commanders = "".join(f"1 {c}\n" for c in d["commanders"])
    main = "".join(f"{n} {k}\n" for k, n in d["main"].items())
    return f"[metadata]\nName={name}\nFormat=commander\n[Commander]\n{commanders}[Main]\n{main}"


def journal(**fields):
    return {"k": "out", "m": {"type": "record_journal", **fields}}


def records(rows):
    game = rows[0]["game"]
    seats = game["seats"]
    total_seats = len(seats)
    if total_seats not in (2, 4):
        raise ValueError(f"Unsupported seat count {total_seats}; expected 2 or 4")
    decks_meta = rows[0]["decks"]
    if len(decks_meta) != total_seats:
        raise ValueError(f"Seat count ({total_seats}) does not match deck count ({len(decks_meta)})")
    commanders_per_seat = [len(d["commanders"]) for d in decks_meta]
    decks = [{"seat": i, "list": deck(name, decks_meta[i])} for i, name in enumerate(seats)]
    local_mode = "ffa" if total_seats == 4 else "duel"
    mode = dict(gameType="Commander", localMode=local_mode, mode="local")
    mseed = match_seed(game["seed"])
    chooser = choose_first_seat(mseed, total_seats)
    yield dict(k="header", engine="native", format="arcane-table-record", decks=decks, **mode)
    yield journal(start=dict(type="start", seed=mseed, matchStructure="bo1",
                             totalSeats=total_seats, **mode))
    yield journal(seq=0, entry=dict(now=0, seat=chooser, action=dict(kind="chooseFirst", first=0)))
    for i, row in enumerate(rows[1:-1], 1):
        move = dict(
            kind="game",
            action=action(row["action"], seats=total_seats, commanders_per_seat=commanders_per_seat),
        )
        yield journal(seq=i, entry=dict(now=0, seat=row["actor"], action=move))


def script_stem(name):
    """Mirror mtg-engine db.rs::script_stem for Forge cardsfolder lookup."""
    out = []
    for ch in name:
        if ch.isalnum():
            out.append(ch.lower())
        elif ch in (" ", "-") and (not out or out[-1] != "_"):
            out.append("_")
    return "".join(out).strip("_")


def fold_name(name):
    """ASCII-fold card names (strip diacritics, ae/oe ligatures, punctuation)."""
    replaced = (
        name.replace("Æ", "Ae").replace("æ", "ae")
        .replace("Œ", "Oe").replace("œ", "oe")
    )
    decomposed = unicodedata.normalize("NFKD", replaced)
    return "".join(ch.lower() for ch in decomposed if not unicodedata.combining(ch) and ch.isalnum())


def deck_card_names(decks):
    names = set()
    for d in decks:
        names.update(d.get("commanders", ()))
        names.update(d.get("main", {}).keys())
    return sorted(names)


def _script_matches_name(path, card_name):
    try:
        text = path.read_text(encoding="utf8", errors="replace")
    except OSError:
        return False
    names = [line[5:].strip() for line in text.splitlines() if line.startswith("Name:")]
    if card_name in names:
        return True
    if " // " in card_name and len(names) > 1 and " // ".join(names) == card_name:
        return True
    folded = fold_name(card_name)
    return any(fold_name(n) == folded for n in names)


def resolve_card_script(cardsfolder, card_name):
    """Return path relative to cardsfolder for card_name, or None if absent."""
    cardsfolder = Path(cardsfolder)
    if not cardsfolder.is_dir():
        return None
    stem = script_stem(card_name)
    if not stem:
        return None
    candidates = [stem]
    if " // " in card_name:
        left = script_stem(card_name.split(" // ", 1)[0])
        if left and left not in candidates:
            candidates.append(left)
    folded_stem = script_stem(
        "".join(
            ch for ch in unicodedata.normalize(
                "NFKD",
                card_name.replace("Æ", "Ae").replace("æ", "ae").replace("Œ", "Oe").replace("œ", "oe"),
            )
            if not unicodedata.combining(ch)
        )
    )
    if folded_stem and folded_stem not in candidates:
        candidates.append(folded_stem)

    for cand in candidates:
        first = cand[0]
        rel = Path(first) / f"{cand}.txt"
        if (cardsfolder / rel).is_file():
            return rel

    for cand in candidates:
        subdir = cardsfolder / cand[0]
        if not subdir.is_dir():
            continue
        for hit in sorted(subdir.glob(f"{cand}_*.txt")):
            if _script_matches_name(hit, card_name):
                return hit.relative_to(cardsfolder)

    # Last-resort check within the initial letter bucket for diacritic/punctuation variants.
    target_folded = fold_name(card_name)
    for bucket in dict.fromkeys(c[0] for c in candidates if c):
        subdir = cardsfolder / bucket
        if not subdir.is_dir():
            continue
        for hit in sorted(subdir.glob("*.txt")):
            if fold_name(hit.stem) == target_folded and _script_matches_name(hit, card_name):
                return hit.relative_to(cardsfolder)
    return None


def default_card_sources(root=ROOT):
    root = Path(root)
    return [
        root / ".cache/sa-engine/cards",
        root / ".cache/arcane",
        root / ".cache/arcane/res",
    ]


def _resolve_cardsfolder_dir(source):
    source = Path(source)
    for candidate in (source / "cardsfolder", source / "res/cardsfolder"):
        if candidate.is_dir():
            return candidate
    if source.name == "cardsfolder" and source.is_dir():
        return source
    return None


def _resolve_tokenscripts_dir(source):
    source = Path(source)
    for candidate in (source / "tokenscripts", source / "res/tokenscripts"):
        if candidate.is_dir():
            return candidate
    if source.name == "cardsfolder" and (source.parent / "tokenscripts").is_dir():
        return source.parent / "tokenscripts"
    return None


def find_missing_cards(decks, native_res_dir):
    native_cards = Path(native_res_dir) / "cardsfolder"
    return [
        name for name in deck_card_names(decks)
        if resolve_card_script(native_cards, name) is None
    ]


def _normalized_text(path):
    return path.read_text(encoding="utf8", errors="replace").replace("\r\n", "\n")


def patch_card_overlay(decks, native_res_dir, cache_dir, source_dirs=None, *, include_differing=False):
    """Copy missing (and optionally updated) deck card scripts into isolated cache_dir/res overlay.

    Never writes to native_res_dir.
    """
    native_res_dir = Path(native_res_dir)
    cache_dir = Path(cache_dir)
    native_cards = native_res_dir / "cardsfolder"
    sources = list(source_dirs) if source_dirs is not None else default_card_sources()
    source_card_dirs = [d for d in (_resolve_cardsfolder_dir(s) for s in sources) if d is not None]
    source_token_dirs = [d for d in (_resolve_tokenscripts_dir(s) for s in sources) if d is not None]

    to_patch = []
    unpatched_missing = []

    for name in deck_card_names(decks):
        native_rel = resolve_card_script(native_cards, name)
        if native_rel is None:
            found = None
            for src_dir in source_card_dirs:
                src_rel = resolve_card_script(src_dir, name)
                if src_rel is not None:
                    found = (src_rel, src_dir / src_rel)
                    break
            if found is None:
                unpatched_missing.append(name)
            else:
                to_patch.append((name, found[0], found[1], "missing"))
        elif include_differing:
            native_file = native_cards / native_rel
            native_txt = _normalized_text(native_file)
            for src_dir in source_card_dirs:
                src_rel = resolve_card_script(src_dir, name)
                if src_rel is not None:
                    src_file = src_dir / src_rel
                    if _normalized_text(src_file) != native_txt:
                        to_patch.append((name, native_rel, src_file, "updated"))
                    break

    patched_cards = []
    patched_tokens = []
    if to_patch:
        overlay_res = cache_dir / "res"
        for folder in ("cardsfolder", "tokenscripts"):
            src_native = native_res_dir / folder
            dest = overlay_res / folder
            if src_native.is_dir() and not dest.exists():
                shutil.copytree(src_native, dest)
            else:
                dest.mkdir(parents=True, exist_ok=True)

        for name, rel_path, src_file, reason in to_patch:
            dest_file = overlay_res / "cardsfolder" / rel_path
            dest_file.parent.mkdir(parents=True, exist_ok=True)
            src_bytes = src_file.read_bytes()
            if not dest_file.exists() or dest_file.read_bytes() != src_bytes:
                shutil.copyfile(src_file, dest_file)
            patched_cards.append({
                "card": name,
                "path": f"cardsfolder/{rel_path.as_posix()}",
                "source": str(src_file),
                "sha256": digest(dest_file.read_bytes()),
                "reason": reason,
            })

        overlay_tokens = overlay_res / "tokenscripts"
        for src_tok_dir in source_token_dirs:
            for src_tok in sorted(src_tok_dir.rglob("*.txt")):
                rel_tok = src_tok.relative_to(src_tok_dir)
                dest_tok = overlay_tokens / rel_tok
                if not dest_tok.exists():
                    dest_tok.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(src_tok, dest_tok)
                    patched_tokens.append({
                        "path": f"tokenscripts/{rel_tok.as_posix()}",
                        "source": str(src_tok),
                        "sha256": digest(dest_tok.read_bytes()),
                    })

    return {
        "patched_cards": patched_cards,
        "patched_tokens": patched_tokens,
        "unpatched_missing_cards": unpatched_missing,
        "overlay_dir": cache_dir,
    }


def _sanitize_id(value):
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", str(value)).strip("-")
    return cleaned or "game"


def game_id_from_trace(trace_path, header=None):
    trace_path = Path(trace_path)
    if header is None and trace_path.is_file():
        with trace_path.open("rb") as fh:
            first_line = fh.readline()
        if first_line:
            header = json.loads(first_line)
    if isinstance(header, dict):
        gid = header.get("game", {}).get("id")
        if gid:
            return _sanitize_id(gid)
    return _sanitize_id(trace_path.parent.name or trace_path.stem)


def default_out_dir(trace_path, game_id=None, root=ROOT):
    root = Path(root)
    trace_path = Path(trace_path)
    if game_id is None:
        try:
            if trace_path.resolve() == TRACE.resolve():
                return root / ".arena/solo-r1-g1"
        except OSError:
            pass
        game_id = game_id_from_trace(trace_path)
    return root / ".arena" / f"solo-{_sanitize_id(game_id)}"


def engine_path(runtime=None):
    rt = Path(runtime) if runtime is not None else RUNTIME
    if rt.suffix.lower() == ".exe":
        return rt
    return rt / "native/mtg-engine-sidecar.exe"


def format_expected_winners(winners):
    inner = ", ".join(f"PlayerId({w})" for w in winners)
    return f"Some([{inner}])"


def native(data, *args, engine=None, cache=None):
    data = Path(data)
    eng = Path(engine) if engine is not None else ENGINE
    cache_dir = Path(cache) if cache is not None else CACHE
    env = dict(os.environ, ARCANE_FORGE_RES_DIR=str(data / "res"), ARCANE_CACHE_DIR=str(cache_dir))
    proc = subprocess.run(
        [eng, *args],
        cwd=data,
        env=env,
        creationflags=CREATE_NO_WINDOW,
        capture_output=True,
        timeout=180,
    )
    return dict(exit_code=proc.returncode, output=(proc.stdout + proc.stderr).decode("utf8", "replace"))


def probe(path, data, *, engine=None, cache=None, final_turn=29):
    # Skip AI analysis after the final turn. The engine still consumes the journal.
    start_turn = max(1, int(final_turn) + 1)
    return native(data, "--atrec-probe", path, str(start_turn), str(start_turn + 1),
                  engine=engine, cache=cache)


def build_parser():
    parser = argparse.ArgumentParser(
        description="Convert a CricketArena trace.jsonl to a Solo Arcanum .atrec replay and validate it natively."
    )
    parser.add_argument(
        "--trace",
        type=Path,
        default=TRACE,
        help="Path to CricketArena trace.jsonl (default: .arena/showcase/round-1/r1-g1/trace.jsonl)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Output directory for <game_id>.atrec and validation.json (default: .arena/solo-<game_id>)",
    )
    parser.add_argument(
        "--runtime",
        type=Path,
        default=RUNTIME,
        help="Path to Solo Arcanum runtime directory (default: %%LOCALAPPDATA%%/Solo Arcanum/runtime)",
    )
    parser.add_argument(
        "--cache",
        type=Path,
        default=CACHE,
        help="Isolated cache and card-script overlay directory (default: .cache/solo/library)",
    )
    parser.add_argument(
        "--card-source",
        type=Path,
        action="append",
        default=None,
        help="Additional card script source directory (repeatable; defaults to .cache/sa-engine/cards and .cache/arcane)",
    )
    return parser


def parse_args(argv=None):
    return build_parser().parse_args(argv)


def run(trace_path, out_dir=None, *, runtime=None, cache=None, card_sources=None):
    trace_path = Path(trace_path)
    runtime_dir = Path(runtime) if runtime is not None else RUNTIME
    cache_dir = Path(cache) if cache is not None else CACHE
    eng = engine_path(runtime_dir)
    if not eng.is_file():
        raise FileNotFoundError(f"Solo Arcanum engine not found: {eng}")

    raw = trace_path.read_bytes()
    rows = [json.loads(line) for line in raw.splitlines() if line.strip()]
    header = rows[0]
    game = header["game"]
    seats = list(game["seats"])
    game_id = game_id_from_trace(trace_path, header)
    target_out = Path(out_dir) if out_dir is not None else default_out_dir(trace_path, game_id)

    target_out.mkdir(parents=True, exist_ok=True)
    cache_dir.mkdir(parents=True, exist_ok=True)

    record_name = f"{game_id}.atrec"
    path = target_out / record_name
    recs = list(records(rows))
    data = b"".join(json.dumps(r).encode() + b"\n" for r in recs)
    path.write_bytes(gzip.compress(data, mtime=0))

    final_turn = rows[-1]["turn"]
    winners = list(rows[-1]["winners"])
    expected_winner = format_expected_winners(winners)
    native_data = runtime_dir / "data"

    stock = probe(path, native_data, engine=eng, cache=cache_dir, final_turn=final_turn)
    result = stock
    active_data = native_data
    used_overlay = False
    patched_cards = []
    patched_tokens = []
    unpatched_missing = []

    sources = list(card_sources) if card_sources else default_card_sources()
    stock_ok = stock["exit_code"] == 0 and expected_winner in stock["output"]
    if not stock_ok:
        patch_info = patch_card_overlay(
            header["decks"], native_data / "res", cache_dir, sources, include_differing=False
        )
        patched_cards = patch_info["patched_cards"]
        patched_tokens = patch_info["patched_tokens"]
        unpatched_missing = patch_info["unpatched_missing_cards"]
        if patched_cards:
            active_data = cache_dir
            used_overlay = True
            result = probe(path, cache_dir, engine=eng, cache=cache_dir, final_turn=final_turn)

        if not (result["exit_code"] == 0 and expected_winner in result["output"]):
            patch_info2 = patch_card_overlay(
                header["decks"], native_data / "res", cache_dir, sources, include_differing=True
            )
            if patch_info2["patched_cards"]:
                patched_cards = patch_info2["patched_cards"]
                seen_tok = {t["path"] for t in patched_tokens}
                patched_tokens.extend(t for t in patch_info2["patched_tokens"] if t["path"] not in seen_tok)
                unpatched_missing = patch_info2["unpatched_missing_cards"]
                active_data = cache_dir
                used_overlay = True
                result = probe(path, cache_dir, engine=eng, cache=cache_dir, final_turn=final_turn)

    report = dict(
        game_id=game_id,
        record_file=record_name,
        trace_path=str(trace_path),
        seats=seats,
        seat_count=len(seats),
        commanders=[list(d.get("commanders", ())) for d in header["decks"]],
        choose_first_seat=recs[2]["m"]["entry"]["seat"],
        trace_sha256=digest(raw),
        record_sha256=digest(path.read_bytes()),
        engine_sha256=digest(eng.read_bytes()),
        actions=len(rows) - 2,
        original_turn=final_turn,
        original_winners=winners,
        gui_tested=False,
        used_overlay=used_overlay,
        data_dir=str(active_data),
        patched_cards=patched_cards,
        patched_tokens=patched_tokens,
        unpatched_missing_cards=unpatched_missing,
        stock=stock,
    )
    if used_overlay:
        if len(patched_cards) == 1:
            report["extra_sha256"] = patched_cards[0]["sha256"]
        report["supplemented"] = result

    report["winner_matches"] = result["exit_code"] == 0 and expected_winner in result["output"]
    with tempfile.TemporaryDirectory(dir=cache_dir) as tmp:
        samples = native(active_data, "--atrec-samples", path, tmp, engine=eng, cache=cache_dir)
        decisions = [
            json.loads(line)
            for f in sorted(Path(tmp).glob("*.jsonl"))
            for line in f.read_bytes().splitlines()
        ]
        report["native_decisions"] = len(decisions)
        report["turns_and_seats_match"] = samples["exit_code"] == 0 and (
            [(d["turn"], d["seat"]) for d in decisions] == [(r["turn"], r["actor"]) for r in rows[1:-1]]
        )

    receipt = json.dumps(report, ensure_ascii=False, indent=2)
    (target_out / "validation.json").write_text(receipt, encoding="utf8")
    return report


def main(argv=None):
    args = parse_args(argv)
    sources = list(args.card_source) + default_card_sources() if args.card_source else None
    report = run(
        args.trace,
        args.out,
        runtime=args.runtime,
        cache=args.cache,
        card_sources=sources,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not report["winner_matches"] or not report["turns_and_seats_match"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
