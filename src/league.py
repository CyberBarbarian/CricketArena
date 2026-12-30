"""Operate an EDH coding league. 'run' explicitly invokes configured paid clients."""
import argparse
import asyncio
import inspect
import json
import os
import re
import sqlite3
import sys
import tempfile
import time
import urllib.request
from contextlib import closing, redirect_stdout
from pathlib import Path

from analytics import write_round_analytics
from arena import ROOT, check, encode, main, read, seat_deadlines
from fixtures.exercise import DECKS
from harness import (
    _MAX_SYNC_FILE_BYTES,
    _PLATFORM_ENTRIES,
    _SKIP_DIRS,
    _is_link,
    _rmtree_retry,
    _sync_back,
    command,
    compact_review_rounds,
    develop,
    doctor,
    prepare,
    season_fingerprint,
)
from judge import play_round
from portal import data, export

_OFFLINE_CLIENT = """import json, subprocess, sys
from pathlib import Path

name = sys.argv[1]
deck = json.loads(sys.argv[2])
window = json.loads(Path("window.json").read_bytes())
if window["round"] > 1:
    previous = json.loads(Path("review.json").read_bytes())[-1]
    assert len(previous["results"]) >= 1
    assert "timelines" not in previous
    assert "decks" in previous and "wins" in previous
    if previous["wins"][name] < len(previous["results"]):
        land = max(deck["main"], key=deck["main"].get)
        other = next(k for k, n in reversed(deck["main"].items()) if n == 1)
        del deck["main"][other]
        deck["main"][land] += 1
    with Path("bot/main.py").open("a", encoding="utf-8") as fp:
        fp.write(f"\\n# Revision after round {previous['round']}\\n")
Path("deck.json").write_text(json.dumps(deck), encoding="utf-8")
subprocess.run([sys.executable, "arena_cli.py", "submit"], check=True)
"""


def _is_harmless_proactor_reset(context: dict) -> bool:
    """Return True ONLY for Windows Proactor _ProactorBasePipeTransport._call_connection_lost
    ConnectionResetError (WinError 10054) cleanup noise."""
    exc = context.get("exception")
    if not isinstance(exc, ConnectionResetError):
        return False
    if getattr(exc, "winerror", None) != 10054:
        return False
    handle = context.get("handle")
    callback = getattr(handle, "_callback", None) if handle is not None else None
    qualname = getattr(callback, "__qualname__", "") or ""
    if "_ProactorBasePipeTransport._call_connection_lost" in qualname:
        return True
    if callback is None:
        message = str(context.get("message") or "")
        if "_ProactorBasePipeTransport._call_connection_lost" in message:
            return True
    return False


def _install_proactor_exception_handler(loop: asyncio.AbstractEventLoop | None = None) -> bool:
    """Install a narrow exception handler on Windows ProactorEventLoop that suppresses
    ONLY harmless _ProactorBasePipeTransport._call_connection_lost WinError 10054 noise."""
    if os.name != "nt":
        return False
    if loop is None:
        loop = asyncio.get_running_loop()
    proactor_cls = getattr(asyncio, "ProactorEventLoop", None)
    if proactor_cls is None or not isinstance(loop, proactor_cls):
        return False
    previous = loop.get_exception_handler()
    if getattr(previous, "_arena_proactor_10054_filter", False):
        return True

    def _handler(active_loop, context):
        if _is_harmless_proactor_reset(context):
            return
        if previous is not None:
            previous(active_loop, context)
        else:
            active_loop.default_exception_handler(context)

    _handler._arena_proactor_10054_filter = True
    loop.set_exception_handler(_handler)
    return True


def cli(home, *args):
    return main(["--db", str(home / "season.sqlite"), *map(str, args)], errors=True)


async def settle(home, early=False, *, quiet=False):
    _install_proactor_exception_handler()
    home = Path(home)
    current = data(home)["rounds"][-1]
    number = current["round"]
    if current["state"] in ("open", "expired"):
        cli(home, "freeze", number, *(["--early"] if early else []))
    destination = home / f"round-{number}"
    if quiet:
        with redirect_stdout(sys.stderr):
            verdict = await play_round(home / "season.sqlite", number, destination)
    else:
        verdict = await play_round(home / "season.sqlite", number, destination)
    report = cli(home, "publish", number, verdict["results"])
    (destination / "review.json").write_bytes(encode(report))
    write_round_analytics(home, number)
    exported = export(home)
    if not quiet:
        print("Round", number, report["wins"], exported, flush=True)
    return report


