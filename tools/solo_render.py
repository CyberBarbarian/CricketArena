"""Play engine states through the local Windows client's preview API, offline."""
import argparse
import gzip
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
D = ROOT / ".cache/solo"
OUT = ROOT / ".arena/solo-r1-g1"
DEFAULT_FPS = 25
INPUT_FPS_NUM = 25
INPUT_FPS_DEN = 2
SEAT_COLORS = ("FFD592", "9292FF", "99DAFF", "BFF780")
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

BROADCAST_NAME_MAP = (
    ("codex", "GPT"),
    ("gpt", "GPT"),
    ("astra", "GPT"),
    ("gemini", "Gemini"),
    ("claude", "Claude"),
    ("opus", "Claude"),
    ("deepseek", "DeepSeek"),
)

SHORT_SLUG_ALIASES = {
    "Aesi, Tyrant of Gyre Strait": "aesi",
    "Chulane, Teller of Tales": "chulane",
    "Doctor Doom, Unrivaled": "doctor_doom",
    "Winota, Joiner of Forces": "winota",
    "Kenrith's Transformation": "kenriths_transformation",
    "Tale's End": "tales_end",
    "Grafdigger's Cage": "grafdiggers_cage",
    "Nature's Claim": "natures_claim",
}

TOKEN_SLUG_HINTS = (
    ("insect", ("token_insect_1_1", "token_insect")),
    ("spirit", ("token_spirit_1_1", "token_spirit")),
    ("treasure", ("token_treasure", "token_treasure_c")),
    ("soldier", ("token_soldier_1_1", "token_soldier")),
    ("goblin", ("token_goblin_1_1", "token_goblin")),
    ("warrior", ("token_warrior_1_1", "token_warrior", "token_soldier_1_1")),
    ("beast", ("token_beast_3_3", "token_beast")),
    ("elf", ("token_elf_1_1", "token_elf")),
    ("clue", ("token_clue",)),
    ("food", ("token_food",)),
    ("elemental", ("token_elemental_4_4", "token_elemental")),
    ("frog", ("token_frog_lizard_3_3", "token_frog_lizard")),
    ("ape", ("token_ape_3_3", "token_ape")),
    ("bird", ("token_bird_2_2", "token_bird")),
    ("rhino", ("token_rhino_4_4", "token_rhino_warrior_4_4", "token_rhino")),
    ("golem", ("token_golem_3_3", "token_phyrexian_golem_3_3", "token_golem")),
    ("gnome", ("token_gnome_1_1", "token_gnome")),
)

FOUR_SEAT_STYLE = """
/* Unlock smooth tap/untap spring transitions and subtle attack chevrons in 4-seat mode */
.table-surface.is-multi-seat .game-card.on-board .card-orientation {
  transition: transform .34s cubic-bezier(.3,1.25,.45,1), filter .22s ease !important;
}
.table-surface.is-multi-seat .game-card.on-board.is-attacking .card-motion:after {
  content: "";
  position: absolute;
  left: 50%;
  z-index: 6;
  width: max(16px, calc(var(--battle-card-width, 72px) * .30));
  height: max(11px, calc(var(--battle-card-width, 72px) * .20));
  background: linear-gradient(180deg, #ff9a7a, #ec3b26 46%, #9c120c);
  clip-path: polygon(50% 0, 100% 100%, 50% 74%, 0 100%);
  filter: drop-shadow(0 0 4px #ff3b1fcc) drop-shadow(0 0 1px #2a0503);
  pointer-events: none;
  animation: attack-chevron 1.1s ease-in-out infinite;
}
.table-surface.is-multi-seat .table-band[data-band="0"] .game-card.on-board.is-attacking .card-motion:after,
.table-surface.is-multi-seat .table-band[data-band="1"] .game-card.on-board.is-attacking .card-motion:after {
  top: 0;
  --chevron-base: translate(-50%, -62%);
}
.table-surface.is-multi-seat .table-band[data-band="2"] .game-card.on-board.is-attacking .card-motion:after,
.table-surface.is-multi-seat .table-band[data-band="3"] .game-card.on-board.is-attacking .card-motion:after {
  bottom: 0;
  --chevron-base: translate(-50%, 62%) scaleY(-1);
}
"""

BROADCAST_STYLE = """
/* Broadcast mode: hide interactive desktop-app chrome and hover clutter */
.app-title-bar,
header.match-chrome,
.match-session-controls,
.action-dock,
.preview-probe,
.player-name-tip,
.global-effects-panel,
.game-alert,
.engine-stall-notice,
.replay-controls,
.controlled-hand-button,
.hand-pager,
.stop-command {
  display: none !important;
}
/* Full-canvas 4-player broadcast grid without asymmetric local hand tray */
.table-surface.is-multi-seat .hand-zone {
  display: none !important;
}
.table-surface.is-multi-seat {
  grid-template-rows: 16px minmax(150px, 1fr) 44px minmax(155px, 1fr) 16px !important;
}
.table-surface.is-multi-seat .table-band.is-near,
.table-surface.is-free-for-all .table-band[data-band="1"] {
  margin-bottom: 0 !important;
}
/* Crisp, centered unified AI seat nameplates (never clipped at left/right viewport edges) */
.table-surface.is-multi-seat .seat-tag,
.table-surface.is-multi-seat .seat-slot.is-left .seat-tag,
.table-surface.is-multi-seat .seat-slot.is-right .seat-tag,
.table-surface.is-free-for-all .table-band[data-band="1"] .seat-tag,
.table-surface.is-free-for-all .table-band[data-band="2"] .seat-tag {
  left: 50% !important;
  right: auto !important;
  top: -12px !important;
  transform: translateX(-50%) !important;
  font-size: 13px !important;
  font-weight: 800 !important;
  padding: 2px 11px !important;
  letter-spacing: .04em !important;
  color: #f6f2e8 !important;
  background: rgba(11, 16, 22, 0.94) !important;
  border-width: 1.5px !important;
  box-shadow: 0 3px 10px rgba(0, 0, 0, 0.6) !important;
}
/* Subtle continuous living-table animation keeps 60fps WGC compositor alive and vibrant */
@keyframes broadcast-vignette-breath {
  0%, 100% { opacity: 0.94; transform: scale(1.0); }
  50% { opacity: 1.0; transform: scale(1.012); }
}
@keyframes broadcast-active-halo {
  0%, 100% { filter: drop-shadow(0 0 6px rgba(235, 198, 120, 0.45)); }
  50% { filter: drop-shadow(0 0 14px rgba(255, 224, 152, 0.85)); }
}
.table-surface.is-multi-seat .table-vignette {
  animation: broadcast-vignette-breath 3.6s ease-in-out infinite !important;
  will-change: opacity, transform;
}
.table-surface.is-multi-seat .seat-slot.is-active-turn .player-hud .avatar {
  animation: broadcast-active-halo 1.8s ease-in-out infinite !important;
}
/* Ensure 4-digit nuke damage bursts (e.g. -3366) fit crisply inside starburst */
.damage-burst.is-nuke {
  width: 204px !important;
  height: 204px !important;
}
.damage-burst.is-nuke b {
  font-size: 46px !important;
  letter-spacing: -0.02em !important;
}
"""

