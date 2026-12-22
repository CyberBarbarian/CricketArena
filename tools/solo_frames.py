"""Recover native Solo Arcanum state messages for any verified CricketArena game."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
import os
from pathlib import Path
import subprocess
import tempfile

try:
    from tools import solo_replay as sr
except ImportError:
    import solo_replay as sr

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
DEFAULT_WORKERS = 2


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def positive_int(value):
    n = int(value)
    if n < 1:
        raise argparse.ArgumentTypeError("must be >= 1")
    return n


def build_standby_request(header, start, out_dir):
    """Write per-seat .dck files into out_dir and build the Solo Arcanum --standby request."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    decks = sorted(header["decks"], key=lambda d: d["seat"])
    seat_count = len(decks)
    if seat_count == 4:
        header.update(localMode="freeForAll")
        request = dict(
            start["m"]["start"],
            localMode="freeForAll",
            command="start_match",
            format="commander",
            ffaSeats=4,
        )
        deck_keys = ["humanDeck", "aiDeck", "opponentAiDeck2", "opponentAiDeck3"]
    elif seat_count == 2:
        header.update(localMode="duel")
        request = dict(
            start["m"]["start"],
            localMode="duel",
            command="start_match",
            format="commander",
        )
        deck_keys = ["humanDeck", "aiDeck"]
    else:
        raise ValueError(f"Unsupported seat count {seat_count}; expected 2 or 4")

    for deck_info, key in zip(decks, deck_keys):
        path = out_dir / f"seat-{deck_info['seat']}.dck"
        path.write_text(deck_info["list"], encoding="utf8", newline="\n")
        request[key] = str(path)
    return request, seat_count


def select_frame_points(trace, seat_count, starting_life=40):
    """Identify trace indices that deserve native state frames and track expected life totals."""
    life = [starting_life] * seat_count
    points = {}
    lives = {}
    for i, row in enumerate(trace):
        dirty = i == 0
        for ev in row["events"]:
            if ev["type"] == "lifeChanged":
                life[ev["player"]] = ev["life"]
            if ev["type"] not in ("stepBegan", "mulliganDone") or ev.get("step") == "untap":
                dirty = True
        lives[i] = life.copy()
        if dirty or row["kind"] == "gameOver":
            points[i] = life.copy()
    return points, lives


def resolve_replay_inputs(trace_path, out_dir=None, *, runtime=None, cache=None):
    """Load validation.json + trace header and resolve dynamic paths and metadata."""
    trace_path = Path(trace_path)
    raw_trace = trace_path.read_bytes()
    lines = [line for line in raw_trace.splitlines() if line.strip()]
    trace_header = json.loads(lines[0])
    trace_rows = [json.loads(line) for line in lines[1:]]

    game_id = sr.game_id_from_trace(trace_path, trace_header)
    target_out = Path(out_dir) if out_dir is not None else sr.default_out_dir(trace_path, game_id)
    validation_path = target_out / "validation.json"
    validation = json.loads(validation_path.read_bytes())

    resolved_gid = validation.get("game_id") or game_id
    record_file = validation.get("record_file") or f"{resolved_gid}.atrec"
    record_path = target_out / record_file
    frames_path = target_out / f"{resolved_gid}-frames.atrec"

    runtime_dir = Path(runtime) if runtime is not None else sr.RUNTIME
    cache_dir = Path(cache) if cache is not None else sr.CACHE
    eng = sr.engine_path(runtime_dir)

    data_dir_str = validation.get("data_dir")
    if data_dir_str and (Path(data_dir_str) / "res").is_dir():
        data_dir = Path(data_dir_str)
    elif validation.get("used_overlay") or validation.get("supplemented"):
        data_dir = cache_dir
    elif (cache_dir / "res").is_dir() and not (runtime_dir / "data/res").is_dir():
        data_dir = cache_dir
    else:
        data_dir = runtime_dir / "data"

    seats = validation.get("seats") or list(trace_header["game"]["seats"])
    commanders = validation.get("commanders") or [
        list(d.get("commanders", ())) for d in trace_header["decks"]
    ]
    return {
        "game_id": resolved_gid,
        "trace_path": trace_path,
        "raw_trace": raw_trace,
        "trace_header": trace_header,
        "trace_rows": trace_rows,
        "out_dir": target_out,
        "validation": validation,
        "record_path": record_path,
        "frames_path": frames_path,
        "runtime_dir": runtime_dir,
        "cache_dir": cache_dir,
        "data_dir": data_dir,
        "engine": eng,
        "seats": list(seats),
        "seat_count": len(seats),
        "commanders": commanders,
    }


