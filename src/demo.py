"""Play and replay one trusted four-seat SDK integration fixture, without scoring a season."""
import argparse
import asyncio
import json
import shutil
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from arena import ROOT, encode, main
from judge import play, play_round, replay

DECKS = [
    ("Isamaru, Hound of Konda", "Plains"),
    ("Kogla, the Titan Ape", "Forest"),
    ("Brimaz, King of Oreskos", "Plains"),
    ("Yargle, Glutton of Urborg", "Swamp"),
]


async def demo(out, full_round=False):
    with TemporaryDirectory() as temp:
        def cli(*args):
            return main(["--db", str(Path(temp) / "demo.sqlite"), *map(str, args)])

        config = Path(temp) / "demo.json"
        names = [c.split(",")[0].lower() for c, _ in DECKS]
        config.write_bytes(encode({"players": names, "initial_minutes": 60, "revision_minutes": 20,
                                   "games_per_round": 4}))
        cli("init", "--config", config)
        cli("open")
        folder = Path(temp) / "submission"
        shutil.copytree(ROOT / "starter", folder)
        for name, (commander, land) in zip(names, DECKS):
            (folder / "deck.json").write_bytes(encode({"commanders": [commander], "main": {land: 99}}))
            cli("submit", 1, name, folder)
        cli("freeze", 1, "--early")
        print(f"Private output: {out}", flush=True)
        if full_round:
            result = await play_round(Path(temp) / "demo.sqlite", 1, out, competition=False)
            cli("publish", 1, result["results"])
            report = cli("review", 1)
            (out / "review.json").write_bytes(encode(report))
            print("Fixture wins", report["wins"], "next round", cli("open")["round"])
            return
        stage = Path(temp) / "game"
        cli("stage", 1, "r1-g1", stage)
        print(json.dumps(await play(stage, out), indent=2), flush=True)
        print(json.dumps(await replay(out / "trace.jsonl"), indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / ".arena" / datetime.now().strftime("demo-%Y%m%d-%H%M%S"))
    parser.add_argument("--round", action="store_true", help="play four fixture games, review and open round two")
    args = parser.parse_args()
    asyncio.run(demo(args.out, args.round))