DRIVER = b"""
const send=s=>chrome.webview.postMessage(s);
window.onerror=(msg,file,line,col)=>send('error '+msg+' '+line+':'+col);
window.onunhandledrejection=e=>send('reject '+e.reason);
function lungeExtra(cardId,playerId){
  const surface=document.querySelector('.table-surface');
  if(!surface)return;
  const card=surface.querySelector('[data-card-id="'+cardId+'"]');
  const hud=surface.querySelector('.player-hud[data-player-id="'+playerId+'"]');
  if(!card||!hud)return;
  const motion=card.querySelector('.card-motion');
  if(!motion)return;
  const a=card.getBoundingClientRect(),b=hud.getBoundingClientRect();
  const dx=b.left+b.width/2-(a.left+a.width/2),dy=b.top+b.height/2-(a.top+a.height/2);
  const d=Math.hypot(dx,dy)||1,l=Math.min(44,d*0.30);
  motion.animate([
    {transform:'translate(0, 0)'},
    {transform:'translate('+(dx/d*l)+'px, '+(dy/d*l)+'px)',offset:0.34},
    {transform:'translate(0, 0)'}
  ],{duration:420,easing:'cubic-bezier(.3,.7,.3,1)'});
}
function fireFx(fx){
  if(!fx||!fx.length||!window.__arcanePreview)return;
  for(const ev of fx){
    const target={kind:'player',owner:ev.owner||'opponent',playerId:ev.playerId};
    if(ev.kind==='impact'&&ev.amount>0){
      const atks=ev.attackerIds||[];
      if(atks.length>0&&window.__arcaneStrike){
        window.__arcaneStrike([{target,amount:ev.amount,attackerId:atks[0]}]);
        for(let k=1;k<atks.length;k++)lungeExtra(atks[k],ev.playerId);
      }else{
        window.__arcanePreview.impact(target,ev.amount);
      }
    }else if(ev.kind==='heal'&&ev.amount>0){
      window.__arcanePreview.heal(target,ev.amount);
    }
  }
}
async function play(){
  const states=await (await fetch('/input')).json();
  const wait=ms=>new Promise(r=>setTimeout(r,ms));
  const raf=()=>new Promise(r=>requestAnimationFrame(r));
  const grab=()=>new Promise(resolve=>{
    const receive=e=>{if(e.data==='rendered'){chrome.webview.removeEventListener('message',receive);resolve()}};
    chrome.webview.addEventListener('message',receive);
    send('frame');
  });
  for(let i=0;i<120&&!window.__arcanePreview;i++)await wait(50);
  if(!window.__arcanePreview) {send('renderer unavailable');send('end');return}
  for(let i=0;i<states.length;i++){
    const entry=states[i];
    const state=entry[0],samples=entry[1],intervalMs=entry[2],fx=entry[3];
    state.stack.reverse();
    window.__arcanePreview.patch(()=>state);
    if(i===0) await wait(1550);
    if(fx&&fx.length){
      await raf();
      fireFx(fx);
    }
    if(intervalMs){
      await raf();
      for(let j=0;j<samples;j++){
        await raf();
        const tRaf=performance.now();
        await wait(4);
        await grab();
        const rem=intervalMs-(performance.now()-tRaf);
        if(rem>2) await wait(rem);
      }
    }else{
      for(let j=0;j<samples;j++){
        const start=performance.now();
        await wait(samples===1?540:12);
        await grab();
        await wait(Math.max(0,80-(performance.now()-start)));
      }
    }
  }
  send('end');
}
addEventListener('load',play);
"""


def _import_brotli():
    py_dir = str(D / "py")
    if py_dir not in sys.path and (D / "py").is_dir():
        sys.path.insert(0, py_dir)
    import brotli
    return brotli


def _import_ffmpeg():
    import imageio_ffmpeg
    return imageio_ffmpeg


def _import_numpy():
    import numpy as np
    return np


def positive_int(value):
    n = int(value)
    if n < 1:
        raise argparse.ArgumentTypeError("must be >= 1")
    return n


def image_key(text):
    return "".join(ch for ch in unicodedata.normalize("NFKD", text) if ch.isalnum()).lower()


def sanitize_ass_text(text):
    return str(text).replace("\\", "\\\\").replace("{", "(").replace("}", ")")


def parse_deck_names(header):
    """Extract seat names from .atrec header deck metadata (`Name=...`), ordered by seat."""
    if not isinstance(header, dict) or not header.get("decks"):
        return []
    decks = sorted(header["decks"], key=lambda d: d.get("seat", 0))
    names = []
    for idx, d in enumerate(decks):
        found = None
        for line in d.get("list", "").splitlines():
            if line.startswith("Name="):
                found = line.split("=", 1)[1].strip()
                break
        names.append(found or f"Seat {idx}")
    return names


def _read_json_if_exists(path):
    path = Path(path)
    if path.is_file():
        return json.loads(path.read_bytes())
    return {}


