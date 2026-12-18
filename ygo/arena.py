"""Windows/WSL CLI launcher for CricketArena's MyCard YGOPro environment."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
elif sys.path[0] != str(HERE):
    sys.path.remove(str(HERE))
    sys.path.insert(0, str(HERE))

import importlib.util
import cards_tool

MYCARD_CACHE = ROOT / ".cache/mycard"
LEGACY_DECKS = ROOT / ".cache/ygo/decks"
STARTER_DECK = HERE / "starter/deck.ydk"
STARTER_BOT = HERE / "starter/bot"
DEFAULT_WSL_DISTRO = os.environ.get("CRICKETARENA_WSL_DISTRO", "Ubuntu-24.04")


def to_linux_path(path: Path) -> str:
    resolved = path.resolve()
    if os.name != "nt":
        return str(resolved)
    if len(resolved.drive) != 2:
        raise SystemExit(f"Expected a local Windows drive path: {resolved}")
    return "/mnt/" + resolved.drive[0].lower() + resolved.as_posix()[2:]


def wsl_runtime_cmd(*runtime_args: str) -> list[str]:
    runtime_py = HERE / "runtime.py"
    if os.name == "nt":
        return [
            "wsl.exe",
            "-d",
            DEFAULT_WSL_DISTRO,
            "--exec",
            "python3",
            "-u",
            to_linux_path(runtime_py),
            *runtime_args,
        ]
    return [sys.executable, "-u", str(runtime_py), *runtime_args]


_YGO_LEGALITY_MOD = None


def _import_legality():
    global _YGO_LEGALITY_MOD
    if _YGO_LEGALITY_MOD is not None:
        return _YGO_LEGALITY_MOD
    leg_path = HERE / "legality.py"
    if not leg_path.is_file():
        return None
    spec = importlib.util.spec_from_file_location("ygo_legality", leg_path)
    if spec is None or spec.loader is None:
        return None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    _YGO_LEGALITY_MOD = mod
    return mod


def _resolve_deck(spec: str) -> Path:
    if spec.lower() == "starter" and STARTER_DECK.is_file():
        return STARTER_DECK
    p = Path(spec)
    if p.is_file():
        return p
    if not spec.lower().endswith(".ydk"):
        cand = LEGACY_DECKS / f"{spec}.ydk"
        if cand.is_file():
            return cand
        cand2 = HERE / "starter" / f"{spec}.ydk"
        if cand2.is_file():
            return cand2
    raise SystemExit(f"Deck file not found: {spec}")


def _resolve_bot(spec: str | None) -> Path:
    if not spec:
        if (STARTER_BOT / "main.py").is_file():
            return STARTER_BOT
        return HERE / "bots/battle.py"
    low = spec.lower()
    if low == "starter" and (STARTER_BOT / "main.py").is_file():
        return STARTER_BOT
    if low in ("battle", "first", "uniform"):
        cand = HERE / "bots" / f"{low}.py"
        if cand.is_file():
            return cand
    p = Path(spec)
    if p.is_file() or (p.is_dir() and (p / "main.py").is_file()):
        return p
    raise SystemExit(f"Bot script or directory (with main.py) not found: {spec}")


def _validate_deck_compat(
    deck_path: Path,
    cat: cards_tool.CardCatalog,
    *,
    enforce_banlist: bool = True,
) -> dict[str, Any]:
    """Validate via ygo/legality.py (with normalized return shape)."""
    leg = _import_legality()
    if leg is None:
        raise SystemExit("Missing ygo/legality.py. Cannot validate decks.")

    raw = leg.validate_deck(deck_path, enforce_banlist=enforce_banlist)
    if isinstance(raw, dict):
        errors = list(raw.get("errors", []))
        valid = bool(raw.get("valid", raw.get("ok", not errors)))
        main_ids = list(raw.get("main", []))
        extra_ids = list(raw.get("extra", []))
        side_ids = list(raw.get("side", []))
        banlist_name = raw.get("banlist") or raw.get("lflist") or cat.banlist_name
    else:
        parsed = leg.parse_ydk(deck_path)
        valid = bool(raw)
        errors = []
        main_ids = list(parsed.get("main", []))
        extra_ids = list(parsed.get("extra", []))
        side_ids = list(parsed.get("side", []))
        banlist_name = cat.banlist_name

    return {
        "valid": valid,
        "errors": errors,
        "main": main_ids,
        "extra": extra_ids,
        "side": side_ids,
        "banlist": banlist_name,
        "enforce_banlist": enforce_banlist,
        "raw": raw,
    }


def cmd_doctor(args: argparse.Namespace) -> int:
    issues: list[str] = []
    win_db = MYCARD_CACHE / "cards.cdb"
    win_lf = MYCARD_CACHE / "lflist.conf"
    win_strings = MYCARD_CACHE / "client/strings.conf"

    print("=== Windows Local MyCard Cache ===")
    if win_db.is_file():
        with sqlite3.connect(win_db.resolve().as_uri() + "?mode=ro", uri=True) as conn:
            win_cards = int(conn.execute("SELECT COUNT(*) FROM datas INNER JOIN texts ON datas.id = texts.id").fetchone()[0])
        print(f"  cards.cdb   : OK ({win_cards} cards) [{win_db}]")
    else:
        issues.append(f"Missing Windows cards.cdb: {win_db}")
        print(f"  cards.cdb   : MISSING [{win_db}]")

    if win_lf.is_file():
        header, lf = cards_tool.load_lflist_file(win_lf)
        c0 = sum(1 for v in lf.values() if v == 0)
        c1 = sum(1 for v in lf.values() if v == 1)
        c2 = sum(1 for v in lf.values() if v == 2)
        print(f"  lflist.conf : OK ({header}: 禁{c0}/限{c1}/准限{c2}) [{win_lf}]")
    else:
        issues.append(f"Missing Windows lflist.conf: {win_lf}")
        print(f"  lflist.conf : MISSING [{win_lf}]")

    print(f"  strings.conf: {'OK' if win_strings.is_file() else 'OPTIONAL-MISSING'} [{win_strings}]")
    print(f"  starter deck: {'OK' if STARTER_DECK.is_file() else 'MISSING'} [{STARTER_DECK}]")
    print(f"  starter bot : {'OK' if (STARTER_BOT / 'main.py').is_file() else 'MISSING'} [{STARTER_BOT}]")

    print("\n=== WSL2 MyCard Engine & Sandbox ===", flush=True)
    proc = subprocess.run(wsl_runtime_cmd("doctor"))
    if proc.returncode != 0:
        issues.append(f"WSL2 doctor exited with code {proc.returncode}")

    if issues:
        print("\nDoctor FAILED:")
        for item in issues:
            print(f"  - {item}", file=sys.stderr)
        return 1
    print("\nDoctor OK: Windows cache + WSL2 MyCard engine + Linux sandbox ready.")
    return 0


def cmd_decks(args: argparse.Namespace) -> int:
    cat = cards_tool.get_catalog()
    leg = _import_legality()

    entries: list[tuple[str, str, Path]] = []
    if STARTER_DECK.is_file():
        entries.append(("starter", "starter", STARTER_DECK))
    if LEGACY_DECKS.is_dir():
        for ydk in sorted(LEGACY_DECKS.glob("*.ydk")):
            entries.append((ydk.stem, "legacy-regression", ydk))

    if not entries:
        print("No .ydk deck files found.")
        return 0

    print(f"Available YDK decks (banlist check against {cat.banlist_name}):")
    for name, source, path in entries:
        if leg is not None:
            info = _validate_deck_compat(path, cat, enforce_banlist=True)
            status = f"PASS {cat.banlist_name}" if info["valid"] else f"FAIL ({len(info['errors'])} err: {info['errors'][0]})"
            counts = f"Main {len(info['main']):>2} / Extra {len(info['extra']):>2}"
        else:
            status = "(legality.py unavailable)"
            counts = ""
        print(f"  {name:<20} [{source:<17}] {counts:<19} {status}")
    return 0


def cmd_check_deck(args: argparse.Namespace) -> int:
    deck_path = _resolve_deck(args.ydk)
    cat = cards_tool.get_catalog()
    info = _validate_deck_compat(deck_path, cat, enforce_banlist=not args.no_banlist)

    def _section_stats(ids: list[int]) -> tuple[list[dict[str, Any]], dict[str, int]]:
        counts = Counter(ids)
        rows: list[dict[str, Any]] = []
        breakdown = {"monster": 0, "spell": 0, "trap": 0, "unknown": 0}
        for code, qty in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
            card = cat.cards.get(code)
            if card is None:
                breakdown["unknown"] += qty
                rows.append({"code": code, "qty": qty, "name": "<UNKNOWN>", "type": "?", "limit": None})
            else:
                ctype = card["type"]
                if ctype & cards_tool.TYPE_MONSTER:
                    breakdown["monster"] += qty
                elif ctype & cards_tool.TYPE_SPELL:
                    breakdown["spell"] += qty
                elif ctype & cards_tool.TYPE_TRAP:
                    breakdown["trap"] += qty
                rows.append({
                    "code": code,
                    "qty": qty,
                    "name": card["name"],
                    "type": cards_tool.format_types(ctype),
                    "limit": cat.limit_of(card),
                })
        return rows, breakdown

    main_rows, main_bd = _section_stats(info["main"])
    extra_rows, _ = _section_stats(info["extra"])
    side_rows, _ = _section_stats(info["side"])

    if args.json:
        payload = {
            "path": str(deck_path),
            "valid": info["valid"],
            "banlist": info["banlist"] if info["enforce_banlist"] else "(disabled)",
            "errors": info["errors"],
            "counts": {
                "main": len(info["main"]),
                "extra": len(info["extra"]),
                "side": len(info["side"]),
                "main_breakdown": main_bd,
            },
            "main": main_rows,
            "extra": extra_rows,
            "side": side_rows,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0 if info["valid"] else 1

    verdict = "PASS" if info["valid"] else "FAIL"
    ban_label = info["banlist"] if info["enforce_banlist"] else "no-banlist"
    print(f"Deck: {deck_path}")
    print(
        f"Status: {verdict} ({ban_label}) | "
        f"Main: {len(info['main'])} (怪兽 {main_bd['monster']} / 魔法 {main_bd['spell']} / 陷阱 {main_bd['trap']}) | "
        f"Extra: {len(info['extra'])} | Side: {len(info['side'])}"
    )
    if info["errors"]:
        print("\nLegality Errors:")
        for err in info["errors"]:
            print(f"  - {err}")

    def _print_section(title: str, rows: list[dict[str, Any]]) -> None:
        if not rows:
            return
        print(f"\n[{title}]")
        for r in rows:
            lim = f" [{cards_tool.banlist_tag(r['limit'])}]" if r["limit"] is not None and r["limit"] < 3 else ""
            print(f"  {r['qty']}x  {r['code']:>8}  {r['name']}  ({r['type']}){lim}")

    _print_section("Main Deck", main_rows)
    _print_section("Extra Deck", extra_rows)
    _print_section("Side Deck", side_rows)
    return 0 if info["valid"] else 1


def cmd_duel(args: argparse.Namespace) -> int:
    if not 0 <= args.seed < 2**31:
        raise SystemExit("Seed must be in [0, 2^31)")
    out = args.out or (ROOT / ".arena/ygo-mycard" / datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
    if out.exists():
        raise SystemExit(f"Choose a new output directory (already exists): {out}")

    deck1 = _resolve_deck(args.deck1)
    deck2 = _resolve_deck(args.deck2)
    bot1 = _resolve_bot(args.bot1)
    bot2 = _resolve_bot(args.bot2)

    out.parent.mkdir(parents=True, exist_ok=True)
    use_sandbox = True if args.sandbox is None else bool(args.sandbox)
    mode_flag = "--sandbox" if use_sandbox else "--trusted-local"

    judge_args = [
        "--deck1", to_linux_path(deck1),
        "--deck2", to_linux_path(deck2),
        "--bot1", to_linux_path(bot1),
        "--bot2", to_linux_path(bot2),
        "--seed", str(args.seed),
        "--out", to_linux_path(out),
        mode_flag,
    ]
    if args.no_shuffle:
        judge_args.append("--no-shuffle")
    if args.no_banlist:
        judge_args.append("--no-banlist")

    print(f"Running MyCard duel ({mode_flag}) -> {out.resolve()}", flush=True)
    proc = subprocess.run(wsl_runtime_cmd("duel", *judge_args))

    result_file = out / "result.json"
    replay_file = out / "replay.yrp"
    if not replay_file.is_file() and (out / "replay.yrp2").is_file():
        replay_file = out / "replay.yrp2"
    if result_file.is_file():
        res = json.loads(result_file.read_text(encoding="utf-8"))
        print("\n=== Duel Summary ===")
        print(
            f"  Status : {res.get('status')} | Winner: {res.get('winner')} | "
            f"Reason: {res.get('win_reason')} | Turns: {res.get('turns')} | Steps: {res.get('steps')}"
        )
        if res.get("lp") is not None:
            print(f"  FinalLP: {res.get('lp')}")
        if res.get("fault"):
            print(f"  Fault  : {json.dumps(res['fault'], ensure_ascii=False)}")
        if res.get("error"):
            print(f"  Error  : {res.get('error')}")
        print(f"  Result : {result_file.resolve()}")
        if replay_file.is_file():
            print(f"  Replay : {replay_file.resolve()}")
    return proc.returncode


def cmd_replay(args: argparse.Namespace) -> int:
    yrp = Path(args.yrp)
    if not yrp.is_file():
        raise SystemExit(f"Replay file not found: {yrp}")
    extra = ["--json"] if args.json else []
    proc = subprocess.run(wsl_runtime_cmd("replay", to_linux_path(yrp), *extra))
    return proc.returncode


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    raw_argv = list(sys.argv[1:] if argv is None else argv)
    # Delegate `arena.py card ...` directly to cards_tool.py so all search/show/banlist filters work
    if raw_argv and raw_argv[0] == "card":
        rest = raw_argv[1:]
        if not rest or rest[0] in ("-h", "--help"):
            return cards_tool.main(["search", "--help"])
        if rest[0] in ("search", "show", "banlist", "archetypes"):
            return cards_tool.main(rest)
        return cards_tool.main(["search", *rest])

    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)

    sub.add_parser("doctor", help="Verify Windows cache, WSL2 MyCard engine, and Linux sandbox")
    sub.add_parser("card", help="Search/inspect cards (delegates to ygo/cards_tool.py)")
    sub.add_parser("decks", help="List available YDK decks and their !2026.10 legality status")

    p_check = sub.add_parser("check-deck", help="Validate a YDK deck and print card breakdown")
    p_check.add_argument("ydk", help="Path to .ydk file, 'starter', or legacy deck name")
    p_check.add_argument("--no-banlist", action="store_true", help="Skip !2026.10 banlist limits")
    p_check.add_argument("--json", action="store_true", help="Emit JSON output")

    default_deck = "starter" if STARTER_DECK.is_file() else "BlueEyes"
    p_duel = sub.add_parser("duel", help="Run a 1v1 duel in WSL2 MyCard engine via ygo/judge.py")
    p_duel.add_argument("--deck1", default=default_deck, help="Seat 1 deck path or preset name")
    p_duel.add_argument("--deck2", default=default_deck, help="Seat 2 deck path or preset name")
    p_duel.add_argument("--bot1", help="Seat 1 bot dir/script (default: starter bot)")
    p_duel.add_argument("--bot2", help="Seat 2 bot dir/script (default: starter bot)")
    p_duel.add_argument("--seed", type=int, default=42, help="PRNG seed in [0, 2^31)")
    p_duel.add_argument("--no-shuffle", action="store_true", help="Disable deck shuffling for fixed-hand tests")
    p_duel.add_argument("--out", type=Path, help="New output directory")
    mode = p_duel.add_mutually_exclusive_group()
    mode.add_argument("--sandbox", dest="sandbox", action="store_true", default=None, help="Run bots in Linux namespace/seccomp sandbox (default)")
    mode.add_argument("--trusted-local", dest="sandbox", action="store_false", help="Run trusted local bots without Linux sandbox")
    p_duel.add_argument("--no-banlist", action="store_true", help="Allow banlist-violating decks (e.g. legacy regressions)")

    p_replay = sub.add_parser("replay", help="Verify a .yrp / .yrp2 replay deterministically in WSL2")
    p_replay.add_argument("yrp", help="Path to replay.yrp (or legacy replay.yrp2) file")
    p_replay.add_argument("--json", action="store_true", help="Emit JSON output")

    args = parser.parse_args(raw_argv)
    if args.action == "doctor":
        return cmd_doctor(args)
    if args.action == "decks":
        return cmd_decks(args)
    if args.action == "check-deck":
        return cmd_check_deck(args)
    if args.action == "duel":
        return cmd_duel(args)
    if args.action == "replay":
        return cmd_replay(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
