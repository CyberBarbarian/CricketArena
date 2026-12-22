"""Local match controller and deterministic action replay."""
import argparse
import asyncio
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
from collections import Counter
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path

from arena import ROOT, check, encode, main as arena, package, read
from sandbox import isolated


class Rejected(ValueError):
    """Explicit refusal from a live engine, distinct from infrastructure failure."""

_ENGINE_BIN = "cricket-engine.exe" if os.name == "nt" else "cricket-engine"
_RELEASE_ENGINE = ROOT / "engine/target/release" / _ENGINE_BIN
_DEBUG_ENGINE = ROOT / "engine/target/debug" / _ENGINE_BIN
ENGINE = _RELEASE_ENGINE if _RELEASE_ENGINE.exists() else _DEBUG_ENGINE
ARCANE_CACHE_DIR = ROOT / ".cache" / "arcane"
MAX_STEPS = 8000
MATCH_TIMEOUT_SEC = 600
MAX_BYTES = 64 * 1024 * 1024
STDERR_LIMIT = 32 * 1024
RAW_LIMIT = 4 * 1024


def digest(data):
    return hashlib.sha256(data).hexdigest()


@asynccontextmanager
async def process(*args, cwd=ROOT, capture_stderr=False):
    proc_env = None
    if args and Path(args[0]).stem.lower() == "cricket-engine":
        ARCANE_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        proc_env = dict(os.environ)
        proc_env["ARCANE_CACHE_DIR"] = str(ARCANE_CACHE_DIR)
    proc = await asyncio.create_subprocess_exec(
        *args, cwd=cwd, env=proc_env, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE if capture_stderr else None,
        limit=4 * 1024 * 1024)
    try:
        yield proc
    finally:
        if proc.returncode is None:
            proc.kill()
        if capture_stderr:
            if proc.stdin is not None:
                proc.stdin.transport.abort()
            while await proc.stdout.read(65536):
                pass
            await proc.wait()
        else:
            await proc.communicate()


async def exchange(proc, message=None):
    async with asyncio.timeout(60 if message is None else 10):
        if message is not None:
            proc.stdin.write(encode(message) + b"\n")
            await proc.stdin.drain()
        line = await proc.stdout.readline()
        check(line, "unexpected end of JSONL stream")
        reply = json.loads(line)
        check(isinstance(reply, dict), "expected JSON object")
        if "error" in reply:
            raise Rejected(reply["error"])
        return reply


def request(state):
    seat = state["actor"]
    view = state["view"]
    check(seat == view["viewer"], "wrong player view")
    return {"protocol": 1, "seat": seat, "view": view, "decision": view["pending"],
            "options": state.get("legal_actions", []),
            **{k: state[k] for k in ("attacks", "blocks") if k in state}}


def _public_card_names(state):
    """Extract object_id -> public card name strictly from public zones only.
    Never reads hand, knownHand, knownLibrary, libraryTop, or face-down realName."""
    view = state.get("view")
    if not isinstance(view, dict):
        return {}
    names = {}

    def add(card):
        if not isinstance(card, dict):
            return
        cid = card.get("id")
        if cid is None:
            return
        if card.get("faceDown"):
            names[cid] = "Face down"
        else:
            name = card.get("name")
            if isinstance(name, str) and name:
                names[cid] = name

    for card in view.get("battlefield") or ():
        add(card)
    for item in view.get("stack") or ():
        if isinstance(item, dict):
            add(item.get("source"))
    for seat in view.get("seats") or ():
        if not isinstance(seat, dict):
            continue
        for zone in ("graveyard", "exile", "command"):
            for card in seat.get(zone) or ():
                add(card)
    return names


def _format_target(target, players, names):
    if not isinstance(target, dict):
        return None
    if "player" in target:
        p = target["player"]
        if isinstance(p, int) and 0 <= p < len(players):
            return players[p]
    elif "object" in target:
        return names.get(target["object"])
    return None