def load_render_context(out_dir, output_mp4=None):
    """Resolve frames.json, validation.json, <game_id>-frames.atrec, and default output MP4."""
    out_dir = Path(out_dir)
    frames_meta = _read_json_if_exists(out_dir / "frames.json")
    validation_meta = _read_json_if_exists(out_dir / "validation.json")

    game_id = frames_meta.get("game_id") or validation_meta.get("game_id")
    frames_file = frames_meta.get("frames_file")

    if not game_id and frames_file:
        game_id = frames_file.removesuffix("-frames.atrec").removesuffix(".atrec")
    if not game_id and validation_meta.get("record_file"):
        game_id = validation_meta["record_file"].removesuffix(".atrec")
    if not game_id:
        candidates = sorted(out_dir.glob("*-frames.atrec"))
        if candidates:
            frames_file = frames_file or candidates[0].name
            game_id = candidates[0].name.removesuffix("-frames.atrec")
    if not game_id:
        game_id = out_dir.name.removeprefix("solo-") or "game"

    if frames_file:
        frames_path = out_dir / frames_file
    else:
        frames_path = out_dir / f"{game_id}-frames.atrec"

    target_mp4 = Path(output_mp4) if output_mp4 is not None else out_dir / f"{game_id}-solo.mp4"
    return {
        "out_dir": out_dir,
        "game_id": game_id,
        "frames_path": frames_path,
        "output_mp4": target_mp4,
        "frames_meta": frames_meta,
        "validation_meta": validation_meta,
    }


def resolve_seat_names(out_dir=None, *, header=None, frames_meta=None, validation_meta=None, seat_count=None):
    """Derive seat display labels dynamically from frames.json / validation.json / .atrec header."""
    if out_dir is not None:
        out_dir = Path(out_dir)
        if frames_meta is None:
            frames_meta = _read_json_if_exists(out_dir / "frames.json")
        if validation_meta is None:
            validation_meta = _read_json_if_exists(out_dir / "validation.json")

    for meta in (frames_meta or {}, validation_meta or {}):
        seats = meta.get("seats")
        if isinstance(seats, list) and seats and (seat_count is None or len(seats) >= seat_count):
            return [str(s) for s in seats[:seat_count]] if seat_count is not None else [str(s) for s in seats]

    deck_names = parse_deck_names(header)
    if deck_names and (seat_count is None or len(deck_names) >= seat_count):
        return deck_names[:seat_count] if seat_count is not None else deck_names

    count = seat_count or (len(header.get("decks", ())) if isinstance(header, dict) else 0) or 4
    return [f"Seat {i}" for i in range(count)]


def select_check_indices(total_frames):
    """Select up to 4 representative frame indices valid for any replay length."""
    if total_frames <= 0:
        return []
    if total_frames <= 4:
        return list(range(total_frames))
    raw = [
        int(total_frames * 0.25),
        int(total_frames * 0.55),
        int(total_frames * 0.85),
        total_frames - 1,
    ]
    seen = []
    for idx in raw:
        idx = max(0, min(total_frames - 1, idx))
        if idx not in seen:
            seen.append(idx)
    return seen


def normalize_broadcast_name(raw_name):
    """Map raw harness IDs (codex, gemini, claude-code, deepseek-dsh) to unified broadcast labels."""
    key = str(raw_name or "").strip().lower()
    for prefix, label in BROADCAST_NAME_MAP:
        if key == prefix or key.startswith(prefix) or prefix in key:
            return label
    return str(raw_name)


def parse_index_range(spec):
    """Parse an inclusive range specification 'START:END', 'START:', ':END', or single 'N'."""
    if spec is None:
        return None
    text = str(spec).strip()
    if not text:
        return None
    if ":" not in text:
        val = int(text)
        return (val, val)
    lo_s, hi_s = text.split(":", 1)
    lo = int(lo_s.strip()) if lo_s.strip() else None
    hi = int(hi_s.strip()) if hi_s.strip() else None
    if lo is not None and hi is not None and lo > hi:
        raise ValueError(f"invalid range {spec!r}: start > end")
    return (lo, hi)


def slice_frames(frames, *, turn_range=None, step_range=None):
    """Filter state frames by optional inclusive turn_range / step_range, returning (selected, prev_before_first)."""
    tr = parse_index_range(turn_range)
    sr = parse_index_range(step_range)
    selected_indices = []
    for idx, state in enumerate(frames):
        if tr is not None:
            turn = int(state.get("turnNumber") or 0)
            if tr[0] is not None and turn < tr[0]:
                continue
            if tr[1] is not None and turn > tr[1]:
                continue
        if sr is not None:
            if sr[0] is not None and idx < sr[0]:
                continue
            if sr[1] is not None and idx > sr[1]:
                continue
        selected_indices.append(idx)
    if not selected_indices:
        raise ValueError(f"No frames matched turn_range={turn_range!r} step_range={step_range!r}")
    first_idx = selected_indices[0]
    prev_state = frames[first_idx - 1] if first_idx > 0 else None
    return [frames[i] for i in selected_indices], prev_state


def compute_fx_cues(frames, *, prev_before_first=None):
    """Compute native Solo Arcanum impact/heal/strike FX cues for life transitions across consecutive states."""
    cues = []
    prev = prev_before_first
    for state in frames:
        step_fx = []
        if prev is not None:
            prev_by_id = {int(p["id"]): p for p in prev.get("players", [])}
            prev_cards = {}
            for pl in prev.get("players", []):
                for c in pl.get("battlefield") or []:
                    prev_cards[int(c["id"])] = c
            cur_cards = {}
            for pl in state.get("players", []):
                for c in pl.get("battlefield") or []:
                    cur_cards[int(c["id"])] = c

            # Collect attackers targeting each player from current or immediately preceding combat snapshot
            atks_by_def = {}
            for src_state in (state, prev):
                combat = src_state.get("combat") or {}
                for a in combat.get("attackers") or []:
                    dfn = a.get("defender") or {}
                    if dfn.get("kind") == "player":
                        did = int(dfn.get("id", -1))
                        aid = int(a["attackerId"])
                        atks_by_def.setdefault(did, [])
                        if aid not in atks_by_def[did]:
                            atks_by_def[did].append(aid)

            for p in sorted(state.get("players", []), key=lambda x: int(x["id"])):
                pid = int(p["id"])
                old_p = prev_by_id.get(pid)
                if not old_p:
                    continue
                delta = int(p["life"]) - int(old_p["life"])
                owner = "player" if p.get("isYou") else "opponent"
                if delta < 0:
                    cand_atks = atks_by_def.get(pid, [])
                    # Prioritize commanders & highest-power attackers currently on board (up to 6 lunges)
                    def _atk_rank(cid):
                        cobj = cur_cards.get(cid) or prev_cards.get(cid) or {}
                        return (1 if cobj.get("commander") else 0, int(cobj.get("power") or 0))
                    ranked_atks = sorted(cand_atks, key=_atk_rank, reverse=True)[:6]
                    step_fx.append({
                        "kind": "impact",
                        "playerId": pid,
                        "owner": owner,
                        "amount": -delta,
                        "attackerIds": ranked_atks,
                    })
                elif delta > 0:
                    step_fx.append({
                        "kind": "heal",
                        "playerId": pid,
                        "owner": owner,
                        "amount": delta,
                    })
        cues.append(step_fx)
        prev = state
    return cues


