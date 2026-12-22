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

DRIVER = b"""
const send=s=>chrome.webview.postMessage(s);
window.onerror=(msg,file,line,col)=>send('error '+msg+' '+line+':'+col);
window.onunhandledrejection=e=>send('reject '+e.reason);
async function play(){
  const states=await (await fetch('/input')).json();
  const wait=ms=>new Promise(r=>setTimeout(r,ms));
  for(let i=0;i<120&&!window.__arcanePreview;i++)await wait(50);
  if(!window.__arcanePreview) {send('renderer unavailable');send('end');return}
  for(let i=0;i<states.length;i++){
    const [state,samples,intervalMs]=states[i];
    state.stack.reverse();
    window.__arcanePreview.patch(()=>state);
    if(i===0) await wait(1550);
    if(intervalMs){
      const t0=performance.now();
      for(let j=0;j<samples;j++){
        if(j>0){
          const rem=t0+j*intervalMs-performance.now();
          if(rem>1) await wait(rem);
        }
        await new Promise(resolve=>{
          const receive=e=>{if(e.data==='rendered'){chrome.webview.removeEventListener('message',receive);resolve()}};
          chrome.webview.addEventListener('message',receive);
          send('frame');
        });
      }
    }else{
      for(let j=0;j<samples;j++){
        const start=performance.now();
        await wait(samples===1?540:12);
        await new Promise(resolve=>{
         const receive=e=>{if(e.data==='rendered'){chrome.webview.removeEventListener('message',receive);resolve()}};
         chrome.webview.addEventListener('message',receive);
         send('frame');
        });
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


def prepare_viewpoint_frames(frames, names):
    """Annotate frames with dynamic seat names and active/defender viewpoint ordering."""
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


def expected_output_frames(total_units, fps=DEFAULT_FPS):
    exact_num = total_units * INPUT_FPS_DEN * fps
    expected = round(exact_num / INPUT_FPS_NUM)
    tolerance = 0 if exact_num % INPUT_FPS_NUM == 0 else 2
    return expected, tolerance


def wgc_frame_schedule(timeline, fps):
    """Map legacy 80ms timeline units to exact integer output frames at target fps."""
    acc = 0
    prev_out = 0
    schedule = []
    max_live = max(1, round(0.95 * fps))
    for s, n in timeline:
        acc += n
        next_out = round(acc * INPUT_FPS_DEN * fps / INPUT_FPS_NUM)
        count = max(1, next_out - prev_out)
        prev_out = next_out
        schedule.append((s, count, min(max_live, count)))
    return schedule, prev_out


def installed_art(frames):
    """Resolve only cards visible in this replay, never faces of hidden cards."""
    requested = set()
    tokens = {}

    def visit(obj):
        if isinstance(obj, list):
            for child in obj:
                visit(child)
        elif isinstance(obj, dict):
            if obj.get("hidden") or obj.get("faceDown"):
                return
            if obj.get("name") and ("zone" in obj or "mana" in obj):
                requested.add(obj["name"])
                if obj.get("tokenImageKey"):
                    tokens[obj["name"]] = obj["tokenImageKey"].lower()
            for child in obj.values():
                visit(child)

    for item in frames:
        visit(item[0])
    root = Path(os.environ.get("APPDATA", "")) / "dev.arcanetable.desktop/card-images"
    needed = {image_key(n) for n in requested}
    paths = {}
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
        if file:
            url = f"/art/{len(assets)}{file.suffix}"
            mapping[name] = url
            assets[url.encode()] = file
    print("Card images", len(mapping), "of", len(requested), "unmatched", sorted(requested - set(mapping)), flush=True)
    return mapping, assets


def client_resources(frames):
    brotli = _import_brotli()
    mapping, assets = installed_art(frames)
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

    def respond(path):
        if path in assets:
            return assets[path].read_bytes()
        if path == js and mapping:
            # Preview mode disables the desktop image loader. Supply the local
            # URLs in its preview image table, in memory only, for 0.4.6.
            module = read(js)
            anchor = b"cardImages:b.useMemo(()=>({...th,...a})"
            if module.count(anchor) != 1:
                raise RuntimeError("unexpected Solo preview image table")
            return module.replace(anchor, anchor[:-2] + b",..." + json.dumps(mapping).encode() + b"})")
        if path.startswith(b"/?"):
            return (
                b'<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><link rel="stylesheet" href="'
                + css
                + b'"><script type="module" src="'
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
            return read(path)
        return b""

    return respond


def preview(frames, *, wgc=False):
    respond = client_resources(frames)
    cmd = [D / "surface.exe", "--wgc"] if wgc else [D / "surface.exe"]
    last_bgra = None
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
                    yield data
                elif kind == b"same":
                    if last_bgra is None:
                        raise RuntimeError("received same before initial bgra frame")
                    yield last_bgra
                else:
                    print(data.decode(errors="replace")[:220], flush=True)
        finally:
            p.stdin.close()
            if p.poll() is None and sys.exc_info()[0]:
                p.kill()
        if p.wait():
            raise RuntimeError(f"surface error {p.returncode}")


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


def render(frames, names, output_mp4, *, fps=DEFAULT_FPS, wgc=False):
    imageio_ffmpeg = _import_ffmpeg()
    output_mp4 = Path(output_mp4)
    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    captions, timeline, total = build_captions_and_timeline(frames, names)
    if wgc:
        schedule, total_out = wgc_frame_schedule(timeline, fps)
        expected, tolerance = total_out, 0
    else:
        expected, tolerance = expected_output_frames(total, fps=fps)

    with tempfile.TemporaryDirectory(dir=output_mp4.parent) as work_str:
        work = Path(work_str)
        (work / "match.ass").write_text("\n".join(captions), encoding="utf-8-sig")
        movie = work / "render-in-progress.mp4"
        if wgc:
            cmd = [
                imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-y",
                "-f", "rawvideo", "-pixel_format", "bgra", "-video_size", "1920x1080",
                "-framerate", str(fps), "-i", "pipe:0",
                "-vf", "ass=match.ass,scale=out_range=tv,format=yuv420p",
                "-pix_fmt", "yuv420p", "-c:v", "libx264",
                "-crf", "17", "-preset", "veryfast", "-threads", "4", "-movflags", "+faststart",
                str(movie),
            ]
            print("wgc frames", total_out, "seconds", round(total * 0.08, 2), "fps", fps, flush=True)
            interval_ms = 1000.0 / float(fps)
            with subprocess.Popen(cmd, cwd=work, stdin=subprocess.PIPE, creationflags=CREATE_NO_WINDOW) as encoder:
                stream = preview([(s, live, interval_ms) for s, _, live in schedule], wgc=True)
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
            cmd = [
                imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-y",
                "-f", "mjpeg", "-framerate", f"{INPUT_FPS_NUM}/{INPUT_FPS_DEN}",
                "-i", "pipe:0",
                "-vf", f"ass=match.ass,fps={fps},crop=1920:1080:0:0,scale=out_range=tv,format=yuv420p",
                "-pix_fmt", "yuv420p", "-c:v", "libx264",
                "-crf", "17", "-preset", "veryfast", "-threads", "4", "-movflags", "+faststart",
                str(movie),
            ]
            print("frames", total, "seconds", total * 0.08, "fps", fps, flush=True)
            with subprocess.Popen(cmd, cwd=work, stdin=subprocess.PIPE, creationflags=CREATE_NO_WINDOW) as encoder:
                stream = preview([(s, min(11, n)) for s, n in timeline])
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
    return parser


def parse_args(argv=None):
    return build_parser().parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    ctx = load_render_context(args.out, args.output_mp4)
    with gzip.open(ctx["frames_path"]) as f:
        records_list = [json.loads(line) for line in f]
    header = records_list[0] if records_list and records_list[0].get("k") == "header" else None
    frames = [r["m"] for r in records_list if r.get("m", {}).get("type") == "state"]
    if not frames:
        raise ValueError(f"No state frames found in {ctx['frames_path']}")
    seat_count = len(frames[0]["players"])
    names = resolve_seat_names(
        ctx["out_dir"],
        header=header,
        frames_meta=ctx["frames_meta"],
        validation_meta=ctx["validation_meta"],
        seat_count=seat_count,
    )
    prepare_viewpoint_frames(frames, names)
    if args.check:
        indices = select_check_indices(len(frames))
        sample_frames = [frames[i] for i in indices]
        ctx["out_dir"].mkdir(parents=True, exist_ok=True)
        for i, data in enumerate(preview([(s, 1) for s in sample_frames])):
            (ctx["out_dir"] / f"preview-{i}.jpg").write_bytes(data)
        return
    render(frames, names, ctx["output_mp4"], fps=args.fps, wgc=args.wgc)


if __name__ == "__main__":
    main()