def _loss_context(state, player_idx, names):
    seats = state.get("seats")
    seat_info = None
    if isinstance(seats, list):
        for s in seats:
            if isinstance(s, dict) and s.get("seat") == player_idx:
                seat_info = s
                break
        if seat_info is None and 0 <= player_idx < len(seats) and isinstance(seats[player_idx], dict):
            seat_info = seats[player_idx]

    view_seat = None
    view = state.get("view")
    if isinstance(view, dict) and isinstance(view.get("seats"), list):
        for s in view["seats"]:
            if isinstance(s, dict) and s.get("id") == player_idx:
                view_seat = s
                break

    if seat_info is None and view_seat is None:
        return ""

    life = seat_info.get("life") if seat_info and "life" in seat_info else (
        view_seat.get("life") if view_seat and "life" in view_seat else None
    )
    reasons = []

    cmd_entries = []
    if seat_info and isinstance(seat_info.get("commander_damage"), list):
        for entry in seat_info["commander_damage"]:
            if isinstance(entry, dict) and isinstance(entry.get("damage"), int):
                cmd_entries.append((entry["damage"], entry.get("commander")))
    elif view_seat and isinstance(view_seat.get("markers"), dict):
        for entry in view_seat["markers"].get("commanderDamage") or ():
            if isinstance(entry, (list, tuple)) and len(entry) == 2 and isinstance(entry[1], int):
                cmd_entries.append((entry[1], names.get(entry[0])))

    lethal_cmd = [(dmg, cname) for dmg, cname in cmd_entries if dmg >= 21]
    if lethal_cmd:
        dmg, cname = max(lethal_cmd, key=lambda x: x[0])
        reasons.append(f"cmd_dmg={dmg} {cname}" if cname else f"cmd_dmg={dmg}")

    if seat_info and seat_info.get("drew_from_empty"):
        reasons.append("empty_library")

    poison = seat_info.get("poison") if seat_info else None
    if isinstance(poison, int) and poison >= 10:
        reasons.append(f"poison={poison}")

    if isinstance(life, int):
        if life <= 0:
            reasons.insert(0, f"life={life}")
        else:
            reasons.append(f"life={life}")

    return f' ({"; ".join(reasons)})' if reasons else ""


