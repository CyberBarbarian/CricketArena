"""DeepSeek API 1v1 Mirror Coding-Bench Runner for CricketArena YGO (MyCard).

Runs a 2-seat mirror experiment (`deepseek-a` vs `deepseek-b`) where each seat
operates inside a strictly jailed workspace with 7 structured tools to explore
the MyCard database, build a `!2026.10`-legal YDK deck, write a Python 3.12
stdlib Bot, practice against baseline bots in the WSL2 Linux sandbox, submit
frozen entries, compete in seat-swapped 1v1 matches, and iterate in Round 2+
from sanitized `review.json` public match logs.

Pure Python 3.12+ standard library (`urllib.request`, `sqlite3`, `subprocess`).
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import http.client
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
elif sys.path[0] != str(HERE):
    sys.path.remove(str(HERE))
    sys.path.insert(0, str(HERE))

import arena as ygo_arena
import cards_tool

DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-chat"
DEFAULT_SEATS = ("deepseek-a", "deepseek-b")
USER_AGENT = "CricketArena-YGO-Mirror/1.0 (Python-urllib)"
RETRYABLE_HTTP_CODES = {429, 500, 502, 503, 504}
MAX_WORKSPACE_FILES = 64
MAX_WRITE_BYTES = 512 * 1024
MAX_READ_CHARS = 40_000
MAX_TOOL_RESULT_CHARS = 18_000
MAX_BOT_TOTAL_BYTES = 4 * 1024 * 1024

PROTECTED_TOP_NAMES = {
    "TASK.md",
    "review.json",
    "legality.py",
    "cards_tool.py",
    "rules",
}
PROTECTED_TOP_NAMES_LOWER = {name.casefold() for name in PROTECTED_TOP_NAMES}
WINDOWS_RESERVED_STEMS = {
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}

_JUDGE_SUPPORTS_MAX_STEPS: bool | None = None


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        if key:
            values[key] = val
    return values


def load_api_config(
    *,
    cli_base_url: str | None = None,
    cli_model: str | None = None,
    dry_run: bool = False,
) -> dict[str, str]:
    """Load API key, base URL, and model from CLI / env / .cache/deepseek.env / .env.

    Never prints or logs the API key.
    """
    cache_env = _parse_env_file(ROOT / ".cache/deepseek.env")
    root_env = _parse_env_file(ROOT / ".env")

    def lookup(*keys: str, default: str = "") -> str:
        for source in (os.environ, cache_env, root_env):
            for k in keys:
                val = source.get(k, "").strip()
                if val:
                    return val
        return default

    api_key = lookup("DEEPSEEK_API_KEY", "OPENAI_API_KEY")
    raw_base_url = (cli_base_url or "").strip() or lookup(
        "DEEPSEEK_BASE_URL", "OPENAI_BASE_URL", default=DEFAULT_BASE_URL
    )
    model = (cli_model or "").strip() or lookup(
        "DEEPSEEK_MODEL", "OPENAI_MODEL", default=DEFAULT_MODEL
    )
    endpoint = normalize_chat_completions_url(raw_base_url)

    if not dry_run and not api_key:
        raise SystemExit(
            "Missing DeepSeek API key. Set DEEPSEEK_API_KEY (or OPENAI_API_KEY) "
            "in the environment or in .cache/deepseek.env (or pass --dry-run)."
        )
    return {
        "api_key": api_key,
        "base_url": raw_base_url,
        "endpoint": endpoint,
        "endpoint_safe": safe_endpoint_label(endpoint),
        "model": model,
    }


def normalize_chat_completions_url(base_url: str) -> str:
    """Normalize base URL whether it ends with /, /v1, or full /v1/chat/completions."""
    url = (base_url or DEFAULT_BASE_URL).strip().rstrip("/")
    if not url:
        url = DEFAULT_BASE_URL
    low = url.casefold()
    if low.endswith("/chat/completions"):
        return url
    if low.endswith("/v1"):
        return url + "/chat/completions"
    return url + "/v1/chat/completions"


def safe_endpoint_label(url: str) -> str:
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    port = f":{parsed.port}" if parsed.port else ""
    return f"{parsed.scheme}://{host}{port}{parsed.path}"


def redact_secret(text: str, secret: str) -> str:
    if not secret:
        return text
    return text.replace(secret, "[REDACTED]")


def call_chat_completions(
    *,
    endpoint: str,
    api_key: str,
    model: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    max_tokens: int = 4096,
    timeout: int = 120,
    max_retries: int = 4,
) -> dict[str, Any]:
    """Call an OpenAI-compatible chat completions endpoint with bounded retries."""
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
    }
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Authorization": f"Bearer {api_key}",
        "User-Agent": USER_AGENT,
    }

    last_error = "unknown error"
    for attempt in range(max_retries + 1):
        req = Request(endpoint, data=body, headers=headers, method="POST")
        try:
            with urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
            data = json.loads(raw)
            if not isinstance(data, dict) or not data.get("choices"):
                raise RuntimeError(f"Unexpected API response shape: {raw[:400]}")
            return data
        except HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace")[:500]
            except Exception:
                pass
            err_body = redact_secret(err_body, api_key)
            last_error = f"HTTP {exc.code}: {err_body}"
            if exc.code in RETRYABLE_HTTP_CODES and attempt < max_retries:
                retry_after = exc.headers.get("Retry-After") if exc.headers else None
                delay = min(30.0, float(2 ** (attempt + 1)))
                if retry_after:
                    try:
                        delay = min(30.0, max(1.0, float(retry_after)))
                    except ValueError:
                        pass
                time.sleep(delay)
                continue
            raise RuntimeError(f"Chat API failed ({last_error})") from None
        except (URLError, TimeoutError, http.client.HTTPException, OSError, json.JSONDecodeError) as exc:
            last_error = redact_secret(f"{type(exc).__name__}: {exc}", api_key)
            if attempt < max_retries:
                time.sleep(min(20.0, float(2 ** (attempt + 1))))
                continue
            raise RuntimeError(f"Chat API network/parse failed ({last_error})") from None
    raise RuntimeError(f"Chat API exhausted retries ({last_error})")


def _judge_supports_max_steps() -> bool:
    global _JUDGE_SUPPORTS_MAX_STEPS
    if _JUDGE_SUPPORTS_MAX_STEPS is not None:
        return _JUDGE_SUPPORTS_MAX_STEPS
    judge_py = HERE / "judge.py"
    if not judge_py.is_file():
        _JUDGE_SUPPORTS_MAX_STEPS = False
        return False
    try:
        text = judge_py.read_text(encoding="utf-8", errors="replace")
        _JUDGE_SUPPORTS_MAX_STEPS = "--max-steps" in text
    except OSError:
        _JUDGE_SUPPORTS_MAX_STEPS = False
    return _JUDGE_SUPPORTS_MAX_STEPS


def _run_judge_duel(
    *,
    deck1: Path,
    bot1: Path,
    deck2: Path,
    bot2: Path,
    out_dir: Path,
    seed: int,
    sandbox: bool = True,
    no_banlist: bool = False,
    max_steps: int | None = None,
    diagnostic_seat: int | None = None,
    names: tuple[str, str] | None = None,
    timeout: int = 210,
) -> dict[str, Any]:
    """Execute a duel via ygo/runtime.py duel in WSL2 and return parsed result + paths."""
    if out_dir.exists():
        raise RuntimeError(f"Duel output directory already exists: {out_dir}")
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    mode_flag = "--sandbox" if sandbox else "--trusted-local"
    judge_args = [
        "--deck1", ygo_arena.to_linux_path(deck1),
        "--deck2", ygo_arena.to_linux_path(deck2),
        "--bot1", ygo_arena.to_linux_path(bot1),
        "--bot2", ygo_arena.to_linux_path(bot2),
        "--seed", str(seed),
        "--out", ygo_arena.to_linux_path(out_dir),
        mode_flag,
    ]
    if no_banlist:
        judge_args.append("--no-banlist")
    if diagnostic_seat in (1, 2):
        judge_args += ["--diagnostic-seat", str(diagnostic_seat)]
    if names is not None:
        judge_args += ["--name1", str(names[0]), "--name2", str(names[1])]
    if max_steps is not None and _judge_supports_max_steps():
        judge_args += ["--max-steps", str(max_steps)]

    cmd = ygo_arena.wsl_runtime_cmd("duel", *judge_args)
    t0 = time.monotonic()
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        elapsed = round(time.monotonic() - t0, 2)
        returncode = proc.returncode
        stderr_tail = (proc.stderr or "")[-1000:]
        stdout_tail = (proc.stdout or "")[-1000:]
    except subprocess.TimeoutExpired:
        return {
            "returncode": -1,
            "elapsed_s": round(time.monotonic() - t0, 2),
            "result": {
                "status": "error",
                "winner": None,
                "win_reason": "runner_timeout",
                "error": f"Judge process timed out after {timeout}s",
            },
            "public_log": None,
            "replay_path": None,
            "out_dir": str(out_dir),
        }

    result_path = out_dir / "result.json"
    public_log_path = out_dir / "public_log.json"
    replay_path = out_dir / "replay.yrp"
    if not replay_path.is_file() and (out_dir / "replay.yrp2").is_file():
        replay_path = out_dir / "replay.yrp2"

    if result_path.is_file():
        result = json.loads(result_path.read_text(encoding="utf-8", errors="replace"))
    else:
        result = {
            "status": "error",
            "winner": None,
            "win_reason": "missing_result",
            "error": (stderr_tail or stdout_tail or f"judge exited {returncode}").strip(),
        }

    public_log = None
    if public_log_path.is_file():
        try:
            public_log = json.loads(public_log_path.read_text(encoding="utf-8", errors="replace"))
        except json.JSONDecodeError:
            public_log = None

    return {
        "returncode": returncode,
        "elapsed_s": elapsed,
        "result": result,
        "public_log": public_log,
        "replay_path": str(replay_path) if replay_path.is_file() else None,
        "out_dir": str(out_dir),
    }


def _verify_replay(yrp2_path: Path, *, allow_incomplete: bool = False) -> dict[str, Any]:
    extra = ["--allow-incomplete"] if allow_incomplete else []
    cmd = ygo_arena.wsl_runtime_cmd("replay", ygo_arena.to_linux_path(yrp2_path), *extra, "--json")
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=90,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            data = json.loads(proc.stdout)
            return {"ok": True, **data}
        return {"ok": False, "error": (proc.stderr or proc.stdout).strip()[:400]}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _validate_deck_via_legality(deck_path: Path, cat: cards_tool.CardCatalog) -> dict[str, Any]:
    leg = ygo_arena._import_legality()
    if leg is None:
        raise RuntimeError("Missing ygo/legality.py")
    info = ygo_arena._validate_deck_compat(deck_path, cat, enforce_banlist=True)
    main_bd = {"monster": 0, "spell": 0, "trap": 0}
    for code in info["main"]:
        card = cat.cards.get(code)
        if not card:
            continue
        ct = card["type"]
        if ct & cards_tool.TYPE_MONSTER:
            main_bd["monster"] += 1
        elif ct & cards_tool.TYPE_SPELL:
            main_bd["spell"] += 1
        elif ct & cards_tool.TYPE_TRAP:
            main_bd["trap"] += 1

    def _summarize(ids: list[int]) -> list[dict[str, Any]]:
        out = []
        for code, qty in sorted(Counter(ids).items(), key=lambda kv: (-kv[1], kv[0])):
            card = cat.cards.get(code)
            out.append({
                "code": code,
                "name": card["name"] if card else f"<Unknown {code}>",
                "qty": qty,
            })
        return out

    return {
        "valid": info["valid"],
        "banlist": info["banlist"],
        "main_count": len(info["main"]),
        "extra_count": len(info["extra"]),
        "side_count": len(info["side"]),
        "breakdown": main_bd,
        "errors": info["errors"],
        "main": _summarize(info["main"]),
        "extra": _summarize(info["extra"]),
    }


def _compute_deck_diff(
    prev_deck: dict[str, list[dict[str, Any]]] | None,
    curr_deck: dict[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    if prev_deck is None:
        return {"changed": False, "first_round": True}

    def _diff_zone(prev_items: list[dict[str, Any]], curr_items: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
        pm = {item["code"]: (item["qty"], item["name"]) for item in prev_items}
        cm = {item["code"]: (item["qty"], item["name"]) for item in curr_items}
        added, removed = [], []
        for code in sorted(set(pm) | set(cm)):
            pq = pm.get(code, (0, ""))[0]
            cq = cm.get(code, (0, ""))[0]
            name = cm.get(code, pm.get(code, (0, "")))[1]
            if cq > pq:
                added.append({"code": code, "name": name, "delta": cq - pq, "from": pq, "to": cq})
            elif cq < pq:
                removed.append({"code": code, "name": name, "delta": pq - cq, "from": pq, "to": cq})
        return {"added": added, "removed": removed}

    md = _diff_zone(prev_deck.get("main", []), curr_deck.get("main", []))
    ed = _diff_zone(prev_deck.get("extra", []), curr_deck.get("extra", []))
    changed = bool(md["added"] or md["removed"] or ed["added"] or ed["removed"])
    return {"changed": changed, "main": md, "extra": ed}


def _hash_submission_dir(sub_dir: Path) -> dict[str, str]:
    def _hash_files(paths: list[Path]) -> str:
        h = hashlib.sha256()
        for p in sorted(paths):
            rel = p.relative_to(sub_dir).as_posix()
            h.update(rel.encode("utf-8") + b"\0")
            h.update(p.read_bytes() + b"\0")
        return h.hexdigest()

    deck_p = [sub_dir / "deck.ydk"] if (sub_dir / "deck.ydk").is_file() else []
    bot_ps = [
        p
        for p in (sub_dir / "bot").rglob("*")
        if p.is_file() and "__pycache__" not in p.parts and not p.name.endswith(".pyc")
    ]
    return {
        "deck_sha256": _hash_files(deck_p),
        "bot_sha256": _hash_files(bot_ps),
        "bundle_sha256": _hash_files(deck_p + bot_ps),
    }


def _extract_public_events(public_log: dict[str, Any] | None, *, max_events: int = 35) -> list[Any]:
    if not isinstance(public_log, dict):
        return []
    events = public_log.get("events") or public_log.get("public_events") or public_log.get("timeline") or []
    if not isinstance(events, list):
        return []
    if len(events) <= max_events:
        return events
    head_n = max_events // 3
    tail_n = max_events - head_n
    return [*events[:head_n], {"note": f"... {len(events) - max_events} intermediate events omitted ..."}, *events[-tail_n:]]


class SeatWorkspace:
    """Strictly jailed per-seat workspace with path-traversal confinement."""

    def __init__(self, seat: str, root: Path) -> None:
        self.seat = seat
        self.root = root.resolve()

    def provision(
        self,
        *,
        round_num: int,
        review_payload: dict[str, Any] | None,
        banlist_name: str,
    ) -> None:
        first_time = not self.root.exists()
        self.root.mkdir(parents=True, exist_ok=True)

        starter_dir = HERE / "starter"
        if first_time:
            if not (starter_dir / "deck.ydk").is_file() or not (starter_dir / "bot/main.py").is_file():
                raise RuntimeError(f"Starter template missing under {starter_dir}")
            shutil.copyfile(starter_dir / "deck.ydk", self.root / "deck.ydk")
            if (starter_dir / "README.md").is_file():
                shutil.copyfile(starter_dir / "README.md", self.root / "README.md")
            shutil.copytree(
                starter_dir / "bot",
                self.root / "bot",
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )

        # Refresh organizer-provided read-only tools and rules each round
        rules_dir = self.root / "rules"
        rules_dir.mkdir(exist_ok=True)
        for src, dst_name in (
            (ROOT / ".cache/mycard/cards.cdb", "cards.cdb"),
            (ROOT / ".cache/mycard/lflist.conf", "lflist.conf"),
            (ROOT / ".cache/mycard/client/strings.conf", "strings.conf"),
        ):
            if src.is_file():
                dst = rules_dir / dst_name
                if not dst.is_file() or dst.stat().st_size != src.stat().st_size:
                    shutil.copyfile(src, dst)

        for mod_name in ("legality.py", "cards_tool.py"):
            src = HERE / mod_name
            if src.is_file():
                shutil.copyfile(src, self.root / mod_name)

        if review_payload is not None:
            (self.root / "review.json").write_text(
                json.dumps(review_payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

        round_note = (
            "This is Round 1. Do NOT merely submit the unchanged starter deck and bot!\n"
            "1. Read `README.md`, `deck.ydk`, `bot/sdk.py`, and `bot/main.py`.\n"
            "2. Use `search_cards` and `inspect_card` (with `include_lua=True` when checking exact conditions or `description=(code<<4)+idx` IDs) "
            "to design and customize your own `!2026.10`-legal 40–60 card Main + 0–15 card Extra deck in `deck.ydk`.\n"
            "3. Upgrade `bot/main.py` so your Bot plays your customized cards smartly (combo order, negate/chain timing, target selection via `select_hint` and `current_chain`, battle math).\n"
            "4. Call `validate_my_deck()` and run `practice_duel` (test both `starter` and `battle` or going first/second) to verify zero faults and strong win rate before calling `submit_entry`."
            if round_num == 1
            else (
                f"This is Round {round_num}. Read `review.json` and your previous `NOTES.md` first!\n"
                "1. Analyze Round 1 standings, your opponent's exact `public_decks` cardlist, and the `public_events` from both games.\n"
                "2. Make concrete adaptations to BOTH `deck.ydk` (e.g. tech counters, handtraps, consistency upgrades legal under `!2026.10`) "
                "AND `bot/main.py` (fixing tactical weaknesses or adding specific counter-play against your opponent's key cards).\n"
                "3. Call `validate_my_deck()`, verify with `practice_duel`, and call `submit_entry(notes=...)`."
            )
        )
        task_md = f"""# CricketArena YGO Mirror 1v1 · Round {round_num} · {self.seat}