def resume(request, entries, n, *, seat_count=4, engine=None, data_dir=None, cache_dir=None):
    # Ask for the first native frame. The engine may process one AI action before
    # pausing. Only keep the result if the entire emitted prefix is identical.
    eng = Path(engine) if engine is not None else sr.ENGINE
    cache = Path(cache_dir) if cache_dir is not None else sr.CACHE
    data = Path(data_dir) if data_dir is not None else cache
    req = dict(request, resumeJournal=entries[:n])
    commands = [req]
    if n < len(entries):
        commands.extend(dict(type="command", command=k, paused=True) for k in ("pause", "resync"))
    proc = subprocess.run(
        [eng, "--standby"],
        input=b"".join(json.dumps(q, separators=(",", ":")).encode() + b"\n" for q in commands),
        cwd=data,
        capture_output=True,
        timeout=30,
        creationflags=CREATE_NO_WINDOW,
        env=dict(os.environ, ARCANE_FORGE_RES_DIR=str(data / "res"), ARCANE_CACHE_DIR=str(cache)),
    )
    check(proc.returncode == 0, proc.stderr.decode(errors="replace")[:300])
    rows = [json.loads(x) for x in proc.stdout.splitlines()]
    check(not any(x["type"] == "error" and x.get("code") != "game_paused" for x in rows),
          f"engine rejected prefix {n}")
    if n < len(entries):
        rows = rows[:next((i + 1 for i, x in enumerate(rows) if x["type"] == "state"), len(rows))]
    journal = [x for x in rows if x["type"] == "record_journal" and "entry" in x]
    if not n <= len(journal) <= min(len(entries), n + 1):
        return None, -1
    for i, row in enumerate(journal):
        if i >= n and any(row["entry"][k] != entries[i][k] for k in ("seat", "action")):
            return None, -1
        check(
            row["seq"] == i and all(row["entry"][k] == entries[i][k] for k in ("seat", "action")),
            f"journal divergence at {i}",
        )
    states = [x for x in rows if x["type"] == "state"]
    if not states and n < len(entries):
        return None, -1
    state = states[0]
    check(len(state["players"]) == seat_count, f"expected {seat_count}-seat frame, got {len(state['players'])}")
    return state, rows if n == len(entries) else len(journal) - 1


WINDOW_CLOSING_EVENTS = frozenset({
    "resolved",
    "countered",
    "fizzled",
    "stepBegan",
    "playerLost",
    "gameOver",
})


def _is_pending_row(row):
    """True while row does not resolve/counter/fizzle the stack, change step, or eliminate a player."""
    events = row.get("events") or ()
    return not any(e.get("type") in WINDOW_CLOSING_EVENTS for e in events)


def pass_window(trace, i):
    """Return trace indices from i through contiguous pending/pass rows (plus i+1 if present)."""
    window = [i]
    if i + 1 < len(trace):
        window.append(i + 1)
    k = i + 1
    while k < len(trace) and _is_pending_row(trace[k]):
        if k not in window:
            window.append(k)
        k += 1
    return window


def verify_event_frames(trace, frames):
    """Verify every spell cast and active combat declaration is visible in recovered frames."""
    # Consecutive passes/triggers before resolution still expose that same stack or combat.
    for i, row in enumerate(trace):
        for e in row["events"]:
            kind = e["type"]
            if kind == "attackersDeclared" and not e.get("attackers"):
                continue
            if kind in {"spellCast", "attackersDeclared", "blockersDeclared"}:
                field = "stack" if kind == "spellCast" else "combat"
                check(
                    any(frames.get(j, {}).get(field) for j in pass_window(trace, i)),
                    f"missed {kind} at {i}",
                )


def recover_frame(
    i,
    end,
    final,
    request,
    entries,
    trace,
    lives,
    *,
    seat_count,
    engine,
    data_dir,
    cache_dir,
    points=(),
    resume_fn=resume,
):
    """Recover a verified native state frame at trace index i, falling back across pending passes."""
    if i == end:
        state, idx = final, end
    else:
        state, idx = resume_fn(
            request, entries, i + 1,
            seat_count=seat_count, engine=engine, data_dir=data_dir, cache_dir=cache_dir,
        )
        k = i + 1
        while state is None and k < end and _is_pending_row(trace[k]) and k not in points:
            state, idx = resume_fn(
                request, entries, k + 1,
                seat_count=seat_count, engine=engine, data_dir=data_dir, cache_dir=cache_dir,
            )
            k += 1
    if state is None:
        return idx, None
    check(state["turnNumber"] == trace[idx]["turn"], f"turn mismatch {idx}")
    check([p["life"] for p in state["players"]] == lives[idx], f"life mismatch {idx}")
    return idx, state


def build_parser():
    parser = argparse.ArgumentParser(
        description="Recover native Solo Arcanum state frames for a validated .atrec replay."
    )
    parser.add_argument(
        "--trace",
        type=Path,
        default=sr.TRACE,
        help="Path to CricketArena trace.jsonl (default: .arena/showcase/round-1/r1-g1/trace.jsonl)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Directory containing <game_id>.atrec and validation.json (default: .arena/solo-<game_id>)",
    )
    parser.add_argument(
        "--workers",
        type=positive_int,
        default=DEFAULT_WORKERS,
        help=f"Worker threads for parallel resume queries (default: {DEFAULT_WORKERS})",
    )
    parser.add_argument(
        "--runtime",
        type=Path,
        default=sr.RUNTIME,
        help="Path to Solo Arcanum runtime directory (default: %%LOCALAPPDATA%%/Solo Arcanum/runtime)",
    )
    parser.add_argument(
        "--cache",
        type=Path,
        default=sr.CACHE,
        help="Isolated cache and card-script overlay directory (default: .cache/solo/library)",
    )
    return parser


