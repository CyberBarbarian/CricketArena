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
    "conversation.id",
}


def _attrs(record):
    return {a["key"]: next(iter(a["value"].values()), None)
            for a in record.get("attributes", []) if a["key"] in _FIELDS}


class CodexMeter:
    def __init__(self, budget):
        self.budget = budget
        self._server = None
        self._conversation = None
        self._active = None
        self._sequence = 0
        self._retrying = False
        self._started = 0
        self._ws = False
        self._early_output = 0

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
                    if metric["name"] != "codex.websocket.event":
                        continue
                    for point in metric["sum"]["dataPoints"]:
                        if _attrs(point).get("kind") in _OUTPUT:
                            at = int(point["timeUnixNano"]) / 1e9
                            # Independent exporters can deliver metrics first.
                            if self._ws and self._active and at >= self._started:
                                self._first(at)
                            else:
                                self._early_output = at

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
            self._conversation = event.get("conversation.id", "")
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
                self.budget.retry(self._active, at=start)
                self._retrying = False
            else:
                self._end(start)
                self._sequence += 1
                self._active = f"codex-{id(self)}-{self._sequence}"
                self.budget.begin(self._active, at=start)
            self._ws, self._started = ws, start
            status = int(event.get("http.response.status_code", 200 if ws else 0))
            if not 200 <= status < 300 or str(event.get("success")).lower() == "false":
                self._fail(status, at)
            elif ws and self._early_output >= start:
                self._first(self._early_output)
            self._early_output = 0
        elif name == "codex.sse_event":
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
