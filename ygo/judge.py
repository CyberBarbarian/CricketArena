"""Privacy-preserving Yu-Gi-Oh! subprocess match controller (protocol v1).

Runs two contestant Bots as isolated JSONL subprocesses (Linux namespace + seccomp
sandbox by default via root `sandbox.py`, or `--trusted-local`) against MyCard `ocgcore`
(`ygo/native.py`) and enforces deck legality (`ygo/legality.py`), strict hidden-card
sanitization (`ygo/protocol.py`), fault-forfeit adjudication (including per-turn per-seat
infinite-loop detection), practice-only bounded `stderr` diagnostics, and `.yrp` replay verification.
"""
from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from contextlib import AsyncExitStack, asynccontextmanager
import json
import os
from pathlib import Path
import random
import shutil
import sys
import tempfile
from typing import Any

YGO_DIR = Path(__file__).resolve().parent
REPO_ROOT = YGO_DIR.parent
if str(YGO_DIR) in sys.path:
    sys.path.remove(str(YGO_DIR))
sys.path.insert(0, str(YGO_DIR))
if str(REPO_ROOT) not in sys.path:
    sys.path.append(str(REPO_ROOT))

import legality  # noqa: E402
import native  # noqa: E402
import protocol  # noqa: E402
from sandbox import isolated  # noqa: E402


STARTER_DIR = YGO_DIR / "starter"
STARTER_BOT = STARTER_DIR / "bot"
STARTER_SDK = STARTER_BOT / "sdk.py"
DEFAULT_STEP_TIMEOUT = 10.0
DEFAULT_MATCH_TIMEOUT = 165.0
DEFAULT_MAX_STEPS = 2000
DEFAULT_MAX_TURN_STEPS_PER_SEAT = 250
DEFAULT_STDERR_LIMIT = 4096


class BotFault(Exception):
    """Seat-attributable bot failure resulting in match forfeit."""

    def __init__(
        self,
        seat: int,
        kind: str,
        prompt_msg: str,
        detail: str,
        raw_reply: Any = None,
    ):
        super().__init__(f"Seat {seat} forfeit ({kind}) on {prompt_msg}: {detail}")
        self.seat = seat
        self.kind = kind
        self.prompt_msg = prompt_msg
        self.detail = detail
        self.raw_reply = raw_reply

    def to_dict(self) -> dict[str, Any]:
        raw = self.raw_reply
        if isinstance(raw, str) and len(raw) > 300:
            raw = raw[:300] + "...(truncated)"
        return {
            "seat": self.seat,
            "kind": self.kind,
            "prompt_msg": self.prompt_msg,
            "raw_reply": raw,
            "detail": self.detail,
        }