def public_lines(state, players, known_public=None):
    # Only public event categories and public-zone card names. Never forward private payloads.
    step_names = _public_card_names(state)
    if known_public is not None:
        known_public.update(step_names)
        names = known_public
    else:
        names = step_names
    turn = state["turn"]
    for event in state["events"]:
        kind = event["type"]
        if kind == "stepBegan":
            turn = event["turn"]
        elif kind == "landPlayed":
            card = names.get(event.get("card"))
            suffix = f" {card}" if card else ""
            yield f'T{turn} {players[event["player"]]} landPlayed{suffix}'
        elif kind == "spellCast":
            card = names.get(event.get("card"))
            targets = []
            for group in event.get("targets") or ():
                if isinstance(group, list):
                    for t in group:
                        label = _format_target(t, players, names)
                        if label:
                            targets.append(label)
            suffix = f" {card}" if card else ""
            if targets:
                shown = targets[:4]
                more = f" (+{len(targets) - 4})" if len(targets) > 4 else ""
                suffix += f' -> {"; ".join(shown)}{more}'
            yield f'T{turn} {players[event["player"]]} spellCast{suffix}'
        elif kind == "abilityActivated":
            source = names.get(event.get("source"))
            suffix = f" {source}" if source else ""
            yield f'T{turn} {players[event["player"]]} abilityActivated{suffix}'
        elif kind == "lifeChanged":
            yield f'T{turn} {players[event["player"]]} lifeChanged {event["delta"]:+d} => {event["life"]}'
        elif kind == "playerLost":
            detail = _loss_context(state, event["player"], names)
            yield f'T{turn} {players[event["player"]]} playerLost{detail}'
        elif kind == "attackersDeclared" and event["attackers"]:
            parts = []
            for entry in event["attackers"]:
                if isinstance(entry, (list, tuple)) and len(entry) == 2:
                    atk = names.get(entry[0])
                    dfn = _format_target(entry[1], players, names)
                    if atk and dfn:
                        parts.append(f"{atk} -> {dfn}")
                    elif atk:
                        parts.append(atk)
            detail = ""
            if parts:
                shown = parts[:8]
                more = f"; +{len(parts) - 8} more" if len(parts) > 8 else ""
                detail = f' [{"; ".join(shown)}{more}]'
            yield f'T{turn} {players[state["active"]]} attacks x{len(event["attackers"])}{detail}'
        elif kind == "blockersDeclared" and event["blocks"]:
            parts = []
            for entry in event["blocks"]:
                if isinstance(entry, (list, tuple)) and len(entry) == 2:
                    blk = names.get(entry[0])
                    atk = names.get(entry[1])
                    if blk and atk:
                        parts.append(f"{blk} -> {atk}")
                    elif blk:
                        parts.append(blk)
            detail = ""
            if parts:
                shown = parts[:8]
                more = f"; +{len(parts) - 8} more" if len(parts) > 8 else ""
                detail = f' [{"; ".join(shown)}{more}]'
            yield f'T{turn} {players[event["player"]]} blocks x{len(event["blocks"])}{detail}'
        elif kind == "countered":
            if card_name := names.get(event.get("card")):
                yield f"T{turn} countered {card_name}"
        elif kind == "abilityCountered":
            if src_name := names.get(event.get("source")):
                yield f"T{turn} abilityCountered {src_name}"
        elif kind == "counterFailed":
            if card_name := names.get(event.get("card")):
                yield f"T{turn} counterFailed {card_name}"
        elif kind == "fizzled":
            if src_name := names.get(event.get("source")):
                yield f"T{turn} fizzled {src_name}"
        elif kind == "tokenCreated":
            tname = event.get("name")
            if isinstance(tname, str) and tname:
                yield f"T{turn} tokenCreated {tname}"
        elif kind == "zoneChanged":
            to_zone = event.get("to_zone")
            from_zone = event.get("from_zone")
            if to_zone == "battlefield":
                cname = names.get(event.get("to"))
                if cname and cname != "Face down":
                    yield f"T{turn} enteredBattlefield {cname}"
            elif from_zone == "battlefield" and to_zone in ("graveyard", "exile", "command"):
                cname = names.get(event.get("from")) or names.get(event.get("to"))
                if cname and cname != "Face down":
                    yield f"T{turn} leftBattlefield {cname} -> {to_zone}"


def snapshot(stage):
    game = read(stage / "game.json")
    decks = read(stage / "decks.json")
    n_seats = len(game["seats"])
    check(n_seats in (2, 4) and len(decks) == n_seats, "expected two or four seats")
    for seat, player in enumerate(game["seats"]):
        data = package(stage / str(seat))
        check(digest(data) == game["entries"][player], f"changed submission at seat {seat}")
        check(json.loads(data)["deck"] == decks[seat], f"changed deck at seat {seat}")
    return {"format": 1, "engine_sha256": digest(ENGINE.read_bytes()), "game": game, "decks": decks}


def _truncate_text(text, limit=RAW_LIMIT):
    if text is None:
        return None
    data = text.encode("utf-8", errors="replace")
    if len(data) <= limit:
        return text
    marker = "...[truncated]"
    head = data[:max(0, limit - len(marker) - 4)].decode("utf-8", errors="replace")
    return head + marker


async def _drain_stderr(stream, limit=STDERR_LIMIT):
    buf = bytearray()
    truncated = False
    while chunk := await stream.read(4096):
        remaining = limit - len(buf)
        if remaining > 0:
            buf.extend(chunk[:remaining])
            if len(chunk) > remaining:
                truncated = True
        else:
            truncated = True
    if not truncated:
        return buf.decode("utf-8", errors="replace")
    marker = "\n...[stderr truncated]"
    head = bytes(buf[:max(0, limit - len(marker) - 4)]).decode("utf-8", errors="replace")
    return head + marker


def _prompt_summary(prompt):
    options = prompt.get("options", [])
    summary = {
        "seat": prompt["seat"],
        "decision": prompt["decision"],
        "options_count": len(options),
        "options_sample": options[:16],
    }
    if "attacks" in prompt:
        summary["attacks_count"] = len(prompt["attacks"])
        summary["attacks_sample"] = prompt["attacks"][:16]
    if "blocks" in prompt:
        summary["blocks_count"] = len(prompt["blocks"])
        summary["blocks_sample"] = prompt["blocks"][:16]
    return summary


