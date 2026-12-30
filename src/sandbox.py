"""Run a bot only through the Linux sandbox, including on Windows via WSL2."""
import asyncio
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path


def _linux_path(path):
    path = path.resolve(strict=True)
    if os.name != "nt":
        return str(path)
    if len(path.drive) != 2:
        raise RuntimeError("WSL requires a local drive")
    return "/mnt/" + path.drive[0].lower() + path.as_posix()[2:]


def _command(bot_dir, *, keep_stderr=False):
    if os.name == "nt":
        prefix = ["wsl.exe", "-d", "Ubuntu-24.04", "--exec"]
    elif sys.platform == "linux":
        prefix = []
    else:
        raise RuntimeError("Linux or WSL2 Ubuntu-24.04 required")
    runner = Path(__file__).parent / "isolation" / "runner.py"
    extra = ["--keep-stderr"] if keep_stderr else []
    return [*prefix, "/usr/bin/env", "-i", "PATH=/usr/bin:/bin", "LANG=C.UTF-8",
            "/usr/bin/python3", "-ISBu", _linux_path(runner), *extra, _linux_path(bot_dir)]


@asynccontextmanager
async def isolated(bot_dir: Path, *, keep_stderr: bool = False):
    try:
        cmd = _command(bot_dir, keep_stderr=True) if keep_stderr else _command(bot_dir)
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE, limit=128 * 1024)
    except OSError as exc:
        raise RuntimeError("Linux sandbox unavailable") from exc
    try:
        try:
            async with asyncio.timeout(20):
                if await proc.stdout.readline() != b"arena-ready-v1\n":
                    detail = (await proc.stderr.read(2048)).decode(errors="replace")
                    raise RuntimeError(f"Linux sandbox startup failed: {detail}")
        except TimeoutError as exc:
            raise RuntimeError("Linux sandbox startup failed: timed out waiting for readiness") from exc
        yield proc
    finally:
        # Discard pending input and signal the supervisor even for a stalled bot.
        proc.stdin.transport.abort()
        try:
            async with asyncio.timeout(4):
                while await proc.stdout.read(65536):
                    pass
                await proc.wait()
        except TimeoutError:
            if proc.returncode is None:
                proc.kill()
            await proc.wait()
            raise RuntimeError("sandbox supervisor did not shut down")