def _json_bytes(obj: Any) -> bytes:
    return json.dumps(obj, allow_nan=False, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _write_ydk(path: Path, main: list[int], extra: list[int]) -> None:
    lines = ["#main", *(str(c) for c in main), "#extra", *(str(c) for c in extra), ""]
    path.write_text("\n".join(lines), encoding="ascii", newline="\n")


def _stage_bot(bot_path: Path, temp_root: Path, seat: int) -> Path:
    """Prepare a clean, symlink-free bot directory containing `main.py` for sandbox/local launch."""
    src = Path(bot_path).resolve()
    if not src.exists():
        raise FileNotFoundError(f"Seat {seat} bot path not found: {bot_path}")

    dest = temp_root / f"bot_seat{seat}"
    dest.mkdir(parents=True, exist_ok=True)

    if src.is_file():
        if src.is_symlink():
            raise ValueError(f"Seat {seat} bot file cannot be a symlink: {bot_path}")
        shutil.copyfile(src, dest / "main.py")
        if STARTER_SDK.is_file():
            shutil.copyfile(STARTER_SDK, dest / "sdk.py")
        return dest

    if src.is_dir():
        if (src / "main.py").is_file():
            src_dir = src
        elif (src / "bot" / "main.py").is_file():
            src_dir = src / "bot"
        else:
            raise FileNotFoundError(f"Seat {seat} bot directory missing main.py: {bot_path}")

        for item in src_dir.rglob("*"):
            rel = item.relative_to(src_dir)
            if "__pycache__" in rel.parts or item.suffix == ".pyc":
                continue
            if item.is_symlink():
                raise ValueError(f"Seat {seat} bot directory contains disallowed symlink: {rel}")
            target = dest / rel
            if item.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            elif item.is_file():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(item, target)
            else:
                raise ValueError(f"Seat {seat} bot directory contains non-regular file: {rel}")
        return dest

    raise ValueError(f"Seat {seat} bot path must be a .py file or directory: {bot_path}")


async def _drain_stderr(stream: asyncio.StreamReader | None, limit: int = DEFAULT_STDERR_LIMIT) -> str:
    """Drain subprocess stderr asynchronously while retaining at most `limit` UTF-8 bytes."""
    if stream is None:
        return ""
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
    head = bytes(buf[: max(0, limit - len(marker) - 4)]).decode("utf-8", errors="replace")
    return head + marker


def _prompt_diagnostic_summary(prompt: dict[str, Any]) -> dict[str, Any]:
    """Summarize a prompt already sanitized for the acting seat (safe for practice diagnostics)."""
    msg = prompt.get("msg")
    summary: dict[str, Any] = {"msg": msg}
    if "options" in prompt and isinstance(prompt["options"], list):
        summary["options_count"] = len(prompt["options"])
        summary["options_sample"] = prompt["options"][:12]
    if "pool" in prompt and isinstance(prompt["pool"], list):
        summary["pool_size"] = len(prompt["pool"])
        summary["min"] = prompt.get("min")
        summary["max"] = prompt.get("max")
        summary["cancelable"] = prompt.get("cancelable")
    if msg == "select_sum":
        summary["goal"] = prompt.get("goal")
        summary["at_least"] = prompt.get("at_least")
    elif msg in ("select_place", "select_disfield"):
        summary["count"] = prompt.get("count")
        summary["selectable_zones"] = (prompt.get("selectable_zones") or [])[:16]
    elif msg == "announce_card":
        codes = prompt.get("declarable_codes") or ()
        summary["declarable_count"] = len(codes)
        summary["declarable_sample"] = list(codes[:16])
    return summary


@asynccontextmanager
async def _sandbox_bot_process(bot_dir: Path, *, keep_stderr: bool = False):
    """Wrap root `sandbox.isolated()` with Python 3.12 closed-pipe teardown safety."""
    cm = isolated(bot_dir, keep_stderr=keep_stderr)
    proc = await cm.__aenter__()
    try:
        yield proc
    finally:
        try:
            await cm.__aexit__(None, None, None)
        except AttributeError:
            # Python 3.12 _UnixWritePipeTransport.abort() raises AttributeError if
            # stdin already closed on BrokenPipeError after an early bot crash.
            if proc.returncode is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
            try:
                async with asyncio.timeout(4):
                    if proc.stdout is not None:
                        while await proc.stdout.read(65536):
                            pass
                    await proc.wait()
            except TimeoutError:
                pass


@asynccontextmanager
async def _trusted_bot_process(bot_dir: Path, *, capture_stderr: bool = False):
    """Run a trusted local bot subprocess in Python isolated mode (`-I -B -u`)."""
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-I",
        "-B",
        "-u",
        "-X",
        "utf8",
        "main.py",
        cwd=bot_dir,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE if capture_stderr else asyncio.subprocess.DEVNULL,
        limit=128 * 1024,
    )
    try:
        yield proc
    finally:
        if proc.stdin is not None:
            try:
                proc.stdin.close()
            except Exception:
                pass
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        try:
            async with asyncio.timeout(4):
                await proc.wait()
        except TimeoutError:
            pass


