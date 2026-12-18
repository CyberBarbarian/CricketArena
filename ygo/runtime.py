"""WSL2 / Linux runtime entry point for CricketArena YGO (MyCard ocgcore).

Runs inside WSL2 Ubuntu-24.04 Python 3.12+ where libocgcore.so, script/,
unshare namespaces, and libseccomp live.
"""
from __future__ import annotations

import ctypes
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
elif sys.path[0] != str(HERE):
    sys.path.remove(str(HERE))
    sys.path.insert(0, str(HERE))

import importlib.util

MYCARD_ROOT = Path(
    os.environ.get("CRICKETARENA_MYCARD", Path.home() / ".local/share/cricketarena-mycard/current")
)


def _check_sandbox() -> dict:
    unshare_bin = shutil.which("unshare") or ("/usr/bin/unshare" if Path("/usr/bin/unshare").is_file() else None)
    seccomp_ok = False
    seccomp_err = None
    try:
        ctypes.CDLL("libseccomp.so.2")
        seccomp_ok = True
    except OSError as exc:
        seccomp_err = str(exc)

    unshare_probe_ok = False
    unshare_probe_err = None
    if unshare_bin:
        try:
            proc = subprocess.run(
                [unshare_bin, "-Urnmiup", "--kill-child", "/usr/bin/python3", "-c", "import os; print(os.getpid())"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            unshare_probe_ok = proc.returncode == 0 and proc.stdout.strip() == "1"
            if not unshare_probe_ok:
                unshare_probe_err = (proc.stderr or proc.stdout).strip()[:200]
        except (OSError, subprocess.SubprocessError) as exc:
            unshare_probe_err = str(exc)

    runner_path = REPO_ROOT / "isolation" / "runner.py"
    return {
        "available": bool(unshare_bin and seccomp_ok and unshare_probe_ok and runner_path.is_file()),
        "unshare": unshare_bin,
        "unshare_probe_ok": unshare_probe_ok,
        "unshare_probe_error": unshare_probe_err,
        "libseccomp_ok": seccomp_ok,
        "libseccomp_error": seccomp_err,
        "runner_exists": runner_path.is_file(),
    }


def _banlist_summary(lflist_path: Path) -> dict:
    header = None
    counts = {0: 0, 1: 0, 2: 0}
    in_first = False
    for raw in lflist_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("!"):
            if in_first:
                break
            header = line
            in_first = True
            continue
        if not in_first or line.startswith("$"):
            continue
        parts = line.split()
        if len(parts) >= 2:
            try:
                lim = int(parts[1])
            except ValueError:
                continue
            if lim in counts:
                counts[lim] += 1
    return {
        "header": header or "(none)",
        "forbidden": counts[0],
        "limited": counts[1],
        "semi_limited": counts[2],
    }


def cmd_doctor(argv: list[str]) -> int:
    as_json = "--json" in argv
    issues: list[str] = []

    py_ver = sys.version.split()[0]
    if sys.version_info < (3, 12):
        issues.append(f"Expected Python 3.12+, got {py_ver}")

    resolved_root = MYCARD_ROOT.resolve() if MYCARD_ROOT.exists() else MYCARD_ROOT
    lib_path = MYCARD_ROOT / "libocgcore.so"
    db_path = MYCARD_ROOT / "cards.cdb"
    lf_path = MYCARD_ROOT / "lflist.conf"
    script_dir = MYCARD_ROOT / "script"

    for label, p, is_dir in (
        ("libocgcore.so", lib_path, False),
        ("cards.cdb", db_path, False),
        ("lflist.conf", lf_path, False),
        ("script/", script_dir, True),
    ):
        ok = p.is_dir() if is_dir else p.is_file()
        if not ok:
            issues.append(f"Missing WSL2 MyCard asset: {p} ({label})")

    lib_load_ok = False
    lib_error = None
    if lib_path.is_file():
        try:
            lib = ctypes.CDLL(str(lib_path))
            lib_load_ok = hasattr(lib, "create_duel_v2") and hasattr(lib, "process")
            if not lib_load_ok:
                lib_error = "libocgcore.so missing create_duel_v2/process symbols"
                issues.append(lib_error)
        except OSError as exc:
            lib_error = str(exc)
            issues.append(f"Failed to load libocgcore.so: {exc}")

    db_rows = 0
    if db_path.is_file():
        with sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True) as conn:
            db_rows = int(conn.execute("SELECT COUNT(*) FROM datas INNER JOIN texts ON datas.id = texts.id").fetchone()[0])
        if db_rows <= 0:
            issues.append("cards.cdb has 0 joined rows")

    card_lua_count = 0
    total_lua_count = 0
    if script_dir.is_dir():
        all_lua = list(script_dir.glob("*.lua"))
        total_lua_count = len(all_lua)
        card_lua_count = sum(1 for p in all_lua if p.name.startswith("c") and p.stem[1:].isdigit())
        if card_lua_count == 0:
            issues.append("script/ contains 0 c*.lua card scripts")

    banlist = _banlist_summary(lf_path) if lf_path.is_file() else {"header": "(missing)"}
    sandbox = _check_sandbox()
    if not sandbox["available"]:
        issues.append("Linux sandbox unavailable (check unshare & libseccomp.so.2)")

    native_status = "missing"
    native_path = HERE / "native.py"
    if native_path.is_file():
        try:
            spec = importlib.util.spec_from_file_location("ygo_native", native_path)
            if spec and spec.loader:
                ygo_native = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(ygo_native)
                native_status = "ready" if hasattr(ygo_native, "Duel") and hasattr(ygo_native, "load_cards") else "incomplete"
        except Exception as exc:
            native_status = f"error: {exc}"
            issues.append(f"native.py import failed: {exc}")

    judge_status = "ready" if (HERE / "judge.py").is_file() else "missing"
    legality_status = "ready" if (HERE / "legality.py").is_file() else "missing"

    report = {
        "ok": not issues,
        "python": py_ver,
        "mycard_root": str(MYCARD_ROOT),
        "mycard_resolved": str(resolved_root),
        "libocgcore_ok": lib_load_ok,
        "libocgcore_error": lib_error,
        "db_cards": db_rows,
        "lua_card_scripts": card_lua_count,
        "lua_total_scripts": total_lua_count,
        "banlist": banlist,
        "sandbox": sandbox,
        "modules": {
            "native": native_status,
            "legality": legality_status,
            "judge": judge_status,
        },
        "issues": issues,
    }
    if as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(
            f"WSL2 MyCard | Python {py_ver} | DB cards: {db_rows} | "
            f"Lua scripts: {card_lua_count} cards ({total_lua_count} total) | "
            f"Banlist: {banlist.get('header')}"
        )
        print(f"  MyCard root : {MYCARD_ROOT} -> {resolved_root}")
        print(f"  libocgcore  : {'OK' if lib_load_ok else 'FAIL'} ({lib_path})")
        sb_desc = "OK (unshare + libseccomp.so.2)" if sandbox["available"] else f"FAIL ({sandbox})"
        print(f"  Sandbox     : {sb_desc}")
        print(
            f"  Modules     : native={native_status}, legality={legality_status}, judge={judge_status}"
        )
        if issues:
            for item in issues:
                print(f"  [ISSUE] {item}", file=sys.stderr)
    return 0 if not issues else 1


def cmd_duel(argv: list[str]) -> int:
    judge_py = HERE / "judge.py"
    if not judge_py.is_file():
        print(f"Missing {judge_py}. Cannot run duel.", file=sys.stderr)
        return 2
    env = os.environ.copy()
    env.setdefault("CRICKETARENA_MYCARD", str(MYCARD_ROOT))
    env["PYTHONUTF8"] = "1"
    proc = subprocess.run([sys.executable, "-u", str(judge_py), *argv], env=env)
    return proc.returncode


def cmd_replay(argv: list[str]) -> int:
    as_json = False
    allow_incomplete = False
    paths: list[str] = []
    for tok in argv:
        if tok == "--json":
            as_json = True
        elif tok == "--allow-incomplete":
            allow_incomplete = True
        else:
            paths.append(tok)
    if len(paths) != 1:
        print("Usage: runtime.py replay <path/to/replay.yrp2> [--allow-incomplete] [--json]", file=sys.stderr)
        return 2
    yrp2 = Path(paths[0])
    if not yrp2.is_file():
        print(f"Replay file not found: {yrp2}", file=sys.stderr)
        return 1
    native_path = HERE / "native.py"
    if not native_path.is_file():
        print(f"Missing {native_path}", file=sys.stderr)
        return 2
    try:
        spec = importlib.util.spec_from_file_location("ygo_native", native_path)
        assert spec and spec.loader
        ygo_native = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ygo_native)
    except Exception as exc:
        print(f"Cannot import ygo/native.py: {exc}", file=sys.stderr)
        return 2
    result = ygo_native.verify_yrp2(yrp2, allow_incomplete=allow_incomplete)
    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        winner = result.get("winner")
        reason = result.get("win_reason")
        steps = result.get("steps")
        print(f"Replay verified OK: {yrp2}")
        print(f"  Winner: Seat {winner} | Reason: {reason} | Steps: {steps}")
        for k, v in result.items():
            if k not in ("winner", "win_reason", "steps"):
                print(f"  {k}: {v}")
    return 0


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        print("Usage: runtime.py <doctor|duel|replay> [args...]", file=sys.stderr)
        return 2
    action, rest = args[0], args[1:]
    if action == "doctor":
        return cmd_doctor(rest)
    if action == "duel":
        return cmd_duel(rest)
    if action == "replay":
        return cmd_replay(rest)
    print(f"Unknown runtime action: {action}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