def _default_ca_runs_dir() -> Path:
    if os.name == "nt":
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            return Path(local_app) / "ca-runs"
    return Path(tempfile.gettempdir()) / "ca-runs"


def _read_json_safe(path: Path):
    if not path.is_file() or _is_link(path):
        return None
    try:
        return read(path)
    except (OSError, ValueError, TypeError):
        return None


def _broker_is_alive(win: dict) -> bool:
    url = win.get("broker_url")
    token = win.get("broker_token")
    if not isinstance(url, str) or not isinstance(token, str) or not token:
        return False
    clean_url = url.strip()
    if not re.fullmatch(r"http://127\.0\.0\.1:\d+", clean_url):
        return False
    req = urllib.request.Request(
        f"{clean_url}/status",
        headers={"Authorization": f"Bearer {token}"},
        method="GET",
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=0.5) as resp:
            if resp.status != 200:
                return False
            body = json.loads(resp.read(65536).decode("utf-8"))
            return (
                isinstance(body, dict)
                and body.get("ok") is True
                and body.get("player") == win.get("player")
                and body.get("round") == win.get("round")
            )
    except Exception:
        return False


def _iter_stage_contestant_files(stage_dir: Path):
    stage_root = stage_dir.resolve()

    def _walk_sub(sub_dir: Path, rel_prefix: str):
        for root, dirs, files in os.walk(sub_dir, followlinks=False):
            root_path = Path(root)
            rel_root = root_path.relative_to(sub_dir)
            kept = []
            for d in dirs:
                dp = root_path / d
                if d in _SKIP_DIRS or _is_link(dp):
                    continue
                try:
                    if not dp.resolve().is_relative_to(stage_root):
                        continue
                except OSError:
                    continue
                kept.append(d)
            dirs[:] = kept
            for f in sorted(files):
                sp = root_path / f
                if _is_link(sp) or not sp.is_file():
                    continue
                try:
                    if not sp.resolve().is_relative_to(stage_root):
                        continue
                    if sp.stat().st_size > _MAX_SYNC_FILE_BYTES:
                        continue
                except OSError:
                    continue
                rel = (Path(rel_prefix) / rel_root / f).as_posix()
                yield rel, sp

    src_bot = stage_dir / "bot"
    if src_bot.is_dir() and not _is_link(src_bot):
        yield from _walk_sub(src_bot, "bot")

    for item in sorted(stage_dir.iterdir(), key=lambda p: p.name):
        name = item.name
        if name == "bot" or name in _PLATFORM_ENTRIES or name.startswith("SUBMIT-"):
            continue
        if name in _SKIP_DIRS or name.startswith(".") or _is_link(item):
            continue
        try:
            if not item.resolve().is_relative_to(stage_root):
                continue
        except OSError:
            continue
        if item.is_file():
            try:
                if item.stat().st_size > _MAX_SYNC_FILE_BYTES:
                    continue
            except OSError:
                continue
            yield name, item
        elif item.is_dir():
            yield from _walk_sub(item, name)


def _inspect_stage_sync(stage_dir: Path, persistent: Path) -> dict:
    valid_workspace = stage_dir.is_dir() and not _is_link(stage_dir)
    if valid_workspace and (persistent / "bot" / "main.py").is_file():
        src_bot = stage_dir / "bot"
        if src_bot.is_dir() and not _is_link(src_bot) and not (src_bot / "main.py").is_file():
            valid_workspace = False

    missing: list[str] = []
    newer: list[str] = []
    older: list[str] = []
    if valid_workspace:
        for rel, src in _iter_stage_contestant_files(stage_dir):
            dst = persistent / rel
            if not dst.is_file() or _is_link(dst):
                missing.append(rel)
                continue
            try:
                if src.read_bytes() == dst.read_bytes():
                    continue
                src_mtime = src.stat().st_mtime
                dst_mtime = dst.stat().st_mtime
            except OSError:
                continue
            if src_mtime >= dst_mtime - 1e-6:
                newer.append(rel)
            else:
                older.append(rel)

    should_sync = valid_workspace and bool(missing or newer) and not older
    return {
        "valid_workspace": valid_workspace,
        "should_sync": should_sync,
        "missing": missing,
        "newer": newer,
        "older": older,
    }