async def _query_bot(
    proc: asyncio.subprocess.Process,
    request: dict[str, Any],
    *,
    seat: int,
    step_timeout: float,
) -> Any:
    """Send one JSONL prompt and read/decode one JSONL `{"action": ...}` reply."""
    prompt_msg = request["prompt"]["msg"]
    payload = _json_bytes(request) + b"\n"
    try:
        async with asyncio.timeout(step_timeout):
            assert proc.stdin is not None and proc.stdout is not None
            proc.stdin.write(payload)
            await proc.stdin.drain()
            raw_line = await proc.stdout.readline()
    except TimeoutError as exc:
        raise BotFault(seat, "timeout", prompt_msg, f"exceeded {step_timeout:.1f}s step timeout") from exc
    except (BrokenPipeError, ConnectionResetError, OSError) as exc:
        raise BotFault(seat, "crash_or_eof", prompt_msg, f"pipe error: {exc}") from exc
    except (asyncio.LimitOverrunError, ValueError) as exc:
        raise BotFault(seat, "oversized_reply", prompt_msg, f"reply exceeded stream limit: {exc}") from exc

    if not raw_line:
        rc = proc.returncode
        raise BotFault(seat, "crash_or_eof", prompt_msg, f"unexpected EOF (returncode={rc})")

    try:
        text = raw_line.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise BotFault(seat, "malformed_json", prompt_msg, f"invalid UTF-8: {exc}", raw_reply=raw_line[:200].hex()) from exc

    text_stripped = text.strip()
    try:
        obj = json.loads(text_stripped)
    except json.JSONDecodeError as exc:
        raise BotFault(seat, "malformed_json", prompt_msg, f"JSON decode error: {exc}", raw_reply=text_stripped) from exc

    if not isinstance(obj, dict) or "action" not in obj:
        raise BotFault(
            seat,
            "malformed_reply",
            prompt_msg,
            "expected JSON object with 'action' key",
            raw_reply=obj,
        )
    return obj["action"]


def _decision_record(
    step: int,
    seat: int,
    tracker: protocol.DuelTracker,
    prompt: dict[str, Any],
    reply: Any,
    encoded: int | bytes,
) -> dict[str, Any]:
    msg = prompt["msg"]
    summary: dict[str, Any] = {
        "step": step,
        "seat": seat,
        "turn": tracker.turn,
        "phase": tracker.phase_name,
        "lp": list(tracker.lp),
        "msg": msg,
        "reply": reply,
        "response": encoded.hex() if isinstance(encoded, (bytes, bytearray)) else encoded,
    }
    if msg == "announce_card":
        summary["declarable_count"] = len(prompt.get("declarable_codes") or ())
    elif "options" in prompt:
        summary["option_count"] = len(prompt["options"])
    elif "pool" in prompt:
        summary["pool_size"] = len(prompt["pool"])
    return summary