def prepare_viewpoint_frames(frames, names, *, four_seat=False, hide_local_hand=False):
    """Annotate frames with dynamic seat names and active/defender (or fixed 4-seat) viewpoint ordering."""
    if four_seat:
        for state in frames:
            active = state["activePlayerId"]
            state["players"].sort(key=lambda p: p["id"])
            seat = state["players"][0]["id"] if state["players"] else 0
            state["viewingPlayerId"] = seat
            state["activePlayer"] = names[active] if active < len(names) else f"Seat {active}"
            for p in state["players"]:
                pid = p["id"]
                p["name"] = names[pid] if pid < len(names) else f"Seat {pid}"
                p["isYou"] = pid == seat
                p["isControlledLocally"] = False if hide_local_hand else p["isYou"]
                if p["isYou"]:
                    if hide_local_hand:
                        p["hand"] = []
                    else:
                        p["hand"] = [c for c in p.get("hand", []) if not c.get("hidden")]
        return frames

    defenders = {
        s["turnNumber"]: a["defender"]["id"]
        for s in frames
        for a in (s.get("combat") or {}).get("attackers", [])
        if a.get("defender", {}).get("kind") == "player"
    }
    for state in frames:
        active = state["activePlayerId"]
        defender = defenders.get(state["turnNumber"])
        players_by_id = {p["id"]: p for p in state["players"]}
        alive_ids = [p["id"] for p in sorted(state["players"], key=lambda x: x["id"]) if not p["hasLost"]]

        seat = 0 if active == 0 or defender is None else defender
        if seat not in players_by_id or (defender is None and players_by_id[seat]["hasLost"]):
            seat = next((pid for pid in alive_ids if pid != active), active)
        fallback_target = next((pid for pid in alive_ids if pid != seat), seat)
        target = active if active != seat else (defender if defender is not None else fallback_target)

        state["players"].sort(key=lambda p: (p["id"] != seat, p["id"] != target))
        state["viewingPlayerId"] = seat
        state["activePlayer"] = names[active] if active < len(names) else f"Seat {active}"
        for p in state["players"]:
            pid = p["id"]
            p["name"] = names[pid] if pid < len(names) else f"Seat {pid}"
            p["isYou"] = pid == seat
            p["isControlledLocally"] = p["isYou"]
            # The local hand renderer accepts only revealed cards. Preserve
            # public handCount, omit unknown faces when changing viewpoint.
            if p["isYou"]:
                p["hand"] = [c for c in p.get("hand", []) if not c.get("hidden")]
    return frames


def build_captions_and_timeline(frames, names):
    """Build ASS HUD captions and per-frame pacing timeline for arbitrary seat counts."""
    captions = ["""[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: HUD,Microsoft YaHei,29,&H00F7F5EE,&H00FFFFFF,&H0011100B,&H0011100B,-1,0,0,0,100,100,0,0,1,1,0,8,0,0,8,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"""]

    def stamp(n):
        s = n * 8
        return f"{s // 360000}:{s // 6000 % 60:02}:{s // 100 % 60:02}.{s % 100:02}"

    timeline = []
    total = 0
    last_life = None
    for i, s in enumerate(frames):
        players = sorted(s["players"], key=lambda x: x["id"])
        life = [p["life"] for p in players]
        if last_life is None:
            last_life = [40] * len(players)
        n = 10
        if s.get("stack"):
            n = 18
        if s.get("combat"):
            n = 19
        if life != last_life:
            n = 21
        if i == 0:
            n = 25
        if i == len(frames) - 1:
            n = 60
        last_life = life

        text = f'T{s["turnNumber"]:02d}      '
        for p in players:
            j = p["id"]
            color = SEAT_COLORS[j % len(SEAT_COLORS)]
            label = sanitize_ass_text(names[j] if j < len(names) else f"Seat {j}")
            score = "出局" if p["hasLost"] else str(p["life"])
            text += "{\\c&H" + color + "&}" + label + "  " + score + "       "
        if i == len(frames) - 1:
            survivors = [p for p in players if not p["hasLost"]]
            if len(survivors) == 1:
                wid = survivors[0]["id"]
                wname = sanitize_ass_text(names[wid] if wid < len(names) else f"Seat {wid}")
                text += wname + "获胜"
            elif survivors:
                wnames = " / ".join(
                    sanitize_ass_text(names[p["id"]] if p["id"] < len(names) else f"Seat {p['id']}")
                    for p in survivors
                )
                text += wnames + "获胜"
        captions.append(f"Dialogue: 0,{stamp(total)},{stamp(total + n)},HUD,,0,0,0,,{text}")
        total += n
        timeline.append((s, n))
    return captions, timeline, total


def build_broadcast_timeline(frames, *, prev_before_first=None):
    """Build tight, smooth broadcast pacing (in 80ms units) tuned for 60fps live WGC capture."""
    timeline = []
    total = 0
    if prev_before_first is not None:
        prev_players = sorted(prev_before_first["players"], key=lambda x: x["id"])
        last_life = [p["life"] for p in prev_players]
        last_lost = [bool(p.get("hasLost")) for p in prev_players]
    else:
        last_life = None
        last_lost = None
    for i, s in enumerate(frames):
        players = sorted(s["players"], key=lambda x: x["id"])
        life = [p["life"] for p in players]
        lost = [bool(p.get("hasLost")) for p in players]
        if last_life is None:
            last_life = life
            last_lost = lost
        stack_len = len(s.get("stack") or [])
        combat = s.get("combat") or {}
        has_attackers = bool(combat.get("attackers"))
        life_changed = life != last_life
        ko_occurred = lost != last_lost

        n = 8  # 0.64s brisk normal step
        if stack_len > 0:
            # Deep trigger cascades (e.g. Winota 20+ triggers) flow rapidly; key spells breathe cleanly
            if stack_len >= 5 and not life_changed and not ko_occurred:
                n = 3
            elif stack_len >= 3 and not life_changed and not ko_occurred:
                n = 6
            else:
                n = 12
        if has_attackers and stack_len == 0:
            n = 15  # 1.20s combat declaration / blockers
        if life_changed:
            n = 21  # 1.68s full impact burst + lunge + shockwave
        if ko_occurred:
            n = 24  # 1.92s KO hold
        if i == 0:
            n = max(n, 16)
        if i == len(frames) - 1:
            n = max(n, 28)

        last_life = life
        last_lost = lost
        total += n
        timeline.append((s, n))
    return timeline, total


