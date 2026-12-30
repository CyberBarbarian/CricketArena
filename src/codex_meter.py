"""Process-local, in-memory observer for native codex exec OTLP JSON.

The CLI reports HTTP headers with duration, WS writes with duration, SSE
event names in logs and WS event names in delta metrics. WS output times
are quantized to collection intervals. Never persist/export incoming data
(which may include tool results), or infer events from contestant stdout.
"""
import asyncio
from datetime import datetime
import json
import re
import secrets
import time

_OUTPUT = {
    "response.output_text.delta", "response.function_call_arguments.delta",
    "response.custom_tool_call_input.delta", "response.refusal.delta",
    "response.reasoning_summary_text.delta", "response.reasoning_text.delta",
    "response.reasoning.delta", "response.reasoning_summary.delta",
}
_FIELDS = {
    "event.name", "event.timestamp", "duration_ms", "endpoint", "success",
    "http.response.status_code", "error.message", "event.kind", "kind",
    "conversation.id", "input_token_count", "cached_token_count",
    "cache_write_token_count", "output_token_count", "reasoning_token_count",
    "tool_token_count", "input_tokens", "cached_tokens", "cached_input_tokens",
    "cache_write_input_tokens", "non_cached_input_tokens", "output_tokens",
    "reasoning_tokens", "reasoning_output_tokens", "gen_ai.usage.input_tokens",
    "gen_ai.usage.output_tokens", "gen_ai.usage.cache_read.input_tokens",
    "token_type", "type",
}
_METRIC_TOKEN_KINDS = {
    "input", "cached_input", "cached", "cache_write_input",
    "non_cached_input", "output", "reasoning_output", "reasoning",
}


def _attrs(record):
    return {a["key"]: next(iter(a["value"].values()), None)
            for a in record.get("attributes", []) if a["key"] in _FIELDS}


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


def _first_num(fields, *keys):
    for k in keys:
        v = _num(fields.get(k))
        if v is not None:
            return v
    return None


def _log_usage(fields):
    in_tok = _first_num(fields, "input_token_count", "input_tokens", "gen_ai.usage.input_tokens")
    cached_tok = _first_num(
        fields, "cached_token_count", "cached_input_tokens",
        "cached_tokens", "gen_ai.usage.cache_read.input_tokens",
    )
    if in_tok is None:
        non_cached = _num(fields.get("non_cached_input_tokens"))
        if non_cached is not None:
            cache_write = _first_num(fields, "cache_write_token_count", "cache_write_input_tokens") or 0
            in_tok = non_cached + (cached_tok or 0) + cache_write
    res = dict(
        input_tokens=in_tok,
        cached_tokens=cached_tok,
        output_tokens=_first_num(fields, "output_token_count", "output_tokens", "gen_ai.usage.output_tokens"),
        reasoning_tokens=_first_num(fields, "reasoning_token_count", "reasoning_output_tokens", "reasoning_tokens"),
    )
    return res if any(v is not None for v in res.values()) else None


