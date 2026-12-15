"""One-game compatibility test for Solo Arcanum 0.4.6. No GUI or record import."""
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TRACE = ROOT / ".arena/showcase/round-1/r1-g1/trace.jsonl"
OUT = ROOT / ".arena/solo-r1-g1"
RUNTIME = Path(os.environ["LOCALAPPDATA"]) / "Solo Arcanum/runtime"
ENGINE = RUNTIME / "native/mtg-engine-sidecar.exe"
CACHE = ROOT / ".cache/solo/library"
ODRIC = Path("cardsfolder/o/odric_master_tactician.txt")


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


def card(i):
    # The commander is allocated last in each seat's initial 100 objects.
    if i >= 400:
        return i
    return i - 1 if i % 100 else i + 99


def action(raw):
    a = raw.copy()
    if "card" in a:
        a["card"] = card(a["card"])
    if "cards" in a:
        a["cards"] = list(map(card, a["cards"]))
    if "piles" in a:
        a["piles"] = [list(map(card, p)) for p in a["piles"]]
    return a


def deck(name, d):
    return (f"[metadata]\nName={name}\nFormat=commander\n[Commander]\n"
            f"1 {d['commanders'][0]}\n[Main]\n"
            + "".join(f"{n} {k}\n" for k, n in d["main"].items()))


def journal(**fields):
    return {"k": "out", "m": {"type": "record_journal", **fields}}


def records(rows):
    game = rows[0]["game"]
    decks = [{"seat": i, "list": deck(name, rows[0]["decks"][i])}
             for i, name in enumerate(game["seats"])]
    mode = dict(gameType="Commander", localMode="ffa", mode="local")
    yield dict(k="header", engine="native", format="arcane-table-record", decks=decks, **mode)
    yield journal(start=dict(type="start", seed=match_seed(game["seed"]),
                             matchStructure="bo1", totalSeats=4, **mode))
    # Only this fixture has been checked for chooser, seat order and object references.
    yield journal(seq=0, entry=dict(now=0, seat=3, action=dict(kind="chooseFirst", first=0)))
    for i, row in enumerate(rows[1:-1], 1):
        move = dict(kind="game", action=action(row["action"]))
        yield journal(seq=i, entry=dict(now=0, seat=row["actor"], action=move))


def native(data, *args):
    env = dict(os.environ, ARCANE_FORGE_RES_DIR=str(data / "res"), ARCANE_CACHE_DIR=str(CACHE))
    proc = subprocess.run([ENGINE, *args], cwd=data,
                          env=env, creationflags=subprocess.CREATE_NO_WINDOW,
                          capture_output=True, timeout=180)
    return dict(exit_code=proc.returncode, output=(proc.stdout + proc.stderr).decode("utf8", "replace"))


def probe(path, data):
    # Skip AI analysis after the final turn. The engine still consumes the journal.
    return native(data, "--atrec-probe", path, "30", "31")


def main():
    raw = TRACE.read_bytes()
    if digest(raw) != "76af3d7b62d412e6ea6638785db13fded52638d046cce8a0ebef08c5d5e99569":
        raise ValueError("Only the original showcase r1-g1 is supported")
    rows = [json.loads(line) for line in raw.splitlines()]
    OUT.mkdir(parents=True, exist_ok=True)
    CACHE.mkdir(parents=True, exist_ok=True)
    path = OUT / "r1-g1.atrec"
    data = b"".join(json.dumps(r).encode() + b"\n" for r in records(rows))
    path.write_bytes(gzip.compress(data, mtime=0))
    report = dict(trace_sha256=digest(raw), record_sha256=digest(path.read_bytes()),
                  engine_sha256=digest(ENGINE.read_bytes()), actions=len(rows)-2,
                  original_turn=rows[-1]["turn"], original_winners=rows[-1]["winners"],
                  gui_tested=False, stock=probe(path, RUNTIME / "data"))
    result = report["stock"]
    runtime = RUNTIME / "data"
    if result["exit_code"] and "Odric, Master Tactician" in result["output"]:
        for folder in ("cardsfolder", "tokenscripts"):
            dest = CACHE / "res" / folder
            if not dest.exists():
                shutil.copytree(RUNTIME / "data/res" / folder, dest)
        extra = ROOT / ".cache/sa-engine/cards" / ODRIC
        target = CACHE / "res" / ODRIC
        if not target.exists():
            shutil.copyfile(extra, target)
        if target.read_bytes() != extra.read_bytes():
            raise ValueError("Different Odric script in isolated cache")
        report["extra_sha256"] = digest(target.read_bytes())
        runtime = CACHE
        result = report["supplemented"] = probe(path, CACHE)
    report["winner_matches"] = result["exit_code"] == 0 and "Some([PlayerId(3)])" in result["output"]
    with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
        samples = native(runtime, "--atrec-samples", path, tmp)
        decisions = [json.loads(line) for f in Path(tmp).glob("*.jsonl")
                     for line in f.read_bytes().splitlines()]
        report["native_decisions"] = len(decisions)
        report["turns_and_seats_match"] = samples["exit_code"] == 0 and (
            [(d["turn"], d["seat"]) for d in decisions] ==
            [(r["turn"], r["actor"]) for r in rows[1:-1]])
    receipt = json.dumps(report, ensure_ascii=False, indent=2)
    (OUT / "validation.json").write_text(receipt, encoding="utf8")
    print(receipt)
    if not report["winner_matches"] or not report["turns_and_seats_match"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