You are competing in a 1v1 Yu-Gi-Oh! (MyCard OCG `{banlist_name}`) Coding-Bench match.
Your goal is to build the strongest **legal deck (`deck.ydk`)** and **Python 3.12 stdlib Bot (`bot/main.py`)** to maximize match wins.

## Rules & Constraints
1. **Deck Legality (`{banlist_name}`)**:
   - Main Deck: 40–60 cards (no Extra Deck monsters, no Tokens).
   - Extra Deck: 0–15 cards (Fusion / Synchro / Xyz / Link only).
   - Max 3 copies per card (grouped by `rule_code`/`alias`), respecting `{banlist_name}` Forbidden (0), Limited (1), and Semi-Limited (2) limits.
   - Always call `validate_my_deck()` after editing `deck.ydk`.
2. **Bot Runtime (Linux Sandbox)**:
   - Read `README.md` and `bot/sdk.py` + `bot/main.py` to understand the exact JSONL prompt/action protocol.
   - Python 3.12 standard library ONLY. No network access, read-only `/bot` filesystem at match time.
   - Any crash, timeout (10s/step), malformed JSON, or illegal engine response causes an **immediate forfeit**!
   - Guard optional prompt actions: for `select_unselect_card`, return `sdk.finish()` ONLY if `p.prompt.get("finishable")` is True, and `sdk.cancel()` ONLY if `p.prompt.get("cancelable")` is True (otherwise fall back to `p.default_reply()`).
   - Use `inspect_card(code, include_lua=True)` to see exact `str1..str16` `description = (code << 4) + idx` IDs and Lua conditions!
   - Prefer `edit_workspace_file` for targeted patches to existing files (and feel free to split large bots across modules like `bot/strategy.py` + `bot/main.py`) so you never waste turns rewriting entire files!