class CodexMeter:
    def __init__(self, budget):
        self.budget = budget
        self._server = None
        self._conversation = None
        self._active = None
        self._last_request = None
        self._logged_usage = set()
        self._has_log_usage = False
        self._cumulative_metrics = {}
        self._sequence = 0
        self._retrying = False
        self._started = 0
        self._ws = False
        self._early_output = 0
        self._early_usage = None

    async def start(self, argv, env):
        self._path = "/" + secrets.token_urlsafe(24)
        self._server = await asyncio.start_server(self._receive, "127.0.0.1", 0)
        port = self._server.sockets[0].getsockname()[1]
        url = f"http://127.0.0.1:{port}{self._path}"
        env.update(OTEL_BLRP_SCHEDULE_DELAY="20", OTEL_METRIC_EXPORT_INTERVAL="20")
        # Keep the original provider, authentication, sandbox and prompt.
        flags = ["-c", "otel.log_user_prompt=false"]
        for key, suffix in (("exporter", "logs"), ("metrics_exporter", "metrics")):
            flags.extend(["-c", f'otel.{key}={{otlp-http={{endpoint="{url}/v1/{suffix}",'
                          'protocol="json",headers={}}}'])
        i = argv.index("exec") + 1
        return [*argv[:i], *flags, *argv[i:]]

    async def close(self):
        if self._server:
            self._server.close()
            await self._server.wait_closed()
            self._server = None
        self._end(time.time())

    async def _receive(self, reader, writer):
        try:
            header = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 2)
            method, target, _ = header.split(b"\r\n", 1)[0].split()
            if method != b"POST" or target.decode() not in (
                    self._path + "/v1/logs", self._path + "/v1/metrics"):
                return
            length = re.search(rb"(?im)^content-length:\s*(\d+)\r?$", header)
            if not length or int(length[1]) > 8 * 1024 * 1024:
                return
            raw = await asyncio.wait_for(reader.readexactly(int(length[1])), 2)
            if self._server:
                self._ingest(json.loads(raw))
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                         b"Connection: close\r\nContent-Length: 2\r\n\r\n{}")
            await writer.drain()
        except (ConnectionError, TimeoutError, asyncio.IncompleteReadError,
                asyncio.LimitOverrunError, ValueError, KeyError, TypeError,
                AttributeError, OverflowError, RecursionError):
            # Never log malformed payloads.
            pass
        finally:
            writer.close()

    def _ingest(self, payload):
        for resource in payload.get("resourceLogs", []):
            for scope in resource["scopeLogs"]:
                for record in scope["logRecords"]:
                    self._log(_attrs(record))
        for resource in payload.get("resourceMetrics", []):
            for scope in resource["scopeMetrics"]:
                for metric in scope["metrics"]:
                    name = metric["name"]
                    if name == "codex.websocket.event":
                        for point in metric["sum"]["dataPoints"]:
                            if _attrs(point).get("kind") in _OUTPUT:
                                at = int(point["timeUnixNano"]) / 1e9
                                # Independent exporters can deliver metrics first.
                                if self._ws and self._active and at >= self._started:
                                    self._first(at)
                                else:
                                    self._early_output = at
                    elif name in ("codex.token_usage", "codex.turn.token_usage"):
                        u, at = self._metric_usage(metric)
                        if u is not None:
                            if self._has_log_usage:
                                continue
                            target = self._active or self._last_request
                            if target is not None:
                                if at is None or at >= self._started:
                                    self._apply_metric_usage(u, target)
                            elif at is not None:
                                self._early_usage = (at, u)

    def _metric_usage(self, metric):
        name = metric.get("name", "")
        container = metric.get("sum") or metric.get("histogram") or metric.get("gauge") or {}
        is_cumulative = container.get("aggregationTemporality") in (2, "AGGREGATION_TEMPORALITY_CUMULATIVE")
        by_type = {}
        direct = {}
        latest_at = None
        for point in container.get("dataPoints", []):
            fields = _attrs(point)
            conv = fields.get("conversation.id")
            if conv is not None and self._conversation is not None and conv != self._conversation:
                continue
            if "timeUnixNano" in point:
                ts = int(point["timeUnixNano"]) / 1e9
                latest_at = ts if latest_at is None else max(latest_at, ts)
            u = _log_usage(fields)
            if u is not None:
                for k, v in u.items():
                    if v is not None:
                        direct[k] = max(direct.get(k, 0), v)
            val = _num(point.get("asInt", point.get("asDouble", point.get("sum"))))
            kind = fields.get("token_type") or fields.get("type") or fields.get("kind")
            if val is not None and kind in _METRIC_TOKEN_KINDS:
                by_type[kind] = by_type.get(kind, 0) + val
        if is_cumulative and by_type:
            delta_by_type = {}
            for kind, total in by_type.items():
                key = (name, kind)
                prev = self._cumulative_metrics.get(key, 0)
                if total >= prev:
                    delta_by_type[kind] = total - prev
                else:
                    delta_by_type[kind] = total
                self._cumulative_metrics[key] = total
            by_type = delta_by_type
        in_tok = by_type.get("input")
        if in_tok is None and "non_cached_input" in by_type:
            in_tok = (by_type["non_cached_input"] + by_type.get("cached_input", 0)
                      + by_type.get("cache_write_input", 0))
        typed = dict(
            input_tokens=in_tok,
            cached_tokens=by_type.get("cached_input", by_type.get("cached")),
            output_tokens=by_type.get("output"),
            reasoning_tokens=by_type.get("reasoning_output", by_type.get("reasoning")),
        )
        merged = {}
        for k in ("input_tokens", "cached_tokens", "output_tokens", "reasoning_tokens"):
            vals = [v for v in (direct.get(k), typed.get(k)) if v is not None]
            merged[k] = max(vals) if vals else None
        if not any(v is not None for v in merged.values()):
            return None, latest_at
        return merged, latest_at

    def _apply_metric_usage(self, usage, target):
        if not self._has_log_usage and target is not None and target not in self._logged_usage:
            self.budget.usage(target, **usage)

    def _end(self, at):
        if self._active:
            self.budget.end(self._active, at=at)
            self._active = None
            self._retrying = False

    def _first(self, at):
        if self._active and not self._retrying and at >= self._started:
            self.budget.first(self._active, at=at)
            self._end(at)

    def _fail(self, status, at):
        if self._active and not self._retrying:
            self._retrying = status == 429 or 500 <= status <= 599
            self.budget.fail(self._active, self._retrying, at=at)
            if not self._retrying:
                self._end(at)

    def _log(self, event):
        name = event.get("event.name")
        if name == "codex.user_prompt":
            conv = event.get("conversation.id", "")
            if conv != self._conversation:
                self._conversation = conv
                self._last_request = None
        # Native generate=false WS prewarm precedes the prompt.
        if self._conversation is None or event.get("conversation.id", "") != self._conversation:
            return
        if not name or "event.timestamp" not in event:
            return
        at = datetime.fromisoformat(event["event.timestamp"].replace("Z", "+00:00")).timestamp()
        if name in ("codex.api_request", "codex.websocket_request"):
            ws = name == "codex.websocket_request"
            if not ws and event.get("endpoint") != "/responses":
                return
            start = at - int(event["duration_ms"]) / 1000
            if self._retrying:
                self._logged_usage.discard(self._active)
                self.budget.retry(self._active, at=start)
                self._retrying = False
            else:
                self._end(start)
                self._sequence += 1
                self._active = f"codex-{id(self)}-{self._sequence}"
                self.budget.begin(self._active, at=start)
            self._last_request = self._active
            self._ws, self._started = ws, start
            status = int(event.get("http.response.status_code", 200 if ws else 0))
            if not 200 <= status < 300 or str(event.get("success")).lower() == "false":
                self._fail(status, at)
            else:
                if ws and self._early_output >= start:
                    self._first(self._early_output)
                if self._early_usage and self._early_usage[0] >= start:
                    self._apply_metric_usage(self._early_usage[1], self._last_request)
            self._early_output = 0
            self._early_usage = None
        elif name in ("codex.sse_event", "codex.token_usage", "codex.turn.token_usage"):
            u = _log_usage(event)
            if u is not None:
                target = self._active or self._last_request
                if target is not None and not (name == "codex.turn.token_usage" and self._has_log_usage):
                    self._logged_usage.add(target)
                    if name in ("codex.sse_event", "codex.token_usage"):
                        self._has_log_usage = True
                    self.budget.usage(target, **u)
            if name == "codex.sse_event":
                kind = event.get("event.kind")
                if event.get("error.message"):
                    # CLI's structured transport error, including WS status.
                    status = re.match(r"(?:unexpected status |exceeded retry limit, last status: )(\d{3})\b",
                                      event["error.message"])
                    self._fail(int(status[1]) if status else 0, at)
                elif kind in _OUTPUT:
                    self._first(at)
                elif kind in ("response.completed", "response.failed", "response.incomplete"):
                    self._end(at)
        elif name == "codex.turn_ttft":
            # Native first token (once per turn), also useful for unnamed SSE.
            self._first(at)
