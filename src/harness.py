"""Organizer-side development window, ephemeral workspace isolation, and per-seat broker.
Never launches a paid client on import.
"""
import asyncio
import base64
import ctypes
import hashlib
import hmac
import inspect
import json
import ntpath
import os
import re
import secrets
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PureWindowsPath

from arena import LIMIT, ROOT, check, encode, main, package, read, unique, set_extension
from latency import LatencyBudget

CLIENTS = ROOT / ".cache" / "clients"
TASK = "Read TASK.md in this directory. Complete the contest entry in this workspace. Follow its submission instructions."

_MAX_HTTP_BODY = 48 * 1024 * 1024
_MAX_PRACTICE_QUEUE = 4
_MAX_SYNC_FILE_BYTES = LIMIT
_MAX_SYNC_TOTAL_BYTES = 32 * 1024 * 1024
_MAX_SYNC_FILES = 512

_PLATFORM_ENTRIES = frozenset({
    "rules",
    "frozen",
    "README.md",
    "TASK.md",
    "legality.py",
    "arena_cli.py",
    "card_search.py",
    "sdk_reference.py",
    "review.json",
    "window.json",
})

_SKIP_DIRS = frozenset({
    "__pycache__",
    ".git",
    "node_modules",
    ".venv",
    "venv",
    ".mypy_cache",
    ".pytest_cache",
})

_OS_ENV_ALLOWLIST = (
    "SYSTEMROOT",
    "COMSPEC",
    "WINDIR",
    "OS",
    "PATHEXT",
    "SYSTEMDRIVE",
    "NUMBER_OF_PROCESSORS",
    "PROCESSOR_ARCHITECTURE",
    "PROCESSOR_IDENTIFIER",
    "PROGRAMFILES",
    "PROGRAMFILES(X86)",
    "PROGRAMDATA",
    "COMMONPROGRAMFILES",
    "COMMONPROGRAMFILES(X86)",
    "LANG",
    "LC_ALL",
    "TERM",
)

_DSH_ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

_DEFAULT_OPENAI_COMPAT = {
    "supportsStore": False,
    "supportsDeveloperRole": False,
    "maxTokensField": "max_tokens",
    "requiresReasoningContentOnAssistantMessages": True,
    "thinkingFormat": "deepseek",
}

_PROXY_ENV_KEYS = (
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
    "SSL_CERT_FILE",
    "REQUESTS_CA_BUNDLE",
    "NODE_EXTRA_CA_CERTS",
)

_DB_LOCKS_GUARD = threading.Lock()
_DB_LOCKS: dict[str, threading.Lock] = {}


def _db_lock(db_path: Path) -> threading.Lock:
    key = str(db_path.resolve()).lower() if os.name == "nt" else str(db_path.resolve())
    with _DB_LOCKS_GUARD:
        lock = _DB_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _DB_LOCKS[key] = lock
        return lock


def _is_link(path: Path) -> bool:
    return path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction())


def _rmtree_retry(path: Path, attempts: int = 6, delay: float = 0.1):
    if not path.exists() and not _is_link(path):
        return
    for i in range(attempts):
        try:
            shutil.rmtree(path)
            return
        except OSError:
            if i + 1 < attempts:
                time.sleep(delay)
    shutil.rmtree(path, ignore_errors=True)


def _mkdir_private(path: Path, *, parents: bool = True, exist_ok: bool = True):
    """Create a private directory.
    On POSIX use mode=0o700; on Windows omit mode so directories inherit %LOCALAPPDATA%'s
    user-private SYSTEM/Administrators/User DACL rather than Python 3.13+'s OWNER RIGHTS ACE
    (which breaks dsh-sandbox-windows-acl's Low-integrity WRITE_RESTRICTED token).
    """
    if os.name == "nt":
        path.mkdir(parents=parents, exist_ok=exist_ok)
    else:
        path.mkdir(mode=0o700, parents=parents, exist_ok=exist_ok)


def _ephemeral_root() -> Path:
    """Return an ephemeral staging root outside ROOT.
    On Windows, prefer %LOCALAPPDATA%\\ca-runs because %TEMP% can carry an inherited
    AppContainer ACE (S-1-15-*) that breaks dsh's Low-integrity workspace-write ACL sandbox.
    """
    root_resolved = ROOT.resolve()
    candidates = []
    if os.name == "nt":
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            candidates.append(Path(local_app) / "ca-runs")
    candidates.append(Path(tempfile.gettempdir()) / "ca-runs")
    candidates.append(Path.home() / ".cricketarena-tmp")

    for cand in candidates:
        try:
            resolved = cand.resolve()
            if resolved.is_relative_to(root_resolved):
                continue
            _mkdir_private(resolved, parents=True, exist_ok=True)
            return resolved
        except (OSError, ValueError):
            continue
    raise OSError("failed to locate an ephemeral staging root outside workspace")


def _make_ephemeral_dir(prefix: str) -> Path:
    base = _ephemeral_root()
    for _ in range(16):
        candidate = base / f"{prefix}-{secrets.token_hex(12)}"
        try:
            _mkdir_private(candidate, parents=False, exist_ok=False)
            return candidate
        except FileExistsError:
            continue
    raise OSError("failed to allocate unique ephemeral directory")


def _infer_seats_count(home: Path, window: dict | None = None, default: int = 4) -> int:
    if isinstance(window, dict) and isinstance(window.get("seats_count"), int):
        return window["seats_count"]
    db_path = home / "season.sqlite"
    if db_path.is_file():
        try:
            with closing(sqlite3.connect(db_path)) as conn:
                row = conn.execute("SELECT config FROM season").fetchone()
                if row:
                    cfg = json.loads(row[0])
                    players = cfg.get("players")
                    if isinstance(players, list) and players:
                        return len(players)
        except (sqlite3.Error, ValueError, KeyError, OSError):
            pass
    return default


def _infer_season_format(home: Path) -> tuple[int, tuple[str, ...]]:
    cfg = None
    db_path = home / "season.sqlite"
    if db_path.is_file():
        try:
            with closing(sqlite3.connect(db_path)) as conn:
                row = conn.execute("SELECT config FROM season").fetchone()
                if row:
                    cfg = json.loads(row[0])
        except (sqlite3.Error, ValueError, KeyError, OSError):
            cfg = None
    if cfg is None and (home / "config.json").is_file():
        try:
            cfg = json.loads((home / "config.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cfg = None
    if not isinstance(cfg, dict):
        return 5, ()
    raw_b = cfg.get("bracket", 5)
    bracket = raw_b if type(raw_b) is int and 1 <= raw_b <= 5 else 5
    raw_eb = cfg.get("extra_banned") or ()
    extra = tuple(s for s in raw_eb if isinstance(s, str) and s.strip()) if isinstance(raw_eb, list) else ()
    return bracket, extra


def _validate_deck_with_format(deck: dict, bracket: int = 5, extra_banned: tuple[str, ...] = ()):
    from legality import validate_deck
    params = inspect.signature(validate_deck).parameters
    if "bracket" in params:
        validate_deck(deck, bracket=bracket, extra_banned=extra_banned)
    else:
        if extra_banned:
            banned_set = set(extra_banned)
            used = [*deck.get("commanders", ()), *(deck.get("main") or {}).keys()]
            for card_name in used:
                if card_name in banned_set:
                    raise ValueError(f"banned in this season: {card_name}")
        validate_deck(deck)


class _WinJobObject:
    """Kernel-enforced Windows Job Object with JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE."""

    _k32 = None
    _EXT = None

    @classmethod
    def _init_api(cls):
        if cls._k32 is not None:
            return cls._k32, cls._EXT
        import ctypes.wintypes as wt

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)

        class BASIC(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_int64),
                ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wt.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wt.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wt.DWORD),
                ("SchedulingClass", wt.DWORD),
            ]

        class IO_COUNTERS(ctypes.Structure):
            _fields_ = [(n, ctypes.c_uint64) for n in ("r_op", "w_op", "o_op", "r_tr", "w_tr", "o_tr")]

        class EXT(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", BASIC),
                ("IoInfo", IO_COUNTERS),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wt.LPCWSTR]
        k32.CreateJobObjectW.restype = wt.HANDLE
        k32.SetInformationJobObject.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD]
        k32.SetInformationJobObject.restype = wt.BOOL
        k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
        k32.OpenProcess.restype = wt.HANDLE
        k32.AssignProcessToJobObject.argtypes = [wt.HANDLE, wt.HANDLE]
        k32.AssignProcessToJobObject.restype = wt.BOOL
        k32.TerminateJobObject.argtypes = [wt.HANDLE, wt.UINT]
        k32.TerminateJobObject.restype = wt.BOOL
        k32.CloseHandle.argtypes = [wt.HANDLE]
        k32.CloseHandle.restype = wt.BOOL
        cls._k32, cls._EXT = k32, EXT
        return k32, EXT

    def __init__(self, handle):
        self._handle = handle
        self._lock = threading.Lock()

    @classmethod
    def attach(cls, pid: int) -> "_WinJobObject | None":
        if os.name != "nt" or not pid:
            return None
        try:
            k32, EXT = cls._init_api()
            job = k32.CreateJobObjectW(None, None)
            if not job:
                return None
            info = EXT()
            info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if not k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
                k32.CloseHandle(job)
                return None
            hp = k32.OpenProcess(0x0101, False, int(pid))  # PROCESS_SET_QUOTA | PROCESS_TERMINATE
            if not hp:
                k32.CloseHandle(job)
                return None
            try:
                ok = bool(k32.AssignProcessToJobObject(job, hp))
            finally:
                k32.CloseHandle(hp)
            if not ok:
                k32.CloseHandle(job)
                return None
            return cls(job)
        except Exception:
            return None

    def close(self):
        with self._lock:
            h = self._handle
            self._handle = None
        if h:
            k32, _ = self._init_api()
            k32.TerminateJobObject(h, 1)
            k32.CloseHandle(h)


def _scrub_error(message: str, extra_paths=()) -> str:
    text = str(message)
    roots = [ROOT, ROOT.resolve(), *extra_paths]
    patterns = []
    for p in roots:
        if p is None:
            continue
        s = str(p)
        if s:
            patterns.append(s)
            alt = s.replace("\\", "/")
            if alt != s:
                patterns.append(alt)
    for pat in sorted(set(patterns), key=len, reverse=True):
        text = re.sub(re.escape(pat), "<organizer>", text, flags=re.IGNORECASE if os.name == "nt" else 0)
    return text


def _filter_path_env(raw_path: str) -> str:
    root_resolved = ROOT.resolve()
    kept = []
    seen = set()
    py_dir = str(Path(sys.executable).resolve().parent)

    def _add(entry: str):
        if not entry:
            return
        try:
            resolved = Path(entry).resolve()
            if resolved.is_relative_to(root_resolved):
                return
        except OSError:
            pass
        norm = entry.lower() if os.name == "nt" else entry
        if norm not in seen:
            seen.add(norm)
            kept.append(entry)

    _add(py_dir)
    for item in raw_path.split(os.pathsep):
        _add(item.strip())
    return os.pathsep.join(kept)


def _merge_no_proxy(existing: str) -> str:
    items = [p.strip() for p in existing.split(",") if p.strip()]
    for host in ("127.0.0.1", "localhost"):
        if host not in items:
            items.append(host)
    return ",".join(items)