def _is_valid_receipt_entry(val) -> bool:
    if isinstance(val, dict):
        return bool(val) and any(k in val for k in ("last", "returncode", "latency", "elapsed"))
    if isinstance(val, str):
        return bool(val.strip())
    return False


def _reconstruct_player_receipt(
    home: Path,
    round_dir: Path,
    number: int,
    player: str,
    *,
    approx_start: float | None,
    db_entry: tuple[str, int] | None,
    stage_dir: Path | None = None,
) -> dict:
    lat_raw = _read_json_safe(round_dir / f"{player}.latency.json")
    lat_summary = None
    elapsed = None
    if isinstance(lat_raw, dict):
        lat_summary = {k: v for k, v in lat_raw.items() if k != "events"}
        obs = lat_raw.get("observed_seconds")
        if isinstance(obs, (int, float)) and not isinstance(obs, bool):
            elapsed = round(max(0.0, float(obs)), 2)
        else:
            st = lat_raw.get("started_unix")
            end = lat_raw.get("observed_until_unix")
            if isinstance(st, (int, float)) and isinstance(end, (int, float)):
                elapsed = round(max(0.0, float(end) - float(st)), 2)
            elif isinstance(st, (int, float)) and isinstance(lat_raw.get("events"), list):
                ts_vals = [
                    float(e[k])
                    for e in lat_raw["events"]
                    if isinstance(e, dict)
                    for k in ("end", "failed", "start")
                    if isinstance(e.get(k), (int, float)) and not isinstance(e.get(k), bool)
                ]
                if ts_vals:
                    elapsed = round(max(0.0, max(ts_vals) - float(st)), 2)

    last = _read_json_safe(home / "work" / player / f"receipt-{number}.json")
    if not isinstance(last, dict) and stage_dir is not None:
        last = _read_json_safe(stage_dir / f"receipt-{number}.json")
    if not isinstance(last, dict):
        if db_entry is not None:
            digest, received = db_entry
            last = {
                "player": player,
                "round": number,
                "sha256": digest,
                "received_unix": received,
            }
        else:
            last = {"error": "no submission recorded"}

    if elapsed is None and approx_start is not None:
        rec_ts = last.get("received_unix") if isinstance(last, dict) else None
        if isinstance(rec_ts, (int, float)) and not isinstance(rec_ts, bool):
            elapsed = round(max(0.0, float(rec_ts) - approx_start), 2)

    return {
        "returncode": None,
        **({"latency": lat_summary} if lat_summary is not None else {}),
        "restarts": 0,
        "stream_restarts": 0,
        "continuations": 0,
        "elapsed": elapsed,
        "last": last,
        "recovered": True,
    }


