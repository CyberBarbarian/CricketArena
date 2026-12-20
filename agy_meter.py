"""Process-local, in-memory observer for native Antigravity CLI (`agy`) stream-json.

Parses `agy --output-format stream-json` NDJSON lines to track:
- `conversation_id` for session continuation (`--conversation <id>`)
- Per-step LLM token usage (`input_tokens + cache_read_tokens`, `cache_read_tokens`,
  `output_tokens`, `thinking_tokens`) and step duration in `LatencyBudget`.

Never persists prompts, tool outputs, or account credentials.
"""
import json
from pathlib import Path
import time


AGY_ISOLATED_SETTINGS = {
    "allowNonWorkspaceAccess": False,
    "enableTerminalSandbox": True,
    "disableSlashCommands": True,
    "permissions": {
        "deny": ["mcp(*)"],
    },
}


def _num(val):
    if val is None or isinstance(val, bool):
        return None
    try:
        return max(0, int(val))
    except (TypeError, ValueError, OverflowError):
        try:
            return max(0, int(float(val)))
        except (TypeError, ValueError, OverflowError):
            return None


def _valid_id(val) -> str | None:
    if not isinstance(val, str):
        return None
    cid = val.strip()
    if cid and not cid.startswith("-") and not any(ch.isspace() for ch in cid):
        return cid
    return None


def _insert_before_prompt_flag(argv: list[str], extra: list[str]) -> list[str]:
    if not extra:
        return list(argv)
    if len(argv) >= 2 and argv[-2] in ("-p", "--print", "--prompt"):
        return [*argv[:-2], *extra, argv[-2], argv[-1]]
    if argv:
        return [*argv[:-1], *extra, argv[-1]]
    return list(extra)


def write_agy_settings(seat_runtime: Path) -> Path:
    """Write a per-seat isolated settings.json blocking MCP and non-workspace access."""
    path = Path(seat_runtime) / "agy-settings.json"
    path.write_text(
        json.dumps(AGY_ISOLATED_SETTINGS, separators=(",", ":"), sort_keys=True),
        encoding="utf-8",
    )
    return path


def prepare_agy_argv(
    argv: list[str],
    *,
    settings_path: Path | None = None,
    stream_json: bool = True,
) -> list[str]:
    """Inject stream-json metering and isolated settings flags before `-p <prompt>`."""
    extra: list[str] = []
    head = argv[:-1] if argv else []
    if stream_json and "--output-format" not in head:
        extra.extend(["--output-format", "stream-json"])
    if settings_path is not None and "--settings" not in head:
        extra.extend(["--settings", str(settings_path)])
    return _insert_before_prompt_flag(argv, extra)


class AgyStreamMeter:
    """In-memory NDJSON observer for `agy --output-format stream-json`."""

    def __init__(self, budget=None):
        self.budget = budget
        self.conversation_id: str | None = None
        self.conversation_ids: list[str] = []
        self._recorded_steps: set[tuple[str, int]] = set()
        self._step_events_seen = False
        self._result_seq = 0
        self._last_result_totals: dict[str, tuple[int, int, int, int]] = {}

    def reset_conversation(self):
        self.conversation_id = None

    def _record_usage(self, ev_id: str, usage: dict, *, duration_seconds=None, now: float | None = None):
        if self.budget is None or not isinstance(usage, dict):
            return
        raw_in = _num(usage.get("input_tokens"))
        cache_read = _num(usage.get("cache_read_tokens"))
        if raw_in is not None or cache_read is not None:
            total_in = (raw_in or 0) + (cache_read or 0)
        else:
            total_in = None
        out_tok = _num(usage.get("output_tokens"))
        think_tok = _num(usage.get("thinking_tokens"))
        if total_in is None and cache_read is None and out_tok is None and think_tok is None:
            return
        t_now = time.time() if now is None else now
        self.budget.begin(ev_id, at=t_now)
        ev = self.budget.first(ev_id, at=t_now)
        if ev is not None and duration_seconds is not None and not isinstance(duration_seconds, bool):
            try:
                ev["stream_seconds"] = round(max(0.0, float(duration_seconds)), 4)
                ev["stream_complete"] = True
            except (TypeError, ValueError, OverflowError):
                pass
        self.budget.usage(
            ev_id,
            input_tokens=total_in,
            cached_tokens=cache_read,
            output_tokens=out_tok,
            reasoning_tokens=think_tok,
        )

    def feed_line(self, raw_line: bytes, *, now: float | None = None):
        line = raw_line.strip()
        if not line or not line.startswith(b"{"):
            return
        try:
            obj = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
            return
        if not isinstance(obj, dict):
            return

        event = obj.get("event")
        su = obj.get("step_update") if isinstance(obj.get("step_update"), dict) else None
        res = obj.get("result") if isinstance(obj.get("result"), dict) else None

        cid = (
            _valid_id(obj.get("conversation_id"))
            or (_valid_id(su.get("conversation_id")) if su else None)
            or (_valid_id(res.get("conversation_id")) if res else None)
        )
        if cid:
            self.conversation_id = cid
            if cid not in self.conversation_ids:
                self.conversation_ids.append(cid)

        if event == "step_update" and su is not None:
            step_type = su.get("step_type")
            step_idx = su.get("step_index")
            state = su.get("state")
            usage = su.get("usage")
            if (
                step_type == "agent_response"
                and state == "DONE"
                and isinstance(step_idx, int)
                and not isinstance(step_idx, bool)
                and isinstance(usage, dict)
            ):
                conv = cid or self.conversation_id or "default"
                key = (conv, step_idx)
                if key not in self._recorded_steps:
                    self._recorded_steps.add(key)
                    self._step_events_seen = True
                    self._record_usage(
                        f"agy-{conv}-{step_idx}",
                        usage,
                        duration_seconds=su.get("duration_seconds"),
                        now=now,
                    )
        elif event == "result" and res is not None and not self._step_events_seen:
            # Fallback only when per-step usage events were absent.
            usage = res.get("usage")
            if isinstance(usage, dict):
                conv = cid or self.conversation_id or "default"
                raw_in = _num(usage.get("input_tokens")) or 0
                cache_read = _num(usage.get("cache_read_tokens")) or 0
                out_tok = _num(usage.get("output_tokens")) or 0
                think_tok = _num(usage.get("thinking_tokens")) or 0
                prev_in, prev_cache, prev_out, prev_think = self._last_result_totals.get(conv, (0, 0, 0, 0))
                delta = {
                    "input_tokens": max(0, raw_in - prev_in),
                    "cache_read_tokens": max(0, cache_read - prev_cache),
                    "output_tokens": max(0, out_tok - prev_out),
                    "thinking_tokens": max(0, think_tok - prev_think),
                }
                self._last_result_totals[conv] = (
                    max(prev_in, raw_in),
                    max(prev_cache, cache_read),
                    max(prev_out, out_tok),
                    max(prev_think, think_tok),
                )
                if any(delta.values()):
                    self._result_seq += 1
                    self._record_usage(
                        f"agy-result-{conv}-{self._result_seq}",
                        delta,
                        duration_seconds=res.get("duration_seconds"),
                        now=now,
                    )

    async def close(self):
        return None