def _read_env_file_value(env_file: str | Path, key: str) -> str | None:
    path = Path(env_file)
    if not path.is_absolute():
        path = ROOT / path
    if not path.is_file():
        return None
    for raw_line in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        if k.strip() != key:
            continue
        val = v.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        return val
    return None


def _lookup_secret_env(spec: dict, key: str) -> str | None:
    val = os.environ.get(key)
    if val:
        return val
    env_file = spec.get("env_file")
    if env_file:
        return _read_env_file_value(env_file, key)
    return None


def _yaml_scalar(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    return json.dumps(str(value), ensure_ascii=False)


def _render_dsh_patch_yaml(spec: dict, *, api_key_env: str, base_url: str | None) -> str:
    """Build $DSH_HOME/cordis.patch.yml for headless DSH without embedding any secret values."""
    effort = spec.get("dsh_reasoning_effort")
    check(effort is None or base_url, "dsh_reasoning_effort needs a configured relay")
    model = spec.get("model") or (_lookup_secret_env(spec, "DEEPSEEK_MODEL") if base_url else None)
    lines: list[str] = []
    if base_url:
        model_id = model or "deepseek-chat"
        api = spec.get("api") or "openai-completions"
        context_window = int(spec.get("context_window") or 131072)
        max_tokens = int(spec.get("max_tokens") or 8192)
        compat = None
        if api == "openai-completions":
            compat = dict(_DEFAULT_OPENAI_COMPAT)
            if isinstance(spec.get("compat"), dict):
                compat.update(spec["compat"])
        elif isinstance(spec.get("compat"), dict):
            compat = dict(spec["compat"])

        lines.extend([
            "- id: llm-pi-ai",
            "  config:",
            "    providers:",
            "      relay:",
            f"        displayName: {_yaml_scalar(spec.get('display_name') or 'Relay API')}",
            f"        apiKeyEnv: {_yaml_scalar(api_key_env)}",
            f"        api: {_yaml_scalar(api)}",
            f"        baseURL: {_yaml_scalar(base_url)}",
        ])
        if compat:
            lines.append("        compat:")
            for k, v in compat.items():
                lines.append(f"          {k}: {_yaml_scalar(v)}")
        lines.extend([
            "        models:",
            f"          - id: {_yaml_scalar(model_id)}",
            f"            contextWindow: {context_window}",
            f"            maxTokens: {max_tokens}",
        ])
        if effort is not None:
            check(compat and compat.get("thinkingFormat") == "deepseek" and effort in ("off", "high"),
                  "dsh_reasoning_effort requires DeepSeek completions and off or high")
            # Hand-declared routes have no reasoning metadata by default.
            # Without this map, pi-ai omits thinking even for an explicit off.
            lines.extend([
                "            reasoningEfforts:",
                '              "off": "off"',
                '              high: "high"',
            ])
        lines.extend([
            "- id: agent-default-model",
            "  config:",
            "    provider: \"relay\"",
            f"    model: {_yaml_scalar(model_id)}",
        ])
        if effort is not None:
            lines.append(f"    reasoningEffort: {_yaml_scalar(effort)}")
    elif model:
        lines.extend([
            "- id: agent-default-model",
            "  config:",
            "    provider: \"deepseek-official\"",
            f"    model: {_yaml_scalar(model)}",
        ])

    lines.extend([
        "- id: session-title-llm",
        "  disabled: true",
    ])
    return "\n".join(lines) + "\n"


def _provision_dsh_home(seat_runtime: Path, spec: dict, env: dict[str, str]):
    """Provision an isolated per-seat DSH_HOME & DSH_AGENTS_HOME so concurrent dsh seats never collide."""
    dsh_home = seat_runtime / "dsh-home"
    dsh_agents = seat_runtime / "dsh-agents"
    _mkdir_private(dsh_home, parents=True, exist_ok=True)
    _mkdir_private(dsh_agents, parents=True, exist_ok=True)

    env["DSH_HOME"] = str(dsh_home)
    env["DSH_AGENTS_HOME"] = str(dsh_agents)
    env["DSH_TELEMETRY_DISABLED"] = "1"

    api_key_env = spec.get("api_key_env") or "DEEPSEEK_API_KEY"
    check(isinstance(api_key_env, str) and bool(_DSH_ENV_NAME_RE.match(api_key_env)),
          f"invalid api_key_env name: {api_key_env!r}")

    base_url = spec.get("base_url")
    if not base_url and spec.get("base_url_env"):
        base_url = _lookup_secret_env(spec, spec["base_url_env"])
    if not base_url:
        base_url = _lookup_secret_env(spec, "DEEPSEEK_BASE_URL")

    api_key = _lookup_secret_env(spec, api_key_env)
    if api_key:
        env[api_key_env] = api_key
        if not base_url and api_key_env != "DEEPSEEK_API_KEY":
            env["DEEPSEEK_API_KEY"] = api_key

    patch_yaml = _render_dsh_patch_yaml(spec, api_key_env=api_key_env, base_url=base_url)
    (dsh_home / "cordis.patch.yml").write_text(patch_yaml, encoding="utf-8")


def _discover_git_bash_path() -> str | None:
    """Locate Git for Windows bash.exe without resolving the WindowsApps WSL stub."""
    candidates: list[Path] = []
    git_exe = shutil.which("git.exe")
    if git_exe:
        try:
            resolved = Path(git_exe).resolve()
            if len(resolved.parents) > 1:
                candidates.append(resolved.parents[1] / "bin" / "bash.exe")
        except OSError:
            pass
    candidates.append(Path(r"C:\Program Files\Git\bin\bash.exe"))
    for cand in candidates:
        try:
            if cand.is_file():
                return str(cand)
        except OSError:
            continue
    return None


def _client_base_url(spec):
    if spec.get("base_url"):
        return spec["base_url"]
    if spec.get("base_url_env"):
        return _lookup_secret_env(spec, spec["base_url_env"])
    if spec["client"] == "dsh":
        return _lookup_secret_env(spec, "DEEPSEEK_BASE_URL")
    if spec["client"] == "gemini" and spec.get("env_file"):
        # Never implicitly route a seat key to the organizer's gateway.
        return _read_env_file_value(spec["env_file"], "GOOGLE_GEMINI_BASE_URL")
    return None


def build_client_env(seat_tmp: Path, seat_runtime: Path, spec: dict | None = None) -> dict[str, str]:
    """Build a minimal, scrubbed environment dictionary for a contestant subprocess."""
    env: dict[str, str] = {}
    for key in _OS_ENV_ALLOWLIST:
        val = os.environ.get(key)
        if val is not None:
            env[key] = val

    env["PATH"] = _filter_path_env(os.environ.get("PATH", ""))
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONNOUSERSITE"] = "1"
    env["TEMP"] = str(seat_tmp)
    env["TMP"] = str(seat_tmp)
    env["TMPDIR"] = str(seat_tmp)

    client = spec.get("client") if spec is not None else None
    if spec is None or client == "gemini":
        seat_home = seat_runtime / "home"
        (seat_home / "AppData" / "Roaming").mkdir(parents=True, exist_ok=True)
        (seat_home / "AppData" / "Local").mkdir(parents=True, exist_ok=True)
        env["HOME"] = str(seat_home)
        env["USERPROFILE"] = str(seat_home)
        env["APPDATA"] = str(seat_home / "AppData" / "Roaming")
        env["LOCALAPPDATA"] = str(seat_home / "AppData" / "Local")
    if spec is None:
        env["NO_PROXY"] = "127.0.0.1,localhost"
        env["no_proxy"] = "127.0.0.1,localhost"
        return env

    # Paid/configured client: forward proxy/CA settings and client-specific auth only.
    for key in _PROXY_ENV_KEYS:
        val = os.environ.get(key)
        if val is not None:
            env[key] = val
    no_proxy = _merge_no_proxy(os.environ.get("NO_PROXY") or os.environ.get("no_proxy") or "")
    env["NO_PROXY"] = no_proxy
    env["no_proxy"] = no_proxy

    if client == "gemini":
        if spec.get("trace_gemini"):
            env["ARENA_GEMINI_TRACE"] = "1"
        env["GEMINI_CLI_HOME"] = env["HOME"]
        env["GEMINI_CLI_TRUST_WORKSPACE"] = "true"
        env["GEMINI_CLI_NO_RELAUNCH"] = "1"
        # With a custom base URL the CLI otherwise infers gateway auth.
        config_dir = seat_home / ".gemini"
        _mkdir_private(config_dir, parents=True, exist_ok=True)
        settings = {"security": {"auth": {"selectedType": "gemini-api-key"}}}
        if "gemini_loop_model" in spec:
            # Keep loop detection enabled on relays without the CLI's preview models.
            models = {"loop-detection": spec["gemini_loop_model"],
                      "loop-detection-double-check": spec.get("model")}
            check(all(isinstance(m, str) and m.startswith("gemini-") and
                      m.removeprefix("gemini-").replace("-", "").replace(".", "").isalnum()
                      for m in models.values()), "expected concrete Gemini loop and main models")
            settings["modelConfigs"] = {"customAliases": {
                name: {"extends": "base", "modelConfig": {"model": model}}
                for name, model in models.items()}}
        (config_dir / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
    else:
        for key in ("USERPROFILE", "HOME", "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA"):
            val = os.environ.get(key)
            if val is not None:
                env[key] = val

    if client == "dsh":
        _provision_dsh_home(seat_runtime, spec, env)
    else:
        client_env_allow = {
            "claude": (
                "ANTHROPIC_API_KEY",
                "ANTHROPIC_BASE_URL",
                "ANTHROPIC_AUTH_TOKEN",
                "CLAUDE_CODE_USE_BEDROCK",
                "CLAUDE_CODE_USE_VERTEX",
                "CLAUDE_CODE_GIT_BASH_PATH",
            ),
            "codex": ("CODEX_API_KEY", "OPENAI_API_KEY", "OPENAI_BASE_URL", "CODEX_HOME"),
            "agy": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
            "gemini": () if spec.get("api_key_env") else ("GEMINI_API_KEY",),
        }.get(client, ())
        for key in client_env_allow:
            if spec and key == spec.get("alternate_key_env"):
                continue
            val = _lookup_secret_env(spec, key)
            if val:
                env[key] = val
        if client == "claude" and spec.get("env_file"):
            claude_cfg_from_file = _read_env_file_value(spec["env_file"], "CLAUDE_CONFIG_DIR")
            if claude_cfg_from_file:
                env["CLAUDE_CONFIG_DIR"] = claude_cfg_from_file
        if client == "claude" and os.name == "nt" and not env.get("CLAUDE_CODE_GIT_BASH_PATH"):
            git_bash = _discover_git_bash_path()
            if git_bash:
                env["CLAUDE_CODE_GIT_BASH_PATH"] = git_bash
        api_key_env = spec.get("api_key_env")
        if api_key_env:
            val = _lookup_secret_env(spec, api_key_env)
            if val:
                env[api_key_env] = val
                if client == "codex":
                    env["CODEX_API_KEY"] = val
                    env["OPENAI_API_KEY"] = val
                elif client == "claude" and api_key_env != "ANTHROPIC_AUTH_TOKEN":
                    env["ANTHROPIC_API_KEY"] = val
                elif client in ("agy", "gemini"):
                    env["GEMINI_API_KEY"] = val
        base_url = _client_base_url(spec)
        if base_url:
            if client == "codex":
                env["OPENAI_BASE_URL"] = base_url
            elif client == "claude":
                env["ANTHROPIC_BASE_URL"] = base_url
            elif client == "gemini":
                env["GOOGLE_GEMINI_BASE_URL"] = base_url
                # The CLI defaults to 60 s, shorter than observed relay waits.
                # Still subject to the original development window deadline.
                env["GEMINI_API_HEADERS_TIMEOUT_MS"] = "120000"

    # Optional explicit extra env from untracked clients config (never allow organizer path or TEMP override).
    extra = spec.get("env")
    if isinstance(extra, dict):
        root_str = str(ROOT.resolve()).lower()
        for k, v in extra.items():
            if not isinstance(k, str) or not isinstance(v, str):
                continue
            if k.upper() in ("TEMP", "TMP", "TMPDIR", "PYTHONPATH", "PYTHONSTARTUP", "DSH_HOME", "DSH_AGENTS_HOME"):
                continue
            if client == "gemini" and k.upper() in ("GEMINI_CLI_HOME", "HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA"):
                continue
            if root_str in v.lower():
                continue
            env[k] = v

    if client == "claude":
        has_claude_config = any(k.upper() == "CLAUDE_CONFIG_DIR" and v.strip() for k, v in env.items())
        if not has_claude_config:
            for k in [k for k in env if k.upper() == "CLAUDE_CONFIG_DIR"]:
                del env[k]
            claude_config = seat_runtime / "claude-config"
            _mkdir_private(claude_config, parents=True, exist_ok=True)
            if spec.get("show_thinking_summaries", True):
                settings_file = claude_config / "settings.json"
                if not settings_file.exists():
                    settings_file.write_text(
                        json.dumps({"showThinkingSummaries": True}, separators=(",", ":")),
                        encoding="utf-8",
                    )
            env["CLAUDE_CONFIG_DIR"] = str(claude_config)
    return env


def command(spec):
    client, model = spec["client"], spec.get("model")
    local = CLIENTS / "node_modules"
    npm = Path(os.getenv("APPDATA", ".")) / "npm/node_modules"
    profile = spec.get("profile") or "headless"
    dsh_flags = ["--profile", profile, "--permission-mode", "workspace-write", "--approval-policy", "never"]
    if spec.get("json", True):
        dsh_flags.append("--json")
    codex_flags = [
        "exec",
        "--ignore-user-config",
        "--ephemeral",
        "--ignore-rules",
        "--skip-git-repo-check",
        "--sandbox",
        "workspace-write",
        "-c",
        'approval_policy="never"',
        "-c",
        "sandbox_workspace_write.network_access=true",
        "-c",
        'web_search="live"',
        *(["-c", 'windows.sandbox="unelevated"'] if os.name == "nt" else []),
        *(
            ["-c", f"model_reasoning_effort={json.dumps(str(spec['codex_reasoning_effort']))}"]
            if spec.get("codex_reasoning_effort")
            else []
        ),
        *(
            ["-c", f"model_reasoning_summary={json.dumps(str(spec['codex_reasoning_summary']))}"]
            if spec.get("codex_reasoning_summary")
            else []
        ),
        *(["--json"] if spec.get("json") else []),
    ]
    claude_flags = [
        "--permission-mode",
        "acceptEdits",
        "--allowedTools",
        "Bash,Read,Edit,Write,Glob,Grep,WebSearch,WebFetch",
        *(["--no-session-persistence"] if spec.get("session_persistence") is False else []),
        "--safe-mode",
        *(["--output-format", "stream-json", "--verbose"] if spec.get("stream_json", True) else []),
        "-p",
    ]
    commands = {
        "dsh": ([local / "node-win-x64/bin/node.exe", local / "@deepseek-ai/dsh/lib/bin.js"], dsh_flags),
        "gemini": ([local / "node-win-x64/bin/node.exe", local / "@google/gemini-cli/bundle/gemini.js"], ["--yolo", "-p"]),
        "agy": ([CLIENTS / "agy.exe"], ["--sandbox", "--dangerously-skip-permissions", "--disable-slash-commands", "-p"]),
        "claude": ([npm / "@anthropic-ai/claude-code/bin/claude.exe"], claude_flags),
        "codex": ([shutil.which("node.exe") or "node.exe", npm / "@openai/codex/bin/codex.js"], codex_flags),
    }
    check(client in commands, f"unknown client: {client}")
    prefix, flags = commands[client]
    native = shutil.which(client + (".exe" if os.name == "nt" else ""))
    if native and client != "gemini":
        prefix = [native]
    if client == "claude" and os.name == "nt":
        bundled = CLIENTS.parent / "edh-claude-2.1.345/node_modules/@anthropic-ai/claude-code/bin/claude.exe"
        if bundled.is_file():
            prefix = [bundled]
    if spec.get("executable"):
        prefix = [spec["executable"]]
    check(all(Path(p).is_file() for p in prefix), f"missing {client} installation")
    if client == "gemini" and not spec.get("executable") and (_client_base_url(spec) or spec.get("trace_gemini")):
        trace = ROOT / "tools/gemini_trace.cjs"
        check(trace.is_file(), "missing Gemini trace helper")
        prefix = [prefix[0], "--require", trace, prefix[1]]
    if model:
        if client == "dsh":
            # Configured in per-seat $DSH_HOME/cordis.patch.yml during develop().
            pass
        elif client == "codex":
            flags = [*flags, "--model", model]
        else:
            flags = ["--model", model, *flags]
    if client == "agy" and spec.get("effort"):
        flags = ["--effort", str(spec["effort"]), *flags]
    return [*map(str, prefix)], [*flags, TASK]


def doctor(specs):
    status = {}
    for name, spec in specs.items():
        rt = None
        try:
            prefix, _ = command(spec)
            rt = _make_ephemeral_dir("ca-doc")
            seat_tmp = rt / "tmp"
            _mkdir_private(seat_tmp, parents=True, exist_ok=True)
            env = build_client_env(seat_tmp, rt, spec=spec)
            run = subprocess.run([*prefix, "--version"], stdin=subprocess.DEVNULL,
                                 capture_output=True, encoding="utf-8", errors="replace",
                                 timeout=20, check=True, env=env)
            info = {
                "available": True,
                "client": spec["client"],
                "version": (run.stdout or run.stderr).strip()[:100],
                "model": spec.get("model") or "client default",
            }
            if spec.get("base_url"):
                info["base_url"] = spec["base_url"]
            if spec["client"] == "dsh" and spec.get("dsh_reasoning_effort"):
                info["dsh_reasoning_effort"] = spec["dsh_reasoning_effort"]
            if spec["client"] == "gemini" and env.get("GEMINI_API_HEADERS_TIMEOUT_MS"):
                info["headers_timeout_ms"] = int(env["GEMINI_API_HEADERS_TIMEOUT_MS"])
            if spec["client"] == "gemini" and "gemini_loop_model" in spec:
                info["gemini_loop_model"] = spec["gemini_loop_model"]
            status[name] = info
        except (ValueError, OSError, subprocess.SubprocessError) as e:
            status[name] = {"available": False, "client": spec.get("client"), "error": str(e)}
        finally:
            if rt is not None:
                _rmtree_retry(rt)
    return status


def _safe_rel_parts(name: str) -> list[str]:
    check(isinstance(name, str) and bool(name), "invalid file name")
    check("\\" not in name and ":" not in name and "\x00" not in name, "invalid file name")
    parts = name.split("/")
    for part in parts:
        check(
            bool(part)
            and part not in (".", "..", "__pycache__")
            and not part.endswith((" ", "."))
            and not (ntpath.isreserved(part) if hasattr(ntpath, "isreserved") else PureWindowsPath(part).is_reserved()),
            "invalid file name",
        )
    return parts


def _extract_frozen_snapshots(home: Path, player: str, number: int, folder: Path):
    """Extract authoritative prior-round frozen packages for `player` from season.sqlite."""
    if number <= 1:
        return
    db_path = home / "season.sqlite"
    if not db_path.is_file():
        return
    with closing(sqlite3.connect(db_path)) as conn:
        rows = conn.execute(
            "SELECT id, plan FROM rounds WHERE id < ? AND plan IS NOT NULL ORDER BY id",
            (number,),
        ).fetchall()
        for prev_round, plan_json in rows:
            plan = json.loads(plan_json)
            digest = plan.get("entries", {}).get(player)
            if not digest:
                continue
            entry_row = conn.execute(
                "SELECT payload FROM entries WHERE round=? AND player=? AND digest=? ORDER BY id DESC LIMIT 1",
                (prev_round, player, digest),
            ).fetchone()
            if not entry_row:
                continue
            blob = entry_row[0]
            check(hashlib.sha256(blob).hexdigest() == digest, f"frozen snapshot checksum mismatch for round {prev_round}")
            entry = json.loads(blob)
            dest = folder / "frozen" / f"round-{prev_round}"
            if dest.exists() or _is_link(dest):
                _rmtree_retry(dest)
            bot_dest = dest / "bot"
            bot_dest.mkdir(parents=True, exist_ok=True)
            (dest / "deck.json").write_bytes(encode(entry["deck"]))
            bot_root = bot_dest.resolve()
            for rel_name, b64 in entry["files"].items():
                parts = _safe_rel_parts(rel_name)
                target = bot_dest.joinpath(*parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                check(target.resolve().is_relative_to(bot_root), "invalid frozen file path")
                target.write_bytes(base64.b64decode(b64, validate=True))
            (dest / "manifest.json").write_bytes(encode({
                "round": prev_round,
                "player": player,
                "sha256": digest,
            }))


def season_fingerprint(home: Path) -> str:
    """Opaque deterministic tag tying an ephemeral workspace to its season without leaking paths."""
    norm = os.path.normcase(str(Path(home).resolve()))
    return hashlib.sha256(f"ca-season:{norm}".encode("utf-8")).hexdigest()[:24]


def _compact_analytics_summary(home: Path, round_item: dict) -> dict | None:
    round_num = round_item.get("round")
    if type(round_num) is not int:
        return None
    analytics_path = home / f"round-{round_num}" / "analytics.json"
    if not analytics_path.is_file() or _is_link(analytics_path):
        return None
    try:
        analytics = read(analytics_path)
    except (OSError, ValueError, TypeError):
        return None
    if not isinstance(analytics, dict):
        return None
    plan_id = round_item.get("plan_id")
    if plan_id and analytics.get("plan_id") and analytics.get("plan_id") != plan_id:
        return None
    players_map = analytics.get("players") if isinstance(analytics.get("players"), dict) else {}
    raw_wins = analytics.get("wins")
    if isinstance(raw_wins, dict):
        wins = dict(raw_wins)
    else:
        wins = {
            p: ps.get("wins")
            for p, ps in players_map.items()
            if isinstance(ps, dict) and "wins" in ps
        }
    mean_placement = {
        p: ps.get("mean_placement")
        for p, ps in players_map.items()
        if isinstance(ps, dict)
    }
    forfeits_count = {
        p: ps.get("forfeits_count", 0)
        for p, ps in players_map.items()
        if isinstance(ps, dict)
    }
    raw_reasons = analytics.get("win_reasons")
    win_reasons = dict(raw_reasons) if isinstance(raw_reasons, dict) else {}
    return {
        "wins": wins,
        "mean_placement": mean_placement,
        "forfeits_count": forfeits_count,
        "win_reasons": win_reasons,
    }


def compact_review_rounds(home: Path, previous) -> list:
    """Strip heavy frontend `timelines` frame arrays from contestant review.json while
    keeping contestant-useful fields and attaching compact per-round analytics_summary."""
    home = Path(home)
    if not isinstance(previous, list):
        return previous
    compacted = []
    for item in previous:
        if not isinstance(item, dict):
            compacted.append(item)
            continue
        slim = {k: v for k, v in item.items() if k != "timelines"}
        if "analytics_summary" not in slim:
            summary = _compact_analytics_summary(home, slim)
            if summary is not None:
                slim["analytics_summary"] = summary
        compacted.append(slim)
    return compacted


def _render_task_md(
    player: str,
    number: int,
    seats_count: int,
    *,
    bracket: int = 5,
    extra_banned: tuple[str, ...] = (),
) -> str:
    fmt_label = "two-player 1v1 Magic Commander (EDH)" if seats_count == 2 else f"{seats_count}-player Magic Commander (EDH)"
    seat_range = f"0..{seats_count - 1}"
    bracket_desc = {
        1: "Bracket 1 (Exhibition): 0 Game Changers, 0 Permanent Fast Mana, 0 extra-turn cards, no Commander Spellbook R/S/P/O combos, no Mass Land Denial.",
        2: "Bracket 2 (Battlecruiser): 0 Game Changers, 0 Permanent Fast Mana, <= 1 extra-turn card, no Commander Spellbook R/S/P/O combos, no Mass Land Denial.",
        3: "Bracket 3 (Clash): <= 3 Game Changers, 0 Permanent Fast Mana, <= 1 extra-turn card, no Commander Spellbook R/S/P combos (2-card/fast/lock/extra-turn/MLD combos or 1-card engines), no Mass Land Denial.",
        4: "Bracket 4 (High-Power): <= 6 Game Changers (<= 3 Permanent Fast Mana).",
        5: "Bracket 5 (Unlimited / cEDH): all legal Commander pool cards permitted.",
    }.get(bracket, f"Bracket {bracket}")
    ban_line = f"\n- Season extra banned cards: {', '.join(extra_banned)}" if extra_banned else ""
    prior_section = ""
    if number > 1:
        prior_section = f"""
## Multi-Round Review & Frozen Recovery
- `review.json` contains prior round public results, decklists, public game logs, and per-round `analytics_summary` (when available).
- `frozen/round-{number - 1}/deck.json` and `frozen/round-{number - 1}/bot/` contain your exact frozen submission from round {number - 1}. You can inspect, diff, or restore from it at any time.
- You can create local sparring subdirectories inside this workspace (e.g. `sparring/opp1/deck.json` and `sparring/opp1/bot/`) modeled after public `review.json` opponent decks and test counterplay via `python arena_cli.py practice --seed 42 --seat 0 --opponents sparring/opp1`.
"""
    return f"""# CricketArena · Round {number} · {player}

You are building a **{fmt_label}** deck and autonomous bot (`seats_count = {seats_count}`). Maximize match wins.

## First checkpoint
Check `python arena_cli.py status` now. Aim to have a legal deck and a small,
working deck-specific change to the starter bot submitted within the first
third of your time. Save one change per tool call. Check and submit this
version before long searches, practice runs or a rewrite. Then practice,
fix any faults and submit improved versions while time remains. Calls can
take minutes to finish. Unfinished tool calls at the deadline are lost.

## Rules & Runtime Constraints
- Read `README.md` for the `protocol: 1` JSON Lines interface and `sdk.py` helpers (`sdk_reference.py` always holds the clean reference SDK).
- Construct a legal 100-card Commander deck in `deck.json` (`commanders` + `main`).
- Active season tier: **{bracket_desc}**{ban_line}
- Implement your bot in `bot/main.py` using **Python 3.12 standard library only**.
- On Windows, avoid writing a UTF-8 BOM into `.py` files (prefer Python `Path.write_text(..., encoding="utf-8")` instead of PowerShell 5.1 `Set-Content -Encoding UTF8`).
- Public web search and online MTG documentation lookup are permitted during this development window. During formal matches and practice games, your bot runs in an offline, read-only Linux sandbox (no network, no filesystem writes, strict CPU/memory/step limits).
- Work strictly inside this workspace directory. Do not attempt to inspect other contestants or organizer files. Do not place secrets or unrelated files inside `bot/`.

## Offline Card Catalog & Deck Tools
- `rules/pool.json` and `rules/cards.json` provide the complete offline Commander legal pool with mana costs, types, P/T, and oracle text.
- Use `card_search.py` to browse and validate offline:
  - `python card_search.py commanders --ci G --limit 20`
  - `python card_search.py search --ci G --type Creature --cmc-max 3 --limit 20`
  - `python card_search.py show "Sol Ring"`
  - `python card_search.py deck deck.json`

## Check, Practice & Submit via `arena_cli.py`
Initial timer, seat count, and local broker credentials are in `window.json`.
Use `python arena_cli.py status` for your current deadline, including any API latency credit.
- Budget time for a working submission before optimization. Check remaining time often.
  After your first submission, practice immediately, inspect
  `diagnostics.forfeited` and `diagnostics.stderr`, fix runtime errors and resubmit.
  A syntax check alone cannot find runtime errors. Re-submit improvements before the deadline.
- Check window status & latest accepted entry: `python arena_cli.py status`
- Validate deck legality, package limits, and Python syntax: `python arena_cli.py check`
- Run an isolated {seats_count}-seat practice game (`--seat` in `{seat_range}`):
  `python arena_cli.py practice --seed 42 --seat 0 --save practice-result.json`
  You may also pass `--opponents <dir1> ...` (1 to {seats_count - 1} subdirectories inside your workspace, each containing `deck.json` and `bot/`) to spar against your own simulated opponent archetypes or prior versions; unallocated seats default to bundled tribal fixture bots.
  Practice returns `public_log` plus candidate-only `diagnostics` (including captured bot `stderr`, your seat's `candidate_actions`, and exact engine `fault` / rejection details if your bot faults).
  **Important**: Formal tournament matches pair you against the **other live contestant(s) in the season** (who design arbitrary Commander decks and custom bots), NOT the bundled fixture bots — build a strong general deck and bot rather than overfitting solely to fixture tribes.
- Submit your current `deck.json` and `bot/`: `python arena_cli.py submit`
  You may also write an empty `SUBMIT-{number}` file as a fallback trigger; check `receipt-{number}.json` for the recorded `sha256` or error.
- Exiting cleanly (`code 0`) automatically submits changed files. To intentionally keep an unchanged entry from the prior round, submit explicitly with `python arena_cli.py submit` (or write `SUBMIT-{number}`).
{prior_section}
## Notes
- Save your strategy notes, test findings, and TODOs in `NOTES.md` — it persists across rounds.
"""


def prepare(home, player, number, previous, *, seats_count=None):
    home = Path(home)
    seats = _infer_seats_count(home) if seats_count is None else int(seats_count)
    bracket, extra_banned = _infer_season_format(home)
    folder = home / "work" / player
    is_new = not folder.exists()
    if is_new:
        shutil.copytree(ROOT / "starter", folder, ignore=shutil.ignore_patterns("__pycache__"))
    (folder / "rules").mkdir(exist_ok=True)
    shutil.copyfile(ROOT / "rules/pool.json", folder / "rules/pool.json")
    if (ROOT / "rules/spellbook_brackets.json.gz").is_file():
        shutil.copyfile(ROOT / "rules/spellbook_brackets.json.gz", folder / "rules/spellbook_brackets.json.gz")
    if (ROOT / "rules/cards.json").is_file():
        shutil.copyfile(ROOT / "rules/cards.json", folder / "rules/cards.json")
    fmt_file = folder / "rules/format.json"
    if bracket != 5 or extra_banned:
        fmt_file.write_bytes(encode({"bracket": bracket, "extra_banned": list(extra_banned)}))
    else:
        fmt_file.unlink(missing_ok=True)
    shutil.copyfile(ROOT / "src" / "legality.py", folder / "legality.py")
    shutil.copyfile(ROOT / "starter/README.md", folder / "README.md")
    shutil.copyfile(ROOT / "starter/arena_cli.py", folder / "arena_cli.py")
    if (ROOT / "starter/card_search.py").is_file():
        shutil.copyfile(ROOT / "starter/card_search.py", folder / "card_search.py")
    # Refresh sdk_reference.py every round while preserving contestant edits to bot/sdk.py.
    if (ROOT / "starter/bot/sdk.py").is_file():
        shutil.copyfile(ROOT / "starter/bot/sdk.py", folder / "sdk_reference.py")
        if is_new or not (folder / "bot").exists():
            (folder / "bot").mkdir(exist_ok=True)
            shutil.copyfile(ROOT / "starter/bot/sdk.py", folder / "bot/sdk.py")

    (folder / "review.json").write_bytes(encode(compact_review_rounds(home, previous)))
    _extract_frozen_snapshots(home, player, number, folder)
    (folder / "TASK.md").write_text(
        _render_task_md(player, number, seats, bracket=bracket, extra_banned=extra_banned),
        encoding="utf-8",
    )
    return folder


def _stage_workspace(persistent: Path, stage_dir: Path):
    """Copy persistent contestant files into an ephemeral staging directory without following links."""
    persistent_root = persistent.resolve()
    for root, dirs, files in os.walk(persistent, followlinks=False):
        root_path = Path(root)
        rel_root = root_path.relative_to(persistent)
        # Filter out symlinks, junctions, and cache dirs before descending.
        kept_dirs = []
        for d in dirs:
            d_path = root_path / d
            if d in _SKIP_DIRS or _is_link(d_path):
                continue
            try:
                if not d_path.resolve().is_relative_to(persistent_root):
                    continue
            except OSError:
                continue
            kept_dirs.append(d)
        dirs[:] = kept_dirs

        dest_dir = stage_dir / rel_root
        dest_dir.mkdir(parents=True, exist_ok=True)
        for f in files:
            if rel_root == Path(".") and (f == "window.json" or f.startswith("SUBMIT-")):
                continue
            src = root_path / f
            if _is_link(src) or not src.is_file():
                continue
            try:
                if not src.resolve().is_relative_to(persistent_root):
                    continue
            except OSError:
                continue
            shutil.copyfile(src, dest_dir / f)


def _copy_tree_safe(src_dir: Path, dst_dir: Path, stage_root: Path, budget: dict):
    """Copy a contestant directory cleanly, skipping symlinks, junctions, caches, and oversized files."""
    dst_dir.mkdir(parents=True, exist_ok=True)
    for root, dirs, files in os.walk(src_dir, followlinks=False):
        root_path = Path(root)
        rel_root = root_path.relative_to(src_dir)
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

        target_parent = dst_dir / rel_root
        target_parent.mkdir(parents=True, exist_ok=True)
        for f in sorted(files):
            sp = root_path / f
            if _is_link(sp) or not sp.is_file():
                continue
            try:
                if not sp.resolve().is_relative_to(stage_root):
                    continue
                size = sp.stat().st_size
            except OSError:
                continue
            if size > _MAX_SYNC_FILE_BYTES:
                continue
            if budget["files"] >= _MAX_SYNC_FILES or budget["bytes"] + size > _MAX_SYNC_TOTAL_BYTES:
                continue
            shutil.copyfile(sp, target_parent / f)
            budget["files"] += 1
            budget["bytes"] += size


def _sync_back(stage_dir: Path, persistent: Path):
    """Sync contestant-editable files (deck.json, bot/, NOTES.md, receipt-*.json, drafts)
    from ephemeral stage_dir back to persistent workspace, excluding links/oversized junk/platform files.
    """
    persistent.mkdir(parents=True, exist_ok=True)
    stage_root = stage_dir.resolve()
    budget = {"files": 0, "bytes": 0}

    # 1. Sync bot/ cleanly (reflecting deletions while never following links).
    src_bot = stage_dir / "bot"
    if src_bot.is_dir() and not _is_link(src_bot):
        tmp_bot = persistent / f".bot-sync-{secrets.token_hex(6)}"
        try:
            _copy_tree_safe(src_bot, tmp_bot, stage_root, budget)
            dst_bot = persistent / "bot"
            if dst_bot.exists() or _is_link(dst_bot):
                _rmtree_retry(dst_bot)
            tmp_bot.rename(dst_bot)
        finally:
            if tmp_bot.exists():
                _rmtree_retry(tmp_bot)

    # 2. Sync top-level contestant-editable files & drafts (deck.json, NOTES.md, receipt-*.json, drafts).
    for item in sorted(stage_dir.iterdir(), key=lambda p: p.name):
        name = item.name
        if name == "bot" or name in _PLATFORM_ENTRIES or name.startswith("SUBMIT-"):
            continue
        if name in _SKIP_DIRS or name.startswith("."):
            continue
        if _is_link(item):
            continue
        try:
            if not item.resolve().is_relative_to(stage_root):
                continue
        except OSError:
            continue
        if item.is_file():
            try:
                size = item.stat().st_size
            except OSError:
                continue
            if size > _MAX_SYNC_FILE_BYTES:
                continue
            if budget["files"] >= _MAX_SYNC_FILES or budget["bytes"] + size > _MAX_SYNC_TOTAL_BYTES:
                continue
            shutil.copyfile(item, persistent / name)
            budget["files"] += 1
            budget["bytes"] += size
        elif item.is_dir():
            dst_sub = persistent / name
            if _is_link(dst_sub):
                continue
            _copy_tree_safe(item, dst_sub, stage_root, budget)


def _stage_payload_into(
    body: dict,
    dest: Path,
    *,
    bracket: int = 5,
    extra_banned: tuple[str, ...] = (),
) -> tuple[bytes, int, int]:
    """Validate and materialize a `{deck, files}` broker request into organizer temp dir `dest`."""
    check(isinstance(body, dict), "expected JSON object")
    check("deck" in body and "files" in body, "expected 'deck' and 'files'")
    files = body["files"]
    check(isinstance(files, dict) and 1 <= len(files) <= 256, "expected 1..256 bot files")

    (dest / "deck.json").write_bytes(encode(body["deck"]))
    bot_dir = dest / "bot"
    bot_dir.mkdir(parents=True, exist_ok=True)
    bot_root = bot_dir.resolve()

    total_bytes = 0
    for rel_name, payload in files.items():
        parts = _safe_rel_parts(rel_name)
        check(isinstance(payload, str), f"invalid base64 payload for {rel_name}")
        try:
            raw = base64.b64decode(payload, validate=True)
        except (ValueError, TypeError) as exc:
            raise ValueError(f"invalid base64 for {rel_name}") from exc
        total_bytes += len(raw)
        check(total_bytes <= LIMIT, "bot exceeds 8 MiB")
        target = bot_dir.joinpath(*parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        check(target.resolve().is_relative_to(bot_root), "invalid file path")
        with target.open("xb") as fp:
            fp.write(raw)

    pkg_bytes = package(dest)
    _validate_deck_with_format(body["deck"], bracket=bracket, extra_banned=extra_banned)
    return pkg_bytes, total_bytes, len(files)


def _compile_all_python(bot_dir: Path):
    """Syntax-check main.py and every .py file under bot_dir."""
    for path in sorted(bot_dir.rglob("*.py")):
        rel = path.relative_to(bot_dir).as_posix()
        try:
            compile(path.read_bytes(), rel, "exec")
        except SyntaxError as exc:
            raise SyntaxError(f"{rel}:{exc.lineno}: {exc.msg}") from exc


class ContestantBroker:
    """Ephemeral 127.0.0.1:0 HTTP broker bound strictly to one seat `(player, round)`."""

    def __init__(
        self,
        home: Path,
        round_number: int,
        player: str,
        seats_count: int,
        deadline: float,
        stage_dir: Path,
        persistent_dir: Path,
        *,
        token: str | None = None,
        practice_fn=None,
    ):
        self.home = Path(home)
        self.round_number = int(round_number)
        self.player = str(player)
        self.seats_count = int(seats_count)
        self.deadline = float(deadline)
        self.stage_dir = Path(stage_dir)
        self.persistent_dir = Path(persistent_dir)
        self.token = token or secrets.token_urlsafe(32)
        self._practice_fn = practice_fn

        self._state_lock = threading.Lock()
        self.last_receipt: dict | None = None
        self.last_submitted_bytes: bytes | None = None
        self.last_error: dict | None = None

        self._practice_lock = threading.Lock()
        self._queue_lock = threading.Lock()
        self._practice_waiting = 0
        self._active_lock = threading.Lock()
        self._active_loop: asyncio.AbstractEventLoop | None = None
        self._active_task: asyncio.Task | None = None
        self._cancelled_tasks: set[asyncio.Task] = set()
        self._practice_threads: set[threading.Thread] = set()
        self._closed = False

        broker = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format, *args):
                return

            def _send_json(self, code: int, obj: dict):
                body = encode(obj)
                try:
                    self.send_response(code)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                    return

            def _authenticate(self) -> bool:
                expected_host = f"127.0.0.1:{self.server.server_port}"
                if self.headers.get("Host") != expected_host:
                    self._send_json(403, {"ok": False, "error": "invalid Host header"})
                    return False
                if self.headers.get("Origin") is not None:
                    self._send_json(403, {"ok": False, "error": "Origin header not permitted"})
                    return False
                auth = self.headers.get("Authorization") or ""
                if not auth.startswith("Bearer "):
                    self._send_json(401, {"ok": False, "error": "missing Bearer token"})
                    return False
                supplied = auth[7:]
                if not supplied or not hmac.compare_digest(supplied, broker.token):
                    self._send_json(403, {"ok": False, "error": "invalid broker token"})
                    return False
                return True

            def _read_json_body(self) -> dict | None:
                if self.headers.get_content_type() != "application/json":
                    self._send_json(415, {"ok": False, "error": "expected application/json"})
                    return None
                raw_len = self.headers.get("Content-Length")
                try:
                    length = int(raw_len)
                except (TypeError, ValueError):
                    self._send_json(400, {"ok": False, "error": "missing or invalid Content-Length"})
                    return None
                if length <= 0 or length > _MAX_HTTP_BODY:
                    self._send_json(413, {"ok": False, "error": "request body exceeds limit"})
                    return None
                raw = self.rfile.read(length)
                try:
                    body = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
                except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
                    self._send_json(400, {"ok": False, "error": f"invalid JSON: {exc}"})
                    return None
                if not isinstance(body, dict):
                    self._send_json(400, {"ok": False, "error": "expected JSON object"})
                    return None
                if "player" in body and body["player"] != broker.player:
                    self._send_json(403, {"ok": False, "error": "player mismatch for broker token"})
                    return None
                if "round" in body and body["round"] != broker.round_number:
                    self._send_json(403, {"ok": False, "error": "round mismatch for broker token"})
                    return None
                return body

            def do_GET(self):
                if not self._authenticate():
                    return
                path = self.path.split("?", 1)[0]
                if path != "/status":
                    self._send_json(404, {"ok": False, "error": "unknown endpoint"})
                    return
                try:
                    result = broker.handle_status()
                    self._send_json(200, result)
                except (OSError, ValueError, sqlite3.Error) as exc:
                    self._send_json(400, {"ok": False, "error": _scrub_error(exc, (broker.home, broker.stage_dir))})

            def do_POST(self):
                if not self._authenticate():
                    return
                path = self.path.split("?", 1)[0]
                if path not in ("/check", "/submit", "/practice"):
                    self._send_json(404, {"ok": False, "error": "unknown endpoint"})
                    return
                body = self._read_json_body()
                if body is None:
                    return
                if path == "/check":
                    code, payload = broker.handle_check(body)
                elif path == "/submit":
                    code, payload = broker.handle_submit(body)
                else:
                    code, payload = broker.handle_practice(body)
                self._send_json(code, payload)

        class _Server(ThreadingHTTPServer):
            daemon_threads = True
            allow_reuse_address = False

            def handle_error(self, request, client_address):
                exc = sys.exc_info()[1]
                if isinstance(exc, (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)):
                    return
                super().handle_error(request, client_address)

        self._httpd = _Server(("127.0.0.1", 0), Handler)
        self.port = self._httpd.server_port
        self.url = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(
            target=self._httpd.serve_forever,
            kwargs={"poll_interval": 0.05},
            daemon=True,
            name=f"arena-broker-{self.player}",
        )

    def start(self):
        self._thread.start()
        return self

    def close(self):
        def _cancel_if_needed(t):
            if not t.done() and t.cancelling() == 0:
                t.cancel()

        with self._active_lock:
            self._closed = True
            loop = self._active_loop
            task = self._active_task
            threads = list(self._practice_threads)
            cancel_first = loop is not None and task is not None and task not in self._cancelled_tasks
            if cancel_first:
                self._cancelled_tasks.add(task)
        if cancel_first:
            try:
                loop.call_soon_threadsafe(_cancel_if_needed, task)
            except RuntimeError:
                pass
        try:
            self._httpd.shutdown()
        finally:
            self._httpd.server_close()
            self._thread.join(timeout=5)
            # Re-check active task in case a practice thread registered a new task right before httpd shutdown.
            with self._active_lock:
                loop = self._active_loop
                task = self._active_task
                cancel_second = loop is not None and task is not None and task not in self._cancelled_tasks
                if cancel_second:
                    self._cancelled_tasks.add(task)
                for t in self._practice_threads:
                    if t not in threads:
                        threads.append(t)
            if cancel_second:
                try:
                    loop.call_soon_threadsafe(_cancel_if_needed, task)
                except RuntimeError:
                    pass
            me = threading.current_thread()
            for t in threads:
                if t is not me and t.is_alive():
                    t.join(timeout=15)

    def __enter__(self):
        return self.start()

    def __exit__(self, exc_type, exc, tb):
        self.close()

    def record_submission(self, receipt: dict, pkg_bytes: bytes | None):
        with self._state_lock:
            self.last_receipt = dict(receipt)
            self.last_submitted_bytes = pkg_bytes
            self.last_error = None

    def record_error(self, error_msg: str):
        with self._state_lock:
            self.last_error = {"error": error_msg}

    def snapshot_state(self) -> tuple[dict | None, bytes | None, dict | None]:
        with self._state_lock:
            return (
                dict(self.last_receipt) if self.last_receipt is not None else None,
                self.last_submitted_bytes,
                dict(self.last_error) if self.last_error is not None else None,
            )

    def handle_status(self) -> dict:
        db_path = self.home / "season.sqlite"
        with _db_lock(db_path):
            status = main(["--db", str(db_path), "status", str(self.round_number)], errors=True)
            sha256 = None
            received_unix = None
            with closing(sqlite3.connect(db_path)) as conn:
                row = conn.execute(
                    "SELECT digest, received FROM entries WHERE round=? AND player=? ORDER BY id DESC LIMIT 1",
                    (self.round_number, self.player),
                ).fetchone()
                if row:
                    sha256, received_unix = row[0], row[1]
        remaining = max(0.0, round(self.deadline - time.time(), 1))
        bracket, extra_banned = _infer_season_format(self.home)
        resp = {
            "ok": True,
            "player": self.player,
            "round": self.round_number,
            "state": "expired" if status["state"] == "open" and time.time() >= self.deadline else status["state"],
            "seats_count": self.seats_count,
            "bracket": bracket,
            "deadline_unix": self.deadline,
            "remaining_seconds": remaining,
            "sha256": sha256,
            "received_unix": received_unix,
            "submitted": sha256 is not None,
        }
        if extra_banned:
            resp["extra_banned"] = list(extra_banned)
        return resp

    def handle_check(self, body: dict) -> tuple[int, dict]:
        try:
            bracket, extra_banned = _infer_season_format(self.home)
            with tempfile.TemporaryDirectory(prefix="ca-check-") as tmp:
                cand = Path(tmp)
                pkg_bytes, total_bytes, file_count = _stage_payload_into(
                    body, cand, bracket=bracket, extra_banned=extra_banned
                )
                _compile_all_python(cand / "bot")
                deck = body["deck"]
                return 200, {
                    "ok": True,
                    "sha256": hashlib.sha256(pkg_bytes).hexdigest(),
                    "files": file_count,
                    "bytes": total_bytes,
                    "commanders": deck["commanders"],
                    "cards": len(deck["commanders"]) + sum(deck["main"].values()),
                    "bracket": bracket,
                }
        except (ValueError, TypeError, KeyError, SyntaxError, OSError) as exc:
            return 400, {"ok": False, "error": _scrub_error(exc, (self.home, self.stage_dir))}

    def handle_submit(self, body: dict) -> tuple[int, dict]:
        receipt_name = f"receipt-{self.round_number}.json"
        try:
            check(time.time() < self.deadline, "deadline passed")
            bracket, extra_banned = _infer_season_format(self.home)
            with tempfile.TemporaryDirectory(prefix="ca-submit-") as tmp:
                cand = Path(tmp)
                pkg_bytes, _, _ = _stage_payload_into(
                    body, cand, bracket=bracket, extra_banned=extra_banned
                )
                _compile_all_python(cand / "bot")
                db_path = self.home / "season.sqlite"
                with _db_lock(db_path):
                    receipt = main(
                        ["--db", str(db_path), "submit", str(self.round_number), self.player, str(cand)],
                        errors=True,
                    )
            self.record_submission(receipt, pkg_bytes)
            encoded_receipt = encode(receipt)
            if self.stage_dir.is_dir():
                (self.stage_dir / receipt_name).write_bytes(encoded_receipt)
            if self.persistent_dir.is_dir():
                (self.persistent_dir / receipt_name).write_bytes(encoded_receipt)
            return 200, {"ok": True, **receipt}
        except (ValueError, TypeError, KeyError, SyntaxError, OSError, sqlite3.Error) as exc:
            err = _scrub_error(exc, (self.home, self.stage_dir))
            self.record_error(err)
            if self.stage_dir.is_dir():
                try:
                    (self.stage_dir / receipt_name).write_bytes(encode({"error": err}))
                except OSError:
                    pass
            return 400, {"ok": False, "error": err}

    def handle_practice(self, body: dict) -> tuple[int, dict]:
        seed = body.get("seed", 42)
        seat = body.get("seat", 0)
        raw_opps = body.get("opponents")
        if type(seed) is not int or not (0 <= seed < 2**63):
            return 400, {"ok": False, "error": "seed must be an integer in 0..2^63-1"}
        if type(seat) is not int or not (0 <= seat < self.seats_count):
            return 400, {"ok": False, "error": f"seat must be an integer in 0..{self.seats_count - 1}"}
        if raw_opps is not None:
            if not isinstance(raw_opps, list) or not (1 <= len(raw_opps) <= self.seats_count - 1):
                return 400, {
                    "ok": False,
                    "error": f"opponents must be a list of 1..{self.seats_count - 1} packages",
                }
        if time.time() >= self.deadline:
            return 400, {"ok": False, "error": "deadline passed"}

        # Fast-fail validation before queuing on the per-seat practice lock.
        try:
            bracket, extra_banned = _infer_season_format(self.home)
            with tempfile.TemporaryDirectory(prefix="ca-prac-cand-") as cand_tmp:
                tmp_root = Path(cand_tmp)
                cand_dir = tmp_root / "cand"
                cand_dir.mkdir()
                _stage_payload_into(body, cand_dir, bracket=bracket, extra_banned=extra_banned)
                _compile_all_python(cand_dir / "bot")
                opp_dirs: list[Path] = []
                for idx, opp_pkg in enumerate(raw_opps or ()):
                    opp_dir = tmp_root / f"opp-{idx}"
                    opp_dir.mkdir()
                    _stage_payload_into(opp_pkg, opp_dir, bracket=bracket, extra_banned=extra_banned)
                    _compile_all_python(opp_dir / "bot")
                    opp_dirs.append(opp_dir)

                with self._queue_lock:
                    if self._practice_waiting >= _MAX_PRACTICE_QUEUE:
                        return 429, {"ok": False, "error": "too many concurrent practice requests for this contestant (practice runs sequentially)"}
                    self._practice_waiting += 1
                try:
                    cur_thread = threading.current_thread()
                    with self._active_lock:
                        if self._closed:
                            return 400, {"ok": False, "error": "development window closed"}
                        self._practice_threads.add(cur_thread)
                    try:
                        with self._practice_lock:
                            with self._active_lock:
                                if self._closed:
                                    return 400, {"ok": False, "error": "development window closed"}
                            if self.deadline - time.time() <= 0.1:
                                return 400, {"ok": False, "error": "deadline passed"}
                            with tempfile.TemporaryDirectory(prefix="ca-prac-out-") as out_tmp:
                                out_dir = Path(out_tmp) / "game"
                                fn = self._practice_fn
                                if fn is None:
                                    import practice as practice_mod
                                    fn = practice_mod.practice
                                fn_params = inspect.signature(fn).parameters
                                extra_kw = {}
                                if opp_dirs:
                                    check("opponents" in fn_params, "practice handler does not support custom opponents")
                                    extra_kw["opponents"] = opp_dirs
                                if "bracket" in fn_params:
                                    extra_kw["bracket"] = bracket
                                    extra_kw["extra_banned"] = extra_banned

                                async def _run_game():
                                    rem = self.deadline - time.time()
                                    if rem <= 0.1:
                                        raise TimeoutError("deadline passed")
                                    timeout = min(195.0, rem)
                                    loop = asyncio.get_running_loop()
                                    timed_out = False
                                    with self._active_lock:
                                        if self._closed:
                                            raise asyncio.CancelledError()
                                        task = asyncio.create_task(
                                            fn(cand_dir, out_dir, seed=seed, seat=seat, seats=self.seats_count, **extra_kw)
                                        )
                                        self._active_loop = loop
                                        self._active_task = task

                                    def _on_timeout():
                                        nonlocal timed_out
                                        if not task.done() and task.cancelling() == 0:
                                            timed_out = True
                                            task.cancel()

                                    timeout_handle = loop.call_later(timeout, _on_timeout)
                                    try:
                                        try:
                                            return await task
                                        except asyncio.CancelledError:
                                            cur = asyncio.current_task()
                                            if timed_out and (cur is None or cur.cancelling() == 0):
                                                raise TimeoutError("practice game timed out") from None
                                            raise
                                    finally:
                                        timeout_handle.cancel()
                                        with self._active_lock:
                                            self._active_loop = None
                                            self._active_task = None
                                            self._cancelled_tasks.discard(task)

                                res = asyncio.run(_run_game())
                                public_log = []
                                result_path = out_dir / "result.json"
                                if result_path.is_file():
                                    result_obj = read(result_path)
                                    games_map = result_obj.get("games") or {}
                                    if games_map:
                                        first_game = next(iter(games_map.values()))
                                        public_log = first_game.get("public_log", [])
                                elif isinstance(res, dict) and isinstance(res.get("public_log"), list):
                                    public_log = res["public_log"]

                                diagnostics = None
                                diag_path = out_dir / "diagnostics.json"
                                if diag_path.is_file():
                                    diagnostics = read(diag_path)
                                elif isinstance(res, dict) and "diagnostics" in res:
                                    diagnostics = res["diagnostics"]

                                actions = res.get("actions", {}) if isinstance(res, dict) else {}
                                return 200, {
                                    "ok": True,
                                    "seed": seed,
                                    "seat": seat,
                                    "seats_count": self.seats_count,
                                    "opponents_count": len(opp_dirs),
                                    "winner": res.get("winner") if isinstance(res, dict) else None,
                                    "turn": res.get("turn") if isinstance(res, dict) else None,
                                    "steps": res.get("steps") if isinstance(res, dict) else None,
                                    "actions": dict(actions) if isinstance(actions, dict) else {},
                                    "public_log": public_log,
                                    "diagnostics": diagnostics,
                                }
                    finally:
                        with self._active_lock:
                            self._practice_threads.discard(cur_thread)
                finally:
                    with self._queue_lock:
                        self._practice_waiting -= 1
        except asyncio.CancelledError:
            return 503, {"ok": False, "error": "development window closed"}
        except (ValueError, TypeError, KeyError, SyntaxError) as exc:
            return 400, {"ok": False, "error": _scrub_error(exc, (self.home, self.stage_dir))}
        except TimeoutError:
            return 504, {"ok": False, "error": "practice game timed out"}
        except Exception as exc:
            return 500, {"ok": False, "error": _scrub_error(exc, (self.home, self.stage_dir))}


async def stop(proc):
    if proc is None:
        return
    if getattr(proc, "_arena_stopped", False):
        await proc.wait()
        return
    proc._arena_stopped = True
    job = getattr(proc, "_arena_job", None)
    if job is not None:
        await asyncio.to_thread(job.close)
    elif os.name == "nt":
        cleanup = await asyncio.create_subprocess_exec("taskkill.exe", "/PID", str(proc.pid), "/T", "/F",
                                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        await cleanup.wait()
    if os.name != "nt":
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    if proc.returncode is None:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
    await proc.wait()


def _parse_dsh_session_id_line(raw_line: bytes) -> str | None:
    """Extract a DSH session ID from one stdout JSONL event line, if present."""
    line = raw_line.strip()
    if not line or not line.startswith(b"{"):
        return None
    try:
        obj = json.loads(line.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return None
    if not isinstance(obj, dict):
        return None
    for key in ("sessionId", "session_id"):
        val = obj.get(key)
        if isinstance(val, str):
            sid = val.strip()
            if sid and not sid.startswith("-") and not any(ch.isspace() for ch in sid):
                return sid
    return None


def _render_continuation_prompt(number: int, seats: int, sha256: str | None, remaining: float) -> str:
    """Build a uniform, client-neutral organizer prompt for post-submission continuation turns."""
    sha_label = sha256 or "accepted"
    seat_range = f"0..{max(0, seats - 1)}"
    return (
        f"Continue working on your Round {number} contest entry in this workspace. "
        f"Your latest accepted submission (sha256 {sha_label}) is safely locked in, "
        f"and {int(remaining)}s ({remaining / 60:.1f} min) remain in Round {number}. "
        f"Check `python arena_cli.py status` and `NOTES.md`. "
        f"Run `python arena_cli.py practice` across multiple seeds and seats ({seat_range}) "
        f"as well as workspace `--opponents` sparring archetypes to measure performance and catch edge-case faults. "
        f"If measurable improvements verify cleanly, refine `deck.json` and/or `bot/main.py` and run "
        f"`python arena_cli.py submit`. "
        f"If thorough testing confirms no further changes are warranted, exit cleanly without modifying files."
    )


def _continuation_argv(
    base_argv: list[str],
    spec: dict,
    prompt: str,
    *,
    dsh_session_id: str | None = None,
    agy_conversation_id: str | None = None,
) -> list[str]:
    """Construct continuation argv for a live client while preserving metering/relay flags."""
    client = spec.get("client")
    if client == "claude":
        if (
            spec.get("session_persistence") is not False
            and "--no-session-persistence" not in base_argv[:-1]
            and len(base_argv) >= 2
            and base_argv[-2] in ("-p", "--print")
        ):
            if "--continue" in base_argv[:-2] or "-c" in base_argv[:-2]:
                return [*base_argv[:-1], prompt]
            return [*base_argv[:-2], "--continue", base_argv[-2], prompt]
        return [*base_argv[:-1], prompt]
    if client == "dsh" and dsh_session_id:
        if "--session-id" in base_argv[:-1]:
            return [*base_argv[:-1], prompt]
        return [*base_argv[:-1], "--session-id", dsh_session_id, prompt]
    if client == "agy" and agy_conversation_id:
        head = base_argv[:-1]
        if "--conversation" in head or "-r" in head or "--resume" in head:
            return [*base_argv[:-1], prompt]
        if len(base_argv) >= 2 and base_argv[-2] in ("-p", "--print", "--prompt"):
            return [*base_argv[:-2], "--conversation", agy_conversation_id, base_argv[-2], prompt]
        return [*base_argv[:-1], "--conversation", agy_conversation_id, prompt]
    return [*base_argv[:-1], prompt]


_MAX_TRANSCRIPT_FILE_BYTES = 64 * 2**20
_MAX_TRANSCRIPT_FILES = 32


def _archive_seat_transcripts(
    home: Path,
    number: int,
    player: str,
    seat_runtime: Path,
    spec: dict,
    agy_conversation_ids: tuple[str, ...] = (),
    *,
    agy_brain_root: Path | None = None,
) -> list[Path]:
    """Best-effort archive of per-seat model thinking/session transcripts into
    `round-<n>/transcripts/<player>/` before ephemeral runtime cleanup.
    """
    client = spec.get("client")
    dest_dir = Path(home) / f"round-{number}" / "transcripts" / player
    copied: list[Path] = []

    def _safe_copy(src: Path, dst_name: str, allowed_root: Path):
        if len(copied) >= _MAX_TRANSCRIPT_FILES:
            return
        if _is_link(src) or not src.is_file():
            return
        try:
            if not src.resolve().is_relative_to(allowed_root.resolve()):
                return
            if src.stat().st_size > _MAX_TRANSCRIPT_FILE_BYTES:
                return
            dest_dir.mkdir(parents=True, exist_ok=True)
            dst = dest_dir / dst_name
            shutil.copyfile(src, dst)
            copied.append(dst)
        except OSError:
            return

    if client == "claude":
        proj_root = Path(seat_runtime) / "claude-config" / "projects"
        if proj_root.is_dir() and not _is_link(proj_root):
            idx = 0
            for root, dirs, files in os.walk(proj_root, followlinks=False):
                rp = Path(root)
                dirs[:] = [d for d in sorted(dirs) if not _is_link(rp / d)]
                for fname in sorted(files):
                    if not fname.endswith(".jsonl"):
                        continue
                    idx += 1
                    _safe_copy(rp / fname, f"claude-{idx:02d}-{fname}", proj_root)
    elif client == "agy" and agy_conversation_ids:
        brain_root = (
            Path(agy_brain_root)
            if agy_brain_root is not None
            else Path.home() / ".gemini" / "antigravity-cli" / "brain"
        )
        if brain_root.is_dir() and not _is_link(brain_root):
            for conv_id in agy_conversation_ids:
                if (
                    not isinstance(conv_id, str)
                    or not conv_id
                    or "/" in conv_id
                    or "\\" in conv_id
                    or ".." in conv_id
                ):
                    continue
                logs_dir = brain_root / conv_id / ".system_generated" / "logs"
                if not logs_dir.is_dir() or _is_link(logs_dir):
                    continue
                for fname in ("transcript_full.jsonl", "transcript.jsonl"):
                    _safe_copy(logs_dir / fname, f"agy-{conv_id}-{fname}", brain_root)
    return copied


async def develop(home, window, player, argv, *, spec=None, seats_count=None, practice_fn=None):
    home = Path(home)
    number, deadline = window["round"], window["deadline_unix"]
    seats = _infer_seats_count(home, window) if seats_count is None else int(seats_count)
    persistent = home / "work" / player
    persistent.mkdir(parents=True, exist_ok=True)
    (home / f"round-{number}").mkdir(parents=True, exist_ok=True)

    stage_dir = _make_ephemeral_dir("ca-seat")
    seat_runtime = _make_ephemeral_dir("ca-rt")
    seat_tmp = seat_runtime / "tmp"
    _mkdir_private(seat_tmp, parents=True, exist_ok=True)
    season_tag = season_fingerprint(home)
    stage_meta: Path | None = None

    broker = None
    proc = None
    reader = None
    answer = {}
    start = time.time()
    meter = latency = None
    agy_observer = None
    summary = {}
    audit = home / f"round-{number}" / f"{player}.latency.json"
    audit_failures = 0
    audit_pending = False

    def refresh(now, final=False):
        nonlocal deadline, summary, audit_failures, audit_pending
        if latency is None:
            return
        report = latency.report(now)
        credit = report["credited_seconds"]
        if credit > summary.get("credited_seconds", 0):
            with _db_lock(home / "season.sqlite"):
                deadline = set_extension(home, number, player, credit)
                broker.deadline = deadline
        if final or audit_pending or report["events"] != last_events:
            tmp = audit.with_suffix(".tmp")
            try:
                tmp.write_bytes(encode(report))
                tmp.replace(audit)
                audit_pending = False
                last_events[:] = report["events"]
            except OSError:
                # A Windows reader can briefly block replace(). SQLite above
                # is authoritative. Retry the snapshot on the next tick and
                # retain full evidence in the receipt if still locked at exit.
                audit_failures += 1
                audit_pending = True
        summary = {k:v for k,v in report.items() if k != "events"}
        if audit_failures:
            summary.update(audit_write_failures=audit_failures, audit_pending=audit_pending)
        if final and audit_pending:
            summary["events"] = report["events"]

    last_events = []

    try:
        check(start < deadline, "deadline passed")
        await asyncio.to_thread(_stage_workspace, persistent, stage_dir)

        marker = stage_dir / f"SUBMIT-{number}"
        receipt = stage_dir / f"receipt-{number}.json"

        broker = ContestantBroker(
            home,
            number,
            player,
            seats,
            deadline,
            stage_dir,
            persistent,
            practice_fn=practice_fn,
        )
        broker.start()

        window_payload = {
            "player": player,
            "round": number,
            "seats_count": seats,
            "minutes": window.get("minutes"),
            "deadline_unix": deadline,
            "season_tag": season_tag,
            "broker_url": broker.url,
            "broker_token": broker.token,
        }
        (stage_dir / "window.json").write_bytes(encode(window_payload))
        stage_meta = home / f"round-{number}" / f"{player}.stage.json"
        stage_meta.write_bytes(encode({
            "player": player,
            "round": number,
            "season_tag": season_tag,
            "stage_dir": stage_dir.name,
            "runtime_dir": seat_runtime.name,
            "started_unix": start,
        }))

        try:
            before = await asyncio.to_thread(package, stage_dir)
        except (ValueError, OSError):
            before = None

        def changed_since_last_submit():
            _, last_bytes, _ = broker.snapshot_state()
            baseline = last_bytes if last_bytes is not None else before
            try:
                return package(stage_dir) != baseline
            except (ValueError, OSError):
                return True

        def submit_from_stage(*, preserve_valid_on_error: bool = False):
            cand = None
            try:
                pkg_bytes = package(stage_dir)
                snapshot = json.loads(pkg_bytes)
                s_bracket, s_extra = _infer_season_format(home)
                with tempfile.TemporaryDirectory(prefix="ca-stage-sub-") as tmp:
                    cand = Path(tmp)
                    pkg_bytes, _, _ = _stage_payload_into(
                        snapshot, cand, bracket=s_bracket, extra_banned=s_extra
                    )
                    _compile_all_python(cand / "bot")
                    db_path = home / "season.sqlite"
                    with _db_lock(db_path):
                        ans = main(
                            ["--db", str(db_path), "submit", str(number), player, str(cand)],
                            errors=True,
                        )
                broker.record_submission(ans, pkg_bytes)
            except (ValueError, TypeError, KeyError, SyntaxError, OSError, sqlite3.Error) as exc:
                ans = {"error": _scrub_error(exc, (home, stage_dir, cand))}
                if preserve_valid_on_error:
                    return ans
                broker.record_error(ans["error"])
            encoded = encode(ans)
            receipt.write_bytes(encoded)
            if "error" not in ans:
                (persistent / f"receipt-{number}.json").write_bytes(encoded)
            return ans

        if spec and spec.get("client") == "agy":
            from agy_meter import AgyStreamMeter, prepare_agy_argv, write_agy_settings
            agy_settings_path = None
            if spec.get("isolate_settings", True):
                agy_settings_path = write_agy_settings(seat_runtime)
            argv = prepare_agy_argv(
                list(argv),
                settings_path=agy_settings_path,
                stream_json=spec.get("stream_json", True),
            )
            if window.get("latency_compensation"):
                latency = LatencyBudget(start, deadline)
                meter = agy_observer = AgyStreamMeter(latency)
            else:
                agy_observer = AgyStreamMeter(None)
        elif window.get("latency_compensation") and spec:
            latency = LatencyBudget(start, deadline)
            if spec["client"] == "codex":
                from codex_meter import CodexMeter
                meter = CodexMeter(latency)
            else:
                from relay_meter import RelayMeter
                upstream = _client_base_url(spec)
                check(upstream and spec["client"] in ("dsh","claude","gemini"),
                      "compensation requires a supported relay, native Codex, or native agy")
                meter = RelayMeter(latency, dict(spec, base_url=upstream))
                spec = dict(spec, base_url=await meter.start())
        env = build_client_env(seat_tmp, seat_runtime, spec=spec)
        if latency and spec["client"] == "codex":
            argv = await meter.start(argv, env)
        log_limit = int(spec.get("log_limit_bytes", 64 * 2**20)) if spec else 64 * 2**20
        count = 0
        restarts = 0
        stream_restarts = 0
        continuations = 0
        dsh_session_id: str | None = None
        parse_dsh_session = bool(spec and spec.get("client") == "dsh")
        parse_stdout_lines = parse_dsh_session or agy_observer is not None

        def _observe_stdout_line(raw_line: bytes):
            nonlocal dsh_session_id
            if parse_dsh_session:
                sid = _parse_dsh_session_id_line(raw_line)
                if sid:
                    dsh_session_id = sid
            if agy_observer is not None:
                agy_observer.feed_line(raw_line)

        async def drain(child, tail_buf):
            nonlocal count
            line_buf = bytearray()
            line_overflow = False
            max_scan_line = 65536
            with (home / f"round-{number}" / f"{player}.log").open("ab") as log:
                while chunk := await child.stdout.read(32768):
                    tail_buf.extend(chunk)
                    if len(tail_buf) > 4096:
                        del tail_buf[:-4096]
                    if parse_stdout_lines:
                        parts = chunk.split(b"\n")
                        if len(parts) == 1:
                            if not line_overflow:
                                if len(line_buf) + len(parts[0]) > max_scan_line:
                                    line_overflow = True
                                    line_buf.clear()
                                else:
                                    line_buf.extend(parts[0])
                        else:
                            if not line_overflow and len(line_buf) + len(parts[0]) <= max_scan_line:
                                line_buf.extend(parts[0])
                                _observe_stdout_line(bytes(line_buf))
                            line_buf.clear()
                            line_overflow = False
                            for mid in parts[1:-1]:
                                if len(mid) <= max_scan_line:
                                    _observe_stdout_line(mid)
                            trailing = parts[-1]
                            if len(trailing) > max_scan_line:
                                line_overflow = True
                            else:
                                line_buf.extend(trailing)
                    if count < log_limit:
                        log.write(chunk[:log_limit - count])
                        if spec and spec.get("trace_gemini"):
                            log.flush()
                        count += len(chunk)
            if parse_stdout_lines and line_buf and not line_overflow:
                _observe_stdout_line(bytes(line_buf))

        async def finish_reader(task, tail_buf, child):
            if task is None:
                return ""
            try:
                await asyncio.wait_for(task, timeout=5)
            except TimeoutError:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
                transport = getattr(child, "_transport", None)
                if transport is not None:
                    transport.close()
            return tail_buf.decode("utf-8", "replace").lower()

        async def launch(args, *, is_continuation: bool = False):
            # Keep one credential per session, alternating only at a round
            # boundary or a fresh client launch, never during an API stream
            # or a normal auto-continuation turn.
            if not is_continuation and spec and spec.get("alternate_key_env"):
                primary = spec["api_key_env"]
                source = spec["alternate_key_env"] if (number + restarts) % 2 == 0 else primary
                selected = _read_env_file_value(spec["env_file"], source)
                check(selected, "missing assigned seat credential")
                env[primary] = selected
                if spec["client"] == "gemini":
                    env["GEMINI_API_KEY"] = selected
                elif spec["client"] == "claude" and primary != "ANTHROPIC_AUTH_TOKEN":
                    env["ANTHROPIC_API_KEY"] = selected
            child = await asyncio.create_subprocess_exec(
                *args, cwd=stage_dir, env=env, stdin=subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                start_new_session=os.name != "nt",
            )
            child._arena_job = _WinJobObject.attach(child.pid)
            buf = bytearray()
            return child, asyncio.create_task(drain(child, buf)), buf

        tail_buf = bytearray()
        sha_before_turn: str | None = None
        turn_started_at = time.time()
        proc, reader, tail_buf = await launch(argv)

        budget = max(0.0, deadline - start)
        grace_lead = min(3.0, budget * 0.4)
        grace_final_lead = min(1.0, grace_lead * 0.4)
        grace_stage = 0

        try:
            while True:
                refresh(time.time())
                if time.time() >= deadline:
                    break
                if marker.is_file():
                    marker.unlink(missing_ok=True)
                    answer = await asyncio.to_thread(submit_from_stage)
                remaining = deadline - time.time()
                if remaining <= 0:
                    break
                if remaining > grace_lead:
                    grace_stage = 0
                elif remaining > grace_final_lead and grace_stage == 2:
                    grace_stage = 1
                # Attempt pre-deadline grace auto-submit while `time.time() < deadline`
                # ONLY when stage files changed since the last accepted submission (or initial stage).
                if (grace_stage == 0 and remaining <= grace_lead) or (
                    grace_stage == 1 and remaining <= grace_final_lead
                ):
                    grace_stage += 1
                    if await asyncio.to_thread(changed_since_last_submit):
                        prev_ok, _, _ = broker.snapshot_state()
                        grace_ans = await asyncio.to_thread(
                            submit_from_stage,
                            preserve_valid_on_error=prev_ok is not None,
                        )
                        if "error" not in grace_ans or prev_ok is None:
                            answer = grace_ans
                    remaining = deadline - time.time()
                    if remaining <= 0:
                        break
                next_threshold = grace_lead if grace_stage == 0 else (grace_final_lead if grace_stage == 1 else 0.0)
                wait_cap = remaining - next_threshold if next_threshold > 0 and remaining > next_threshold else remaining
                try:
                    await asyncio.wait_for(proc.wait(), min(0.5, max(0.001, wait_cap)))
                except TimeoutError:
                    continue
                refresh(time.time())
                await stop(proc)
                tail = await finish_reader(reader, tail_buf, proc)
                reader = None
                if (proc.returncode and restarts < 2 and spec
                        and spec.get("client") in ("claude", "gemini") and argv[-1] == TASK):
                    interrupted = spec["client"] == "gemini" and getattr(meter, "interrupted_stream", False)
                    signature_error = any(msg in tail for msg in (
                            "invalid thought signature", "missing a thought_signature",
                            "invalid `signature` in `thinking` block",
                            "无法验证历史思考块的签名"))
                    if deadline - time.time() > 15 and (interrupted or signature_error):
                        if interrupted:
                            meter.interrupted_stream = False
                            stream_restarts += 1
                        restarts += 1
                        resume = (TASK + " A previous client session ended with a provider error. "
                                  "Continue from the existing files. Check arena_cli.py status and "
                                  "remaining time first. Keep valid submissions and useful work.")
                        prev_ok, _, _ = broker.snapshot_state()
                        sha_before_turn = prev_ok.get("sha256") if prev_ok is not None else None
                        turn_started_at = time.time()
                        proc, reader, tail_buf = await launch([*argv[:-1], resume])
                        continue
                if time.time() < deadline:
                    submitted_on_exit = False
                    if marker.is_file():
                        marker.unlink(missing_ok=True)
                        answer = await asyncio.to_thread(submit_from_stage)
                        submitted_on_exit = True
                    elif proc.returncode == 0 and await asyncio.to_thread(changed_since_last_submit):
                        answer = await asyncio.to_thread(submit_from_stage)
                        submitted_on_exit = True

                    last_ok, _, last_err = broker.snapshot_state()
                    if not submitted_on_exit:
                        if last_ok is not None:
                            answer = last_ok
                        elif (
                            proc.returncode == 0
                            and restarts < 2
                            and spec
                            and argv
                            and argv[-1] == TASK
                            and deadline - time.time() > 60
                        ):
                            restarts += 1
                            dsh_session_id = None
                            if agy_observer is not None:
                                agy_observer.reset_conversation()
                            resume = (
                                TASK
                                + " The previous client session exited without modifying or submitting an entry. "
                                "Use your local workspace tools to read TASK.md, edit deck.json and bot/main.py, "
                                "practice, and run python arena_cli.py submit before the deadline."
                            )
                            sha_before_turn = None
                            turn_started_at = time.time()
                            proc, reader, tail_buf = await launch([*argv[:-1], resume])
                            continue
                        elif not answer and last_err is not None:
                            answer = last_err
                        elif not answer:
                            answer = {"error": "no explicit submission or successful change"}

                    if (
                        proc.returncode == 0
                        and last_ok is not None
                        and spec is not None
                        and argv
                        and argv[-1] == TASK
                        and spec.get("auto_continue", True)
                    ):
                        now = time.time()
                        remaining = deadline - now
                        min_continue = float(spec.get("min_continue_seconds", 180.0))
                        max_continuations = int(spec.get("max_continuations", 4))
                        idle_stop = float(spec.get("idle_continue_stop_seconds", 90.0))
                        turn_elapsed = now - turn_started_at
                        is_idle_continuation = (
                            continuations >= 1
                            and last_ok.get("sha256") == sha_before_turn
                            and turn_elapsed < idle_stop
                        )
                        if (
                            not is_idle_continuation
                            and remaining > 0
                            and remaining >= min_continue
                            and continuations < max_continuations
                        ):
                            continuations += 1
                            sha_before_turn = last_ok.get("sha256")
                            turn_started_at = time.time()
                            cont_prompt = _render_continuation_prompt(
                                number, seats, last_ok.get("sha256"), remaining
                            )
                            cont_argv = _continuation_argv(
                                argv,
                                spec,
                                cont_prompt,
                                dsh_session_id=dsh_session_id,
                                agy_conversation_id=(
                                    agy_observer.conversation_id if agy_observer is not None else None
                                ),
                            )
                            proc, reader, tail_buf = await launch(cont_argv, is_continuation=True)
                            continue
                break
            if not answer:
                last_ok, _, last_err = broker.snapshot_state()
                if last_ok is not None:
                    answer = last_ok
                elif last_err is not None:
                    answer = last_err
        finally:
            stopped = time.time()
            await stop(proc)
            await finish_reader(reader, tail_buf, proc)
            reader = None
            if meter is not None:
                await meter.close()
                meter = None
                refresh(stopped, final=True)
            if broker is not None:
                await asyncio.to_thread(broker.close)
                broker = None
            await asyncio.to_thread(_sync_back, stage_dir, persistent)
    finally:
        if meter is not None:
            await meter.close()
        if broker is not None:
            await asyncio.to_thread(broker.close)
        if spec:
            await asyncio.to_thread(
                _archive_seat_transcripts,
                home,
                number,
                player,
                seat_runtime,
                spec,
                tuple(agy_observer.conversation_ids) if agy_observer is not None else (),
            )
        await asyncio.to_thread(_rmtree_retry, stage_dir)
        await asyncio.to_thread(_rmtree_retry, seat_runtime)
        if stage_meta is not None:
            stage_meta.unlink(missing_ok=True)

    return {"returncode": proc.returncode if proc is not None else -1,
            **({"latency": summary} if latency else {}),
            "restarts": restarts,
            "stream_restarts": stream_restarts,
            "continuations": continuations,
            "elapsed": round(time.time() - start, 2),
            "last": answer}
