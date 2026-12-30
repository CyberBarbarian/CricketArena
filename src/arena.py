"""Local tournament desk. Only the organizer runs this process."""
import argparse
import base64
import hashlib
import itertools
import json
import re
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIMIT = 8 * 1024 * 1024


def check(ok, message):
    if not ok:
        raise ValueError(message)


def encode(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def unique(pairs):
    result = dict(pairs)
    check(len(result) == len(pairs), "duplicate JSON key")
    return result


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)


def positive(n):
    return type(n) is int and n > 0


def package(folder):
    check(not folder.is_symlink() and not folder.is_junction() and
          not (folder / "deck.json").is_symlink(), "unexpected link")
    deck = read(folder / "deck.json")
    check(isinstance(deck, dict) and set(deck) == {"commanders", "main"}, "invalid deck fields")
    leaders, main = deck["commanders"], deck["main"]
    check(isinstance(leaders, list) and 1 <= len(leaders) <= 2, "expected 1-2 commanders")
    check(isinstance(main, dict) and all(map(positive, main.values())), "invalid card counts")
    check(all(isinstance(s, str) and s.strip() == s and s for s in leaders + list(main)),
          "expected card names")
    check(len(leaders) + sum(main.values()) == 100, "expected 100 cards including commanders")
    bot = folder / "bot"
    check(bot.is_dir() and not bot.is_symlink() and not bot.is_junction(), "expected bot/")
    files = {}
    remaining = LIMIT
    for path in sorted(bot.rglob("*")):
        check(not path.is_symlink() and not path.is_junction(), "unexpected link")
        if path.is_dir() or "__pycache__" in path.parts:
            continue
        check(path.is_file() and len(files) < 256, "expected up to 256 regular files")
        remaining -= path.stat().st_size
        check(remaining >= 0, "bot exceeds 8 MiB")
        files[path.relative_to(bot).as_posix()] = base64.b64encode(path.read_bytes()).decode()
    check(files.get("main.py"), "expected non-empty bot/main.py")
    return encode({"deck": deck, "files": files})


SCHEMA = """
CREATE TABLE IF NOT EXISTS season(config TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS rounds(
 id INTEGER PRIMARY KEY, deadline INTEGER NOT NULL, plan TEXT, report TEXT);
CREATE TABLE IF NOT EXISTS entries(
 id INTEGER PRIMARY KEY, round INTEGER NOT NULL, player TEXT NOT NULL,
 received INTEGER NOT NULL, digest TEXT NOT NULL, payload BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS extensions(
 round INTEGER NOT NULL, player TEXT NOT NULL, seconds REAL NOT NULL CHECK(seconds BETWEEN 0 AND 450),
 PRIMARY KEY(round, player));
"""


def seat_deadlines(db, number, players, deadline):
    deadlines = dict.fromkeys(players, deadline)
    # The read-only portal can also open seasons created before extensions existed.
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='extensions'").fetchone():
        for player, seconds in db.execute("SELECT player,seconds FROM extensions WHERE round=?", (number,)):
            deadlines[player] = deadline + seconds
    return deadlines


def set_extension(home, number, player, seconds):
    """Record the organizer's cumulative latency allowance and return the seat deadline."""
    check(type(seconds) in (int, float) and 0 <= seconds <= 450, "invalid extension")
    path = home / "season.sqlite"
    check(path.is_file(), "run init first")
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript(SCHEMA)
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT config FROM season").fetchone()
        check(row, "run init first")
        cfg = json.loads(row[0])
        check(cfg.get("latency_compensation") is True, "latency compensation disabled")
        check(player in cfg["players"], "unknown player")
        current = db.execute("SELECT id,deadline,plan,report FROM rounds ORDER BY id DESC LIMIT 1").fetchone()
        check(current and current[0] == number, "wrong round")
        check(not current[2] and not current[3], "round closed")
        total = db.execute("""
            INSERT INTO extensions(round,player,seconds) VALUES (?,?,?)
            ON CONFLICT(round,player) DO UPDATE SET seconds=max(seconds,excluded.seconds)
            RETURNING seconds
        """, (number, player, seconds)).fetchone()[0]
        return current[1] + total


