"""Structured post-round research analytics and longitudinal season summary CSV."""
import argparse
import base64
import csv
import hashlib
import json
import re
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path

from arena import check, encode, read

_LOSS_LINE_RE = re.compile(r"^T\d+\s+(\S+)\s+playerLost(?:\s+\(([^)]*)\))?$")
_FORFEIT_LINE_RE = re.compile(r"^T\d+\s+(\S+)\s+forfeit\s+(\S+)$")

SUMMARY_COLUMNS = (
    "round",
    "player",
    "games",
    "wins",
    "draws",
    "win_rate",
    "mean_placement",
    "forfeits_count",
    "mean_turns",
    "mean_steps",
    "commanders",
    "commander_changed",
    "cards_added",
    "cards_removed",
    "jaccard_distance",
    "bot_files_count",
    "bot_total_bytes",
    "main_py_lines",
    "bot_changed",
    "decision_count",
    "decision_ms_mean",
    "decision_ms_max",
    "dev_elapsed",
    "dev_effective_seconds",
    "dev_credited_seconds",
    "dev_attempts",
    "dev_retries",
    "dev_restarts",
    "dev_input_tokens",
    "dev_cached_tokens",
    "dev_output_tokens",
    "dev_reasoning_tokens",
    "dev_tokens",
)


def _deck_multiset(deck: dict) -> Counter:
    counts = Counter()
    for name, qty in (deck.get("main") or {}).items():
        counts[name] += int(qty)
    for name in deck.get("commanders") or ():
        counts[name] += 1
    return counts


def compute_deck_changes(curr_deck: dict, prev_deck: dict | None) -> dict | None:
    if prev_deck is None:
        return None
    c_curr = _deck_multiset(curr_deck)
    c_prev = _deck_multiset(prev_deck)
    added = sum((c_curr - c_prev).values())
    removed = sum((c_prev - c_curr).values())
    inter = sum((c_curr & c_prev).values())
    union = sum((c_curr | c_prev).values())
    jaccard_dist = round(1.0 - (inter / union), 6) if union > 0 else 0.0
    cmd_changed = sorted(curr_deck.get("commanders") or ()) != sorted(prev_deck.get("commanders") or ())
    return {
        "cards_added": added,
        "cards_removed": removed,
        "jaccard_distance": jaccard_dist,
        "commander_changed": cmd_changed,
    }


def compute_bot_stats(curr_files: dict, prev_files: dict | None) -> dict:
    total_bytes = 0
    main_py_lines = 0
    for rel_path, b64 in (curr_files or {}).items():
        raw = base64.b64decode(b64)
        total_bytes += len(raw)
        if rel_path == "main.py":
            main_py_lines = len(raw.decode("utf-8", errors="replace").splitlines())
    changed = None if prev_files is None else bool(curr_files != prev_files)
    return {
        "files_count": len(curr_files or {}),
        "total_bytes": total_bytes,
        "main_py_lines": main_py_lines,
        "changed_vs_prev_round": changed,
    }


