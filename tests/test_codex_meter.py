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


def token_metric(name, at, counts, *, histogram=False):
    points = []
    for kind, val in counts.items():
        point = {"attributes": attrs({"token_type": kind}), "timeUnixNano": str(at * 10**9)}
        if histogram:
            point["sum"] = float(val)
        else:
            point["asInt"] = str(val)
        points.append(point)
    body = {"histogram": {"dataPoints": points}} if histogram else {"sum": {"dataPoints": points}}
    return {"resourceMetrics": [{"scopeMetrics": [{"metrics": [{"name": name, **body}]}]}]}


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

    def test_sse_token_usage_after_first_and_no_turn_metric_double_count(self):
        secret_prompt = "CODEX_SECRET_PROMPT_4411"
        secret_tool = "CODEX_SECRET_TOOL_OUTPUT_8822"
        self.accept(logs(
            log("user_prompt", 10, prompt=secret_prompt),
            http(20, 200, 5),
            log("sse_event", 21, **{"event.kind": "response.output_text.delta", "content": secret_prompt}),
            # `response.completed` arrives AFTER `response.output_text.delta` already ended `_active`.
            log("sse_event", 24, **{
                "event.kind": "response.completed",
                "input_token_count": 1200,
                "cached_token_count": 900,
                "output_token_count": 150,
                "reasoning_token_count": 80,
                "tool_token_count": 0,
            }),
            log("tool_result", 26, output=secret_tool, arguments=secret_prompt),
            http(35, 200, 4),
            log("sse_event", 36, **{"event.kind": "response.function_call_arguments.delta"}),
            log("sse_event", 39, **{
                "event.kind": "response.completed",
                "input_token_count": 1400,
                "cached_token_count": 1100,
                "output_token_count": 90,
                "reasoning_token_count": 40,
                "tool_token_count": 10,
            }),
        ))
        # Turn-level summary metric emitted at end of turn must NOT double-count already-logged requests.
        self.accept(token_metric("codex.turn.token_usage", 40, {
            "input": 2600,
            "cached_input": 2000,
            "output": 240,
            "reasoning_output": 120,
        }))
        rep = self.budget.report(50)
        self.assertEqual(rep["tokens"], dict(
            input_tokens=2600,
            cached_tokens=2000,
            output_tokens=240,
            reasoning_tokens=120,
            total_tokens=2840,
            usage_events=2,
        ))
        dumped = json.dumps(rep)
        self.assertNotIn(secret_prompt, dumped)
        self.assertNotIn(secret_tool, dumped)

    def test_ws_metric_token_usage_prewarm_and_secret_rejection(self):
        canary = "SK_LIVE_SECRET_CANARY_999"
        # Prewarm before `user_prompt` must be ignored.
        self.accept(logs(ws(1)))
        self.accept(token_metric("codex.turn.token_usage", 2, {"input": 9999, "output": 9999}))

        # Real prompt + early metric delivery before WS request log arrives.
        self.accept(logs(log("user_prompt", 40, prompt=canary)))
        self.accept(token_metric("codex.turn.token_usage", 46, {
            "input": 600,
            "cached_input": 250,
            "output": 75,
            "reasoning_output": 30,
        }, histogram=True))
        self.accept(metric("response.output_text.delta", 44))
        self.accept(logs(ws(41)))

        # Second WS request with `codex.token_usage` sum metric + malformed secret in numeric field.
        self.accept(logs(
            ws(60),
            log("sse_event", 62, **{"event.kind": "response.output_text.delta", "input_token_count": canary}),
        ))
        self.accept(token_metric("codex.token_usage", 65, {
            "non_cached_input": 100,
            "cached_input": 300,
            "cache_write_input": 50,
            "output": 45,
            "reasoning_output": 15,
        }))

        rep = self.budget.report(80)
        self.assertEqual(rep["tokens"], dict(
            input_tokens=1050,
            cached_tokens=550,
            output_tokens=120,
            reasoning_tokens=45,
            total_tokens=1170,
            usage_events=2,
        ))
        self.assertNotIn(canary, json.dumps(rep))

    def test_turn_metric_before_final_sse_completed_does_not_inflate_request(self):
        # Reproduce the exact OTLP race where `codex.turn.token_usage` (cumulative turn total)
        # arrives before the final request's `response.completed` SSE log record.
        self.accept(logs(
            log("user_prompt", 10),
            ws(12),
            log("sse_event", 14, **{
                "event.kind": "response.completed",
                "input_token_count": 1000,
                "cached_token_count": 800,
                "output_token_count": 100,
                "reasoning_token_count": 20,
            }),
            ws(20),
        ))
        # Turn-level cumulative metric arrives BEFORE request #2's response.completed log.
        self.accept(token_metric("codex.turn.token_usage", 22, {
            "input": 25_000_000,
            "cached_input": 24_900_000,
            "output": 37_000,
            "reasoning_output": 12_000,
        }))
        self.accept(logs(
            log("sse_event", 23, **{
                "event.kind": "response.completed",
                "input_token_count": 1200,
                "cached_token_count": 1000,
                "output_token_count": 150,
                "reasoning_token_count": 30,
            }),
        ))
        rep = self.budget.report(30)
        self.assertEqual(rep["tokens"], dict(
            input_tokens=2200,
            cached_tokens=1800,
            output_tokens=250,
            reasoning_tokens=50,
            total_tokens=2450,
            usage_events=2,
        ))

    def test_cumulative_otlp_metric_takes_delta_in_metric_only_mode(self):
        self.accept(logs(log("user_prompt", 10), ws(12)))
        m1 = token_metric("codex.token_usage", 15, {
            "input": 1000,
            "cached_input": 700,
            "output": 80,
            "reasoning_output": 10,
        })
        m1["resourceMetrics"][0]["scopeMetrics"][0]["metrics"][0]["sum"]["aggregationTemporality"] = 2
        self.accept(m1)

        self.accept(logs(ws(20)))
        m2 = token_metric("codex.token_usage", 25, {
            "input": 2500,
            "cached_input": 2000,
            "output": 200,
            "reasoning_output": 35,
        })
        m2["resourceMetrics"][0]["scopeMetrics"][0]["metrics"][0]["sum"]["aggregationTemporality"] = 2
        self.accept(m2)

        rep = self.budget.report(30)
        self.assertEqual(rep["tokens"], dict(
            input_tokens=2500,
            cached_tokens=2000,
            output_tokens=200,
            reasoning_tokens=35,
            total_tokens=2700,
            usage_events=2,
        ))