def expected_output_frames(total_units, fps=DEFAULT_FPS):
    exact_num = total_units * INPUT_FPS_DEN * fps
    expected = round(exact_num / INPUT_FPS_NUM)
    tolerance = 0 if exact_num % INPUT_FPS_NUM == 0 else 2
    return expected, tolerance


def wgc_frame_schedule(timeline, fps):
    """Map 80ms timeline units to exact integer output frames at target fps with full live capture."""
    acc = 0
    prev_out = 0
    schedule = []
    for s, n in timeline:
        acc += n
        next_out = round(acc * INPUT_FPS_DEN * fps / INPUT_FPS_NUM)
        count = max(1, next_out - prev_out)
        prev_out = next_out
        schedule.append((s, count, count))
    return schedule, prev_out


def _expand_card_art_dirs(card_art_dirs):
    """Expand user-supplied --card-art-dir entries into ordered (cards_dirs, token_dirs)."""
    card_dirs = []
    token_dirs = []
    seen = set()

    def _add(target, folder):
        folder = Path(folder)
        if folder.is_dir():
            key = str(folder.resolve()).lower()
            if key not in seen:
                seen.add(key)
                target.append(folder)

    for raw in card_art_dirs or ():
        p = Path(raw)
        if not p.is_dir():
            continue
        if (p / "cards_zh").is_dir():
            _add(card_dirs, p / "cards_zh")
        if (p / "tokens").is_dir():
            _add(token_dirs, p / "tokens")
        if p.name.lower() == "tokens":
            _add(token_dirs, p)
        else:
            _add(card_dirs, p)
            if p.name.lower() == "cards_zh" and (p.parent / "tokens").is_dir():
                _add(token_dirs, p.parent / "tokens")
    return card_dirs, token_dirs


def _match_custom_token(name, token_key, custom_tokens):
    low_name = (name or "").lower()
    low_key = (token_key or "").lower()
    probes = []
    for hint, candidates in TOKEN_SLUG_HINTS:
        if hint in low_name or hint in low_key:
            probes.extend(candidates)
    if low_key:
        probes.append(low_key)
    for stem in probes:
        hit = custom_tokens.get(image_key(stem))
        if hit:
            return hit
    return None


def installed_art(frames, *, card_art_dirs=None):
    """Resolve only cards visible in this replay, preferring optional --card-art-dir Chinese art."""
    requested = set()
    tokens = {}
    zh_to_en = {}

    def visit(obj):
        if isinstance(obj, list):
            for child in obj:
                visit(child)
        elif isinstance(obj, dict):
            if obj.get("hidden") or obj.get("faceDown"):
                return
            if obj.get("name") and ("zone" in obj or "mana" in obj):
                requested.add(obj["name"])
                if obj.get("zhName"):
                    zh_to_en[obj["zhName"]] = obj["name"]
                if obj.get("tokenImageKey"):
                    tokens[obj["name"]] = obj["tokenImageKey"].lower()
            if obj.get("sourceName"):
                requested.add(obj["sourceName"])
                if obj.get("sourceZhName"):
                    zh_to_en[obj["sourceZhName"]] = obj["sourceName"]
            for child in obj.values():
                visit(child)

    for item in frames:
        visit(item[0])

    paths = {}
    custom_hits = 0

    # 1. Optional user-supplied Chinese card & token directories take priority
    if card_art_dirs:
        card_dirs, token_dirs = _expand_card_art_dirs(card_art_dirs)
        custom_cards = {}
        custom_tokens = {}
        for folder in card_dirs:
            for file in sorted(folder.iterdir()):
                if file.is_file() and file.suffix.lower() in {".webp", ".jpg", ".jpeg", ".png"}:
                    k = image_key(file.stem.removesuffix(".full"))
                    custom_cards.setdefault(k, file)
        for folder in token_dirs:
            for file in sorted(folder.iterdir()):
                if file.is_file() and file.suffix.lower() in {".webp", ".jpg", ".jpeg", ".png"}:
                    k = image_key(file.stem.removesuffix(".full"))
                    custom_tokens.setdefault(k, file)

        for name in sorted(requested):
            nkey = image_key(name)
            matched = None
            is_tok = name in tokens or name.endswith(" Token")
            if is_tok:
                matched = _match_custom_token(name, tokens.get(name), custom_tokens)
            if not matched:
                candidates = []
                if name in SHORT_SLUG_ALIASES:
                    candidates.append(image_key(SHORT_SLUG_ALIASES[name]))
                candidates.append(nkey)
                if "//" in name:
                    candidates.append(image_key(name.split("//", 1)[0]))
                if "," in name:
                    candidates.append(image_key(name.split(",", 1)[0]))
                for cand in candidates:
                    if cand in custom_cards:
                        matched = custom_cards[cand]
                        break
            if matched:
                paths[nkey] = matched
                custom_hits += 1

    # 2. Fall back to Solo Arcanum's locally installed card packs
    root = Path(os.environ.get("APPDATA", "")) / "dev.arcanetable.desktop/card-images"
    needed = {image_key(n) for n in requested} - set(paths)
    if needed:
        for lang in ("zh-CN", "en"):
            for folder in (root / "packs" / lang, root / "downloaded" / lang / "default"):
                if not folder.is_dir():
                    continue
                for file in sorted(folder.rglob("*")):
                    if file.suffix.lower() not in {".webp", ".jpg", ".png"}:
                        continue
                    stem = file.stem.removesuffix(".full")
                    if file.parent.name == "tokens":
                        match = next(
                            (
                                name
                                for name, token in tokens.items()
                                if stem == token or re.fullmatch(re.escape(token) + r"_[a-z0-9]+", stem)
                            ),
                            None,
                        )
                        if not match:
                            continue
                        key = image_key(match)
                    else:
                        key = image_key(stem)
                    if key in needed and key not in paths and file.is_file():
                        paths[key] = file
    assets = {}
    mapping = {}
    for name in sorted(requested):
        file = paths.get(image_key(name))
        if not file and name in zh_to_en:
            file = paths.get(image_key(zh_to_en[name]))
        if file:
            url = f"/art/{len(assets)}{file.suffix}"
            mapping[name] = url
            assets[url.encode()] = file
    print(
        "Card images", len(mapping), "of", len(requested),
        f"(custom {custom_hits}, fallback {len(mapping) - custom_hits})",
        "unmatched", sorted(requested - set(mapping)),
        flush=True,
    )
    return mapping, assets