def extract_development_stats(receipts: dict | None, player: str) -> dict | None:
    if not isinstance(receipts, dict) or player not in receipts:
        return None
    rec = receipts[player]
    if not isinstance(rec, dict):
        return {
            "elapsed": None,
            "effective_seconds": None,
            "credited_seconds": None,
            "attempts": None,
            "retries": None,
            "restarts": None,
            "tokens": None,
            "error": str(rec),
        }
    lat = rec.get("latency") if isinstance(rec.get("latency"), dict) else {}
    elapsed = rec.get("elapsed")
    credited = lat.get("credited_seconds", rec.get("credited_seconds"))
    if credited is None and isinstance(elapsed, (int, float)):
        credited = 0.0
    effective = lat.get("effective_seconds", rec.get("effective_seconds"))
    if effective is None and isinstance(elapsed, (int, float)):
        effective = round(max(0.0, float(elapsed) - float(credited or 0.0)), 3)
    attempts = lat.get("attempts", rec.get("attempts"))
    retries = lat.get("retries", rec.get("retries"))
    restarts = rec.get("restarts")
    raw_tokens = rec.get("tokens")
    if raw_tokens is None:
        raw_tokens = lat.get("tokens")
    if raw_tokens is None and isinstance(rec.get("usage"), dict):
        raw_tokens = rec["usage"]

    tokens = None
    breakdown = None
    if isinstance(raw_tokens, dict):
        has_usage = raw_tokens.get("usage_events", 1) > 0 or any(
            isinstance(raw_tokens.get(k), int) and raw_tokens.get(k, 0) > 0
            for k in ("total_tokens", "tokens", "input_tokens", "output_tokens")
        )
        if has_usage:
            total = raw_tokens.get("total_tokens", raw_tokens.get("tokens"))
            if isinstance(total, (int, float)) and not isinstance(total, bool):
                tokens = int(total)
            breakdown = {
                k: int(raw_tokens[k])
                for k in ("input_tokens", "cached_tokens", "output_tokens", "reasoning_tokens", "total_tokens", "usage_events")
                if isinstance(raw_tokens.get(k), (int, float)) and not isinstance(raw_tokens.get(k), bool)
            }
    elif isinstance(raw_tokens, (int, float)) and not isinstance(raw_tokens, bool):
        tokens = int(raw_tokens)

    out = {
        "elapsed": elapsed,
        "effective_seconds": effective,
        "credited_seconds": credited,
        "attempts": attempts,
        "retries": retries,
        "restarts": restarts,
        "tokens": tokens,
    }
    if breakdown:
        out["token_breakdown"] = breakdown
    return out


def _load_frozen_entries(conn: sqlite3.Connection, round_num: int, plan: dict) -> dict[str, dict]:
    loaded = {}
    entries_map = plan.get("entries") or {}
    decks_map = plan.get("decks") or {}
    for player, digest in entries_map.items():
        row = conn.execute(
            "SELECT payload FROM entries WHERE round=? AND player=? AND digest=? ORDER BY id DESC LIMIT 1",
            (round_num, player, digest),
        ).fetchone()
        if row is not None:
            blob = row[0]
            check(hashlib.sha256(blob).hexdigest() == digest,
                  f"frozen entry checksum mismatch for round {round_num} player {player}")
            loaded[player] = json.loads(blob)
        elif player in decks_map:
            loaded[player] = {"deck": decks_map[player], "files": {}}
    return loaded


def _parse_public_log_signals(public_log: list[str]):
    loss_reasons: dict[str, dict] = {}
    log_forfeits: dict[str, str] = {}
    for line in public_log or ():
        if not isinstance(line, str):
            continue
        fm = _FORFEIT_LINE_RE.match(line.strip())
        if fm:
            log_forfeits.setdefault(fm.group(1), fm.group(2))
            continue
        lm = _LOSS_LINE_RE.match(line.strip())
        if lm:
            player = lm.group(1)
            detail = lm.group(2) or ""
            info = loss_reasons.setdefault(player, {
                "commander_damage": False,
                "poison": False,
                "empty_library": False,
                "life": None,
            })
            for part in (p.strip() for p in detail.split(";") if p.strip()):
                if part.startswith("cmd_dmg="):
                    try:
                        val = int(part[len("cmd_dmg="):].split()[0])
                        if val >= 21:
                            info["commander_damage"] = True
                    except ValueError:
                        info["commander_damage"] = True
                elif part == "empty_library":
                    info["empty_library"] = True
                elif part.startswith("poison="):
                    try:
                        if int(part[len("poison="):]) >= 10:
                            info["poison"] = True
                    except ValueError:
                        info["poison"] = True
                elif part.startswith("life="):
                    try:
                        info["life"] = int(part[len("life="):])
                    except ValueError:
                        pass
    return loss_reasons, log_forfeits