def _fault_detail(state, prompt, fault, engine_error, *, raw_bytes=None, action=None):
    raw_text = None
    if raw_bytes is not None:
        raw_text = _truncate_text(raw_bytes.decode("utf-8", errors="replace").rstrip("\r\n"))
    attempted_action = None
    if action is not None:
        try:
            encoded = encode(action)
        except (TypeError, ValueError, RecursionError):
            attempted_action = _truncate_text(repr(action))
        else:
            if len(encoded) <= RAW_LIMIT:
                attempted_action = action
            else:
                attempted_action = _truncate_text(encoded.decode("utf-8", errors="replace"))
    return {
        "step": state["steps"],
        "turn": state["turn"],
        "fault": fault,
        "engine_error": _truncate_text(str(engine_error)),
        "attempted_raw": raw_text,
        "attempted_action": attempted_action,
        "prompt": _prompt_summary(prompt),
    }


def frame(state):
    return {"step": state["steps"], "actor": state["actor"], "turn": state["turn"],
            "kind": state["decision"]["kind"], "events": state["events"],
            "state_sha256": digest(encode(state))}


def record(stream, row):
    data = encode(row) + b"\n"
    check(stream.tell() + len(data) <= MAX_BYTES, "trace limit reached")
    stream.write(data)
    stream.flush()


def validate_mulligan(decision, action):
    # CR 103.5. The engine clamps bottom to hand size but accepts further
    # redraws indefinitely. Use the engine's bottom count including free draws.
    if (decision.get("kind") == "mulligan" and action.get("kind") == "mulligan"
            and action.get("keep") is False and decision["bottom"] >= len(decision["hand"])):
        raise Rejected("No further mulligan at zero opening hand size (CR 103.5). "
                       "Keep and bottom the full hand. Check your keep condition and card lookup.")


async def decide(bots, engine, state, competition, *, diagnostic_seat=None):
    seat = state["actor"]
    prompt = request(state)
    raw_bytes = None
    action = None
    t0 = time.perf_counter()
    try:
        async with asyncio.timeout(10):
            bots[seat].stdin.write(encode(prompt) + b"\n")
            await bots[seat].stdin.drain()
            raw_bytes = await bots[seat].stdout.readline()
        check(raw_bytes, "unexpected end of JSONL stream")
        reply = json.loads(raw_bytes)
        check(isinstance(reply, dict), "expected JSON object")
        if "error" in reply:
            raise Rejected(reply["error"])
        action = reply["action"]
        check(isinstance(action, dict) and isinstance(action.get("kind"), str), "bad action")
        encode(action)
    except (TimeoutError, ValueError, KeyError, BrokenPipeError, ConnectionResetError, RecursionError) as error:
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        if not competition:
            raise
        fault_name = type(error).__name__
        detail = None
        if diagnostic_seat == seat:
            detail = _fault_detail(state, prompt, fault_name, str(error) or fault_name,
                                   raw_bytes=raw_bytes, action=action)
        return {"kind": "concede"}, await exchange(engine, {"kind": "concede"}), fault_name, detail, elapsed_ms
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    try:
        validate_mulligan(prompt["decision"], action)
        return action, await exchange(engine, action), None, None, elapsed_ms
    except Rejected as error:
        if not competition:
            raise
        detail = None
        if diagnostic_seat == seat:
            detail = _fault_detail(state, prompt, "illegalAction", str(error),
                                   raw_bytes=raw_bytes, action=action)
        return {"kind": "concede"}, await exchange(engine, {"kind": "concede"}), "illegalAction", detail, elapsed_ms