async def recover(home, *, dry_run=False, no_settle=False, ca_runs_dir=None) -> dict:
    """Safely recover an interrupted round: sync/clean matched orphaned ca-seat-* dirs,
    rebuild missing/incomplete receipts.json, and optionally freeze + settle."""
    _install_proactor_exception_handler()
    home = Path(home).resolve()
    db_path = home / "season.sqlite"
    check(db_path.is_file(), "initialize a season first")

    with closing(sqlite3.connect(db_path)) as conn:
        cfg_row = conn.execute("SELECT config FROM season").fetchone()
        check(cfg_row is not None, "initialize a season first")
        cfg = json.loads(cfg_row[0])
        players = list(cfg["players"])
        latest_row = conn.execute(
            "SELECT id, deadline, plan, report FROM rounds ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if latest_row is None:
            return {
                "home": str(home),
                "round": None,
                "state": None,
                "dry_run": bool(dry_run),
                "no_settle": bool(no_settle),
                "orphans_matched": [],
                "orphans_synced": [],
                "orphans_removed": [],
                "orphans_skipped": [],
                "receipts_action": "none",
                "receipts_rebuilt_players": [],
                "submitted": [],
                "missing_submissions": list(players),
                "ready_to_settle": False,
                "settled": False,
                "action": "no_rounds",
            }
        number, base_deadline, plan_json, report_json = latest_row
        deadlines = seat_deadlines(conn, number, players, base_deadline)
        if report_json and not plan_json:
            state = "void"
        elif report_json:
            state = "review"
        elif plan_json:
            state = "frozen"
        elif time.time() >= max(deadlines.values()):
            state = "expired"
        else:
            state = "open"

        db_entries_by_player: dict[str, list[tuple[str, int]]] = {}
        for p, digest, received in conn.execute(
            "SELECT player, digest, received FROM entries WHERE round=? ORDER BY id ASC",
            (number,),
        ):
            db_entries_by_player.setdefault(p, []).append((digest, received))
        latest_db_entry = {p: rows[-1] for p, rows in db_entries_by_player.items() if rows}

        prior_plan_ids: dict[int, str] = {}
        prior_frozen_entries: dict[int, dict[str, str]] = {}
        has_prior_plan = False
        for r_id, p_json in conn.execute(
            "SELECT id, plan FROM rounds WHERE id < ? AND plan IS NOT NULL ORDER BY id ASC",
            (number,),
        ):
            has_prior_plan = True
            plan_obj = json.loads(p_json)
            if isinstance(plan_obj.get("plan_id"), str):
                prior_plan_ids[r_id] = plan_obj["plan_id"]
            if isinstance(plan_obj.get("entries"), dict):
                prior_frozen_entries[r_id] = dict(plan_obj["entries"])

    if state in ("review", "void"):
        submitted = sorted(latest_db_entry.keys())
        return {
            "home": str(home),
            "round": number,
            "state": state,
            "initial_state": state,
            "dry_run": bool(dry_run),
            "no_settle": bool(no_settle),
            "orphans_matched": [],
            "orphans_synced": [],
            "orphans_removed": [],
            "orphans_skipped": [],
            "receipts_action": "unchanged",
            "receipts_rebuilt_players": [],
            "submitted": submitted,
            "missing_submissions": sorted(set(players) - set(submitted)),
            "ready_to_settle": False,
            "settled": False,
            "already_complete": True,
        }

    round_dir = home / f"round-{number}"
    runs_dir = Path(ca_runs_dir).resolve() if ca_runs_dir is not None else _default_ca_runs_dir()
    expected_tag = season_fingerprint(home)
    budget_minutes = cfg.get("revision_minutes" if has_prior_plan else "initial_minutes")
    approx_start = (
        float(base_deadline) - float(budget_minutes) * 60.0
        if isinstance(budget_minutes, (int, float))
        else None
    )

    stage_meta_by_player: dict[str, dict] = {}
    if round_dir.is_dir():
        for p in players:
            meta_path = round_dir / f"{p}.stage.json"
            meta = _read_json_safe(meta_path)
            if (
                isinstance(meta, dict)
                and meta.get("player") == p
                and meta.get("round") == number
                and meta.get("season_tag") in (None, expected_tag)
            ):
                stage_meta_by_player[p] = {**meta, "_path": meta_path}

    orphans_matched: list[dict] = []
    orphans_synced: list[dict] = []
    orphans_removed: list[str] = []
    orphans_skipped: list[dict] = []
    matched_stage_by_player: dict[str, Path] = {}

    if runs_dir.is_dir():
        candidates_by_player: dict[str, list[tuple[Path, dict, bool]]] = {}
        for cand in sorted(runs_dir.iterdir(), key=lambda p: p.name):
            if not cand.is_dir() or _is_link(cand) or not cand.name.startswith("ca-seat-"):
                continue
            win = _read_json_safe(cand / "window.json")
            if not isinstance(win, dict):
                orphans_skipped.append({"dir": cand.name, "reason": "invalid_window"})
                continue
            if type(win.get("round")) is not int or win["round"] != number:
                orphans_skipped.append({"dir": cand.name, "reason": "round_mismatch"})
                continue
            player = win.get("player")
            if not isinstance(player, str) or player not in players:
                orphans_skipped.append({"dir": cand.name, "reason": "player_mismatch"})
                continue
            if "seats_count" in win and win["seats_count"] != len(players):
                orphans_skipped.append({"dir": cand.name, "reason": "seats_count_mismatch"})
                continue
            win_deadline = win.get("deadline_unix")
            if not isinstance(win_deadline, (int, float)) or isinstance(win_deadline, bool):
                orphans_skipped.append({"dir": cand.name, "reason": "deadline_mismatch"})
                continue
            if (
                abs(float(win_deadline) - float(base_deadline)) > 1e-3
                and abs(float(win_deadline) - float(deadlines[player])) > 1e-3
            ):
                orphans_skipped.append({"dir": cand.name, "reason": "deadline_mismatch"})
                continue

            win_tag = win.get("season_tag")
            if win_tag is not None and win_tag != expected_tag:
                orphans_skipped.append({"dir": cand.name, "reason": "season_tag_mismatch"})
                continue

            meta = stage_meta_by_player.get(player)
            if meta and meta.get("stage_dir") and cand.name != meta["stage_dir"]:
                orphans_skipped.append({"dir": cand.name, "reason": "stage_manifest_mismatch"})
                continue

            receipt_matched = False
            stage_receipt = _read_json_safe(cand / f"receipt-{number}.json")
            if isinstance(stage_receipt, dict) and isinstance(stage_receipt.get("sha256"), str):
                known_digests = {d for d, _ in db_entries_by_player.get(player, ())}
                if stage_receipt["sha256"] not in known_digests:
                    orphans_skipped.append({"dir": cand.name, "reason": "receipt_sha_mismatch"})
                    continue
                receipt_matched = True

            if number > 1:
                stage_review = _read_json_safe(cand / "review.json")
                if isinstance(stage_review, list):
                    mismatch = False
                    for item in stage_review:
                        if (
                            isinstance(item, dict)
                            and type(item.get("round")) is int
                            and item["round"] in prior_plan_ids
                            and isinstance(item.get("plan_id"), str)
                            and item["plan_id"] != prior_plan_ids[item["round"]]
                        ):
                            mismatch = True
                            break
                    if mismatch:
                        orphans_skipped.append({"dir": cand.name, "reason": "review_plan_mismatch"})
                        continue

                frozen_dir = cand / "frozen"
                if frozen_dir.is_dir() and not _is_link(frozen_dir):
                    frozen_mismatch = False
                    for prev_r, entries_map in prior_frozen_entries.items():
                        manifest = _read_json_safe(frozen_dir / f"round-{prev_r}" / "manifest.json")
                        if (
                            isinstance(manifest, dict)
                            and isinstance(manifest.get("sha256"), str)
                            and player in entries_map
                            and manifest["sha256"] != entries_map[player]
                        ):
                            frozen_mismatch = True
                            break
                    if frozen_mismatch:
                        orphans_skipped.append({"dir": cand.name, "reason": "frozen_manifest_mismatch"})
                        continue

            if _broker_is_alive(win):
                orphans_skipped.append({"dir": cand.name, "reason": "broker_active"})
                continue

            strong_proof = bool(
                win_tag == expected_tag
                or (meta is not None and meta.get("stage_dir") == cand.name)
                or receipt_matched
            )
            candidates_by_player.setdefault(player, []).append((cand, win, strong_proof))

        for player, cands in sorted(candidates_by_player.items()):
            chosen = None
            if len(cands) == 1:
                chosen = cands[0]
            else:
                strong = [c for c in cands if c[2]]
                if len(strong) == 1:
                    chosen = strong[0]
                    for other_cand, _, _ in cands:
                        if other_cand != chosen[0]:
                            orphans_skipped.append({"dir": other_cand.name, "reason": "ambiguous"})
                else:
                    for other_cand, _, _ in cands:
                        orphans_skipped.append(
                            {"dir": other_cand.name, "reason": "ambiguous_multiple_matches"}
                        )
                    continue

            cand, _, _ = chosen
            matched_stage_by_player[player] = cand
            persistent = home / "work" / player
            sync_info = _inspect_stage_sync(cand, persistent)
            has_conflict = not sync_info["valid_workspace"] or bool(
                sync_info["older"] and (sync_info["missing"] or sync_info["newer"])
            )
            orphans_matched.append({
                "player": player,
                "dir": cand.name,
                "would_sync": sync_info["should_sync"],
                "missing_files": len(sync_info["missing"]),
                "newer_files": len(sync_info["newer"]),
                "older_conflicts": len(sync_info["older"]),
                **({"preserved_due_to_conflict": True} if has_conflict else {}),
            })
            if sync_info["should_sync"]:
                if not dry_run:
                    _sync_back(cand, persistent)
                    orphans_synced.append({"player": player, "dir": cand.name})
            if not dry_run and not has_conflict:
                _rmtree_retry(cand)
                orphans_removed.append(cand.name)
                meta = stage_meta_by_player.get(player)
                if meta is not None and meta.get("stage_dir") == cand.name:
                    rt_name = meta.get("runtime_dir")
                    if (
                        isinstance(rt_name, str)
                        and rt_name.startswith("ca-rt-")
                        and "/" not in rt_name
                        and "\\" not in rt_name
                    ):
                        rt_path = runs_dir / rt_name
                        if rt_path.is_dir() and not _is_link(rt_path):
                            _rmtree_retry(rt_path)
                    meta["_path"].unlink(missing_ok=True)

    active_brokers = [item["dir"] for item in orphans_skipped if item.get("reason") == "broker_active"]
    receipts_path = round_dir / "receipts.json"
    existing_existed = receipts_path.is_file() and not _is_link(receipts_path)
    existing_receipts = _read_json_safe(receipts_path) if existing_existed else None
    receipts_rebuilt_players: list[str] = []

    if active_brokers:
        receipts_action = "skipped_broker_active"
    elif isinstance(existing_receipts, dict) and all(
        p in existing_receipts and _is_valid_receipt_entry(existing_receipts[p]) for p in players
    ):
        receipts_action = "preserved"
    else:
        merged = {}
        if isinstance(existing_receipts, dict):
            for k, v in existing_receipts.items():
                if _is_valid_receipt_entry(v):
                    merged[k] = v
        for p in players:
            if p in merged:
                continue
            merged[p] = _reconstruct_player_receipt(
                home,
                round_dir,
                number,
                p,
                approx_start=approx_start,
                db_entry=latest_db_entry.get(p),
                stage_dir=matched_stage_by_player.get(p) if dry_run else None,
            )
            receipts_rebuilt_players.append(p)
        if dry_run:
            receipts_action = "would_rebuild" if not existing_existed else "would_repair"
        else:
            round_dir.mkdir(parents=True, exist_ok=True)
            receipts_path.write_bytes(encode(merged))
            receipts_action = "rebuilt" if not existing_existed else "repaired"

    status = cli(home, "status", number)
    submitted = sorted(status["entries"].keys())
    missing_submissions = sorted(set(players) - set(submitted))
    all_submitted = len(missing_submissions) == 0
    ready_to_settle = all_submitted and not active_brokers

    settled = False
    wins = None
    final_state = state
    if ready_to_settle and not dry_run and not no_settle:
        if "quiet" in inspect.signature(settle).parameters:
            report = await settle(home, early=True, quiet=True)
        else:
            report = await settle(home, early=True)
        settled = True
        if isinstance(report, dict):
            wins = report.get("wins")
        final_state = "review"

    return {
        "home": str(home),
        "round": number,
        "state": final_state,
        "initial_state": state,
        "dry_run": bool(dry_run),
        "no_settle": bool(no_settle),
        "active_brokers": active_brokers,
        "orphans_matched": orphans_matched,
        "orphans_synced": orphans_synced,
        "orphans_removed": orphans_removed,
        "orphans_skipped": orphans_skipped,
        "receipts_action": receipts_action,
        "receipts_rebuilt_players": receipts_rebuilt_players,
        "submitted": submitted,
        "missing_submissions": missing_submissions,
        "ready_to_settle": ready_to_settle,
        "settled": settled,
        **({"wins": wins} if wins is not None else {}),
    }


async def conduct(home, rounds, specs=None, *, season_config=None):
    _install_proactor_exception_handler()
    home = Path(home)
    season_cfg_path = Path(season_config) if season_config is not None else ROOT / "configs" / "season.json"
    offline = specs is None

    if not (home / "season.sqlite").exists():
        cfg = read(season_cfg_path)
        n_players = len(cfg["players"])
        check(n_players in (2, 4), "season players must have length 2 or 4")
        if offline:
            names = list(DECKS[:n_players])
            title = "两套牌 · 本地演练" if n_players == 2 else "四套牌 · 本地演练"
            cfg.update(players=names, title=title)
        else:
            names = list(specs)
            check(cfg["players"] == names, "clients must match season players")
            default_title = "CricketArena · 1v1 EDH" if n_players == 2 else "CricketArena · EDH"
            cfg.setdefault("title", default_title)
        home.mkdir(parents=True, exist_ok=True)
        (home / "config.json").write_bytes(encode(cfg))
        cli(home, "init", "--config", home / "config.json")
    else:
        existing_players = data(home)["players"]
        names = existing_players if offline else list(specs)

    seats_count = len(names)
    if offline:
        commands = {}
        for idx, p in enumerate(names):
            deck_name = p if p in DECKS else DECKS[idx]
            deck_json = (ROOT / "src" / "fixtures" / f"{deck_name}.json").read_text(encoding="utf-8")
            commands[p] = [sys.executable, "-c", _OFFLINE_CLIENT, p, deck_json]
        versions = {p: "offline fixture" for p in names}
    else:
        versions = doctor(specs)
        check(all(v["available"] for v in versions.values()), str(versions))
        commands = {p: sum(command(specs[p]), []) for p in names}

    for _ in range(rounds):
        season = data(home)
        check(season["players"] == names, "wrong season")
        number = len(season["rounds"]) + 1
        # Strip heavy frontend timelines from contestant review.json while keeping public results/decks/wins.
        previous = compact_review_rounds(home, [r for r in season["rounds"] if r["state"] == "review"])
        check(not season["rounds"] or season["rounds"][-1]["state"] in ("review", "void"),
              "unfinished round: inspect receipts and use settle or arena.py")
        for p in names:
            prepare(home, p, number, previous, seats_count=seats_count)
        directory = home / f"round-{number}"
        directory.mkdir(exist_ok=True)
        (directory / "clients.json").write_bytes(encode(versions))
        window = cli(home, "open")
        window["seats_count"] = seats_count
        print("Development window", window, flush=True)
        outcomes = await asyncio.gather(
            *(develop(
                home,
                window,
                p,
                commands[p],
                spec=None if offline else specs[p],
                seats_count=seats_count,
            ) for p in names),
            return_exceptions=True,
        )
        results = {p: str(v) if isinstance(v, BaseException) else v for p, v in zip(names, outcomes)}
        (directory / "receipts.json").write_bytes(encode(results))
        status = cli(home, "status", number)
        check(set(status["entries"]) == set(names), f"missing submission, inspect {directory}/receipts.json")
        await settle(home, early=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    doc = sub.add_parser("doctor")
    doc.add_argument("--clients-config", type=Path, default=ROOT / "configs" / "clients.json")
    doc.add_argument("--season-config", type=Path, default=ROOT / "configs" / "season.json")
    for mode in ("rehearse", "run", "settle"):
        op = sub.add_parser(mode)
        op.add_argument("home", type=Path)
        if mode != "settle":
            op.add_argument("--rounds", type=int, default=2 if mode == "rehearse" else 1)
            op.add_argument("--season-config", type=Path, default=ROOT / "configs" / "season.json")
            op.add_argument("--clients-config", type=Path, default=ROOT / "configs" / "clients.json")
    rec = sub.add_parser("recover")
    rec.add_argument("home", type=Path)
    rec.add_argument("--dry-run", action="store_true")
    rec.add_argument("--no-settle", action="store_true")
    rec.add_argument("--ca-runs-dir", type=Path, default=None)
    args = parser.parse_args()
    if args.mode == "doctor":
        print(json.dumps(doctor(read(args.clients_config)), indent=2))
    elif args.mode == "settle":
        asyncio.run(settle(args.home.resolve()))
    elif args.mode == "recover":
        summary = asyncio.run(
            recover(
                args.home.resolve(),
                dry_run=args.dry_run,
                no_settle=args.no_settle,
                ca_runs_dir=args.ca_runs_dir,
            )
        )
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        check(args.rounds > 0, "rounds must be positive")
        specs = read(args.clients_config) if args.mode == "run" else None
        asyncio.run(conduct(args.home.resolve(), args.rounds, specs, season_config=args.season_config))