async def play_duel(
    deck1: Path | str,
    bot1: Path | str,
    deck2: Path | str,
    bot2: Path | str,
    out: Path | str,
    *,
    seed: int = 42,
    no_shuffle: bool = False,
    sandbox: bool = True,
    no_banlist: bool = False,
    names: tuple[str, str] = ("Seat 1", "Seat 2"),
    step_timeout: float = DEFAULT_STEP_TIMEOUT,
    match_timeout: float = DEFAULT_MATCH_TIMEOUT,
    max_steps: int = DEFAULT_MAX_STEPS,
    max_turn_steps_per_seat: int = DEFAULT_MAX_TURN_STEPS_PER_SEAT,
    diagnostic_seat: int | None = None,
    stderr_limit: int = DEFAULT_STDERR_LIMIT,
    lp: int = 8000,
    start_hand: int = 5,
    draw_count: int = 1,
    duel_rule: int = 5,
    mycard_root: Path | str | None = None,
) -> dict[str, Any]:
    """Run one complete privacy-preserving Yu-Gi-Oh! duel and write match artifacts to `out`."""
    if not 0 <= seed < (1 << 31):
        raise ValueError(f"seed must be in [0, 2^31), got {seed!r}")
    if diagnostic_seat is not None and diagnostic_seat not in (1, 2):
        raise ValueError(f"diagnostic_seat must be 1, 2, or None, got {diagnostic_seat!r}")
    if max_turn_steps_per_seat < 0:
        raise ValueError(f"max_turn_steps_per_seat must be >= 0, got {max_turn_steps_per_seat!r}")

    out_dir = Path(out)
    out_dir.mkdir(parents=True, exist_ok=True)

    result: dict[str, Any] = {
        "protocol": 1,
        "seed": seed,
        "shuffle": not no_shuffle,
        "sandbox": sandbox,
        "banlist": None,
        "names": list(names),
        "decks": [str(deck1), str(deck2)],
        "bots": [str(bot1), str(bot2)],
        "status": "error",
        "winner": None,
        "win_reason": None,
        "turns": 0,
        "steps": 0,
        "lp": [lp, lp],
        "fault": None,
        "replay": None,
        "replay_verified": False,
    }

    tracker: protocol.DuelTracker | None = None

    try:
        root = Path(mycard_root) if mycard_root is not None else native.MYCARD_ROOT
        cards = native.load_cards(root / "cards.cdb")
        lflist_path = root / "lflist.conf"
        lflist_arg = lflist_path if lflist_path.is_file() else None

        decks_data: list[tuple[list[int], list[int]]] = []
        banlist_used: str | None = None
        shuffler = random.Random(seed)
        for seat, dpath in ((1, Path(deck1)), (2, Path(deck2))):
            check = legality.validate_deck(
                dpath,
                cards=cards,
                lflist=lflist_arg,
                enforce_banlist=not no_banlist,
            )
            if not check["valid"]:
                joined = "; ".join(check["errors"][:10])
                raise ValueError(f"Seat {seat} deck ({dpath}) invalid: {joined}")
            banlist_used = check["banlist"]
            main, extra = list(check["main"]), list(check["extra"])
            _write_ydk(out_dir / f"seat{seat}.ydk", main, extra)
            if not no_shuffle:
                shuffler.shuffle(main)
            decks_data.append((main, extra))
        result["banlist"] = banlist_used

        tracker = protocol.DuelTracker(cards=cards, lp=lp)
        decisions_path = out_dir / "decisions.jsonl"
        replay_path = out_dir / "replay.yrp"
        step = 0
        current_turn_no = tracker.turn
        turn_seat_steps = {1: 0, 2: 0}
        seat_msg_counts: dict[int, Counter[str]] = {1: Counter(), 2: Counter()}
        last_actor_seat: int | None = None
        last_prompt_msg: str = ""
        last_sanitized_prompt: dict[str, Any] | None = None
        last_raw_reply: Any = None
        win_event: dict[str, Any] | None = None
        fault_obj: BotFault | None = None
        fault_sanitized_prompt: dict[str, Any] | None = None
        hit_step_limit = False
        captured_stderr = ""
        stderr_task: asyncio.Task[str] | None = None

        with tempfile.TemporaryDirectory(prefix="ygo_judge_") as tmp_str, decisions_path.open(
            "w", encoding="utf-8", buffering=1
        ) as decisions_file:
            tmp_dir = Path(tmp_str)
            bot_dirs = [
                _stage_bot(Path(bot1), tmp_dir, 1),
                _stage_bot(Path(bot2), tmp_dir, 2),
            ]

            try:
                async with AsyncExitStack() as stack, asyncio.timeout(match_timeout):
                    procs: list[asyncio.subprocess.Process] = []
                    for seat_idx, bdir in enumerate(bot_dirs, start=1):
                        capture = diagnostic_seat == seat_idx
                        cm = (
                            _sandbox_bot_process(bdir, keep_stderr=capture)
                            if sandbox
                            else _trusted_bot_process(bdir, capture_stderr=capture)
                        )
                        proc = await stack.enter_async_context(cm)
                        if capture:
                            stderr_task = asyncio.create_task(_drain_stderr(proc.stderr, limit=stderr_limit))
                        procs.append(proc)

                    with native.Duel(
                        cards,
                        seed,
                        decks_data,
                        lp=lp,
                        start_hand=start_hand,
                        draw_count=draw_count,
                        duel_rule=duel_rule,
                        no_shuffle=no_shuffle,
                        mycard_root=root,
                    ) as game:
                        try:
                            while True:
                                data = game.process()
                                if not data:
                                    break
                                for event in protocol.parse(data, cards):
                                    msg = event["msg"]
                                    if msg == "retry":
                                        if last_actor_seat is None:
                                            raise RuntimeError("Engine emitted MSG_RETRY before any decision")
                                        fault_sanitized_prompt = last_sanitized_prompt
                                        raise BotFault(
                                            last_actor_seat,
                                            "engine_retry",
                                            last_prompt_msg,
                                            "ocgcore rejected the last response with MSG_RETRY",
                                            raw_reply=last_raw_reply,
                                        )

                                    if msg in protocol.PROMPT_MESSAGES:
                                        if tracker.turn != current_turn_no:
                                            current_turn_no = tracker.turn
                                            turn_seat_steps = {1: 0, 2: 0}
                                        player = int(event["player"])
                                        seat = player + 1
                                        zones = game.view(player)
                                        req = tracker.build_request(event, zones, step + 1)
                                        sanitized_prompt = req["prompt"]
                                        turn_seat_steps[seat] += 1
                                        if max_turn_steps_per_seat > 0 and turn_seat_steps[seat] > max_turn_steps_per_seat:
                                            fault_sanitized_prompt = sanitized_prompt
                                            raise BotFault(
                                                seat,
                                                "step_limit",
                                                msg,
                                                f"exceeded {max_turn_steps_per_seat} decisions in turn {tracker.turn}",
                                            )
                                        if step >= max_steps:
                                            hit_step_limit = True
                                            break
                                        step += 1
                                        try:
                                            raw_reply = await _query_bot(
                                                procs[player],
                                                req,
                                                seat=seat,
                                                step_timeout=step_timeout,
                                            )
                                        except BotFault:
                                            fault_sanitized_prompt = sanitized_prompt
                                            raise
                                        try:
                                            encoded = protocol.encode_response(event, raw_reply, cards=cards)
                                        except ValueError as exc:
                                            fault_sanitized_prompt = sanitized_prompt
                                            raise BotFault(
                                                seat,
                                                "illegal_action",
                                                msg,
                                                str(exc),
                                                raw_reply=raw_reply,
                                            ) from exc

                                        seat_msg_counts[seat][msg] += 1
                                        rec = _decision_record(step, seat, tracker, event, raw_reply, encoded)
                                        decisions_file.write(json.dumps(rec, ensure_ascii=False) + "\n")
                                        last_actor_seat = seat
                                        last_prompt_msg = msg
                                        last_sanitized_prompt = sanitized_prompt
                                        last_raw_reply = raw_reply
                                        game.respond(encoded)
                                    else:
                                        tracker.apply(event)
                                        if tracker.turn != current_turn_no:
                                            current_turn_no = tracker.turn
                                            turn_seat_steps = {1: 0, 2: 0}
                                        if msg == "win":
                                            win_event = event
                                            break
                                if win_event is not None or hit_step_limit:
                                    break
                        except BotFault as bf:
                            fault_obj = bf
                            decisions_file.write(
                                json.dumps({"terminal": True, "steps": step, "fault": bf.to_dict()}, ensure_ascii=False)
                                + "\n"
                            )

                        # Always write replay.yrp (YRP2 payload with .yrp extension recognized by YGOPro/MyCard clients)
                        game.write_yrp2(replay_path, names=names)
                        result["replay"] = str(replay_path)

                        if fault_obj is not None:
                            winner = 3 - fault_obj.seat
                            result.update(
                                status="finished",
                                winner=winner,
                                win_reason=f"forfeit:{fault_obj.kind}",
                                reason=f"Seat {fault_obj.seat} forfeited ({fault_obj.kind})",
                                turns=tracker.turn,
                                steps=step,
                                lp=list(tracker.lp),
                                fault=fault_obj.to_dict(),
                                replay_verified=False,
                            )
                        elif hit_step_limit:
                            decisions_file.write(
                                json.dumps({"terminal": True, "steps": step, "step_limit": True}, ensure_ascii=False)
                                + "\n"
                            )
                            result.update(
                                status="step_limit",
                                winner=None,
                                win_reason="step_limit",
                                reason=f"Reached max_steps={max_steps} cleanly",
                                turns=tracker.turn,
                                steps=step,
                                lp=list(tracker.lp),
                                replay_verified=False,
                            )
                        elif win_event is not None:
                            wp = win_event["player"]
                            wr = win_event["reason"]
                            winner = wp + 1 if wp in (0, 1) else None
                            status = "finished" if winner in (1, 2) else "draw"
                            decisions_file.write(
                                json.dumps(
                                    {
                                        "terminal": True,
                                        "steps": step,
                                        "winner": winner,
                                        "win_player": wp,
                                        "win_reason": wr,
                                    },
                                    ensure_ascii=False,
                                )
                                + "\n"
                            )
                            result.update(
                                status=status,
                                winner=winner,
                                win_reason=wr,
                                reason=f"MSG_WIN {wr}",
                                turns=tracker.turn,
                                steps=step,
                                lp=list(tracker.lp),
                            )
                        else:
                            raise RuntimeError("Engine ended without MSG_WIN")
            finally:
                if stderr_task is not None:
                    try:
                        captured_stderr = await asyncio.wait_for(stderr_task, timeout=4.0)
                    except (TimeoutError, asyncio.CancelledError):
                        stderr_task.cancel()
                        try:
                            await stderr_task
                        except (asyncio.CancelledError, Exception):
                            pass

        # Verify .yrp determinism after closing the live Duel cleanly
        if win_event is not None:
            verified = native.verify_yrp2(replay_path, cards=cards, mycard_root=root)
            if (
                verified["winner"] != result["winner"]
                or verified["win_reason"] != result["win_reason"]
                or verified["steps"] != result["steps"]
            ):
                raise RuntimeError(
                    f"Replay verification mismatch: live=({result['winner']}, {result['win_reason']}, {result['steps']}) "
                    f"vs replay=({verified['winner']}, {verified['win_reason']}, {verified['steps']})"
                )
            result["replay_verified"] = True

        if diagnostic_seat is not None:
            cand_fault: dict[str, Any] | None = None
            if fault_obj is not None and fault_obj.seat == diagnostic_seat:
                fdict = fault_obj.to_dict()
                cand_fault = {
                    "seat": diagnostic_seat,
                    "fault": fdict["kind"],
                    "kind": fdict["kind"],
                    "turn": result["turns"],
                    "step": result["steps"],
                    "prompt_msg": fdict["prompt_msg"],
                    "engine_error": fdict["detail"],
                    "attempted_action": fdict["raw_reply"],
                    "prompt": (
                        _prompt_diagnostic_summary(fault_sanitized_prompt)
                        if fault_sanitized_prompt is not None
                        else {"msg": fdict["prompt_msg"]}
                    ),
                }
            diagnostics = {
                "seat": diagnostic_seat,
                "seats_count": 2,
                "winner": result["winner"],
                "turn": result["turns"],
                "steps": result["steps"],
                "forfeited": bool(fault_obj is not None and fault_obj.seat == diagnostic_seat),
                "fault": cand_fault,
                "stderr": captured_stderr,
                "candidate_actions": dict(seat_msg_counts[diagnostic_seat]),
            }
            (out_dir / "diagnostics.json").write_text(
                json.dumps(diagnostics, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            result["diagnostics"] = diagnostics

    except Exception as exc:
        result["status"] = "error"
        result["winner"] = None
        result["error"] = str(exc)
        if tracker is not None:
            result["turns"] = tracker.turn
            result["lp"] = list(tracker.lp)
        _write_outputs(out_dir, result, tracker)
        raise

    _write_outputs(out_dir, result, tracker)
    return result


def _write_outputs(
    out_dir: Path,
    result: dict[str, Any],
    tracker: protocol.DuelTracker | None,
) -> None:
    (out_dir / "result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    raw_fault = result.get("fault")
    public_fault = (
        {
            "seat": raw_fault["seat"],
            "kind": raw_fault["kind"],
            "prompt_msg": raw_fault["prompt_msg"],
        }
        if isinstance(raw_fault, dict)
        else None
    )
    public_log = {
        "protocol": 1,
        "status": result["status"],
        "winner": result["winner"],
        "win_reason": result["win_reason"],
        "turns": result["turns"],
        "steps": result["steps"],
        "final_lp": result["lp"],
        "names": result["names"],
        "fault": public_fault,
        "events": tracker.public_events if tracker is not None else [],
    }
    (out_dir / "public_log.json").write_text(
        json.dumps(public_log, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def run_duel(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """Synchronous convenience wrapper around `play_duel`."""
    return asyncio.run(play_duel(*args, **kwargs))


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run a privacy-preserving Yu-Gi-Oh! 1v1 duel.")
    parser.add_argument("--deck1", type=Path, required=True, help="Seat 1 .ydk deck path")
    parser.add_argument("--deck2", type=Path, required=True, help="Seat 2 .ydk deck path")
    parser.add_argument("--bot1", type=Path, default=STARTER_BOT, help="Seat 1 bot dir or .py script")
    parser.add_argument("--bot2", type=Path, default=STARTER_BOT, help="Seat 2 bot dir or .py script")
    parser.add_argument("--out", type=Path, required=True, help="Output directory for match artifacts")
    parser.add_argument("--seed", type=int, default=42, help="Deterministic RNG seed in [0, 2^31)")
    parser.add_argument("--no-shuffle", action="store_true", help="Draw main decks in exact file order")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--sandbox",
        dest="sandbox",
        action="store_true",
        help="Run bots inside Linux namespace + seccomp sandbox (default)",
    )
    mode.add_argument(
        "--trusted-local",
        dest="sandbox",
        action="store_false",
        help="Run bots directly as isolated local Python subprocesses",
    )
    parser.set_defaults(sandbox=True)
    parser.add_argument("--no-banlist", action="store_true", help="Skip !2026.10 banlist limits")
    parser.add_argument("--name1", default="Seat 1", help="Seat 1 display name in replay")
    parser.add_argument("--name2", default="Seat 2", help="Seat 2 display name in replay")
    parser.add_argument("--step-timeout", type=float, default=DEFAULT_STEP_TIMEOUT, help="Per-decision timeout (s)")
    parser.add_argument("--match-timeout", type=float, default=DEFAULT_MATCH_TIMEOUT, help="Total match timeout (s)")
    parser.add_argument("--max-steps", type=int, default=DEFAULT_MAX_STEPS, help="Max decisions before stopping")
    parser.add_argument(
        "--max-turn-steps",
        type=int,
        default=DEFAULT_MAX_TURN_STEPS_PER_SEAT,
        help="Max decisions by one seat within a single turn before forfeit:step_limit (0 disables)",
    )
    parser.add_argument(
        "--diagnostic-seat",
        type=int,
        choices=(1, 2),
        default=None,
        help="Practice mode only: capture bounded stderr and write diagnostics.json for seat 1 or 2",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = _build_parser()
    args = parser.parse_args(argv)
    if not 0 <= args.seed < (1 << 31):
        parser.error("Seed must be in [0, 2^31)")

    try:
        res = run_duel(
            args.deck1,
            args.bot1,
            args.deck2,
            args.bot2,
            args.out,
            seed=args.seed,
            no_shuffle=args.no_shuffle,
            sandbox=args.sandbox,
            no_banlist=args.no_banlist,
            names=(args.name1, args.name2),
            step_timeout=args.step_timeout,
            match_timeout=args.match_timeout,
            max_steps=args.max_steps,
            max_turn_steps_per_seat=args.max_turn_steps,
            diagnostic_seat=args.diagnostic_seat,
        )
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(res, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
