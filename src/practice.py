"""Development game against bundled test decks. Never imports participant Python."""
import argparse
import asyncio
import inspect
import json
import tempfile
from pathlib import Path

from arena import check, package, read
from fixtures.exercise import stage_fixture
from judge import play
from legality import validate_deck


def _check_deck(deck, bracket=None, extra_banned=None):
    params = inspect.signature(validate_deck).parameters
    if "bracket" in params:
        validate_deck(deck, bracket=bracket, extra_banned=extra_banned)
    else:
        validate_deck(deck)


async def practice(folder, out, seed=42, seat=0, seats=4, opponents=None, *, bracket=None, extra_banned=None):
    folder, out = Path(folder), Path(out)
    check(type(seats) is int and seats in (2, 4), "expected 2 or 4 seats")
    check(type(seat) is int and 0 <= seat < seats, f"seat must be in 0..{seats - 1}")
    _check_deck(read(folder / "deck.json"), bracket=bracket, extra_banned=extra_banned)
    package(folder)
    opp_paths = [Path(p) for p in (opponents or ())]
    check(len(opp_paths) <= seats - 1, f"expected at most {seats - 1} opponents for {seats}-seat game")
    for opp in opp_paths:
        _check_deck(read(opp / "deck.json"), bracket=bracket, extra_banned=extra_banned)
        package(opp)
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        stage_fixture(stage, seed, candidate=folder, seat=seat, seats=seats, opponents=opp_paths or None)
        return await play(stage, out, competition=True, diagnostic_seat=seat)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--seat", type=int, choices=range(4), default=0)
    parser.add_argument("--seats", type=int, choices=(2, 4), default=4)
    parser.add_argument("--opponents", nargs="+", type=Path, default=None,
                        help="Optional 1..(seats-1) local sparring packages (each with deck.json and bot/)")
    options = parser.parse_args()
    if not (0 <= options.seat < options.seats):
        parser.error(f"--seat must be in 0..{options.seats - 1} for --seats {options.seats}")
    if options.opponents and len(options.opponents) > options.seats - 1:
        parser.error(f"--opponents accepts at most {options.seats - 1} directories for --seats {options.seats}")
    print(json.dumps(asyncio.run(practice(**vars(options))), indent=2))