def client_resources(frames, *, four_seat=False, broadcast=False, card_art_dirs=None):
    brotli = _import_brotli()
    mapping, assets = installed_art(frames, card_art_dirs=card_art_dirs)
    binary = (Path(os.environ["LOCALAPPDATA"]) / "Solo Arcanum/desktop.exe").read_bytes()

    def read(key):
        pos = binary.find(key)
        if pos < 0:
            return b""
        i = pos + len(key)
        stream = brotli.Decompressor()
        out = bytearray()
        try:
            while not stream.is_finished() and i < len(binary):
                out.extend(stream.process(binary[i:i + 1]))
                i += 1
        except brotli.error:
            return b""
        return out

    home = read(b"/index.html")
    js = re.search(rb'src="(/assets/index-[\w-]+\.js)"', home)[1]
    css = re.search(rb'href="(/assets/index-[\w-]+\.css)"', home)[1]

    # Always write podOptions cleanly before app bootstrap so profile localStorage never leaks across modes.
    pod_table = "four" if four_seat else "pod"
    bootstrap_js = (
        f'try{{localStorage.setItem("mtg.podOptions",JSON.stringify({{seats:4,table:"{pod_table}"}}));}}catch{{}}'
    ).encode()
    extra_css_parts = []
    if four_seat:
        extra_css_parts.append(FOUR_SEAT_STYLE)
    if broadcast:
        extra_css_parts.append(BROADCAST_STYLE)
    extra_css_tag = (
        b"<style>" + "".join(extra_css_parts).encode("utf-8") + b"</style>"
        if extra_css_parts
        else b""
    )

    def respond(path):
        if path in assets:
            return assets[path].read_bytes()
        if path == js:
            module = bytes(read(js))
            if mapping:
                # Preview mode disables the desktop image loader. Supply the local
                # URLs in its preview image table, in memory only, for 0.4.6.
                anchor = b"cardImages:b.useMemo(()=>({...th,...a})"
                if module.count(anchor) != 1:
                    raise RuntimeError("unexpected Solo preview image table")
                module = module.replace(
                    anchor, anchor[:-2] + b",..." + json.dumps(mapping).encode() + b"})"
                )
            if broadcast and four_seat:
                # Neutral spectator labels: show actual unified player names (GPT/Gemini/Claude/DeepSeek)
                # instead of "你" / "对手 1" on seat tags and the midline turn banner.
                role_anchor = (
                    'labelOf:_=>{const T=C.get(_);return T?T.relation==="self"?o("你"):T.name:""},'
                    'roleLabelOf:_=>{const T=C.get(_);if(!T)return o("对手");if(T.relation==="self")return o("你");'
                    'if(u&&d(T.index))return o("魔王");const j=T.relation==="teammate"?o("队友"):o(u?"英雄":"对手"),'
                    'N=w.filter(L=>L.relation===T.relation);return N.length>1?`${j} ${N.indexOf(T)+1}`:j}'
                ).encode("utf-8")
                role_repl = (
                    'labelOf:_=>{const T=C.get(_);return T?T.name:""},'
                    'roleLabelOf:_=>{const T=C.get(_);return T&&T.name?T.name:o("对手")}'
                ).encode("utf-8")
                if module.count(role_anchor) == 1:
                    module = module.replace(role_anchor, role_repl)
                turn_anchor = 'Lr==="self"?o("你的回合"):$o?'.encode("utf-8")
                turn_repl = 'Lr==="self"&&!$o?o("你的回合"):$o?'.encode("utf-8")
                if module.count(turn_anchor) == 1:
                    module = module.replace(turn_anchor, turn_repl)
            return module
        if path.startswith(b"/?"):
            return (
                b'<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><script>'
                + bootstrap_js
                + b'</script><link rel="stylesheet" href="'
                + css
                + b'">'
                + extra_css_tag
                + b'<script type="module" src="'
                + js
                + b'"></script></head><body><div id="root"></div><script>'
                + DRIVER
                + b"</script></body></html>"
            )
        if path == b"/input":
            return json.dumps(frames, ensure_ascii=False).encode()
        if re.fullmatch(rb"/fonts/[\w.-]+\.woff2", path):
            font = Path(os.environ["LOCALAPPDATA"]) / "Solo Arcanum/frontend-assets" / path.decode()[1:]
            return font.read_bytes() if font.is_file() else b""
        if path == b"/app-icon.svg" or re.fullmatch(rb"/assets/[\w.-]+\.(?:css|js|woff2|jpg|png|webp)", path):
            blob = bytes(read(path))
            if broadcast and four_seat and path.startswith(b"/assets/seat-parts-") and path.endswith(b".js"):
                # Show Seat 0's fanned card-back hand count symmetrically in 4-seat broadcast mode
                hand_anchor = b"function Te(n){var o;const t=P(),{player:e}=n,{seatId:r,duel:s,zoneOwner:l,isSelf:m,role:g}=L(t,n);if(m)return null;"
                hand_repl = b"function Te(n){var o;const t=P(),{player:e}=n,{seatId:r,duel:s,zoneOwner:l,isSelf:m,role:g}=L(t,n);if(m&&s)return null;"
                if blob.count(hand_anchor) == 1:
                    blob = blob.replace(hand_anchor, hand_repl)
            if broadcast and four_seat and path.startswith(b"/assets/battlefield-view-") and path.endswith(b".js"):
                # Clamp corner nuke/heavy damage bursts safely inside 1920x1080 bounds (prevents -3366 edge clipping)
                burst_anchor = b"x:Math.min(b.width-52,Math.max(52,k.x)),y:Math.min(b.height-68,Math.max(68,k.y))"
                burst_repl = b"x:Math.min(b.width-155,Math.max(155,k.x)),y:Math.min(b.height-120,Math.max(120,k.y))"
                if blob.count(burst_anchor) == 1:
                    blob = blob.replace(burst_anchor, burst_repl)
            return blob
        return b""

    return respond