async def play(stage, out, *, competition=False, diagnostic_seat=None):
    info = snapshot(stage)
    if competition:
        info["runtime"] = "isolated-v1"
    game = info["game"]
    players = game["seats"]
    n_seats = len(players)
    check(diagnostic_seat is None or (type(diagnostic_seat) is int and 0 <= diagnostic_seat < n_seats),
          f"diagnostic_seat must be in 0..{n_seats - 1}")
    out.mkdir(parents=True, exist_ok=False)
    log, counts = [], Counter()
    seat_counts = [Counter() for _ in range(n_seats)]
    seat_decision_count = [0] * n_seats
    seat_decision_ms_total = [0.0] * n_seats
    seat_decision_ms_max = [0.0] * n_seats
    seat_faults = [None] * n_seats
    known_public = {}
    stderr_task = None
    diagnostic_fault = None
    captured_stderr = ""
    with (out / "trace.jsonl").open("xb") as trace, tempfile.TemporaryDirectory() as temp:
        record(trace, info)
        try:
            async with AsyncExitStack() as stack, asyncio.timeout(MATCH_TIMEOUT_SEC):
                decks = Path(temp) / "decks.json"
                decks.write_bytes(encode(info["decks"]))
                engine = await stack.enter_async_context(process(ENGINE, "serve", decks, str(game["seed"])))
                bots = []
                for i in range(n_seats):
                    folder = stage / str(i) / "bot"
                    capture = diagnostic_seat == i
                    if competition:
                        runner = isolated(folder, keep_stderr=True) if capture else isolated(folder)
                    else:
                        runner = process(
                            sys.executable, "-I", "-B", "-u", "-X", "utf8", "main.py",
                            cwd=folder, capture_stderr=capture)
                    bot_proc = await stack.enter_async_context(runner)
                    if capture:
                        stderr_task = asyncio.create_task(_drain_stderr(bot_proc.stderr))
                    bots.append(bot_proc)
                state = await exchange(engine)
                action = None
                try:
                    while True:
                        step = state["steps"]
                        log.extend(public_lines(state, players, known_public))
                        if state["winners"] is not None:
                            record(trace, {**frame(state), "winners": state["winners"]})
                            break
                        if step >= MAX_STEPS:
                            record(trace, {**frame(state), "winners": [], "draw_reason": "stepLimit"})
                            state = {**state, "winners": []}
                            break
                        seat = state["actor"]
                        action = None
                        action, following, fault, detail, elapsed_ms = await decide(
                            bots, engine, state, competition, diagnostic_seat=diagnostic_seat)
                        seat_decision_count[seat] += 1
                        seat_decision_ms_total[seat] += elapsed_ms
                        if elapsed_ms > seat_decision_ms_max[seat]:
                            seat_decision_ms_max[seat] = elapsed_ms
                        check(following["steps"] == step + 1, "engine step mismatch")
                        adjudication = {"fault": fault} if fault else {}
                        if fault:
                            seat_faults[seat] = fault
                            log.append(f'T{state["turn"]} {players[seat]} forfeit {fault}')
                            if detail is not None and diagnostic_fault is None:
                                diagnostic_fault = detail
                        record(trace, {**frame(state), "action": action, **adjudication})
                        kind = action.get("kind", "?")
                        counts[kind] += 1
                        seat_counts[seat][kind] += 1
                        state = following
                except (Exception, asyncio.CancelledError) as error:
                    (out / "failure.json").write_bytes(encode(
                        {"state": state, "attempt": action, "error": repr(error)}))
                    raise
        finally:
            if stderr_task is not None:
                try:
                    captured_stderr = await asyncio.wait_for(stderr_task, timeout=5)
                except (TimeoutError, asyncio.CancelledError):
                    stderr_task.cancel()
                    try:
                        await stderr_task
                    except (asyncio.CancelledError, Exception):
                        pass
    winners = state["winners"]
    check(len(winners) <= 1, "multiple winners need a scoring rule")
    winner = players[winners[0]] if winners else None
    log.append(f'T{state["turn"]} winner={winner}')
    result = {"plan_id": game["plan_id"], "games": {game["id"]: {"winner": winner, "public_log": log}}}
    (out / "result.json").write_bytes(encode(result))
    per_seat_metrics = {}
    for i, player_name in enumerate(players):
        cnt = seat_decision_count[i]
        tot_ms = round(seat_decision_ms_total[i], 3)
        max_ms = round(seat_decision_ms_max[i], 3)
        per_seat_metrics[player_name] = {
            "seat": i,
            "decision_count": cnt,
            "decision_ms_total": tot_ms,
            "decision_ms_max": max_ms,
            "fault": seat_faults[i],
        }
    metrics = {
        "game": game["id"],
        "seats": list(players),
        "winner": winner,
        "turn": state["turn"],
        "steps": step,
        "per_seat": per_seat_metrics,
        "final_seats": state.get("seats", []),
    }
    (out / "metrics.json").write_bytes(encode(metrics))
    actions_by_seat = {players[i]: dict(seat_counts[i]) for i in range(n_seats)}
    summary = {"game": game["id"], "steps": step, "turn": state["turn"], "winner": winner,
               "actions": counts, "actions_by_seat": actions_by_seat, "directory": str(out)}
    if diagnostic_seat is not None:
        diagnostics = {
            "seat": diagnostic_seat,
            "seats_count": n_seats,
            "winner": winner,
            "turn": state["turn"],
            "steps": step,
            "forfeited": diagnostic_fault is not None,
            "fault": diagnostic_fault,
            "stderr": captured_stderr,
            "candidate_actions": dict(seat_counts[diagnostic_seat]),
        }
        (out / "diagnostics.json").write_bytes(encode(diagnostics))
        summary["diagnostics"] = diagnostics
    return summary