def _compute_placements(seats: list[str], winner: str | None, elim_step: dict[int, int], final_step: int) -> dict[str, int]:
    scores = {}
    for idx, player in enumerate(seats):
        if winner is not None and player == winner:
            scores[player] = (2, 0)
        elif idx not in elim_step:
            scores[player] = (1, final_step)
        else:
            scores[player] = (0, elim_step[idx])
    return {
        player: 1 + sum(1 for other in seats if scores[other] > scores[player])
        for player in seats
    }


def _classify_seat_loss(
    seat_idx: int,
    player: str,
    *,
    elim_at: int | None,
    conceded_step: dict[int, int],
    forfeits: dict[str, str],
    final_seat_info: dict | None,
    log_loss_info: dict | None,
    tracked_cmd_dmg_max: int,
    tracked_poison: int,
    tracked_life: int,
) -> str:
    if (elim_at is not None and conceded_step.get(seat_idx) == elim_at) or player in forfeits:
        if conceded_step.get(seat_idx) == elim_at or elim_at is None:
            return "forfeit"

    has_cmd = tracked_cmd_dmg_max >= 21
    if final_seat_info and isinstance(final_seat_info.get("commander_damage"), list):
        if any(isinstance(e, dict) and isinstance(e.get("damage"), int) and e["damage"] >= 21
               for e in final_seat_info["commander_damage"]):
            has_cmd = True
    if log_loss_info and log_loss_info.get("commander_damage"):
        has_cmd = True
    if has_cmd:
        return "commander_damage"

    has_poison = tracked_poison >= 10
    if final_seat_info and isinstance(final_seat_info.get("poison"), int) and final_seat_info["poison"] >= 10:
        has_poison = True
    if log_loss_info and log_loss_info.get("poison"):
        has_poison = True
    if has_poison:
        return "poison"

    has_empty_lib = False
    if final_seat_info and final_seat_info.get("drew_from_empty"):
        has_empty_lib = True
    if log_loss_info and log_loss_info.get("empty_library"):
        has_empty_lib = True
    if has_empty_lib:
        return "empty_library"

    life = tracked_life
    if final_seat_info and isinstance(final_seat_info.get("life"), int):
        life = final_seat_info["life"]
    elif log_loss_info and isinstance(log_loss_info.get("life"), int):
        life = log_loss_info["life"]
    if life <= 0:
        return "life_zero"

    if player in forfeits:
        return "forfeit"
    return "alternate_win"