def preview(frames, *, wgc=False, four_seat=False, broadcast=False, card_art_dirs=None):
    respond = client_resources(
        frames,
        four_seat=four_seat,
        broadcast=broadcast,
        card_art_dirs=card_art_dirs,
    )
    cmd = [D / "surface.exe", "--wgc"] if wgc else [D / "surface.exe"]
    last_bgra = None
    wgc_fresh = 0
    wgc_same = 0
    with subprocess.Popen(
        cmd,
        cwd=ROOT,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        creationflags=CREATE_NO_WINDOW,
    ) as p:
        try:
            while line := p.stdout.readline():
                kind, n = line.split()
                data = p.stdout.read(int(n))
                if kind == b"get":
                    body = respond(data)
                    p.stdin.write(str(len(body)).encode() + b"\n")
                    p.stdin.write(body)
                    p.stdin.flush()
                elif kind == b"jpg":
                    yield data
                elif kind == b"bgra":
                    last_bgra = data
                    wgc_fresh += 1
                    yield data
                elif kind == b"same":
                    if last_bgra is None:
                        raise RuntimeError("received same before initial bgra frame")
                    wgc_same += 1
                    yield last_bgra
                else:
                    print(data.decode(errors="replace")[:220], flush=True)
        finally:
            p.stdin.close()
            if p.poll() is None and sys.exc_info()[0]:
                p.kill()
        if p.wait():
            raise RuntimeError(f"surface error {p.returncode}")
    if wgc:
        print(f"wgc capture bgra={wgc_fresh} same={wgc_same}", flush=True)


def verify_video(path, expected, *, tolerance=0):
    # The native UI can replace the table with a dark error panel even while
    # the encoder continues. Check the table area independently of the HUD.
    imageio_ffmpeg = _import_ffmpeg()
    np = _import_numpy()
    data = subprocess.check_output(
        [
            imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-xerror",
            "-i", str(path), "-vf", "scale=96:54,format=gray", "-f", "rawvideo", "-",
        ],
        creationflags=CREATE_NO_WINDOW,
    )
    pixels = np.frombuffer(data, dtype="uint8").reshape((-1, 54, 96))
    if abs(len(pixels) - expected) > tolerance:
        raise RuntimeError(f"expected {expected} (±{tolerance}) frames, got {len(pixels)}")
    contrast = pixels[:, 5:-1, 2:94].std(axis=(1, 2))
    if contrast.min() < 14:
        raise RuntimeError(f"check blank/error panel near frame {contrast.argmin()}")


def save_bgra_png(bgra_bytes, output_png):
    """Encode a 1920x1080 BGRA frame losslessly to PNG via imageio-ffmpeg."""
    imageio_ffmpeg = _import_ffmpeg()
    output_png = Path(output_png)
    output_png.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-y",
        "-f", "rawvideo", "-pixel_format", "bgra", "-video_size", "1920x1080",
        "-i", "pipe:0", "-frames:v", "1", str(output_png),
    ]
    subprocess.run(cmd, input=bgra_bytes, check=True, creationflags=CREATE_NO_WINDOW)
    return output_png


def render(
    frames,
    names,
    output_mp4,
    *,
    fps=DEFAULT_FPS,
    wgc=False,
    four_seat=False,
    broadcast=False,
    no_hud=False,
    card_art_dirs=None,
    fx_cues=None,
    prev_before_first=None,
):
    imageio_ffmpeg = _import_ffmpeg()
    output_mp4 = Path(output_mp4)
    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    use_hud = not (no_hud or broadcast)
    if broadcast:
        captions = []
        timeline, total = build_broadcast_timeline(frames, prev_before_first=prev_before_first)
    else:
        captions, timeline, total = build_captions_and_timeline(frames, names)
    if fx_cues is None and broadcast:
        fx_cues = compute_fx_cues(frames, prev_before_first=prev_before_first)
    if wgc:
        schedule, total_out = wgc_frame_schedule(timeline, fps)
        expected, tolerance = total_out, 0
    else:
        expected, tolerance = expected_output_frames(total, fps=fps)

    with tempfile.TemporaryDirectory(dir=output_mp4.parent) as work_str:
        work = Path(work_str)
        if use_hud:
            (work / "match.ass").write_text("\n".join(captions), encoding="utf-8-sig")
        movie = work / "render-in-progress.mp4"
        if wgc:
            vf = "ass=match.ass,scale=out_range=tv,format=yuv420p" if use_hud else "scale=out_range=tv,format=yuv420p"
            cmd = [
                imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-y",
                "-f", "rawvideo", "-pixel_format", "bgra", "-video_size", "1920x1080",
                "-framerate", str(fps), "-i", "pipe:0",
                "-vf", vf,
                "-pix_fmt", "yuv420p", "-c:v", "libx264",
                "-crf", "17", "-preset", "veryfast", "-threads", "4", "-movflags", "+faststart",
                str(movie),
            ]
            print("wgc frames", total_out, "seconds", round(total * 0.08, 2), "fps", fps, flush=True)
            interval_ms = 1000.0 / float(fps)
            driver_items = [
                (s, live, interval_ms, fx_cues[i] if fx_cues is not None else [])
                for i, (s, _, live) in enumerate(schedule)
            ]
            with subprocess.Popen(cmd, cwd=work, stdin=subprocess.PIPE, creationflags=CREATE_NO_WINDOW) as encoder:
                stream = preview(
                    driver_items,
                    wgc=True,
                    four_seat=four_seat,
                    broadcast=broadcast,
                    card_art_dirs=card_art_dirs,
                )
                for i, (s, count, live) in enumerate(schedule):
                    for j in range(count):
                        if j < live:
                            data = next(stream)
                        encoder.stdin.write(data)
                    if i % 25 == 0:
                        print("rendered", i, s["turnNumber"], flush=True)
                if next(stream, None) is not None:
                    raise RuntimeError("extra frames")
                encoder.stdin.close()
                if encoder.wait():
                    raise RuntimeError("encode failed")
        else:
            vf = (
                f"ass=match.ass,fps={fps},crop=1920:1080:0:0,scale=out_range=tv,format=yuv420p"
                if use_hud
                else f"fps={fps},crop=1920:1080:0:0,scale=out_range=tv,format=yuv420p"
            )
            cmd = [
                imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-y",
                "-f", "mjpeg", "-framerate", f"{INPUT_FPS_NUM}/{INPUT_FPS_DEN}",
                "-i", "pipe:0",
                "-vf", vf,
                "-pix_fmt", "yuv420p", "-c:v", "libx264",
                "-crf", "17", "-preset", "veryfast", "-threads", "4", "-movflags", "+faststart",
                str(movie),
            ]
            print("frames", total, "seconds", total * 0.08, "fps", fps, flush=True)
            driver_items = [
                (s, min(11, n), 0, fx_cues[i] if fx_cues is not None else [])
                for i, (s, n) in enumerate(timeline)
            ]
            with subprocess.Popen(cmd, cwd=work, stdin=subprocess.PIPE, creationflags=CREATE_NO_WINDOW) as encoder:
                stream = preview(
                    driver_items,
                    four_seat=four_seat,
                    broadcast=broadcast,
                    card_art_dirs=card_art_dirs,
                )
                for i, (s, n) in enumerate(timeline):
                    for j in range(n):
                        if j < 11:
                            data = next(stream)
                        encoder.stdin.write(data)
                    if i % 25 == 0:
                        print("rendered", i, s["turnNumber"], flush=True)
                if next(stream, None) is not None:
                    raise RuntimeError("extra frames")
                encoder.stdin.close()
                if encoder.wait():
                    raise RuntimeError("encode failed")
        verify_video(movie, expected, tolerance=tolerance)
        movie.replace(output_mp4)
    return output_mp4