def parse_args(argv=None):
    return build_parser().parse_args(argv)


def run(trace_path, out_dir=None, *, workers=DEFAULT_WORKERS, runtime=None, cache=None):
    ctx = resolve_replay_inputs(trace_path, out_dir, runtime=runtime, cache=cache)
    game_id = ctx["game_id"]
    src = ctx["record_path"]
    out = ctx["out_dir"]
    validation = ctx["validation"]
    trace = ctx["trace_rows"]
    eng = ctx["engine"]
    data_dir = ctx["data_dir"]
    cache_dir = ctx["cache_dir"]
    seat_count = ctx["seat_count"]
    seats = ctx["seats"]
    commanders = ctx["commanders"]

    for path, key in [(src, "record_sha256"), (ctx["trace_path"], "trace_sha256"), (eng, "engine_sha256")]:
        check(sr.digest(path.read_bytes()) == validation[key], f"unverified {path}")

    with gzip.open(src) as file:
        header, start, *journal = map(json.loads, file)
    entries = [x["m"]["entry"] for x in journal]
    check(len(entries) == len(trace), "trace length")

    request, req_seats = build_standby_request(header, start, out)
    check(req_seats == seat_count, f"deck seat count {req_seats} != {seat_count}")

    points, lives = select_frame_points(trace, seat_count)
    end = len(entries) - 1
    final, rows = resume(
        request, entries, len(entries),
        seat_count=seat_count, engine=eng, data_dir=data_dir, cache_dir=cache_dir,
    )
    check([p["life"] for p in final["players"]] == points[end], "terminal life mismatch")
    check([p["id"] for p in final["players"] if not p["hasLost"]] == trace[-1]["winners"], "winner mismatch")
    over, = [x for x in rows if x["type"] == "match_over"]
    begun, = [x for x in rows if x["type"] == "match_started"]
    messages = [x for x in rows if x["type"] == "record_journal"]
    check(len(messages) == len(entries) + 1, "incomplete journal")

    def frame(i):
        return recover_frame(
            i, end, final, request, entries, trace, lives,
            seat_count=seat_count, engine=eng, data_dir=data_dir, cache_dir=cache_dir,
            points=points,
        )

    with ThreadPoolExecutor(max_workers=workers) as pool:
        frames = {}
        for idx, state in pool.map(frame, points):
            if state is not None:
                frames[idx] = state

    turns = sorted({x["turnNumber"] for x in frames.values()})
    check(turns == list(range(1, trace[-1]["turn"] + 1)), "incomplete turn coverage")
    verify_event_frames(trace, frames)

    output = [header]

    def emit(msg, t):
        output.append({"k": "out", "t": t, "m": msg})

    emit(begun, 0)
    emit(messages[0], 0)
    clock = 0
    for step, item in enumerate(messages[1:]):
        emit(item, clock)
        if step in frames:
            clock += 1100
            emit(frames[step], clock)
    emit(over, clock + 1500)

    path = ctx["frames_path"]
    path.write_bytes(
        gzip.compress(
            b"".join(json.dumps(x, ensure_ascii=False, separators=(",", ":")).encode() + b"\n" for x in output),
            mtime=0,
        )
    )
    final_turn = trace[-1]["turn"]
    expected_winner = sr.format_expected_winners(trace[-1]["winners"])
    result = sr.probe(path, data_dir, engine=eng, cache=cache_dir, final_turn=final_turn)
    check(result["exit_code"] == 0 and expected_winner in result["output"], result["output"])

    cache_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache_dir) as tmp:
        samples = sr.native(data_dir, "--atrec-samples", path, tmp, engine=eng, cache=cache_dir)
        pairs = [
            (v["seat"], v["turn"])
            for f in sorted(Path(tmp).glob("*.jsonl"))
            for v in map(json.loads, f.read_bytes().splitlines())
        ]
        check(
            samples["exit_code"] == 0 and pairs == [(x["actor"], x["turn"]) for x in trace[:-1]],
            "native sample mismatch",
        )

    report = dict(
        game_id=game_id,
        frames_file=path.name,
        seats=seats,
        seat_count=seat_count,
        commanders=commanders,
        sha256=sr.digest(path.read_bytes()),
        decisions=len(pairs),
        frame_steps=sorted(frames),
        turns=turns,
        winner=over,
        winners=list(trace[-1]["winners"]),
        native_probe=result,
        desktop_playback_verified=False,
    )
    (out / "frames.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    return report


def main(argv=None):
    args = parse_args(argv)
    report = run(
        args.trace,
        args.out,
        workers=args.workers,
        runtime=args.runtime,
        cache=args.cache,
    )
    print(len(report["frame_steps"]), report["turns"], report["winner"])


if __name__ == "__main__":
    main()