def _analyze_game(game_plan: dict, game_report: dict, game_dir: Path) -> dict:
    game_id = game_plan["id"]
    seed = game_plan["seed"]
    seats = list(game_plan["seats"])
    n_seats = len(seats)
    winner = game_report["winner"]
    public_log = game_report.get("public_log") or []
    log_losses, log_forfeits = _parse_public_log_signals(public_log)

    turns = 1
    steps = 0
    elim_step: dict[int, int] = {}
    conceded_step: dict[int, int] = {}
    forfeits: dict[str, str] = {}
    tracked_life = [40] * n_seats
    tracked_poison = [0] * n_seats
    cmd_root: dict[int, int] = {}
    cmd_damage: Counter = Counter()

    trace_path = game_dir / "trace.jsonl"
    if trace_path.is_file():
        with trace_path.open("rb") as stream:
            first = stream.readline()
            if first:
                info = json.loads(first)
                decks = info.get("decks") or []
                obj_cursor = 0
                for seat_decks in decks:
                    for _ in seat_decks.get("commanders") or ():
                        cmd_root[obj_cursor] = obj_cursor
                        obj_cursor += 1
                    for count in (seat_decks.get("main") or {}).values():
                        obj_cursor += int(count)
            for raw_line in stream:
                if not raw_line.strip():
                    continue
                row = json.loads(raw_line)
                step = int(row.get("step", steps))
                steps = step
                if isinstance(row.get("turn"), int):
                    turns = row["turn"]
                for ev in row.get("events") or ():
                    if not isinstance(ev, dict):
                        continue
                    etype = ev.get("type")
                    if etype == "stepBegan" and isinstance(ev.get("turn"), int):
                        turns = ev["turn"]
                    elif etype == "lifeChanged":
                        p = ev.get("player")
                        if isinstance(p, int) and 0 <= p < n_seats and isinstance(ev.get("life"), int):
                            tracked_life[p] = ev["life"]
                    elif etype == "playerCountersAdded":
                        p = ev.get("player")
                        kind = str(ev.get("kind", "")).lower()
                        amt = ev.get("amount")
                        if isinstance(p, int) and 0 <= p < n_seats and kind == "poison" and isinstance(amt, int):
                            tracked_poison[p] += amt
                    elif etype == "zoneChanged":
                        frm = ev.get("from")
                        to = ev.get("to")
                        if isinstance(frm, int) and isinstance(to, int):
                            if frm in cmd_root:
                                cmd_root[to] = cmd_root[frm]
                            elif ev.get("from_zone") == "command":
                                cmd_root[frm] = frm
                                cmd_root[to] = frm
                    elif etype == "damage" and ev.get("combat") is True:
                        src = ev.get("source")
                        tgt = ev.get("target")
                        amt = ev.get("amount")
                        if (isinstance(src, int) and src in cmd_root and isinstance(tgt, dict)
                                and isinstance(tgt.get("player"), int) and isinstance(amt, int) and amt > 0):
                            cmd_damage[(cmd_root[src], tgt["player"])] += amt
                    elif etype == "damageBatch":
                        for hit in ev.get("hits") or ():
                            if isinstance(hit, (list, tuple)) and len(hit) == 4 and hit[3] is True:
                                src, tgt, amt, _ = hit
                                if (isinstance(src, int) and src in cmd_root and isinstance(tgt, dict)
                                        and isinstance(tgt.get("player"), int) and isinstance(amt, int) and amt > 0):
                                    cmd_damage[(cmd_root[src], tgt["player"])] += amt
                    elif etype == "playerLost":
                        p = ev.get("player")
                        if isinstance(p, int) and 0 <= p < n_seats and p not in elim_step:
                            elim_step[p] = step

                actor = row.get("actor")
                action = row.get("action")
                fault = row.get("fault")
                if isinstance(actor, int) and 0 <= actor < n_seats:
                    if isinstance(fault, str) and fault:
                        forfeits[seats[actor]] = fault
                        conceded_step[actor] = step + 1
                    elif isinstance(action, dict) and action.get("kind") == "concede":
                        conceded_step[actor] = step + 1
                        forfeits.setdefault(seats[actor], "concede")

    for p_name, fault_name in log_forfeits.items():
        forfeits.setdefault(p_name, fault_name)

    metrics_path = game_dir / "metrics.json"
    decision_ms = None
    final_seats_by_idx: dict[int, dict] = {}
    if metrics_path.is_file():
        metrics = read(metrics_path)
        if not trace_path.is_file():
            if isinstance(metrics.get("turn"), int):
                turns = metrics["turn"]
            if isinstance(metrics.get("steps"), int):
                steps = metrics["steps"]
        for s_obj in metrics.get("final_seats") or ():
            if isinstance(s_obj, dict) and isinstance(s_obj.get("seat"), int):
                final_seats_by_idx[s_obj["seat"]] = s_obj
        per_seat = metrics.get("per_seat")
        if isinstance(per_seat, dict):
            decision_ms = {}
            for player in seats:
                entry = per_seat.get(player) or {}
                cnt = int(entry.get("decision_count", 0))
                tot = float(entry.get("decision_ms_total", 0.0))
                mx = float(entry.get("decision_ms_max", 0.0))
                if entry.get("fault") and player not in forfeits:
                    forfeits[player] = str(entry["fault"])
                decision_ms[player] = {
                    "count": cnt,
                    "mean": round(tot / cnt, 3) if cnt > 0 else 0.0,
                    "max": round(mx, 3),
                }

    placements = _compute_placements(seats, winner, elim_step, steps)

    if winner is None:
        win_reason = "draw"
    else:
        winner_idx = seats.index(winner)
        opponents = [i for i in range(n_seats) if i != winner_idx]
        if trace_path.is_file():
            uneliminated = [i for i in opponents if i not in elim_step]
            if uneliminated:
                win_reason = "alternate_win"
            else:
                max_elim = max(elim_step[i] for i in opponents)
                final_losers = [i for i in opponents if elim_step[i] == max_elim]
                priority = {
                    "forfeit": 0,
                    "commander_damage": 1,
                    "poison": 2,
                    "empty_library": 3,
                    "life_zero": 4,
                    "alternate_win": 5,
                }
                reasons = []
                for idx in final_losers:
                    max_cmd = max((dmg for (_, v), dmg in cmd_damage.items() if v == idx), default=0)
                    reasons.append(_classify_seat_loss(
                        idx,
                        seats[idx],
                        elim_at=elim_step.get(idx),
                        conceded_step=conceded_step,
                        forfeits=forfeits,
                        final_seat_info=final_seats_by_idx.get(idx),
                        log_loss_info=log_losses.get(seats[idx]),
                        tracked_cmd_dmg_max=max_cmd,
                        tracked_poison=tracked_poison[idx],
                        tracked_life=tracked_life[idx],
                    ))
                win_reason = min(reasons, key=lambda r: priority[r])
        else:
            # Fallback if trace.jsonl is unavailable: inspect final opponent mentioned in public_log.
            opp_names = [seats[i] for i in opponents]
            lost_in_order = [p for p in (
                (_LOSS_LINE_RE.match(l.strip()) or _FORFEIT_LINE_RE.match(l.strip()))
                for l in public_log if isinstance(l, str)
            ) if p and p.group(1) in opp_names]
            if len({m.group(1) for m in lost_in_order}) < len(opp_names):
                win_reason = "alternate_win"
            else:
                last_loser = lost_in_order[-1].group(1)
                last_idx = seats.index(last_loser)
                win_reason = _classify_seat_loss(
                    last_idx,
                    last_loser,
                    elim_at=None,
                    conceded_step={},
                    forfeits=forfeits,
                    final_seat_info=final_seats_by_idx.get(last_idx),
                    log_loss_info=log_losses.get(last_loser),
                    tracked_cmd_dmg_max=0,
                    tracked_poison=0,
                    tracked_life=40,
                )

    return {
        "game_id": game_id,
        "seed": seed,
        "seats": seats,
        "winner": winner,
        "turns": turns,
        "steps": steps,
        "placements": placements,
        "win_reason": win_reason,
        "forfeits": forfeits,
        "decision_ms": decision_ms,
    }