async def replay(trace, expected_info=None, *, timeline=None, binary=ENGINE, on_state=None):
    with trace.open("rb") as stream, tempfile.TemporaryDirectory() as temp:
        info = json.loads(next(stream))
        if expected_info is not None:
            check(info == expected_info, "wrong frozen game or changed engine")
        check(info["format"] == 1 and info["engine_sha256"] == digest(binary.read_bytes()),
              "replay format or engine mismatch")
        decks = Path(temp) / "decks.json"
        decks.write_bytes(encode(info["decks"]))
        game = info["game"]
        n_seats = len(game["seats"])
        check(n_seats in (2, 4) and len(info["decks"]) == n_seats, "expected two or four seats")
        async with process(binary, "serve", decks, str(game["seed"])) as engine, asyncio.timeout(MATCH_TIMEOUT_SEC):
            state = await exchange(engine)
            log = []
            known_public = {}
            for line in stream:
                public = list(public_lines(state, game["seats"], known_public))
                log.extend(public)
                row = json.loads(line)
                expected = frame(state)
                step = state["steps"]
                if timeline is not None and (public or not step or state["winners"] is not None):
                    board = [[] for _ in range(n_seats)]
                    for card in state.get("view", {}).get("battlefield", []):
                        board[card["controller"]].append("Face down" if card["faceDown"] else card["name"])
                    if state["winners"] is not None:
                        board = timeline[-1]["board"] if timeline else board
                        public.append("Winner: " + (", ".join(game["seats"][i] for i in state["winners"]) or "Draw"))
                    timeline.append({"turn": state["turn"], "step": step, "active": state["active"],
                                     "life": [s["life"] for s in state["seats"]], "board": board, "events": public})
                if state["winners"] is not None or (step >= MAX_STEPS and row.get("draw_reason") == "stepLimit"):
                    if state["winners"] is not None:
                        check(row == {**expected, "winners": state["winners"]} and not stream.read(1),
                              f"terminal mismatch at step {step}")
                        raw_winners = state["winners"]
                    else:
                        check(row == {**expected, "winners": [], "draw_reason": "stepLimit"} and not stream.read(1),
                              f"terminal mismatch at step {step}")
                        raw_winners = []
                    if on_state is not None:
                        on_state(state)
                    winners = [game["seats"][i] for i in raw_winners]
                    if expected_info is not None:
                        check(len(winners) <= 1, "multiple winners need a scoring rule")
                        winner = winners[0] if winners else None
                        log.append(f'T{state["turn"]} winner={winner}')
                        return {"winner": winner, "public_log": log}
                    return {"verified_steps": step, "turn": state["turn"], "winners": winners}
                action = row.pop("action")
                if "fault" in row:
                    fault = row.pop("fault")
                    check(action == {"kind": "concede"} and fault in (
                        "illegalAction", "TimeoutError", "ValueError", "KeyError", "BrokenPipeError",
                        "ConnectionResetError", "RecursionError", "JSONDecodeError", "Rejected",
                        "UnicodeDecodeError", "UnicodeEncodeError"), "bad adjudication")
                    line = f'T{state["turn"]} {game["seats"][state["actor"]]} forfeit {fault}'
                    log.append(line)
                    if timeline is not None:
                        timeline[-1]["events"].append(line)
                check(row == expected, f"replay mismatch at step {step}")
                if on_state is not None:
                    on_state(state)
                state = await exchange(engine, action)
    raise ValueError("incomplete trace")


