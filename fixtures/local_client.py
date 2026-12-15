"""Offline orchestrator fixture; never sends a prompt or impersonates a provider."""
import json
import sys
from pathlib import Path

name = sys.argv[1]
window = json.loads(Path("window.json").read_bytes())
source = Path(__file__).with_name(name + ".json")
deck = json.loads(source.read_bytes())
if window["round"] > 1:
    previous = json.loads(Path("review.json").read_bytes())[-1]
    assert len(previous["results"]) == 4
    # Exercise a legal revision based on the prior scoreboard.
    if previous["wins"][name] < len(previous["results"]):
        land = max(deck["main"], key=deck["main"].get)
        other = next(k for k, n in reversed(deck["main"].items()) if n == 1)
        del deck["main"][other]
        deck["main"][land] += 1
    with Path("bot/main.py").open("a", encoding="utf-8") as fp:
        fp.write(f"\n# Revision after round {previous['round']}\n")
Path("deck.json").write_text(json.dumps(deck), encoding="utf-8")