def _build_round_analytics(home: Path, conn: sqlite3.Connection, number: int, players: list[str]) -> dict:
    row = conn.execute("SELECT plan, report FROM rounds WHERE id=?", (number,)).fetchone()
    check(row is not None and row[0] and row[1], f"round {number} is not settled in review state")
    plan = json.loads(row[0])
    report = json.loads(row[1])

    curr_entries = _load_frozen_entries(conn, number, plan)
    prev_entries = None
    if number > 1:
        prev_row = conn.execute("SELECT plan FROM rounds WHERE id=?", (number - 1,)).fetchone()
        if prev_row is not None and prev_row[0]:
            prev_entries = _load_frozen_entries(conn, number - 1, json.loads(prev_row[0]))

    round_dir = home / f"round-{number}"
    receipts_path = round_dir / "receipts.json"
    receipts = read(receipts_path) if receipts_path.is_file() else None

    games_stats = [
        _analyze_game(game, report["results"][game["id"]], round_dir / game["id"])
        for game in plan["games"]
    ]

    players_summary = {}
    for player in players:
        curr_entry = curr_entries.get(player) or {"deck": plan["decks"][player], "files": {}}
        prev_entry = prev_entries.get(player) if prev_entries is not None else None
        curr_deck = curr_entry["deck"]
        prev_deck = prev_entry["deck"] if prev_entry is not None else None
        curr_files = curr_entry.get("files") or {}
        prev_files = prev_entry.get("files") if prev_entry is not None else None

        p_games = [g for g in games_stats if player in g["placements"]]
        wins = int(report["wins"].get(player, sum(1 for g in p_games if g["winner"] == player)))
        mean_placement = (
            round(sum(g["placements"][player] for g in p_games) / len(p_games), 4)
            if p_games else None
        )
        forfeits_count = sum(1 for g in p_games if player in g["forfeits"])

        dec_counts = 0
        dec_total_ms = 0.0
        dec_max_ms = 0.0
        has_dec_metrics = False
        for g in p_games:
            dms = g.get("decision_ms")
            if isinstance(dms, dict) and player in dms:
                has_dec_metrics = True
                c = int(dms[player]["count"])
                dec_counts += c
                dec_total_ms += c * float(dms[player]["mean"])
                if float(dms[player]["max"]) > dec_max_ms:
                    dec_max_ms = float(dms[player]["max"])

        player_decision_ms = (
            {
                "count": dec_counts,
                "mean": round(dec_total_ms / dec_counts, 3) if dec_counts > 0 else 0.0,
                "max": round(dec_max_ms, 3),
            }
            if has_dec_metrics else None
        )

        players_summary[player] = {
            "wins": wins,
            "mean_placement": mean_placement,
            "forfeits_count": forfeits_count,
            "commanders": list(curr_deck.get("commanders") or ()),
            "deck_changes_vs_prev_round": compute_deck_changes(curr_deck, prev_deck),
            "bot_stats": compute_bot_stats(curr_files, prev_files),
            "development": extract_development_stats(receipts, player),
            "decision_ms": player_decision_ms,
        }

    return {
        "round": number,
        "plan_id": plan["plan_id"],
        "rules_id": plan.get("rules_id"),
        "wins": report["wins"],
        "draws": report["draws"],
        "win_reasons": dict(Counter(g["win_reason"] for g in games_stats)),
        "games": games_stats,
        "players": players_summary,
    }


