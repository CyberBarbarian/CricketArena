"""Run a repeatable integration game with trusted local decks and the starter bot."""
import argparse
import asyncio
import json
import shutil
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from arena import ROOT, check, encode, package, read
from judge import digest, play, replay, snapshot

DECKS = ("elves", "goblins", "soldiers", "drakes")


def stage_fixture(stage, seed, candidate=None, seat=None, seats=4, opponents=None):
    check(type(seats) is int and seats in (2, 4), "expected 2 or 4 seats")
    check(seat is None or (type(seat) is int and 0 <= seat < seats), f"seat must be in 0..{seats - 1}")
    check(seat is None or candidate is not None, "candidate required when seat is set")
    opp_list = list(opponents or ())
    if opp_list:
        check(seat is not None, "seat required when custom opponents are provided")
        check(len(opp_list) <= seats - 1, f"expected at most {seats - 1} opponents for {seats}-seat game")
    entries = {}
    decks = []
    chosen = list(DECKS[:seats])
    opp_idx = 0
    for index, name in enumerate(DECKS[:seats]):
        folder = stage / str(index)
        source = ROOT / "starter"
        card_file = ROOT / "src" / "fixtures" / f"{name}.json"
        if index == seat:
            source, card_file = candidate, candidate / "deck.json"
            chosen[index] = name = "candidate"
        elif opp_idx < len(opp_list):
            opp_dir = Path(opp_list[opp_idx])
            opp_idx += 1
            source, card_file = opp_dir, opp_dir / "deck.json"
            chosen[index] = name = f"opponent-{opp_idx}"
        shutil.copytree(source / "bot", folder / "bot", symlinks=True,
                        ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copyfile(card_file, folder / "deck.json")
        entries[name] = digest(package(folder))
        decks.append(read(folder / "deck.json"))
    game = {"id": "fixture" if candidate is None else "practice", "seed": seed, "seats": chosen, "entries": entries}
    (stage / "game.json").write_bytes(encode({**game, "plan_id": digest(encode(game))}))
    (stage / "decks.json").write_bytes(encode(decks))


async def exercise(seed, out, seats=4):
    with TemporaryDirectory() as tmp:
        stage = Path(tmp)
        stage_fixture(stage, seed, seats=seats)
        print(out, flush=True)
        info = snapshot(stage)
        result = await play(stage, out)
        verified = await replay(out / "trace.jsonl", info)
        check(verified == read(out / "result.json")["games"]["fixture"], "different replay result")
        print(json.dumps({**result, "replay_verified": True}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--seats", type=int, choices=(2, 4), default=4)
    parser.add_argument("--out", type=Path, default=ROOT / ".arena" / datetime.now().strftime("fixtures-%Y%m%d-%H%M%S"))
    args = parser.parse_args()
    asyncio.run(exercise(args.seed, args.out, seats=args.seats))
