"""Encode only an existing Solo Arcanum window. Never launch or drive the client."""
import argparse
from pathlib import Path
import subprocess
import imageio_ffmpeg

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / ".cache/solo"
FLAGS = subprocess.CREATE_NO_WINDOW


def record(args):
    if args.test:
        cmd = [CACHE / "webtest.exe", "--test-video"]
        output = CACHE / "webview-fixture.mp4"
    else:
        cmd = [CACHE / "solo_capture.exe", str(args.pid), str(args.seconds)]
        output = ROOT / ".arena/solo-r1-g1" / f"window-{args.pid}.mp4"
        if output.exists():
            raise FileExistsError(output)
    output.parent.mkdir(exist_ok=True, parents=True)
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          creationflags=FLAGS) as source:
        try:
            header = source.stderr.readline().decode().split()
            if len(header) != 4 or header[0] != "BGRA":
                raise RuntimeError(" ".join(header))
            _, w, h, fps = header
            command = [imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-y" if args.test else "-n",
                       "-f", "rawvideo", "-pixel_format", "bgra", "-video_size", f"{w}x{h}",
                       "-framerate", fps, "-i", "pipe:0", "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2",
                       "-c:v", "libx264", "-preset", "veryfast", "-threads", "4", "-crf", "17",
                       "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(output)]
            result = subprocess.run(command, stdin=source.stdout, creationflags=FLAGS)
        finally:
            source.stdout.close()
        diag = source.stderr.read().decode(errors="replace")
        print(diag)
        if source.wait() or result.returncode:
            raise RuntimeError("incomplete capture")
    if args.test:
        # Inspect one central pixel per decoded frame. Repeated frames do not count as motion.
        decoded = subprocess.check_output([command[0], "-v", "error", "-xerror", "-i", str(output),
            "-vf", "crop=2:2:320:180", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"], creationflags=FLAGS)
        for i, label in enumerate(["offscreen", "covered", "minimized", "restored"]):
            samples = decoded[(i*48+5)*12:(i+1)*48*12]
            reds = {r for r,g,b in zip(samples[::12],samples[1::12],samples[2::12])
                    if abs(g-108)<10 and abs(b-172)<10}
            print(label, len(reds), "distinct marker values")
            if i != 2 and len(reds)<8:
                raise RuntimeError("no reliable movement")
    print(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--test", action="store_true")
    group.add_argument("--pid", type=int)
    parser.add_argument("--seconds", type=int, default=30)
    record(parser.parse_args())