def _regenerate_summary_csv(home: Path, conn: sqlite3.Connection, players: list[str]):
    settled_rows = conn.execute(
        "SELECT id FROM rounds WHERE plan IS NOT NULL AND report IS NOT NULL ORDER BY id ASC"
    ).fetchall()

    csv_rows = []
    for (r_num,) in settled_rows:
        analytics_path = home / f"round-{r_num}" / "analytics.json"
        if analytics_path.is_file():
            r_data = read(analytics_path)
        else:
            r_data = _build_round_analytics(home, conn, r_num, players)
        games = r_data.get("games") or []
        draws = int(r_data.get("draws", 0))
        players_map = r_data.get("players") or {}
        for player in players:
            if player not in players_map:
                continue
            ps = players_map[player]
            p_games = [g for g in games if player in (g.get("seats") or ())]
            n_games = len(p_games)
            wins = int(ps.get("wins", 0))
            win_rate = round(wins / n_games, 4) if n_games > 0 else 0.0
            mean_turns = round(sum(g["turns"] for g in p_games) / n_games, 3) if n_games > 0 else 0.0
            mean_steps = round(sum(g["steps"] for g in p_games) / n_games, 3) if n_games > 0 else 0.0
            deck_chg = ps.get("deck_changes_vs_prev_round") or {}
            bot_st = ps.get("bot_stats") or {}
            dec_ms = ps.get("decision_ms") or {}
            dev = ps.get("development") or {}
            csv_rows.append({
                "round": r_num,
                "player": player,
                "games": n_games,
                "wins": wins,
                "draws": draws,
                "win_rate": win_rate,
                "mean_placement": ps.get("mean_placement"),
                "forfeits_count": ps.get("forfeits_count", 0),
                "mean_turns": mean_turns,
                "mean_steps": mean_steps,
                "commanders": " // ".join(ps.get("commanders") or ()),
                "commander_changed": deck_chg.get("commander_changed"),
                "cards_added": deck_chg.get("cards_added"),
                "cards_removed": deck_chg.get("cards_removed"),
                "jaccard_distance": deck_chg.get("jaccard_distance"),
                "bot_files_count": bot_st.get("files_count"),
                "bot_total_bytes": bot_st.get("total_bytes"),
                "main_py_lines": bot_st.get("main_py_lines"),
                "bot_changed": bot_st.get("changed_vs_prev_round"),
                "decision_count": dec_ms.get("count"),
                "decision_ms_mean": dec_ms.get("mean"),
                "decision_ms_max": dec_ms.get("max"),
                "dev_elapsed": dev.get("elapsed"),
                "dev_effective_seconds": dev.get("effective_seconds"),
                "dev_credited_seconds": dev.get("credited_seconds"),
                "dev_attempts": dev.get("attempts"),
                "dev_retries": dev.get("retries"),
                "dev_restarts": dev.get("restarts"),
                "dev_input_tokens": (dev.get("token_breakdown") or {}).get("input_tokens"),
                "dev_cached_tokens": (dev.get("token_breakdown") or {}).get("cached_tokens"),
                "dev_output_tokens": (dev.get("token_breakdown") or {}).get("output_tokens"),
                "dev_reasoning_tokens": (dev.get("token_breakdown") or {}).get("reasoning_tokens"),
                "dev_tokens": dev.get("tokens"),
            })

    summary_path = home / "summary.csv"
    with summary_path.open("w", encoding="utf-8", newline="") as fp:
        writer = csv.DictWriter(fp, fieldnames=SUMMARY_COLUMNS)
        writer.writeheader()
        writer.writerows(csv_rows)


