"""Development game against bundled test decks. Never imports participant Python."""
import argparse
import asyncio
import json
import tempfile
from pathlib import Path

from arena import check, package, read
from fixtures.exercise import stage_fixture
from judge import play
from legality import validate_deck


async def practice(folder, out, seed=42, seat=0, seats=4):
    folder, out = Path(folder), Path(out)
    check(type(seats) is int and seats in (2, 4), "expected 2 or 4 seats")
    check(type(seat) is int and 0 <= seat < seats, f"seat must be in 0..{seats - 1}")
    validate_deck(read(folder / "deck.json"))
    package(folder)
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        stage_fixture(stage, seed, candidate=folder, seat=seat, seats=seats)
        return await play(stage, out, competition=True, diagnostic_seat=seat)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--seat", type=int, choices=range(4), default=0)
    parser.add_argument("--seats", type=int, choices=(2, 4), default=4)
    options = parser.parse_args()
    if not (0 <= options.seat < options.seats):
        parser.error(f"--seat must be in 0..{options.seats - 1} for --seats {options.seats}")
    print(json.dumps(asyncio.run(practice(**vars(options))), indent=2))
