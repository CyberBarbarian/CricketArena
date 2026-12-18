"""Operate an EDH coding league. 'run' explicitly invokes configured paid clients."""
import argparse
import asyncio
import json
import sys
from pathlib import Path

from analytics import write_round_analytics
from arena import ROOT, check, encode, main, read
from fixtures.exercise import DECKS
from harness import command, develop, doctor, prepare
from judge import play_round
from portal import data, export

_OFFLINE_CLIENT = """import json, subprocess, sys
from pathlib import Path

name = sys.argv[1]
deck = json.loads(sys.argv[2])
window = json.loads(Path("window.json").read_bytes())
if window["round"] > 1:
    previous = json.loads(Path("review.json").read_bytes())[-1]
    assert len(previous["results"]) >= 1
    assert "timelines" in previous
    if previous["wins"][name] < len(previous["results"]):
        land = max(deck["main"], key=deck["main"].get)
        other = next(k for k, n in reversed(deck["main"].items()) if n == 1)
        del deck["main"][other]
        deck["main"][land] += 1
    with Path("bot/main.py").open("a", encoding="utf-8") as fp:
        fp.write(f"\\n# Revision after round {previous['round']}\\n")
Path("deck.json").write_text(json.dumps(deck), encoding="utf-8")
subprocess.run([sys.executable, "arena_cli.py", "submit"], check=True)
"""


def cli(home, *args):
    return main(["--db", str(home / "season.sqlite"), *map(str, args)], errors=True)


async def settle(home, early=False):
    home = Path(home)
    current = data(home)["rounds"][-1]
    number = current["round"]
    if current["state"] in ("open", "expired"):
        cli(home, "freeze", number, *(["--early"] if early else []))
    destination = home / f"round-{number}"
    verdict = await play_round(home / "season.sqlite", number, destination)
    report = cli(home, "publish", number, verdict["results"])
    (destination / "review.json").write_bytes(encode(report))
    write_round_analytics(home, number)
    print("Round", number, report["wins"], export(home), flush=True)


async def conduct(home, rounds, specs=None, *, season_config=None):
    home = Path(home)
    season_cfg_path = Path(season_config) if season_config is not None else ROOT / "season.json"
    offline = specs is None

    if not (home / "season.sqlite").exists():
        cfg = read(season_cfg_path)
        n_players = len(cfg["players"])
        check(n_players in (2, 4), "season players must have length 2 or 4")
        if offline:
            names = list(DECKS[:n_players])
            title = "两套牌 · 本地演练" if n_players == 2 else "四套牌 · 本地演练"
            cfg.update(players=names, title=title)
        else:
            names = list(specs)
            check(cfg["players"] == names, "clients must match season players")
            default_title = "CricketArena · 1v1 EDH" if n_players == 2 else "CricketArena · EDH"
            cfg.setdefault("title", default_title)
        home.mkdir(parents=True, exist_ok=True)
        (home / "config.json").write_bytes(encode(cfg))
        cli(home, "init", "--config", home / "config.json")
    else:
        existing_players = data(home)["players"]
        names = existing_players if offline else list(specs)

    seats_count = len(names)
    if offline:
        commands = {}
        for idx, p in enumerate(names):
            deck_name = p if p in DECKS else DECKS[idx]
            deck_json = (ROOT / "fixtures" / f"{deck_name}.json").read_text(encoding="utf-8")
            commands[p] = [sys.executable, "-c", _OFFLINE_CLIENT, p, deck_json]
        versions = {p: "offline fixture" for p in names}
    else:
        versions = doctor(specs)
        check(all(v["available"] for v in versions.values()), str(versions))
        commands = {p: sum(command(specs[p]), []) for p in names}

    for _ in range(rounds):
        season = data(home)
        check(season["players"] == names, "wrong season")
        number = len(season["rounds"]) + 1
        # Include public sampled board timelines verified safe for public dashboard export.
        previous = [r for r in season["rounds"] if r["state"] == "review"]
        check(not season["rounds"] or season["rounds"][-1]["state"] in ("review", "void"),
              "unfinished round: inspect receipts and use settle or arena.py")
        for p in names:
            prepare(home, p, number, previous, seats_count=seats_count)
        directory = home / f"round-{number}"
        directory.mkdir(exist_ok=True)
        (directory / "clients.json").write_bytes(encode(versions))
        window = cli(home, "open")
        window["seats_count"] = seats_count
        print("Development window", window, flush=True)
        outcomes = await asyncio.gather(
            *(develop(
                home,
                window,
                p,
                commands[p],
                spec=None if offline else specs[p],
                seats_count=seats_count,
            ) for p in names),
            return_exceptions=True,
        )
        results = {p: str(v) if isinstance(v, BaseException) else v for p, v in zip(names, outcomes)}
        (directory / "receipts.json").write_bytes(encode(results))
        status = cli(home, "status", number)
        check(set(status["entries"]) == set(names), f"missing submission, inspect {directory}/receipts.json")
        await settle(home, early=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    doc = sub.add_parser("doctor")
    doc.add_argument("--clients-config", type=Path, default=ROOT / "clients.json")
    doc.add_argument("--season-config", type=Path, default=ROOT / "season.json")
    for mode in ("rehearse", "run", "settle"):
        op = sub.add_parser(mode)
        op.add_argument("home", type=Path)
        if mode != "settle":
            op.add_argument("--rounds", type=int, default=2 if mode == "rehearse" else 1)
            op.add_argument("--season-config", type=Path, default=ROOT / "season.json")
            op.add_argument("--clients-config", type=Path, default=ROOT / "clients.json")
    args = parser.parse_args()
    if args.mode == "doctor":
        print(json.dumps(doctor(read(args.clients_config)), indent=2))
    elif args.mode == "settle":
        asyncio.run(settle(args.home.resolve()))
    else:
        check(args.rounds > 0, "rounds must be positive")
        specs = read(args.clients_config) if args.mode == "run" else None
        asyncio.run(conduct(args.home.resolve(), args.rounds, specs, season_config=args.season_config))