def execute(db, args):
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    db.execute("BEGIN IMMEDIATE")
    cmd = args.command
    row = db.execute("SELECT config FROM season").fetchone()
    if cmd == "init":
        check(row is None, "already initialized")
        cfg = read(args.config)
        players = cfg["players"]
        check(isinstance(players, list) and len(players) in (2, 4) and
              all(isinstance(p, str) and re.fullmatch("[a-z0-9-]{1,40}", p) for p in players)
              and len(set(players)) == len(players), "expected two or four distinct player IDs")
        check(all(positive(cfg[k]) for k in ("initial_minutes", "revision_minutes", "games_per_round"))
              and cfg["games_per_round"] % len(players) == 0,
              f"check minutes and games (multiples of {len(players)})")
        if "bracket" in cfg:
            check(type(cfg["bracket"]) is int and 1 <= cfg["bracket"] <= 5, "expected bracket 1..5")
        if "extra_banned" in cfg:
            extra_banned = cfg["extra_banned"]
            check(isinstance(extra_banned, list) and
                  all(isinstance(s, str) and s.strip() == s and s for s in extra_banned),
                  "expected extra_banned list of card names")
        db.execute("INSERT INTO season VALUES (?)", (encode(cfg).decode(),))
        return cfg
    check(row, "run init first")
    cfg = json.loads(row[0])
    players = cfg["players"]
    current = db.execute("SELECT * FROM rounds ORDER BY id DESC LIMIT 1").fetchone()
    if cmd == "open":
        check(not current or current["report"], "previous round incomplete")
        number = current["id"] + 1 if current else 1
        played = db.execute("SELECT 1 FROM rounds WHERE plan IS NOT NULL LIMIT 1").fetchone()
        budget = cfg["revision_minutes" if played else "initial_minutes"]
        start = time.time()
        deadline = (start if cfg.get("latency_compensation") is True else int(start)) + budget * 60
        db.execute("INSERT INTO rounds(id,deadline) VALUES (?,?)", (number, deadline))
        window = {"round": number, "deadline_unix": deadline, "minutes": budget}
        if cfg.get("latency_compensation") is True:
            window["latency_compensation"] = True
        return window
    check(current, "no rounds yet")
    if cmd in ("plan", "review", "stage"):
        field = "report" if cmd == "review" else "plan"
        rec = db.execute(f"SELECT {field} FROM rounds WHERE id=?", (args.round,)).fetchone()
        check(rec and rec[0], "artifact not yet available")
        artifact = json.loads(rec[0])
        if cmd != "stage":
            return artifact
        game = next((g for g in artifact["games"] if g["id"] == args.game), None)
        check(game, "unknown game")
        dest = args.output
        dest.mkdir(parents=True, exist_ok=False)
        for i, p in enumerate(game["seats"]):
            digest = artifact["entries"][p]
            blob = db.execute("SELECT payload FROM entries WHERE round=? AND player=? AND digest=?",
                              (args.round, p, digest)).fetchone()[0]
            check(hashlib.sha256(blob).hexdigest() == digest, "snapshot checksum mismatch")
            entry = json.loads(blob)
            seat = dest / str(i)
            seat.mkdir()
            (seat / "deck.json").write_bytes(encode(entry["deck"]))
            for name, data in entry["files"].items():
                path = seat / "bot" / name
                check(path.resolve().is_relative_to(seat.resolve()), "invalid file name")
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(base64.b64decode(data))
        (dest / "decks.json").write_bytes(encode([artifact["decks"][p] for p in game["seats"]]))
        (dest / "game.json").write_bytes(encode({**game, "plan_id": artifact["plan_id"],
                                                 "entries": artifact["entries"]}))
        return game
    n = current["id"]
    check(args.round == n, "wrong round")
    deadlines = seat_deadlines(db, n, players, current["deadline"])
    closes = max(deadlines.values())
    latest = {r["player"]: r for r in db.execute(
        "SELECT * FROM entries WHERE round=? ORDER BY id", (n,))}
    hashes = {p: r["digest"] for p, r in latest.items()}
    if cmd == "void":
        check(not current["report"] and not current["plan"] and len(latest) < len(players)
              and time.time() >= closes, "only incomplete expired rounds can be voided")
        report = {"round": n, "state": "void", "missing": sorted(set(players) - hashes.keys())}
        db.execute("UPDATE rounds SET report=? WHERE id=?", (encode(report).decode(), n))
        return report
    if cmd == "status":
        state = "review" if current["report"] else "frozen" if current["plan"] else (
            "expired" if time.time() >= closes else "open")
        if current["report"] and not current["plan"]:
            state = "void"
        return {"round": n, "state": state, "deadline_unix": current["deadline"],
                "seat_deadlines": deadlines, "entries": hashes}
    if cmd == "submit":
        check(not current["plan"] and not current["report"] and args.player in players, "closed or unknown player")
        data = package(args.folder)
        from legality import validate_deck
        validate_deck(
            json.loads(data)["deck"],
            bracket=cfg.get("bracket", 5),
            extra_banned=cfg.get("extra_banned", ()),
        )
        compile(base64.b64decode(json.loads(data)["files"]["main.py"]), "main.py", "exec")
        received = time.time()
        check(received < deadlines[args.player], "deadline passed")
        now = int(received)
        digest = hashlib.sha256(data).hexdigest()
        db.execute("INSERT INTO entries(round,player,received,digest,payload) VALUES (?,?,?,?,?)",
                   (n, args.player, now, digest, data))
        return {"player": args.player, "round": n, "sha256": digest, "received_unix": now}
    if cmd == "freeze":
        seat_count = len(players)
        words = {2: "two", 4: "four"}
        check(not current["plan"], "already frozen")
        check(len(latest) == seat_count, f"need {words.get(seat_count, seat_count)} submissions")
        check(time.time() >= closes or args.early, "deadline pending")
        decks = {p: json.loads(r["payload"])["deck"] for p, r in latest.items()}
        from legality import rules_id_for, validate_deck
        bracket = cfg.get("bracket", 5)
        extra_banned = cfg.get("extra_banned", ())
        for deck in decks.values():
            validate_deck(deck, bracket=bracket, extra_banned=extra_banned)
        rng = secrets.SystemRandom()
        base_necklaces = [[players[0], *perm] for perm in itertools.permutations(players[1:])]
        batch_games = len(base_necklaces) * seat_count
        games = []
        necklaces = []
        order = []
        shifts = []
        for i in range(cfg["games_per_round"]):
            if i % batch_games == 0:
                necklaces = base_necklaces.copy()
                rng.shuffle(necklaces)
            if i % seat_count == 0:
                order = necklaces[(i // seat_count) % len(necklaces)]
                shifts = list(range(seat_count))
                rng.shuffle(shifts)
            s = shifts[i % seat_count]
            games.append({"id": f"r{n}-g{i+1}", "seats": order[s:] + order[:s],
                          "seed": secrets.randbits(53)})
        plan = {
            "round": n,
            "entries": hashes,
            "decks": decks,
            "games": games,
            "rules_id": rules_id_for(bracket, extra_banned),
        }
        if "bracket" in cfg:
            plan["bracket"] = bracket
        if cfg.get("extra_banned"):
            plan["extra_banned"] = list(extra_banned)
        plan["plan_id"] = hashlib.sha256(encode(plan)).hexdigest()
        db.execute("UPDATE rounds SET plan=? WHERE id=?", (encode(plan).decode(), n))
        return plan
    check(current["plan"] and not current["report"], "expected a frozen round")
    plan = json.loads(current["plan"])
    result = read(args.results)
    check(result["plan_id"] == plan["plan_id"], "wrong plan")
    games = result["games"]
    check(isinstance(games, dict) and set(games) == {g["id"] for g in plan["games"]},
          "missing or unexpected game")
    wins = dict.fromkeys(players, 0)
    draws = 0
    for game in games.values():
        check(set(game) == {"winner", "public_log"} and isinstance(game["public_log"], list)
              and game["public_log"] and all(isinstance(s, str) and s.strip() for s in game["public_log"]),
              "expected winner and non-empty public log")
        winner = game["winner"]
        check(winner is None or winner in players, "unknown winner")
        if winner is None:
            draws += 1
        else:
            wins[winner] += 1
    report = {**plan, "results": games, "wins": wins, "draws": draws}
    db.execute("UPDATE rounds SET report=? WHERE id=?", (encode(report).decode(), n))
    return report


def main(argv=None, *, errors=False):
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, default=ROOT / ".arena" / "season.sqlite")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init").add_argument("--config", type=Path, default=ROOT / "configs" / "season.json")
    sub.add_parser("open")
    for name in ("submit", "freeze", "status", "plan", "stage", "publish", "review", "void"):
        op = sub.add_parser(name)
        op.add_argument("round", type=int)
        if name == "submit":
            op.add_argument("player")
            op.add_argument("folder", type=Path)
        if name == "freeze":
            op.add_argument("--early", action="store_true", help="organizer dry runs only")
        if name == "publish":
            op.add_argument("results", type=Path)
        if name == "stage":
            op.add_argument("game")
            op.add_argument("output", type=Path)
    args = parser.parse_args(argv)
    try:
        args.db.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(args.db)) as db, db:
            return execute(db, args)
    except (OSError, ValueError, sqlite3.Error, KeyError, TypeError, SyntaxError) as exc:
        if errors:
            raise
        parser.error(str(exc))


if __name__ == "__main__":
    print(json.dumps(main(), ensure_ascii=False, indent=2))