def build_parser():
    parser = argparse.ArgumentParser(
        description="Render a Solo Arcanum *-frames.atrec replay to MP4 via offscreen preview."
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=OUT,
        help="Replay directory containing <game_id>-frames.atrec and frames.json (default: .arena/solo-r1-g1)",
    )
    parser.add_argument(
        "--output-mp4",
        type=Path,
        default=None,
        help="Output MP4 path (default: <out>/<game_id>-solo.mp4)",
    )
    parser.add_argument(
        "--output-png",
        type=Path,
        default=None,
        help="Render the first matched frame to a lossless 1920x1080 PNG (ideal with --turn-range/--step-range)",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Render sample preview JPEGs into --out instead of encoding the full MP4",
    )
    parser.add_argument(
        "--fps",
        type=positive_int,
        default=DEFAULT_FPS,
        help=f"Output video framerate (default: {DEFAULT_FPS})",
    )
    parser.add_argument(
        "--wgc",
        action="store_true",
        help="Capture native BGRA at --fps via Direct3D11 WGC for smooth 30/60fps animations",
    )
    parser.add_argument(
        "--four-seat",
        action="store_true",
        help="Force Solo Arcanum native 4-player simultaneous table (四人桌 / .is-multi-seat)",
    )
    parser.add_argument(
        "--broadcast",
        action="store_true",
        help="Clean broadcast feed: unified GPT/Gemini/Claude/DeepSeek names, no desktop chrome, no ASS HUD, native impact FX",
    )
    parser.add_argument(
        "--no-hud",
        action="store_true",
        help="Disable legacy burned-in ASS top HUD",
    )
    parser.add_argument(
        "--card-art-dir",
        type=Path,
        action="append",
        default=None,
        help="Optional directory of custom card/token art (repeatable; falls back to Solo installed pack)",
    )
    parser.add_argument(
        "--turn-range",
        type=str,
        default=None,
        help="Optional inclusive turn filter 'START:END' (e.g. '41:43' or '11')",
    )
    parser.add_argument(
        "--step-range",
        type=str,
        default=None,
        help="Optional inclusive 0-based state index filter 'START:END' (e.g. '360:373' or '66')",
    )
    return parser


def parse_args(argv=None):
    return build_parser().parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    ctx = load_render_context(args.out, args.output_mp4)
    with gzip.open(ctx["frames_path"]) as f:
        records_list = [json.loads(line) for line in f]
    header = records_list[0] if records_list and records_list[0].get("k") == "header" else None
    all_frames = [r["m"] for r in records_list if r.get("m", {}).get("type") == "state"]
    if not all_frames:
        raise ValueError(f"No state frames found in {ctx['frames_path']}")
    seat_count = len(all_frames[0]["players"])
    names = resolve_seat_names(
        ctx["out_dir"],
        header=header,
        frames_meta=ctx["frames_meta"],
        validation_meta=ctx["validation_meta"],
        seat_count=seat_count,
    )
    if args.broadcast:
        names = [normalize_broadcast_name(n) for n in names]

    if args.turn_range or args.step_range:
        frames, prev_before_first = slice_frames(
            all_frames, turn_range=args.turn_range, step_range=args.step_range
        )
    else:
        frames, prev_before_first = all_frames, None

    if prev_before_first is not None:
        prepare_viewpoint_frames(
            [prev_before_first],
            names,
            four_seat=args.four_seat,
            hide_local_hand=args.broadcast and args.four_seat,
        )
    prepare_viewpoint_frames(
        frames,
        names,
        four_seat=args.four_seat,
        hide_local_hand=args.broadcast and args.four_seat,
    )

    if args.output_png is not None:
        # Grab a settled frame via WGC for lossless 1920x1080 PNG snapshot
        stream = preview(
            [(frames[0], 4, 1000.0 / 60.0, [])],
            wgc=True,
            four_seat=args.four_seat,
            broadcast=args.broadcast,
            card_art_dirs=args.card_art_dir,
        )
        last_bgra = None
        for data in stream:
            last_bgra = data
        if last_bgra is None:
            raise RuntimeError("No frame captured for --output-png")
        save_bgra_png(last_bgra, args.output_png)
        return

    if args.check:
        indices = select_check_indices(len(frames))
        sample_frames = [frames[i] for i in indices]
        ctx["out_dir"].mkdir(parents=True, exist_ok=True)
        for i, data in enumerate(
            preview(
                [(s, 1) for s in sample_frames],
                four_seat=args.four_seat,
                broadcast=args.broadcast,
                card_art_dirs=args.card_art_dir,
            )
        ):
            (ctx["out_dir"] / f"preview-{i}.jpg").write_bytes(data)
        return

    render(
        frames,
        names,
        ctx["output_mp4"],
        fps=args.fps,
        wgc=args.wgc,
        four_seat=args.four_seat,
        broadcast=args.broadcast,
        no_hud=args.no_hud,
        card_art_dirs=args.card_art_dir,
        prev_before_first=prev_before_first,
    )


if __name__ == "__main__":
    main()
