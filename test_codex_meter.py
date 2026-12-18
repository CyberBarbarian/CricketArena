"""Offline native OTLP fixtures. No model, credentials or Codex install needed."""
import asyncio
from datetime import datetime, timezone
import json
import re
import unittest

from codex_meter import CodexMeter
from latency import LatencyBudget


def attrs(fields):
    return [{"key": k, "value": {"stringValue": str(v)}} for k, v in fields.items()]


def log(name, at, **fields):
    return {"attributes": attrs({
        "event.name": "codex." + name,
        "event.timestamp": datetime.fromtimestamp(at, timezone.utc).isoformat(),
        "conversation.id": "main",
        **fields,
    })}


def logs(*records):
    return {"resourceLogs": [{"scopeLogs": [{"logRecords": records}]}]}


def metric(kind, at):
    point = {"attributes": attrs({"kind": kind}), "timeUnixNano": str(at * 10**9)}
    item = {"name": "codex.websocket.event", "sum": {"dataPoints": [point]}}
    return {"resourceMetrics": [{"scopeMetrics": [{"metrics": [item]}]}]}


def ws(at):
    return log("websocket_request", at, duration_ms=0, success="true")


def http(at, status, duration):
    return log("api_request", at, endpoint="/responses", duration_ms=duration * 1000,
               **{"http.response.status_code": status})


class MeterTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.budget = LatencyBudget(0, 3600)
        self.meter = CodexMeter(self.budget)
        self.accept = self.meter._ingest

    def test_ws_prewarm_retry_and_multiple_outputs(self):
        self.accept(logs(ws(1), log("user_prompt", 40), ws(41)))
        self.accept(metric("response.created", 42))
        self.accept(logs(log("sse_event", 44, **{
            "event.kind": "response.completed",
            "error.message": "unexpected status 503 Service Unavailable: message"}), ws(49)))
        self.assertEqual(self.budget.report(70)["credited_seconds"], 14)
        self.accept(metric("response.function_call_arguments.delta", 71))
        self.accept(metric("response.function_call_arguments.delta", 78))
        self.accept(logs(log("tool_result", 110, output="codex.websocket_request"), ws(120)))
        self.accept(metric("response.reasoning_summary_text.delta", 140))
        self.accept(metric("response.output_text.delta", 180))
        report = self.budget.report(200)
        self.assertEqual(report["attempts"], 3)
        self.assertEqual(report["retries"], 1)
        self.assertEqual(report["credited_seconds"], 8 + 7 + 5)

    def test_http_reconstructed_start_and_no_retry(self):
        self.accept(logs(log("user_prompt", 3), http(5, 429, 1), http(34, 200, 20),
                         log("sse_event", 35, **{"event.kind": "response.created"}),
                         log("sse_event", 38, **{"event.kind": "response.output_text.delta"}),
                         http(62, 400, 1), http(80, 503, 2)))
        self.assertEqual(self.budget.report(240)["credited_seconds"], 10 + 9)

    async def test_receiver(self):
        env = {"CODEX_HOME": "unchanged"}
        argv = ["codex", "exec", "--ignore-user-config", "--model", "test", "task"]
        result = await self.meter.start(argv, env)
        self.addAsyncCleanup(self.meter.close)
        self.assertEqual(result[-4:], argv[-4:])
        self.assertEqual(env["CODEX_HOME"], "unchanged")
        port, path = re.search(r"http://127\.0\.0\.1:(\d+)(/[^\x22]+)", " ".join(result)).groups()

        async def send(target):
            reader, writer = await asyncio.open_connection("127.0.0.1", int(port))
            raw = json.dumps(logs(log("user_prompt", 1), ws(2))).encode()
            writer.write(f"POST {target} HTTP/1.1\r\nContent-Length: {len(raw)}\r\n\r\n".encode() + raw)
            await writer.drain()
            response = await reader.read()
            writer.close()
            await writer.wait_closed()
            return response

        self.assertFalse(await send("/wrong"))
        self.assertEqual(self.budget.report(20)["attempts"], 0)
        self.assertIn(b"200 OK", await send(path))
        self.assertEqual(self.budget.report(20)["credited_seconds"], 3)
