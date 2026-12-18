"""Self-contained CricketArena contestant CLI (Python 3.12+ standard library only)."""
import argparse
import base64
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

LIMIT = 8 * 1024 * 1024
MAX_FILES = 256
WINDOW_FILE = "window.json"


def _configure_stdio():
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except OSError:
                pass


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON key")
    return result


def _is_link(path: Path) -> bool:
    return path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction())


def _load_window(workspace: Path) -> dict:
    window_path = workspace / WINDOW_FILE
    if not window_path.is_file() or _is_link(window_path):
        raise ValueError(f"missing {WINDOW_FILE} in workspace")
    try:
        data = json.loads(window_path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid {WINDOW_FILE}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"invalid {WINDOW_FILE}: expected JSON object")
    url = data.get("broker_url")
    token = data.get("broker_token")
    if not isinstance(url, str) or not url.startswith("http://127.0.0.1:"):
        raise ValueError(f"{WINDOW_FILE} has no active local broker_url (is a development window open?)")
    if not isinstance(token, str) or not token:
        raise ValueError(f"{WINDOW_FILE} has no broker_token")
    return data


def _collect_package(workspace: Path) -> dict:
    deck_path = workspace / "deck.json"
    if _is_link(workspace) or not deck_path.is_file() or _is_link(deck_path):
        raise ValueError("expected regular deck.json in workspace")
    try:
        deck = json.loads(deck_path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError(f"invalid deck.json: {exc}") from exc

    bot_dir = workspace / "bot"
    if not bot_dir.is_dir() or _is_link(bot_dir):
        raise ValueError("expected regular bot/ directory in workspace")

    files = {}
    remaining = LIMIT
    for path in sorted(bot_dir.rglob("*")):
        if _is_link(path):
            raise ValueError(f"unexpected symlink or junction in bot/: {path.relative_to(bot_dir).as_posix()}")
        if path.is_dir() or "__pycache__" in path.parts:
            continue
        if not path.is_file():
            raise ValueError(f"non-regular file in bot/: {path.relative_to(bot_dir).as_posix()}")
        if len(files) >= MAX_FILES:
            raise ValueError(f"expected at most {MAX_FILES} regular files in bot/")
        raw = path.read_bytes()
        remaining -= len(raw)
        if remaining < 0:
            raise ValueError("bot/ exceeds 8 MiB limit")
        rel = path.relative_to(bot_dir).as_posix()
        files[rel] = base64.b64encode(raw).decode("ascii")

    if not files.get("main.py"):
        raise ValueError("expected non-empty bot/main.py")
    return {"deck": deck, "files": files}


def _request(window: dict, method: str, endpoint: str, payload=None, *, timeout: int = 60):
    url = window["broker_url"].rstrip("/") + endpoint
    headers = {
        "Authorization": f"Bearer {window['broker_token']}",
        "Accept": "application/json",
    }
    body = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    # Bypass system/environment HTTP proxies for local loopback broker calls.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read()
            return resp.status, json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        exc.close()
        try:
            parsed = json.loads(raw.decode("utf-8", errors="replace"))
            if isinstance(parsed, dict):
                return exc.code, parsed
        except json.JSONDecodeError:
            pass
        return exc.code, {"ok": False, "error": f"HTTP {exc.code}: {raw.decode('utf-8', errors='replace').strip()}"}
    except urllib.error.URLError as exc:
        raise RuntimeError(f"cannot reach arena broker at {window['broker_url']}: {exc.reason}") from exc


def _print_json(data):
    print(json.dumps(data, ensure_ascii=False, indent=2))


def _cmd_status(args, window: dict) -> int:
    code, data = _request(window, "GET", "/status", timeout=30)
    if args.json:
        _print_json(data)
        return 0 if code < 400 and data.get("ok") else 1
    if code >= 400 or not data.get("ok"):
        print(f"STATUS FAILED: {data.get('error', f'HTTP {code}')}", file=sys.stderr)
        return 1
    seats = data.get("seats_count", window.get("seats_count", "?"))
    bracket = data.get("bracket", window.get("bracket", 5))
    print(
        f"Player: {data.get('player')} | Round: {data.get('round')} ({data.get('state')}) | "
        f"Format: {seats}-seat Commander (Bracket {bracket})"
    )
    if data.get("extra_banned"):
        print(f"Season extra banned: {', '.join(data['extra_banned'])}")
    print(f"Remaining: {data.get('remaining_seconds')}s (deadline_unix={data.get('deadline_unix')})")
    if data.get("sha256"):
        print(f"Latest accepted entry: sha256={data['sha256']} (received_unix={data.get('received_unix')})")
    else:
        print("Latest accepted entry: none yet")
    return 0


def _cmd_check(args, window: dict) -> int:
    payload = _collect_package(args.workspace)
    code, data = _request(window, "POST", "/check", payload, timeout=30)
    if args.json:
        _print_json(data)
        return 0 if code < 400 and data.get("ok") else 1
    if code >= 400 or not data.get("ok"):
        print(f"CHECK FAILED: {data.get('error', f'HTTP {code}')}", file=sys.stderr)
        return 1
    leaders = ", ".join(data.get("commanders", []))
    print("OK: deck and bot passed legality, package, and syntax checks")
    if leaders:
        print(f"Commanders: {leaders} | Cards: {data.get('cards', 100)} | Bot files: {data.get('files')} ({data.get('bytes')} bytes)")
    if data.get("sha256"):
        print(f"Package sha256: {data['sha256']}")
    return 0


def _cmd_submit(args, window: dict) -> int:
    payload = _collect_package(args.workspace)
    code, data = _request(window, "POST", "/submit", payload, timeout=60)
    if args.json:
        _print_json(data)
        return 0 if code < 400 and data.get("ok") else 1
    if code >= 400 or not data.get("ok"):
        print(f"SUBMIT FAILED: {data.get('error', f'HTTP {code}')}", file=sys.stderr)
        return 1
    print(f"SUBMITTED: player={data.get('player')} round={data.get('round')}")
    print(f"sha256={data.get('sha256')}")
    print(f"received_unix={data.get('received_unix')}")
    return 0


def _resolve_workspace_opponent(workspace: Path, raw_path: Path) -> Path:
    if _is_link(workspace):
        raise ValueError("workspace cannot be a symlink or junction")
    ws_root = workspace.resolve()
    candidate = raw_path if raw_path.is_absolute() else (workspace / raw_path)
    # Check every path component inside workspace for symlinks/junctions before resolving.
    if _is_link(candidate):
        raise ValueError(f"opponent directory cannot be a symlink or junction: {raw_path}")
    resolved = candidate.resolve()
    if not resolved.is_relative_to(ws_root):
        raise ValueError(f"opponent directory must reside inside your workspace: {raw_path}")
    rel = resolved.relative_to(ws_root)
    cur = ws_root
    for part in rel.parts:
        cur = cur / part
        if _is_link(cur):
            raise ValueError(f"opponent path traverses a symlink or junction: {raw_path}")
    if not resolved.is_dir():
        raise ValueError(f"opponent directory not found: {raw_path}")
    return resolved


def _cmd_practice(args, window: dict) -> int:
    payload = _collect_package(args.workspace)
    payload["seed"] = args.seed
    payload["seat"] = args.seat
    if args.opponents:
        seats_limit = window.get("seats_count")
        if isinstance(seats_limit, int) and seats_limit >= 2 and len(args.opponents) > seats_limit - 1:
            raise ValueError(f"expected at most {seats_limit - 1} --opponents for {seats_limit}-seat format")
        opp_pkgs = []
        for opp_raw in args.opponents:
            opp_dir = _resolve_workspace_opponent(args.workspace, opp_raw)
            opp_pkgs.append(_collect_package(opp_dir))
        payload["opponents"] = opp_pkgs
    code, data = _request(window, "POST", "/practice", payload, timeout=240)
    if code >= 400 or not data.get("ok"):
        if args.json:
            _print_json(data)
        else:
            print(f"PRACTICE FAILED: {data.get('error', f'HTTP {code}')}", file=sys.stderr)
        return 1

    if args.save is not None:
        save_path = args.save if args.save.is_absolute() else (args.workspace / args.save)
        save_path.parent.mkdir(parents=True, exist_ok=True)
        save_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if args.json:
        _print_json(data)
        return 0

    seats = data.get("seats_count", window.get("seats_count", "?"))
    print(
        f"Practice finished: winner={data.get('winner')} | turn={data.get('turn')} | "
        f"steps={data.get('steps')} | seat={data.get('seat')} ({seats}-seat) | seed={data.get('seed')}"
    )
    diag = data.get("diagnostics")
    if isinstance(diag, dict):
        cand_actions = diag.get("candidate_actions")
        if isinstance(cand_actions, dict) and cand_actions:
            cand_summary = ", ".join(f"{k}={v}" for k, v in sorted(cand_actions.items()))
            print(f"Candidate actions (your seat only): {cand_summary}")

    actions = data.get("actions")
    if isinstance(actions, dict) and actions:
        summary = ", ".join(f"{k}={v}" for k, v in sorted(actions.items()))
        print(f"Table actions (all seats): {summary}")

    if isinstance(diag, dict):
        print(f"Candidate forfeited: {bool(diag.get('forfeited'))}")
        fault = diag.get("fault")
        if isinstance(fault, dict):
            print("--- FAULT DIAGNOSTICS ---")
            print(f"Fault: {fault.get('fault')} (turn={fault.get('turn')}, step={fault.get('step')})")
            if fault.get("engine_error"):
                print(f"Engine error: {fault['engine_error']}")
            if fault.get("attempted_action") is not None:
                print(f"Attempted action: {json.dumps(fault['attempted_action'], ensure_ascii=False)}")
            if fault.get("attempted_raw") is not None:
                print(f"Attempted raw: {fault['attempted_raw']}")
            if fault.get("prompt") is not None:
                print(f"Prompt summary: {json.dumps(fault['prompt'], ensure_ascii=False)}")
        elif fault:
            print(f"Fault: {fault}")

        stderr_text = diag.get("stderr")
        if stderr_text:
            print("--- BOT STDERR ---")
            print(stderr_text.rstrip())
            print("--- END BOT STDERR ---")

    log = data.get("public_log") or []
    if log:
        print(f"--- PUBLIC LOG ({len(log)} lines) ---")
        if len(log) <= 50:
            for line in log:
                print(line)
        else:
            for line in log[:10]:
                print(line)
            print(f"... ({len(log) - 40} lines omitted; pass --save <file> to inspect full log) ...")
            for line in log[-30:]:
                print(line)

    if args.save is not None:
        print(f"Saved full practice output to {args.save}")
    return 0


def main(argv=None) -> int:
    _configure_stdio()
    parser = argparse.ArgumentParser(
        prog="arena_cli.py",
        description="CricketArena contestant CLI (talks to the local development broker in window.json).",
    )
    parser.add_argument("--workspace", type=Path, default=Path("."), help="Contestant workspace directory (default: .)")
    sub = parser.add_subparsers(dest="command", required=True)

    p_status = sub.add_parser("status", help="Show round state, remaining time, and latest accepted submission")
    p_status.add_argument("--json", action="store_true", help="Print raw JSON response")

    p_check = sub.add_parser("check", help="Validate deck legality, bot package limits, and Python syntax")
    p_check.add_argument("--json", action="store_true", help="Print raw JSON response")

    p_practice = sub.add_parser("practice", help="Run an isolated practice game and return diagnostics")
    p_practice.add_argument("--seed", type=int, default=42, help="Deterministic game seed (default: 42)")
    p_practice.add_argument("--seat", type=int, default=0, help="Candidate seat index (default: 0)")
    p_practice.add_argument(
        "--opponents",
        nargs="+",
        type=Path,
        default=None,
        help="Optional 1..(seats-1) workspace subdirectories (each containing deck.json and bot/) to spar against",
    )
    p_practice.add_argument("--save", type=Path, default=None, help="Save full JSON practice result to file")
    p_practice.add_argument("--json", action="store_true", help="Print raw JSON response")

    p_submit = sub.add_parser("submit", help="Submit deck.json and bot/ for the current round")
    p_submit.add_argument("--json", action="store_true", help="Print raw JSON response")

    args = parser.parse_args(argv)
    try:
        window = _load_window(args.workspace)
        handlers = {
            "status": _cmd_status,
            "check": _cmd_check,
            "practice": _cmd_practice,
            "submit": _cmd_submit,
        }
        return handlers[args.command](args, window)
    except (ValueError, RuntimeError, OSError) as exc:
        if getattr(args, "json", False):
            _print_json({"ok": False, "error": str(exc)})
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