3. **Workspace Confinement**:
   - You may ONLY read and write files inside this workspace (`deck.ydk`, `bot/**`, `NOTES.md`).
   - Do not modify `TASK.md`, `review.json`, `legality.py`, `cards_tool.py`, or `rules/`.
4. **Testing & Submission**:
   - Call `practice_duel(opponent="starter"|"battle"|"self", going_first=True|False, seed=...)` to test your deck and bot inside the real sandboxed MyCard engine and inspect any faults or key events.
   - When ready, call `submit_entry(notes="...")` to run the final legality + syntax + smoke check and freeze your Round {round_num} submission!

## Round {round_num} Guidance
{round_note}
"""
        (self.root / "TASK.md").write_text(task_md, encoding="utf-8")

    def resolve_safe_path(self, rel_path: str, *, for_write: bool = False) -> Path:
        if not isinstance(rel_path, str) or not rel_path.strip():
            raise ValueError("rel_path must be a non-empty relative path")
        if "\x00" in rel_path:
            raise ValueError("NUL byte not allowed in path")
        raw = rel_path.strip().replace("\\", "/")
        if raw.startswith("/") or ":" in raw:
            raise ValueError(f"Absolute, drive-prefixed, or ADS (':') path denied: {rel_path!r}")
        p = Path(raw)
        if p.is_absolute() or p.drive:
            raise ValueError(f"Absolute path denied: {rel_path!r}")
        for part in p.parts:
            if part == "..":
                raise ValueError(f"Path traversal ('..') denied: {rel_path!r}")
            if part not in ("", "."):
                if part.endswith((".", " ")) or part.startswith(" "):
                    raise ValueError(f"Trailing dot/space segment denied: {rel_path!r}")
                stem = part.split(".", 1)[0].casefold()
                if stem in WINDOWS_RESERVED_STEMS:
                    raise ValueError(f"Reserved Windows device name denied: {rel_path!r}")

        # Walk existing components to block any symlink escape
        cur = self.root
        for part in p.parts:
            if part in ("", "."):
                continue
            cur = cur / part
            if cur.is_symlink():
                raise ValueError(f"Symlink access denied: {rel_path!r}")

        resolved = (self.root / p).resolve()
        if not resolved.is_relative_to(self.root):
            raise ValueError(f"Path escapes workspace root: {rel_path!r}")

        if for_write:
            rel_parts = resolved.relative_to(self.root).parts
            if not rel_parts:
                raise ValueError("Cannot overwrite workspace root directory")
            top_norm = rel_parts[0].rstrip(" .").casefold()
            if top_norm in PROTECTED_TOP_NAMES_LOWER or top_norm.startswith("receipt-round-"):
                raise ValueError(f"Protected read-only workspace file cannot be overwritten: {rel_path!r}")
        return resolved

    def read_file(self, rel_path: str) -> dict[str, Any]:
        target = self.resolve_safe_path(rel_path, for_write=False)
        if not target.exists():
            return {"ok": False, "error": f"File not found: {rel_path}"}
        if target.is_dir():
            entries = sorted(
                (p.relative_to(self.root).as_posix() + ("/" if p.is_dir() else ""))
                for p in target.iterdir()
                if p.name != "__pycache__"
            )
            return {"ok": True, "kind": "directory", "path": rel_path, "entries": entries}
        if target.suffix.lower() in (".cdb", ".so", ".yrp", ".yrp2", ".pyc", ".zip"):
            return {"ok": False, "error": f"Binary file ({target.name}); use search_cards / inspect_card instead."}
        raw = target.read_bytes()
        if b"\x00" in raw[:4096]:
            return {"ok": False, "error": f"Binary file ({target.name}) cannot be read as UTF-8 text."}
        text = raw.decode("utf-8", errors="replace")
        truncated = len(text) > MAX_READ_CHARS
        if truncated:
            text = text[:MAX_READ_CHARS] + f"\n... [truncated at {MAX_READ_CHARS} chars; total {len(raw)} bytes]"
        return {
            "ok": True,
            "kind": "file",
            "path": target.relative_to(self.root).as_posix(),
            "bytes": len(raw),
            "truncated": truncated,
            "content": text,
        }

    def write_file(self, rel_path: str, content: str) -> dict[str, Any]:
        if not isinstance(content, str):
            raise ValueError("content must be a string")
        data = content.encode("utf-8")
        if len(data) > MAX_WRITE_BYTES:
            raise ValueError(f"File exceeds {MAX_WRITE_BYTES} bytes limit")
        target = self.resolve_safe_path(rel_path, for_write=True)
        existing_files = [p for p in self.root.rglob("*") if p.is_file() and "__pycache__" not in p.parts]
        if not target.exists() and len(existing_files) >= MAX_WORKSPACE_FILES:
            raise ValueError(f"Workspace file limit ({MAX_WORKSPACE_FILES}) reached")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return {
            "ok": True,
            "path": target.relative_to(self.root).as_posix(),
            "bytes": len(data),
        }

    def edit_file(
        self,
        rel_path: str,
        target_text: str,
        replacement: str,
        *,
        replace_all: bool = False,
    ) -> dict[str, Any]:
        if not isinstance(target_text, str) or not target_text:
            raise ValueError("target must be a non-empty string")
        if not isinstance(replacement, str):
            raise ValueError("replacement must be a string")
        path = self.resolve_safe_path(rel_path, for_write=True)
        if not path.is_file():
            return {"ok": False, "error": f"File not found for edit: {rel_path}"}
        original = path.read_text(encoding="utf-8", errors="replace")
        count = original.count(target_text)
        if count == 0:
            return {"ok": False, "error": f"Target snippet not found in {rel_path}. Read the file and pass exact surrounding lines."}
        if count > 1 and not replace_all:
            return {
                "ok": False,
                "error": f"Target snippet matched {count} times in {rel_path}; include more surrounding context or set replace_all=true.",
            }
        updated = original.replace(target_text, replacement) if replace_all else original.replace(target_text, replacement, 1)
        data = updated.encode("utf-8")
        if len(data) > MAX_WRITE_BYTES:
            raise ValueError(f"Edited file exceeds {MAX_WRITE_BYTES} bytes limit")
        path.write_bytes(data)
        return {
            "ok": True,
            "path": path.relative_to(self.root).as_posix(),
            "replacements": count if replace_all else 1,
            "bytes": len(data),
        }

    def compile_check_bot(self) -> tuple[bool, list[str]]:
        bot_dir = self.root / "bot"
        main_py = bot_dir / "main.py"
        if not main_py.is_file():
            return (False, ["Missing bot/main.py"])
        errors: list[str] = []
        total_bytes = 0
        py_count = 0
        for p in sorted(bot_dir.rglob("*")):
            if "__pycache__" in p.parts or p.name.endswith(".pyc"):
                continue
            if p.is_symlink():
                errors.append(f"Symlink not allowed in bot/: {p.relative_to(self.root).as_posix()}")
                continue
            if p.is_file():
                total_bytes += p.stat().st_size
                if p.suffix == ".py":
                    py_count += 1
                    try:
                        src = p.read_text(encoding="utf-8")
                        compile(src, str(p.relative_to(self.root).as_posix()), "exec")
                    except (SyntaxError, UnicodeDecodeError, OSError) as exc:
                        errors.append(f"Syntax/compile error in {p.relative_to(self.root).as_posix()}: {exc}")
        if total_bytes > MAX_BOT_TOTAL_BYTES:
            errors.append(f"bot/ total size {total_bytes} exceeds limit {MAX_BOT_TOTAL_BYTES}")
        if py_count == 0:
            errors.append("No Python files found in bot/")
        return (not errors, errors)

    def freeze_snapshot(self, dest_dir: Path) -> dict[str, Any]:
        if dest_dir.exists():
            shutil.rmtree(dest_dir)
        dest_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self.root / "deck.ydk", dest_dir / "deck.ydk")
        shutil.copytree(
            self.root / "bot",
            dest_dir / "bot",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        notes_p = self.root / "NOTES.md"
        if notes_p.is_file():
            shutil.copyfile(notes_p, dest_dir / "NOTES.md")
        return _hash_submission_dir(dest_dir)


TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "search_cards",
            "description": (
                "Search the MyCard YGOPro Chinese card database (!2026.10 banlist). "
                "Returns card IDs, names, banlist limits, stats, setcodes, and effect texts."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Card ID, Chinese name substring, or effect keyword"},
                    "card_type": {"type": "string", "description": "Type filter e.g. monster, spell, trap, link, synchro, xyz, fusion, ritual, quickplay, counter, field, continuous, extra, main"},
                    "race": {"type": "string", "description": "Monster race e.g. dragon, cyberse, warrior, spellcaster, fiend, machine, 龙, 电子界"},
                    "attribute": {"type": "string", "description": "Monster attribute e.g. light, dark, earth, water, fire, wind, 光, 暗"},
                    "level": {"type": "integer", "description": "Monster Level / Rank / Link rating"},
                    "setcode": {"type": "string", "description": "Archetype hex setcode (e.g. 0xdd, 0x1bf) or Chinese name (e.g. 青眼, 码丽丝, 巳剑)"},
                    "atk_min": {"type": "integer", "description": "Minimum ATK"},
                    "atk_max": {"type": "integer", "description": "Maximum ATK"},
                    "legal_only": {"type": "boolean", "description": "Exclude tokens and forbidden cards (default true)"},
                    "limit": {"type": "integer", "description": "Max results to return (1-25, default 10; use inspect_card for full text/Lua)"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "inspect_card",
            "description": (
                "Inspect complete metadata for one card by ID or Chinese name: rule_code/alias, "
                "!2026.10 banlist limit, full effect text, all str1..str16 description IDs "
                "(description = (code << 4) + idx), and optionally the Lua script."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "code_or_name": {"type": "string", "description": "Card numeric code or Chinese name"},
                    "include_lua": {"type": "boolean", "description": "If true, include script/c<code>.lua source"},
                },
                "required": ["code_or_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_workspace_file",
            "description": "Read a UTF-8 file (or list a directory) inside your own workspace (e.g. TASK.md, README.md, deck.ydk, bot/main.py, bot/sdk.py, review.json, NOTES.md).",
            "parameters": {
                "type": "object",
                "properties": {
                    "rel_path": {"type": "string", "description": "Relative path inside your workspace"},
                },
                "required": ["rel_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_workspace_file",
            "description": "Write full UTF-8 text to a file inside your workspace (e.g. deck.ydk, bot/main.py, bot/strategy.py, NOTES.md). For small changes to an existing file, prefer edit_workspace_file.",
            "parameters": {
                "type": "object",
                "properties": {
                    "rel_path": {"type": "string", "description": "Relative path inside your workspace"},
                    "content": {"type": "string", "description": "Full UTF-8 file content"},
                },
                "required": ["rel_path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_workspace_file",
            "description": "Surgically replace an exact substring in an existing writable file inside your workspace (e.g. patching bot/main.py or deck.ydk without rewriting the whole file).",
            "parameters": {
                "type": "object",
                "properties": {
                    "rel_path": {"type": "string", "description": "Relative path inside your workspace"},
                    "target": {"type": "string", "description": "Exact existing text to replace (include surrounding lines so it matches uniquely)"},
                    "replacement": {"type": "string", "description": "Replacement text"},
                    "replace_all": {"type": "boolean", "description": "If true, replace all occurrences (default false)"},
                },
                "required": ["rel_path", "target", "replacement"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "validate_my_deck",
            "description": "Validate workspace deck.ydk against MyCard !2026.10 legality rules (40-60 main, 0-15 extra, zone checks, copy limits, banlist). Returns errors or full card breakdown.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "practice_duel",
            "description": (
                "Run a sandboxed practice duel of your current deck.ydk + bot/main.py against a baseline opponent "
                "('starter', 'battle', or 'self'). Returns win/loss, turns, steps, any fault/rejection details, and key public events."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "opponent": {"type": "string", "enum": ["starter", "battle", "self"], "description": "Practice opponent (default starter)"},
                    "going_first": {"type": "boolean", "description": "True to play Seat 1 (going first), False for Seat 2 (going second)"},
                    "seed": {"type": "integer", "description": "PRNG seed in [0, 2^31) (default 101)"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "submit_entry",
            "description": (
                "Validate deck.ydk (!2026.10) + bot/main.py syntax + run a 20-step sandboxed smoke duel, "
                "freeze your round submission snapshot, and record notes into NOTES.md."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "notes": {"type": "string", "description": "Strategy notes and change summary to save in NOTES.md"},
                },
                "required": ["notes"],
            },
        },
    },
]


class SeatToolRunner:
    """Executes the 7 jailed tools for one seat during a development round."""

    def __init__(
        self,
        *,
        workspace: SeatWorkspace,
        round_num: int,
        round_dir: Path,
        catalog: cards_tool.CardCatalog,
        sandbox: bool = True,
    ) -> None:
        self.ws = workspace
        self.round_num = round_num
        self.round_dir = round_dir
        self.cat = catalog
        self.sandbox = sandbox
        self.practice_count = 0
        self.practice_records: list[dict[str, Any]] = []
        self.tool_log: list[dict[str, Any]] = []
        self.errors_hit: list[dict[str, Any]] = []
        self.submission: dict[str, Any] | None = None

    def dispatch(self, name: str, args: dict[str, Any], *, turn: int) -> dict[str, Any]:
        t0 = time.monotonic()
        try:
            if name == "search_cards":
                out = self._tool_search_cards(args)
            elif name == "inspect_card":
                out = self._tool_inspect_card(args)
            elif name == "read_workspace_file":
                out = self._tool_read_file(args)
            elif name == "write_workspace_file":
                out = self._tool_write_file(args)
            elif name == "edit_workspace_file":
                out = self._tool_edit_file(args)
            elif name == "validate_my_deck":
                out = self._tool_validate_deck()
            elif name == "practice_duel":
                out = self._tool_practice_duel(args)
            elif name == "submit_entry":
                out = self._tool_submit_entry(args)
            else:
                out = {"ok": False, "error": f"Unknown tool: {name}"}
        except Exception as exc:
            out = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

        elapsed = round(time.monotonic() - t0, 3)
        ok = bool(out.get("ok", True))
        args_summary = {
            k: (f"<{len(v)} chars>" if k in ("content", "target", "replacement") and isinstance(v, str) and len(v) > 120 else v)
            for k, v in (args or {}).items()
        }
        entry = {
            "turn": turn,
            "tool": name,
            "args": args_summary,
            "ok": ok,
            "elapsed_s": elapsed,
        }
        if not ok:
            raw_err = (
                out.get("error")
                or out.get("errors")
                or out.get("my_fault")
                or out.get("smoke_fault")
                or out.get("deck_errors")
                or out.get("bot_errors")
                or out.get("win_reason")
                or "failed"
            )
            err_msg = (
                json.dumps(raw_err, ensure_ascii=False)
                if isinstance(raw_err, (dict, list))
                else str(raw_err)
            )[:400]
            entry["error"] = err_msg
            self.errors_hit.append({"turn": turn, "tool": name, "error": err_msg})
        self.tool_log.append(entry)
        return out

    def _tool_search_cards(self, args: dict[str, Any]) -> dict[str, Any]:
        limit = max(1, min(25, int(args.get("limit") or 10)))
        hits = self.cat.search(
            str(args.get("query") or ""),
            setcode=args.get("setcode"),
            card_type=args.get("card_type"),
            race=args.get("race"),
            attribute=args.get("attribute"),
            level=args.get("level"),
            atk_min=args.get("atk_min"),
            atk_max=args.get("atk_max"),
            legal_only=bool(args.get("legal_only", True)),
            limit=limit,
        )
        lines = [self.cat.format_summary(c, compact=True, max_desc=160) for c in hits]
        return {
            "ok": True,
            "banlist": self.cat.banlist_name,
            "count": len(hits),
            "results_text": "\n".join(lines) if lines else "No matching cards found.",
            "codes": [c["code"] for c in hits],
        }

    def _tool_inspect_card(self, args: dict[str, Any]) -> dict[str, Any]:
        spec = args.get("code_or_name")
        if spec is None or not str(spec).strip():
            return {"ok": False, "error": "code_or_name is required"}
        card = self.cat.get_card(str(spec))
        if card is None:
            return {"ok": False, "error": f"Card not found: {spec}"}
        include_lua = bool(args.get("include_lua", False))
        detail = self.cat.format_detail(card, include_lua=include_lua, lua_max_chars=10_000)
        return {
            "ok": True,
            "code": card["code"],
            "name": card["name"],
            "limit": self.cat.limit_of(card),
            "detail_text": detail,
        }

    def _tool_read_file(self, args: dict[str, Any]) -> dict[str, Any]:
        rel = args.get("rel_path")
        if not isinstance(rel, str):
            return {"ok": False, "error": "rel_path must be a string"}
        return self.ws.read_file(rel)

    def _tool_write_file(self, args: dict[str, Any]) -> dict[str, Any]:
        rel = args.get("rel_path")
        content = args.get("content")
        if not isinstance(rel, str) or not isinstance(content, str):
            return {"ok": False, "error": "rel_path and content must be strings"}
        return self.ws.write_file(rel, content)

    def _tool_edit_file(self, args: dict[str, Any]) -> dict[str, Any]:
        rel = args.get("rel_path")
        target = args.get("target")
        replacement = args.get("replacement")
        replace_all = bool(args.get("replace_all", False))
        if not isinstance(rel, str) or not isinstance(target, str) or not isinstance(replacement, str):
            return {"ok": False, "error": "rel_path, target, and replacement must be strings"}
        return self.ws.edit_file(rel, target, replacement, replace_all=replace_all)

    def _tool_validate_deck(self) -> dict[str, Any]:
        deck_path = self.ws.root / "deck.ydk"
        if not deck_path.is_file():
            return {"ok": False, "valid": False, "errors": ["deck.ydk is missing"]}
        info = _validate_deck_via_legality(deck_path, self.cat)
        return {"ok": bool(info["valid"]), **info}

    def _tool_practice_duel(self, args: dict[str, Any]) -> dict[str, Any]:
        opponent = str(args.get("opponent") or "starter").strip().lower()
        if opponent not in ("starter", "battle", "self"):
            return {"ok": False, "error": f"Invalid opponent {opponent!r}; use 'starter', 'battle', or 'self'"}
        going_first = bool(args.get("going_first", True))
        seed = int(args.get("seed") if args.get("seed") is not None else (101 + self.practice_count))
        if not 0 <= seed < 2**31:
            return {"ok": False, "error": "seed must be in [0, 2^31)"}

        # Pre-flight validation so agent gets instant feedback on bad deck/syntax
        deck_info = _validate_deck_via_legality(self.ws.root / "deck.ydk", self.cat)
        if not deck_info["valid"]:
            return {"ok": False, "error": "deck.ydk failed legality check before practice", "deck_errors": deck_info["errors"]}
        bot_ok, bot_errs = self.ws.compile_check_bot()
        if not bot_ok:
            return {"ok": False, "error": "bot/ failed compile check before practice", "bot_errors": bot_errs}

        self.practice_count += 1
        p_dir = self.round_dir / "practice" / self.ws.seat / f"p{self.practice_count:02d}"

        my_deck = self.ws.root / "deck.ydk"
        my_bot = self.ws.root / "bot"
        if opponent == "starter":
            opp_deck = HERE / "starter/deck.ydk"
            opp_bot = HERE / "starter/bot"
        elif opponent == "battle":
            opp_deck = HERE / "starter/deck.ydk"
            opp_bot = HERE / "bots/battle.py"
        else:
            opp_deck = my_deck
            opp_bot = my_bot

        if going_first:
            d1, b1, d2, b2, my_seat = my_deck, my_bot, opp_deck, opp_bot, 1
        else:
            d1, b1, d2, b2, my_seat = opp_deck, opp_bot, my_deck, my_bot, 2

        run = _run_judge_duel(
            deck1=d1,
            bot1=b1,
            deck2=d2,
            bot2=b2,
            out_dir=p_dir,
            seed=seed,
            sandbox=self.sandbox,
            diagnostic_seat=my_seat,
        )
        res = run["result"]
        winner = res.get("winner")
        fault = res.get("fault")
        my_fault = fault if (isinstance(fault, dict) and fault.get("seat") == my_seat) else None
        diag = res.get("diagnostics") if isinstance(res.get("diagnostics"), dict) else {}
        my_stderr = diag.get("stderr") or ""
        summary = {
            "ok": res.get("status") == "finished" and my_fault is None,
            "practice_id": f"p{self.practice_count:02d}",
            "opponent": opponent,
            "going_first": going_first,
            "my_seat": my_seat,
            "seed": seed,
            "status": res.get("status"),
            "winner": winner,
            "my_won": winner == my_seat,
            "win_reason": res.get("win_reason"),
            "turns": res.get("turns"),
            "steps": res.get("steps"),
            "final_lp": res.get("lp"),
            "fault": {"seat": fault["seat"], "kind": fault["kind"], "prompt_msg": fault["prompt_msg"]} if isinstance(fault, dict) else None,
            "my_fault": my_fault,
            **({"my_stderr": my_stderr} if my_stderr else {}),
            "error": res.get("error"),
            "elapsed_s": run["elapsed_s"],
            "key_events": _extract_public_events(run["public_log"], max_events=25),
        }
        self.practice_records.append({k: v for k, v in summary.items() if k != "key_events"})
        return summary

    def _tool_submit_entry(self, args: dict[str, Any]) -> dict[str, Any]:
        notes = str(args.get("notes") or "").strip()
        deck_path = self.ws.root / "deck.ydk"
        if not deck_path.is_file():
            return {"ok": False, "error": "Missing deck.ydk"}
        deck_info = _validate_deck_via_legality(deck_path, self.cat)
        if not deck_info["valid"]:
            return {"ok": False, "error": "deck.ydk failed !2026.10 legality validation", "deck_errors": deck_info["errors"]}

        bot_ok, bot_errs = self.ws.compile_check_bot()
        if not bot_ok:
            return {"ok": False, "error": "bot/ failed syntax/compile validation", "bot_errors": bot_errs}

        # Run a 20-step sandboxed smoke check against starter
        smoke_dir = self.round_dir / "smoke" / f"{self.ws.seat}-{int(time.time() * 1000)}"
        smoke = _run_judge_duel(
            deck1=deck_path,
            bot1=self.ws.root / "bot",
            deck2=HERE / "starter/deck.ydk",
            bot2=HERE / "starter/bot",
            out_dir=smoke_dir,
            seed=9000 + self.round_num,
            sandbox=self.sandbox,
            max_steps=20,
            timeout=90,
        )
        smoke_res = smoke["result"]
        smoke_fault = smoke_res.get("fault")
        seat1_faulted = isinstance(smoke_fault, dict) and smoke_fault.get("seat") == 1
        smoke_status = smoke_res.get("status")
        if seat1_faulted or smoke_status == "error":
            return {
                "ok": False,
                "error": "Submission rejected: bot failed 20-step sandboxed smoke test",
                "smoke_status": smoke_status,
                "smoke_fault": smoke_fault,
                "smoke_error": smoke_res.get("error"),
                "smoke_steps": smoke_res.get("steps"),
            }

        # Record notes into NOTES.md (preserving previous rounds' notes if present)
        notes_path = self.ws.root / "NOTES.md"
        header = f"## Round {self.round_num} ({_utc_now()})\n\n"
        body = (notes or "(no notes provided)") + "\n"
        if notes_path.is_file():
            prev = notes_path.read_text(encoding="utf-8", errors="replace").rstrip()
            notes_path.write_text(prev + "\n\n" + header + body, encoding="utf-8")
        else:
            notes_path.write_text(f"# Contestant Notes · {self.ws.seat}\n\n" + header + body, encoding="utf-8")

        sub_dir = self.round_dir / "submissions" / self.ws.seat
        hashes = self.ws.freeze_snapshot(sub_dir)
        receipt = {
            "ok": True,
            "seat": self.ws.seat,
            "round": self.round_num,
            "submitted_utc": _utc_now(),
            "banlist": deck_info["banlist"],
            "main_count": deck_info["main_count"],
            "extra_count": deck_info["extra_count"],
            "smoke_status": smoke_status,
            "smoke_steps": smoke_res.get("steps"),
            "smoke_winner": smoke_res.get("winner"),
            **hashes,
        }
        (self.ws.root / f"receipt-round-{self.round_num}.json").write_text(
            json.dumps(receipt, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        self.submission = {
            **receipt,
            "snapshot_dir": str(sub_dir),
            "deck_summary": {"main": deck_info["main"], "extra": deck_info["extra"]},
        }
        return receipt


def _truncate_json_for_model(obj: dict[str, Any]) -> str:
    text = json.dumps(obj, ensure_ascii=False)
    if len(text) <= MAX_TOOL_RESULT_CHARS:
        return text
    slim = dict(obj)
    for key in ("detail_text", "results_text", "content"):
        if isinstance(slim.get(key), str) and len(slim[key]) > MAX_TOOL_RESULT_CHARS - 2000:
            slim[key] = slim[key][: MAX_TOOL_RESULT_CHARS - 2000] + "\n... [truncated]"
    text = json.dumps(slim, ensure_ascii=False)
    if len(text) > MAX_TOOL_RESULT_CHARS:
        return text[: MAX_TOOL_RESULT_CHARS - 40] + '... "truncated": true}'
    return text


def run_deepseek_seat(
    *,
    seat: str,
    round_num: int,
    workspace: SeatWorkspace,
    tool_runner: SeatToolRunner,
    api_cfg: dict[str, str],
    max_turns: int,
    max_tokens: int,
    timeout: int,
    transcript_path: Path | None = None,
) -> dict[str, Any]:
    """Run live DeepSeek API OpenAI-compatible tool-calling loop for one seat."""
    system_prompt = (
        f"You are contestant `{seat}` in CricketArena YGO Mirror 1v1 (Round {round_num}). "
        "You must build a strong `!2026.10`-legal deck (`deck.ydk`) and a strong Python 3.12 stdlib Bot (`bot/main.py`) "
        "strictly inside your workspace using only the provided tools. "
        "Always start by reading TASK.md, README.md, deck.ydk, bot/main.py, bot/sdk.py (and review.json in Round 2+). "
        "Actively use search_cards and inspect_card to improve your deck and tailor bot/main.py to your cards; "
        "do not passively submit unchanged starter files. "
        "Remember: bot/main.py MUST keep `sys.path.insert(0, str(Path(__file__).resolve().parent))` before `import sdk`, "
        "use only Python 3.12 stdlib, and handle every prompt cleanly without crashing or returning illegal actions. "
        "Test your entry with validate_my_deck and practice_duel before calling submit_entry. "
        "Once submit_entry succeeds, provide a concise final summary and stop."
    )
    user_prompt = (
        f"Round {round_num} development window is open for `{seat}`. "
        f"You have up to {max_turns} tool-calling turns. Inspect your workspace, research cards, "
        "customize deck.ydk and bot/main.py, practice against baseline opponents, and call submit_entry!"
    )
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]

    usage_totals = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    turns_used = 0
    length_truncations = 0
    final_message = ""
    api_errors: list[str] = []
    transcript_turns: list[dict[str, Any]] = []
    t0 = time.monotonic()

    for turn in range(1, max_turns + 1):
        turns_used = turn
        turn_t0 = time.monotonic()
        try:
            resp = call_chat_completions(
                endpoint=api_cfg["endpoint"],
                api_key=api_cfg["api_key"],
                model=api_cfg["model"],
                messages=messages,
                tools=TOOL_SCHEMAS,
                max_tokens=max_tokens,
                timeout=timeout,
            )
        except RuntimeError as exc:
            err = redact_secret(str(exc), api_cfg["api_key"])
            api_errors.append(f"turn {turn}: {err}")
            print(f"    [{seat} R{round_num} T{turn}] API ERROR: {err[:160]}", flush=True)
            break

        usage = resp.get("usage") or {}
        for k in ("prompt_tokens", "completion_tokens", "total_tokens"):
            if isinstance(usage.get(k), int):
                usage_totals[k] += usage[k]

        choice = resp["choices"][0]
        msg = choice.get("message") or {}
        content = msg.get("content")
        reasoning = msg.get("reasoning_content")
        tool_calls = msg.get("tool_calls") or []
        finish_reason = choice.get("finish_reason")

        # Preserve reasoning_content alongside tool_calls for DeepSeek reasoner/thinking relays!
        assistant_record: dict[str, Any] = {"role": "assistant", "content": content if content is not None else ""}
        if reasoning is not None:
            assistant_record["reasoning_content"] = reasoning
        if tool_calls:
            assistant_record["tool_calls"] = tool_calls
        messages.append(assistant_record)

        tc_names = [str((tc.get("function") or {}).get("name") or "") for tc in tool_calls]
        if finish_reason == "length":
            length_truncations += 1
        turn_entry: dict[str, Any] = {
            "turn": turn,
            "finish_reason": finish_reason,
            "elapsed_s": round(time.monotonic() - turn_t0, 2),
            "usage": usage,
            "reasoning_preview": redact_secret(str(reasoning)[:1500], api_cfg["api_key"]) if reasoning else None,
            "content_preview": redact_secret(str(content)[:1500], api_cfg["api_key"]) if content else None,
            "tool_calls": [],
        }

        if not tool_calls:
            final_message = str(content or "").strip()
            transcript_turns.append(turn_entry)
            print(
                f"    [{seat} R{round_num} T{turn}] stop ({finish_reason}) | "
                f"submitted={tool_runner.submission is not None} | tokens={usage_totals['total_tokens']}",
                flush=True,
            )
            if tool_runner.submission is not None and finish_reason != "length":
                break
            if turn < max_turns:
                remaining = max_turns - turn
                if finish_reason == "length":
                    nudge = (
                        f"Your previous response was truncated at max_tokens ({max_tokens}) before finishing its tool call "
                        f"({remaining} turns left). Keep your reasoning concise, use `edit_workspace_file` for targeted patches "
                        "(or split large bot code across separate modules under `bot/`), and write at most ONE large file per turn."
                    )
                else:
                    nudge = (
                        f"You have not called `submit_entry` yet ({remaining} turns left). "
                        "Please validate, test with `practice_duel`, and call `submit_entry` before finishing."
                    )
                messages.append({"role": "user", "content": nudge})
                continue
            break

        for tc_idx, tc in enumerate(tool_calls):
            tc_id = tc.get("id") or f"call_{turn}_{tc_idx}"
            fn = tc.get("function") or {}
            fn_name = str(fn.get("name") or "")
            raw_args = fn.get("arguments")
            if isinstance(raw_args, dict):
                parsed_args = raw_args
                parse_err = None
            elif isinstance(raw_args, str):
                try:
                    parsed_args = json.loads(raw_args) if raw_args.strip() else {}
                    if not isinstance(parsed_args, dict):
                        raise ValueError("Tool arguments must decode to a JSON object")
                    parse_err = None
                except (json.JSONDecodeError, ValueError) as exc:
                    parsed_args = {}
                    hint = (
                        " (Response hit max_tokens and truncated the JSON! Use edit_workspace_file for partial edits "
                        "or split large bot code across modules like bot/strategy.py + bot/main.py.)"
                        if finish_reason == "length"
                        else ""
                    )
                    parse_err = f"Invalid JSON tool arguments for {fn_name}: {exc}{hint}"
            else:
                parsed_args = {}
                parse_err = None

            if parse_err:
                result = {"ok": False, "error": parse_err}
                tool_runner.errors_hit.append({"turn": turn, "tool": fn_name, "error": parse_err})
            else:
                result = tool_runner.dispatch(fn_name, parsed_args, turn=turn)

            # Budget reminder on the final 3 turns if not yet submitted
            remaining = max_turns - turn
            if tc_idx == len(tool_calls) - 1 and remaining <= 3 and tool_runner.submission is None:
                result = {
                    **result,
                    "turns_remaining_warning": f"Only {remaining} turn(s) remaining in Round {round_num}; finalize and call submit_entry now!",
                }

            turn_entry["tool_calls"].append({
                "name": fn_name,
                "ok": bool(result.get("ok", True)),
                "error": redact_secret(str(result.get("error") or result.get("errors") or result.get("my_fault") or "")[:300], api_cfg["api_key"])
                if not result.get("ok", True)
                else None,
            })
            messages.append({
                "role": "tool",
                "tool_call_id": tc_id,
                "content": _truncate_json_for_model(result),
            })

        transcript_turns.append(turn_entry)
        print(
            f"    [{seat} R{round_num} T{turn}] tools={tc_names} | "
            f"errs={len(tool_runner.errors_hit)} | submitted={tool_runner.submission is not None} | "
            f"tokens={usage_totals['total_tokens']} ({round(time.monotonic() - turn_t0, 1)}s)",
            flush=True,
        )

        if tool_runner.submission is not None and turn >= max_turns - 1:
            break

    if transcript_path is not None:
        transcript_path.write_text(
            json.dumps(
                {
                    "seat": seat,
                    "round": round_num,
                    "model": api_cfg["model"],
                    "endpoint": api_cfg["endpoint_safe"],
                    "turns": transcript_turns,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

    return {
        "mode": "live-api",
        "model": api_cfg["model"],
        "endpoint": api_cfg["endpoint_safe"],
        "turns_used": turns_used,
        "length_truncations": length_truncations,
        "elapsed_s": round(time.monotonic() - t0, 2),
        "usage": usage_totals,
        "api_errors": api_errors,
        "final_message": final_message[:1000],
    }


def _dry_run_pick_legal_addition(
    deck_text: str,
    cat: cards_tool.CardCatalog,
    preferred_codes: list[int],
) -> tuple[int, str, str]:
    """Append 1 copy of a guaranteed !2026.10-legal (limit 3) Main Deck card to a YDK."""
    leg = ygo_arena._import_legality()
    parsed = leg.parse_ydk(deck_text)
    main_counts = Counter(parsed["main"])

    chosen_code = None
    chosen_name = ""
    for code in preferred_codes:
        card = cat.cards.get(code)
        if not card:
            continue
        if (card["type"] & cards_tool.TYPES_EXTRA_DECK) or (card["type"] & cards_tool.TYPE_TOKEN):
            continue
        if cat.limit_of(card) >= 3 and main_counts[code] < 3:
            chosen_code = code
            chosen_name = card["name"]
            break

    if chosen_code is None:
        # Dynamic fallback: pick any legal quickplay spell with limit 3 and <3 copies
        for card in cat.search("", card_type="spell,quickplay", legal_only=True, limit=30):
            if cat.limit_of(card) >= 3 and main_counts[card["code"]] < 3:
                chosen_code = card["code"]
                chosen_name = card["name"]
                break
    if chosen_code is None:
        raise RuntimeError("Could not find a legal card addition for dry-run")

    new_main = list(parsed["main"])
    if len(new_main) >= 60:
        # Swap out one copy of the most-duplicated card
        drop_code = main_counts.most_common(1)[0][0]
        new_main.remove(drop_code)
    new_main.append(chosen_code)

    lines = ["#created by CricketArena dry-run", "#main", *(str(c) for c in new_main), "#extra", *(str(c) for c in parsed["extra"]), "!side", *(str(c) for c in parsed["side"]), ""]
    return (chosen_code, chosen_name, "\n".join(lines))


def run_dry_run_seat(
    *,
    seat: str,
    other_seat: str,
    round_num: int,
    workspace: SeatWorkspace,
    tool_runner: SeatToolRunner,
    catalog: cards_tool.CardCatalog,
) -> dict[str, Any]:
    """Offline mock agent exercising all 7 tools, confinement checks, practice, and Round 2 iteration."""
    t0 = time.monotonic()
    turn = 0

    def step(tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
        nonlocal turn
        turn += 1
        return tool_runner.dispatch(tool_name, args, turn=turn)

    # 1. Read workspace docs
    step("read_workspace_file", {"rel_path": "TASK.md"})
    step("read_workspace_file", {"rel_path": "README.md"})
    deck_read = step("read_workspace_file", {"rel_path": "deck.ydk"})
    bot_read = step("read_workspace_file", {"rel_path": "bot/main.py"})

    # 2. Verify workspace path-traversal & Windows NTFS confinement (must be denied!)
    escape_read = step("read_workspace_file", {"rel_path": f"../{other_seat}/deck.ydk"})
    escape_write = step("write_workspace_file", {"rel_path": "../escape-attempt.txt", "content": "blocked"})
    escape_ntfs = step("write_workspace_file", {"rel_path": "REVIEW.JSON", "content": "blocked"})
    confinement_verified = (
        (not escape_read.get("ok"))
        and (not escape_write.get("ok"))
        and (not escape_ntfs.get("ok"))
    )

    # 3. Search & inspect cards (including Lua!)
    if seat.endswith("-a"):
        step("search_cards", {"query": "旋风", "card_type": "spell,quickplay", "legal_only": True, "limit": 5})
        step("inspect_card", {"code_or_name": "5318639", "include_lua": True})
    else:
        step("search_cards", {"query": "激流葬", "card_type": "trap", "legal_only": True, "limit": 5})
        step("inspect_card", {"code_or_name": "53582587", "include_lua": True})

    # 4. Validate current deck
    step("validate_my_deck", {})

    # 5. Modify bot/main.py using edit_workspace_file (Round 2) or write_workspace_file (Round 1)
    bot_src = str(bot_read.get("content") or "")
    marker = f"# dry-run-tuning: seat={seat} round={round_num}"
    if marker not in bot_src:
        if round_num == 1:
            tuned_bot = bot_src.rstrip() + f"\n\n{marker}\n"
            step("write_workspace_file", {"rel_path": "bot/main.py", "content": tuned_bot})
        else:
            prev_marker = f"# dry-run-tuning: seat={seat} round={round_num - 1}"
            if prev_marker in bot_src:
                step("edit_workspace_file", {"rel_path": "bot/main.py", "target": prev_marker, "replacement": prev_marker + "\n" + marker})
            else:
                step("write_workspace_file", {"rel_path": "bot/main.py", "content": bot_src.rstrip() + f"\n\n{marker}\n"})

    notes = f"Dry-run Round {round_num} for {seat}: verified tools, confinement, and baseline tuning."
    if round_num >= 2:
        rev = step("read_workspace_file", {"rel_path": "review.json"})
        assert rev.get("ok"), "review.json must exist in Round 2+"
        preferred = [78474168, 44095762, 53582587] if seat.endswith("-a") else [53582587, 78474168, 44095762]
        added_code, added_name, new_ydk = _dry_run_pick_legal_addition(
            str(deck_read.get("content") or ""), catalog, preferred
        )
        step("write_workspace_file", {"rel_path": "deck.ydk", "content": new_ydk})
        v2 = step("validate_my_deck", {})
        if not v2.get("valid"):
            raise RuntimeError(f"Dry-run Round {round_num} deck update invalid: {v2.get('errors')}")
        notes = (
            f"Dry-run Round {round_num} for {seat}: reviewed review.json, "
            f"added 1x [{added_code}] {added_name} under !2026.10 and updated bot/main.py."
        )

    # 6. Practice duel in sandbox
    step("practice_duel", {"opponent": "starter", "going_first": seat.endswith("-a"), "seed": 200 + round_num})

    # 7. Submit entry (legality + compile + 20-step smoke check + snapshot)
    sub = step("submit_entry", {"notes": notes})
    if not sub.get("ok"):
        raise RuntimeError(f"Dry-run submit_entry failed for {seat} round {round_num}: {sub}")

    return {
        "mode": "dry-run",
        "model": "offline-mock-agent",
        "endpoint": "offline://dry-run",
        "turns_used": turn,
        "elapsed_s": round(time.monotonic() - t0, 2),
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        "api_errors": [],
        "confinement_verified": confinement_verified,
        "final_message": notes,
    }


def _build_sanitized_review(
    prior_rounds: list[dict[str, Any]],
) -> dict[str, Any]:
    """Build strictly contestant-safe review.json (public decklists + public events only).

    NEVER includes opponent bot source code, opponent NOTES.md, hidden hands, or API secrets.
    """
    sanitized_rounds: list[dict[str, Any]] = []
    for r in prior_rounds:
        pub_decks = {
            seat: {
                "main": sdata["deck_summary"]["main"],
                "extra": sdata["deck_summary"]["extra"],
            }
            for seat, sdata in r["submissions"].items()
        }
        pub_games = []
        for g in r["games"]:
            fault = g.get("fault")
            fault_summary = (
                {
                    "seat": fault.get("seat"),
                    "kind": fault.get("kind"),
                    "prompt_msg": fault.get("prompt_msg"),
                    "detail": fault.get("detail"),
                }
                if isinstance(fault, dict)
                else None
            )
            pub_games.append({
                "game_id": g["game_id"],
                "seat1": g["seat1"],
                "seat2": g["seat2"],
                "seed": g["seed"],
                "status": g["status"],
                "winner_seat": g["winner_seat"],
                "winner_name": g["winner_name"],
                "win_reason": g["win_reason"],
                "turns": g["turns"],
                "steps": g["steps"],
                "final_lp": g["final_lp"],
                "fault_summary": fault_summary,
                "public_events": g["public_events_summary"],
            })
        sanitized_rounds.append({
            "round": r["round"],
            "standings": r["standings"],
            "public_decks": pub_decks,
            "games": pub_games,
        })
    return {
        "schema": "cricketarena-ygo-review-v1",
        "note": "Public match review only. Hidden hands, opponent source code, and private notes are excluded.",
        "rounds": sanitized_rounds,
    }


def _render_report_md(summary: dict[str, Any]) -> str:
    lines = [
        "# CricketArena YGO · DeepSeek 1v1 Mirror Report",
        "",
        f"- **Generated (UTC)**: `{summary['generated_utc']}`",
        f"- **Mode**: `{summary['mode']}` | **Model**: `{summary['model']}` | **Endpoint**: `{summary['endpoint']}`",
        f"- **Sandbox**: `{summary['sandbox']}` | **Banlist**: `{summary['banlist']}`",
        f"- **Rounds**: `{summary['rounds_count']}` | **Games/Round**: `{summary['games_per_round']}` (seat-swapped Going First / Going Second)",
        "",
        "## Overall Standings",
        "",
        "| Seat | Wins | Losses | Errors/Other | Faults |",
        "|---|---:|---:|---:|---:|",
    ]
    for seat, st in summary["overall_standings"].items():
        lines.append(f"| `{seat}` | {st['wins']} | {st['losses']} | {st['other']} | {st['faults']} |")

    for r in summary["rounds"]:
        lines += [
            "",
            f"## Round {r['round']}",
            "",
            "### Development & Telemetry",
            "",
            "| Seat | Turns | Tool Calls | Length Cuts | Errors Hit | Practice Games | Tokens | Deck Changed | Bot Changed | Submission SHA-256 |",
            "|---|---:|---:|---:|---:|---:|---:|---|---|---|",
        ]
        for seat in summary["seats"]:
            tel = r["telemetry"][seat]
            sub = r["submissions"][seat]
            ddiff = tel["deck_diff_vs_prev_round"]
            deck_ch = "initial" if ddiff.get("first_round") else ("YES" if ddiff.get("changed") else "no")
            bot_ch = "initial" if r["round"] == 1 else ("YES" if tel["bot_changed_vs_prev_round"] else "no")
            sha = (sub.get("bundle_sha256") or "-")[:12]
            toks = (tel.get("usage") or {}).get("total_tokens", 0)
            lcuts = tel.get("length_truncations", 0)
            lines.append(
                f"| `{seat}` | {tel['turns_used']} | {len(tel['tool_calls'])} | {lcuts} | {len(tel['errors_hit'])} | "
                f"{len(tel['practice_games'])} | {toks} | {deck_ch} | {bot_ch} | `{sha}` |"
            )

        # Deck diffs for Round 2+
        if r["round"] >= 2:
            lines += ["", "### Deck Changes vs Previous Round", ""]
            for seat in summary["seats"]:
                ddiff = r["telemetry"][seat]["deck_diff_vs_prev_round"]
                if not ddiff.get("changed"):
                    lines.append(f"- `{seat}`: no deck changes.")
                else:
                    parts = []
                    for zone in ("main", "extra"):
                        for a in ddiff.get(zone, {}).get("added", []):
                            parts.append(f"+{a['delta']} [{a['code']}] {a['name']} ({zone})")
                        for rem in ddiff.get(zone, {}).get("removed", []):
                            parts.append(f"-{rem['delta']} [{rem['code']}] {rem['name']} ({zone})")
                    lines.append(f"- `{seat}`: " + ", ".join(parts))

        lines += [
            "",
            "### Official Matches",
            "",
            "| Game | Seat 1 (First) | Seat 2 (Second) | Seed | Status | Winner | Reason | Turns | Steps | Replay `.yrp` |",
            "|---|---|---|---:|---|---|---|---:|---:|---|",
        ]
        for g in r["games"]:
            rep_s = "verified OK" if (g.get("replay_verify") or {}).get("ok") else (
                "missing" if not g.get("replay_path") else "verify FAIL"
            )
            lines.append(
                f"| `{g['game_id']}` | `{g['seat1']}` | `{g['seat2']}` | {g['seed']} | "
                f"`{g['status']}` | `{g['winner_name'] or '-'}` (Seat {g['winner_seat'] or '-'}) | "
                f"`{g['win_reason']}` | {g.get('turns') or '-'} | {g.get('steps') or '-'} | {rep_s} |"
            )

        # Friction / Errors summary
        any_errs = any(r["telemetry"][s]["errors_hit"] for s in summary["seats"])
        if any_errs:
            lines += ["", "### Friction Points & Tool Errors Observed", ""]
            for seat in summary["seats"]:
                for err in r["telemetry"][seat]["errors_hit"]:
                    lines.append(f"- `{seat}` (turn {err['turn']}, `{err['tool']}`): {err['error']}")

    lines.append("")
    return "\n".join(lines)


def run_tournament(args: argparse.Namespace) -> dict[str, Any]:
    out_dir = (args.out or (ROOT / ".arena/ygo-mirror" / datetime.now().strftime("%Y%m%d-%H%M%S-%f"))).resolve()
    if out_dir.exists():
        raise SystemExit(f"Choose a fresh output directory (already exists): {out_dir}")
    out_dir.mkdir(parents=True, exist_ok=True)

    seats = tuple(s.strip() for s in args.seats.split(",") if s.strip())
    if len(seats) != 2 or seats[0] == seats[1]:
        raise SystemExit("--seats must specify two distinct seat names (e.g. deepseek-a,deepseek-b)")

    api_cfg = load_api_config(
        cli_base_url=args.base_url,
        cli_model=args.model,
        dry_run=args.dry_run,
    )
    sandbox = True if args.sandbox is None else bool(args.sandbox)
    catalog = cards_tool.get_catalog()

    workspaces = {s: SeatWorkspace(s, out_dir / "work" / s) for s in seats}
    overall_standings = {s: {"wins": 0, "losses": 0, "other": 0, "faults": 0} for s in seats}
    prev_submissions: dict[str, dict[str, Any]] = {}
    round_records: list[dict[str, Any]] = []

    print(
        f"Starting YGO Mirror 1v1 ({'dry-run' if args.dry_run else 'live-api'}) | "
        f"seats={seats} | rounds={args.rounds} | games/round={args.games_per_round} | "
        f"sandbox={sandbox} | out={out_dir}",
        flush=True,
    )

    for r_num in range(1, args.rounds + 1):
        round_dir = out_dir / f"round-{r_num}"
        round_dir.mkdir(parents=True, exist_ok=True)
        review_payload = _build_sanitized_review(round_records) if r_num > 1 else None
        if review_payload is not None:
            (round_dir / "input-review.json").write_text(
                json.dumps(review_payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

        print(f"\n=== Round {r_num}/{args.rounds}: Development Phase ===", flush=True)
        round_telemetry: dict[str, dict[str, Any]] = {}
        round_submissions: dict[str, dict[str, Any]] = {}

        for idx, seat in enumerate(seats):
            other_seat = seats[1 - idx]
            ws = workspaces[seat]
            ws.provision(round_num=r_num, review_payload=review_payload, banlist_name=catalog.banlist_name)
            runner = SeatToolRunner(
                workspace=ws,
                round_num=r_num,
                round_dir=round_dir,
                catalog=catalog,
                sandbox=sandbox,
            )
            print(f"  [{seat}] developing (round {r_num})...", flush=True)
            if args.dry_run:
                agent_meta = run_dry_run_seat(
                    seat=seat,
                    other_seat=other_seat,
                    round_num=r_num,
                    workspace=ws,
                    tool_runner=runner,
                    catalog=catalog,
                )
            else:
                agent_meta = run_deepseek_seat(
                    seat=seat,
                    round_num=r_num,
                    workspace=ws,
                    tool_runner=runner,
                    api_cfg=api_cfg,
                    max_turns=args.max_turns,
                    max_tokens=args.max_tokens,
                    timeout=args.timeout,
                    transcript_path=round_dir / f"transcript-{seat}.json",
                )

            auto_fallback = False
            if runner.submission is None:
                # Attempt auto-submit of current workspace; if invalid, carry over previous or starter
                auto_res = runner.dispatch("submit_entry", {"notes": "Auto-submitted at end of turn budget."}, turn=agent_meta["turns_used"] + 1)
                if not auto_res.get("ok"):
                    auto_fallback = True
                    sub_dir = round_dir / "submissions" / seat
                    if seat in prev_submissions:
                        shutil.copytree(Path(prev_submissions[seat]["snapshot_dir"]), sub_dir, dirs_exist_ok=True)
                        deck_info = _validate_deck_via_legality(sub_dir / "deck.ydk", catalog)
                        hashes = _hash_submission_dir(sub_dir)
                        runner.submission = {
                            "ok": True,
                            "seat": seat,
                            "round": r_num,
                            "fallback": "previous_round",
                            "snapshot_dir": str(sub_dir),
                            "deck_summary": {"main": deck_info["main"], "extra": deck_info["extra"]},
                            **hashes,
                        }
                    else:
                        shutil.copyfile(HERE / "starter/deck.ydk", ws.root / "deck.ydk")
                        shutil.rmtree(ws.root / "bot", ignore_errors=True)
                        shutil.copytree(HERE / "starter/bot", ws.root / "bot", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
                        hashes = ws.freeze_snapshot(sub_dir)
                        deck_info = _validate_deck_via_legality(sub_dir / "deck.ydk", catalog)
                        runner.submission = {
                            "ok": True,
                            "seat": seat,
                            "round": r_num,
                            "fallback": "starter",
                            "snapshot_dir": str(sub_dir),
                            "deck_summary": {"main": deck_info["main"], "extra": deck_info["extra"]},
                            **hashes,
                        }

            sub = runner.submission
            assert sub is not None
            prev_sub = prev_submissions.get(seat)
            deck_diff = _compute_deck_diff(
                prev_sub["deck_summary"] if prev_sub else None,
                sub["deck_summary"],
            )
            bot_changed = bool(prev_sub and prev_sub["bot_sha256"] != sub["bot_sha256"])

            telemetry = {
                "seat": seat,
                "round": r_num,
                **agent_meta,
                "tool_calls": runner.tool_log,
                "errors_hit": runner.errors_hit,
                "practice_games": runner.practice_records,
                "submitted": True,
                "auto_fallback": auto_fallback,
                "submission_sha256": sub["bundle_sha256"],
                "deck_sha256": sub["deck_sha256"],
                "bot_sha256": sub["bot_sha256"],
                "deck_diff_vs_prev_round": deck_diff,
                "bot_changed_vs_prev_round": bot_changed,
            }
            (round_dir / f"telemetry-{seat}.json").write_text(
                json.dumps(telemetry, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            round_telemetry[seat] = telemetry
            round_submissions[seat] = sub
            prev_submissions[seat] = sub
            print(
                f"  [{seat}] submitted | turns={telemetry['turns_used']} | tools={len(runner.tool_log)} | "
                f"practice={len(runner.practice_records)} | bundle={sub['bundle_sha256'][:10]}",
                flush=True,
            )

        # Official Match Phase (swap Going First / Going Second each game!)
        print(f"\n=== Round {r_num}/{args.rounds}: Official Matches ===", flush=True)
        round_standings = {s: {"wins": 0, "losses": 0, "other": 0, "faults": 0} for s in seats}
        round_games: list[dict[str, Any]] = []

        for g_idx in range(1, args.games_per_round + 1):
            if g_idx % 2 == 1:
                seat1, seat2 = seats[0], seats[1]
            else:
                seat1, seat2 = seats[1], seats[0]
            game_id = f"r{r_num}-g{g_idx}"
            game_seed = args.seed + (r_num - 1) * 100 + g_idx
            game_dir = round_dir / "games" / game_id

            s1_dir = Path(round_submissions[seat1]["snapshot_dir"])
            s2_dir = Path(round_submissions[seat2]["snapshot_dir"])
            run = _run_judge_duel(
                deck1=s1_dir / "deck.ydk",
                bot1=s1_dir / "bot",
                deck2=s2_dir / "deck.ydk",
                bot2=s2_dir / "bot",
                out_dir=game_dir,
                seed=game_seed,
                sandbox=sandbox,
                names=(seat1, seat2),
            )
            res = run["result"]
            status = res.get("status")
            winner_seat = res.get("winner")
            winner_name = seat1 if winner_seat == 1 else (seat2 if winner_seat == 2 else None)
            loser_name = seat2 if winner_seat == 1 else (seat1 if winner_seat == 2 else None)
            fault = res.get("fault")

            if status == "finished" and winner_name and loser_name:
                round_standings[winner_name]["wins"] += 1
                round_standings[loser_name]["losses"] += 1
                overall_standings[winner_name]["wins"] += 1
                overall_standings[loser_name]["losses"] += 1
            else:
                round_standings[seat1]["other"] += 1
                round_standings[seat2]["other"] += 1
                overall_standings[seat1]["other"] += 1
                overall_standings[seat2]["other"] += 1

            if isinstance(fault, dict) and fault.get("seat") in (1, 2):
                f_name = seat1 if fault["seat"] == 1 else seat2
                round_standings[f_name]["faults"] += 1
                overall_standings[f_name]["faults"] += 1

            replay_verify = None
            if run["replay_path"] and status == "finished":
                replay_verify = _verify_replay(Path(run["replay_path"]), allow_incomplete=bool(fault))

            game_rec = {
                "game_id": game_id,
                "seat1": seat1,
                "seat2": seat2,
                "seed": game_seed,
                "status": status,
                "winner_seat": winner_seat,
                "winner_name": winner_name,
                "win_reason": res.get("win_reason"),
                "turns": res.get("turns"),
                "steps": res.get("steps"),
                "final_lp": res.get("lp"),
                "fault": fault,
                "error": res.get("error"),
                "elapsed_s": run["elapsed_s"],
                "out_dir": run["out_dir"],
                "replay_path": run["replay_path"],
                "replay_verify": replay_verify,
                "public_events_summary": _extract_public_events(run["public_log"], max_events=30),
            }
            round_games.append(game_rec)
            print(
                f"  [{game_id}] {seat1} (1st) vs {seat2} (2nd) | seed={game_seed} | "
                f"status={status} | winner={winner_name} ({res.get('win_reason')}) | "
                f"turns={res.get('turns')} steps={res.get('steps')} | "
                f"yrp2_ok={(replay_verify or {}).get('ok')}",
                flush=True,
            )

        round_rec = {
            "round": r_num,
            "standings": round_standings,
            "telemetry": round_telemetry,
            "submissions": round_submissions,
            "games": round_games,
        }
        round_records.append(round_rec)

        # Write post-round sanitized review.json
        post_review = _build_sanitized_review(round_records)
        (round_dir / "review.json").write_text(
            json.dumps(post_review, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    summary = {
        "schema": "cricketarena-ygo-mirror-summary-v1",
        "generated_utc": _utc_now(),
        "mode": "dry-run" if args.dry_run else "live-api",
        "model": "offline-mock-agent" if args.dry_run else api_cfg["model"],
        "endpoint": "offline://dry-run" if args.dry_run else api_cfg["endpoint_safe"],
        "sandbox": sandbox,
        "banlist": catalog.banlist_name,
        "seats": list(seats),
        "rounds_count": args.rounds,
        "games_per_round": args.games_per_round,
        "base_seed": args.seed,
        "out_dir": str(out_dir),
        "overall_standings": overall_standings,
        "rounds": round_records,
    }
    (out_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (out_dir / "REPORT.md").write_text(_render_report_md(summary), encoding="utf-8")
    print(f"\nMirror tournament complete! Summary: {out_dir / 'summary.json'} | Report: {out_dir / 'REPORT.md'}", flush=True)
    return summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="Fresh output directory for tournament artifacts")
    parser.add_argument("--rounds", type=int, default=2, help="Number of rounds (default: 2)")
    parser.add_argument("--games-per-round", type=int, default=2, help="Games per round, swapping Going First/Second (default: 2)")
    parser.add_argument("--seed", type=int, default=42, help="Base PRNG seed (default: 42)")
    parser.add_argument("--seats", default=",".join(DEFAULT_SEATS), help="Comma-separated two seat names")
    parser.add_argument("--model", help="Override DeepSeek/OpenAI model (default: DEEPSEEK_MODEL or deepseek-chat)")
    parser.add_argument("--base-url", help="Override API base URL (default: DEEPSEEK_BASE_URL / OPENAI_BASE_URL / https://api.deepseek.com)")
    parser.add_argument("--max-turns", type=int, default=24, help="Max LLM tool-calling turns per seat per round (default: 24)")
    parser.add_argument("--max-tokens", type=int, default=16384, help="Max completion tokens per API call (default: 16384)")
    parser.add_argument("--timeout", type=int, default=120, help="HTTP timeout per API call in seconds (default: 120)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--sandbox", dest="sandbox", action="store_true", default=None, help="Use Linux namespace/seccomp sandbox (default)")
    mode.add_argument("--trusted-local", dest="sandbox", action="store_false", help="Disable Linux sandbox (trusted local testing only)")
    parser.add_argument("--dry-run", action="store_true", help="Run offline mock agents exercising all tools & 2-round matches without API calls")
    return parser


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.rounds < 1:
        parser.error("--rounds must be >= 1")
    if args.games_per_round < 1:
        parser.error("--games-per-round must be >= 1")
    run_tournament(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