def write_round_analytics(home: Path, number: int) -> dict:
    """Compute structured analytics for round `number`, write round-{number}/analytics.json,
    and regenerate home/summary.csv across all settled review rounds."""
    home = Path(home)
    number = int(number)
    db_path = home / "season.sqlite"
    check(db_path.is_file(), "initialize a season first")
    with closing(sqlite3.connect(db_path)) as conn:
        cfg_row = conn.execute("SELECT config FROM season").fetchone()
        check(cfg_row is not None, "initialize a season first")
        cfg = json.loads(cfg_row[0])
        players = list(cfg["players"])
        analytics = _build_round_analytics(home, conn, number, players)
        round_dir = home / f"round-{number}"
        round_dir.mkdir(parents=True, exist_ok=True)
        (round_dir / "analytics.json").write_bytes(encode(analytics))
        _regenerate_summary_csv(home, conn, players)
    return analytics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("home", type=Path)
    parser.add_argument("--round", dest="round_number", type=int, default=None,
                        help="Specific settled round number (defaults to all settled rounds)")
    args = parser.parse_args()
    home = args.home.resolve()
    if args.round_number is not None:
        out = write_round_analytics(home, args.round_number)
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        with closing(sqlite3.connect(home / "season.sqlite")) as conn:
            settled = [r[0] for r in conn.execute(
                "SELECT id FROM rounds WHERE plan IS NOT NULL AND report IS NOT NULL ORDER BY id ASC"
            )]
        check(settled, "no settled rounds found")
        last = None
        for r_num in settled:
            last = write_round_analytics(home, r_num)
        print(json.dumps({"settled_rounds": settled, "latest_round": last["round"]}, indent=2))


if __name__ == "__main__":
    main()