def _game_complete(directory: Path) -> bool:
    return (directory / "result.json").is_file() and (directory / "trace.jsonl").is_file()


def _is_transient_sandbox_error(exc: Exception) -> bool:
    if not isinstance(exc, RuntimeError):
        return False
    msg = str(exc)
    return (
        "sandbox supervisor did not shut down" in msg
        or "Linux sandbox startup failed" in msg
    )


async def play_round(db, number, out, *, competition=True, concurrency=4):
    """Stage and run up to `concurrency` games in parallel. Reuse only complete, verified traces on resume."""
    def cli(*args):
        return arena(["--db", str(db), *map(str, args)], errors=True)

    plan = cli("plan", number)
    check(cli("status", number)["state"] == "frozen", "expected a frozen round")
    out.mkdir(parents=True, exist_ok=True)
    sem = asyncio.Semaphore(max(1, int(concurrency)))

    async def run_game(game):
        name = game["id"]
        directory = out / name
        async with sem:
            with tempfile.TemporaryDirectory() as temp:
                stage = Path(temp) / "stage"
                cli("stage", number, name, stage)
                info = snapshot(stage)
                if competition:
                    info["runtime"] = "isolated-v1"
                if directory.exists() and not _game_complete(directory):
                    shutil.rmtree(directory, ignore_errors=True)
                if not directory.exists():
                    for attempt in range(3):
                        try:
                            print(json.dumps(await play(stage, directory, competition=competition)), flush=True)
                            break
                        except RuntimeError as exc:
                            if not _is_transient_sandbox_error(exc) or attempt == 2:
                                raise
                            shutil.rmtree(directory, ignore_errors=True)
                            await asyncio.sleep(0.5 * (attempt + 1))
                timeline = []
                result = await replay(directory / "trace.jsonl", info, timeline=timeline)
                (directory / "timeline.json").write_bytes(encode(timeline))
                print(f"Verified {name}: {result['winner']}", flush=True)
                return name, result

    completed = dict(await asyncio.gather(*(run_game(game) for game in plan["games"])))
    results = {
        "plan_id": plan["plan_id"],
        "games": {game["id"]: completed[game["id"]] for game in plan["games"]},
    }
    target = out / "results.json"
    if target.exists():
        check(read(target) == results, "existing results differ")
    else:
        with target.open("xb") as stream:
            stream.write(encode(results))
    return {"results": str(target), "games": len(plan["games"])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    match = sub.add_parser("play", help="run an isolated game")
    match.add_argument("stage", type=Path)
    match.add_argument("out", type=Path)
    verify = sub.add_parser("replay")
    verify.add_argument("trace", type=Path)
    verify.add_argument("--binary", type=Path, default=ENGINE)
    series = sub.add_parser("round", help="run and replay isolated frozen submissions locally")
    series.add_argument("number", type=int)
    series.add_argument("out", type=Path)
    series.add_argument("--db", type=Path, default=ROOT / ".arena" / "season.sqlite")
    series.add_argument("--concurrency", type=int, default=4)
    args = parser.parse_args()
    if args.cmd == "round":
        result = asyncio.run(play_round(args.db, args.number, args.out, concurrency=args.concurrency))
    elif args.cmd == "play":
        result = asyncio.run(play(args.stage, args.out, competition=True))
    else:
        result = asyncio.run(replay(args.trace, binary=args.binary))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
