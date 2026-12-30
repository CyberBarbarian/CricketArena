import asyncio
import json
import subprocess
import unittest
from unittest.mock import Mock, call
from urllib.parse import urlsplit

from relay_meter import RelayMeter, _Output, _usage_dict
from latency import LatencyBudget
from test_gemini_trace import NODE, ROOT


@unittest.skipUnless(NODE, "Node required for CLI tracing")
class MeteredRecoveryTest(unittest.TestCase):
    def test_local_recovery_requires_header(self):
        script = r"""
const assert = require('node:assert/strict');
const relay = process.env.GOOGLE_GEMINI_BASE_URL = 'http://127.0.0.1:1234/' + 'a'.repeat(48);
const url = relay + '/v1beta/models/x:streamGenerateContent';
const body = JSON.stringify({contents:[
  {role:'model',parts:[{functionCall:{name:'f'},thoughtSignature:'old'}]},
  {role:'user',parts:[{functionResponse:{name:'f'}}]}
]});
let trusted = false;
require('node:timers/promises').setTimeout = async () => {};
globalThis.fetch = async (_, init) => {
  if (init.body !== body) {
    assert.ok(trusted);
    assert.ok(init.body.includes('skip_thought_signature_validator'));
    return new Response('success');
  }
  const headers = trusted ? {'x-arena-signature-recovery': '1'} : {};
  return Response.json({error:{message:'Invalid thought signature.'}}, {status:400, headers});
};
require('./tools/gemini_trace.cjs');
(async () => {
  assert.equal((await fetch(url, {body})).status, 400);
  trusted = true;
  assert.equal((await fetch(url, {body})).status, 200);
})();
"""
        subprocess.run([NODE, "-"], cwd=ROOT, input=script, capture_output=True,
                       encoding="utf-8", timeout=10, check=True)


class RelayTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.budget = Mock()
        self.meter = RelayMeter(self.budget, dict(base_url="https://lightingtheword.com"))
        self.local = urlsplit(await self.meter.start())
        self.addAsyncCleanup(self.meter.close)
        self.requests = asyncio.Queue()
        self.upstream = await asyncio.start_server(self.respond, "127.0.0.1", 0)
        self.addCleanup(self.upstream.close)
        self.meter._connect = lambda: asyncio.open_connection(*self.upstream.sockets[0].getsockname())

    async def respond(self, reader, writer):
        try:
            headers = await reader.readuntil(b"\r\n\r\n")
            length = int(headers.lower().split(b"content-length: ")[1].split(b"\r")[0])
            body = await reader.readexactly(length)
            await self.requests.put((headers, body, writer))
            await reader.read()
        finally:
            writer.close()

    async def open(self, path, body=b"{}", route=None):
        reader, writer = await asyncio.open_connection(self.local.hostname, self.local.port)
        self.addCleanup(writer.close)
        path = (self.local.path if route is None else route) + path
        writer.write(f"POST {path} HTTP/1.1\r\nHost: wrong.invalid\r\nContent-Length: {len(body)}\r\n\r\n".encode()+body)
        return reader, writer

    async def test_stream_and_disconnect(self):
        path = "/v1/chat/completions"
        reader, client = await self.open(path)
        headers, body, writer = await asyncio.wait_for(self.requests.get(), 2)
        self.assertTrue(headers.startswith(b"POST /v1/chat/completions HTTP/1.1\r\n"))
        self.assertIn(b"host: lightingtheword.com", headers.lower())
        self.assertEqual(body, b"{}")
        writer.write(b'HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n\r\n'
                     b': ping\n\ndata: {"choices":[{"delta":{"role":"assistant"}}]}\n\n')
        await asyncio.wait_for(reader.readuntil(b"]}\n\n"), 2)
        self.budget.first.assert_not_called()
        writer.write(b'data: {"choices":[{"delta":{"reasoning_content":"x"}}]}\n\n')
        await asyncio.wait_for(reader.readuntil(b"]}\n\n"), 2)
        self.budget.first.assert_called_once_with(*self.budget.begin.call_args.args)
        client.close()
        _, client = await self.open(path)
        await asyncio.wait_for(self.requests.get(), 2)
        closed = asyncio.Event()
        self.budget.end.side_effect = lambda _: closed.set()
        client.close()
        await asyncio.wait_for(closed.wait(), 2)

    async def reply(self, path, body, status, data):
        reader, _ = await self.open(path, body)
        _, _, writer = await asyncio.wait_for(self.requests.get(), 2)
        writer.write(f"HTTP/1.1 {status} Test\r\nContent-Length: {len(data)}\r\n\r\n".encode()+data)
        return await asyncio.wait_for(reader.read(), 2)

    async def test_new_gemini_generation_clears_interruption(self):
        path = "/v1beta/models/example:streamGenerateContent"
        reader, _ = await self.open(path)
        _, _, writer = await asyncio.wait_for(self.requests.get(), 2)
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 200\r\n\r\ndata: {}\n\n")
        await writer.drain()
        writer.close()
        await asyncio.wait_for(reader.read(), 2)
        self.assertTrue(self.meter.interrupted_stream)
        await self.reply("/v1beta/models/example:generateContent", b"{}", 200, b"{}")
        self.assertFalse(self.meter.interrupted_stream)

    async def test_retry_matching(self):
        path = "/v1/messages?beta=true"
        for status in (429, 503):
            await self.reply(path, b"{}", status, b"error")
        key = self.budget.begin.call_args.args[0]
        self.budget.retry.assert_called_once_with(key)
        await self.reply(path, b'{"other":1}', 400, b"invalid")
        self.assertEqual(self.budget.retry.call_count, 1)
        self.assertFalse(self.budget.fail.call_args.args[1])
        await self.reply(path, b"{}", 200, b'{"content":[{"type":"tool_use"}]}')
        self.assertEqual(self.budget.retry.call_count, 2)
        self.budget.first.assert_called_once_with(key)

    async def test_recovery(self):
        path = "/v1beta/models/m:streamGenerateContent?alt=sse"
        turns = []
        for signature in ("skip_thought_signature_validator", "sig", "sig"):
            turns.extend([{"role":"model", "parts":[{"functionCall":{"name":"f"}, "thoughtSignature":signature}]},
                          {"role":"user", "parts":[{"functionResponse":{"name":"f"}}]}])
        body = json.dumps({"contents": turns}, separators=(",", ":")).encode()
        for _ in range(2):
            reply = await self.reply(path, body, 400, b'{"error":{"message":"Invalid thought signature."}}')
            self.assertIn(b"x-arena-signature-recovery: 1", reply)
        await self.reply(path, body.replace(b'"sig"', b'"skip_thought_signature_validator"'), 200,
                         b'data: {"candidates":[{"content":{"parts":[{"functionCall":{"name":"f"}}]}}]}\n\n')
        self.budget.begin.assert_called_once()
        self.assertEqual(self.budget.retry.call_args_list, [call(*self.budget.begin.call_args.args)] * 2)
        self.budget.first.assert_called_once_with(*self.budget.begin.call_args.args)

    async def test_signature_and_first_output_are_accounted_separately(self):
        import time
        budget = self.meter.budget = LatencyBudget(time.time(),time.time()+900)
        path = "/v1beta/models/m:streamGenerateContent?alt=sse"
        await self.reply(path, b'{}', 400, b'{"error":{"message":"Invalid thought signature."}}')
        await self.reply(path, b'{}', 200,
                         b'data: {"candidates":[{"content":{"parts":[{"text":"ok"}]}}]}\n\n')
        failed, success = budget.report()["events"]
        self.assertEqual((failed["http_status"],failed["state"]), (400,"retry"))
        self.assertTrue(failed["signature_rejected"])
        self.assertFalse(success["signature_rejected"])
        self.assertEqual((success["http_status"],success["state"]), (200,"first"))
        self.assertTrue(success["stream_complete"])
        self.assertGreaterEqual(success["stream_seconds"],0)

    async def test_wrong_route(self):
        reader, _ = await self.open("/v1/messages", route="")
        self.assertIn(b"404", await asyncio.wait_for(reader.read(), 2))
        self.assertTrue(self.requests.empty())

    def test_fragments(self):
        output = _Output()
        for data in [{"type":"ping"}, {"type":"content_block_start","content_block":{"text":""}},
                     {"type":"content_block_delta","delta":{"type":"signature_delta","signature":"x"}}]:
            self.assertFalse(output.feed(b"data: " + json.dumps(data).encode()+b"\r\n\r\n"))
        self.assertFalse(output.feed(b'event: content_block_delta\r\ndata: {"type":"content_block_delta",'))
        self.assertTrue(output.feed(b'"delta":{"thinking":"x"}}\r\n\r\n'))

    async def test_openai_and_deepseek_sse_and_json_usage(self):
        import time
        budget = self.meter.budget = LatencyBudget(time.time(), time.time() + 900)
        secret_prompt = "PROMPT_SECRET_CANARY_9182"
        secret_reply = "RESPONSE_SECRET_CANARY_7364"

        # 1. OpenAI streaming SSE with intermediate `usage: null` and final usage chunk.
        sse = (
            b'data: {"choices":[{"delta":{"role":"assistant"}}],"usage":null}\n\n'
            + f'data: {{"choices":[{{"delta":{{"content":"{secret_reply}"}}}}],"usage":null}}\n\n'.encode()
            + b'data: {"choices":[],"usage":{"prompt_tokens":320,"prompt_tokens_details":{"cached_tokens":256},'
            b'"completion_tokens":95,"completion_tokens_details":{"reasoning_tokens":64}}}\n\n'
            b'data: [DONE]\n\n'
        )
        req_body = json.dumps({"messages": [{"role": "user", "content": secret_prompt}]}).encode()
        await self.reply("/v1/chat/completions", req_body, 200, sse)

        # 2. DeepSeek non-streaming JSON with `prompt_cache_hit_tokens` and top-level `reasoning_tokens`.
        ds_json = json.dumps({
            "choices": [{"message": {"role": "assistant", "content": secret_reply, "reasoning_content": "think"}}],
            "usage": {
                "prompt_tokens": 180,
                "prompt_cache_hit_tokens": 128,
                "completion_tokens": 40,
                "reasoning_tokens": 15,
            },
        }).encode()
        await self.reply("/v1/chat/completions", req_body, 200, ds_json)

        rep = budget.report()
        self.assertEqual(rep["tokens"], dict(
            input_tokens=500,
            cached_tokens=384,
            output_tokens=135,
            reasoning_tokens=79,
            total_tokens=635,
            usage_events=2,
        ))
        serialized = json.dumps(rep)
        self.assertNotIn(secret_prompt, serialized)
        self.assertNotIn(secret_reply, serialized)

    async def test_anthropic_streaming_and_non_streaming_usage(self):
        import time
        budget = self.meter.budget = LatencyBudget(time.time(), time.time() + 900)
        secret_text = "ANTHROPIC_SECRET_BODY_5544"

        # 1. Anthropic SSE: `message_start` (uncached + cache_read + cache_creation) + `message_delta` (`output_tokens`).
        reader, _ = await self.open("/v1/messages", json.dumps({"messages": [secret_text]}).encode())
        _, _, writer = await asyncio.wait_for(self.requests.get(), 2)
        writer.write(
            b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n\r\n"
            b'event: message_start\n'
            b'data: {"type":"message_start","message":{"usage":{"input_tokens":30,'
            b'"cache_creation_input_tokens":70,"cache_read_input_tokens":400,"output_tokens":1}}}\n\n'
        )
        await writer.drain()
        writer.write(
            b'event: content_block_delta\n'
            + f'data: {{"type":"content_block_delta","delta":{{"type":"text_delta","text":"{secret_text}"}}}}\n\n'.encode()
        )
        await writer.drain()
        writer.write(
            b'event: message_delta\n'
            b'data: {"type":"message_delta","delta":{"stop_reason":"end_turn"},"usage":{"output_tokens":88}}\n\n'
            b'event: message_stop\n'
            b'data: {"type":"message_stop"}\n\n'
        )
        await writer.drain()
        writer.close()
        await asyncio.wait_for(reader.read(), 2)

        # 2. Anthropic non-streaming JSON.
        non_stream = json.dumps({
            "type": "message",
            "content": [{"type": "text", "text": secret_text}],
            "usage": {
                "input_tokens": 50,
                "cache_creation_input_tokens": 0,
                "cache_read_input_tokens": 150,
                "output_tokens": 22,
            },
        }).encode()
        await self.reply("/v1/messages", b"{}", 200, non_stream)

        rep = budget.report()
        self.assertEqual(rep["events"][0]["usage"], dict(
            input_tokens=500, cached_tokens=400, output_tokens=88, reasoning_tokens=0,
        ))
        self.assertEqual(rep["events"][1]["usage"], dict(
            input_tokens=200, cached_tokens=150, output_tokens=22, reasoning_tokens=0,
        ))
        self.assertEqual(rep["tokens"], dict(
            input_tokens=700,
            cached_tokens=550,
            output_tokens=110,
            reasoning_tokens=0,
            total_tokens=810,
            usage_events=2,
        ))
        self.assertNotIn(secret_text, json.dumps(rep))

    async def test_anthropic_thinking_tokens_streaming_and_non_streaming(self):
        import time
        budget = self.meter.budget = LatencyBudget(time.time(), time.time() + 900)
        secret_thought = "ANTHROPIC_THINKING_CANARY_8899"

        # 1. Anthropic SSE carrying `output_tokens_details.thinking_tokens` across cumulative deltas.
        reader, _ = await self.open("/v1/messages", b'{"model":"claude-opus"}')
        _, _, writer = await asyncio.wait_for(self.requests.get(), 2)
        writer.write(
            b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n\r\n"
            b'event: message_start\n'
            b'data: {"type":"message_start","message":{"usage":{"input_tokens":40,'
            b'"cache_creation_input_tokens":60,"cache_read_input_tokens":300,"output_tokens":1}}}\n\n'
        )
        await writer.drain()
        writer.write(
            b'event: content_block_delta\n'
            + f'data: {{"type":"content_block_delta","delta":{{"type":"thinking_delta","thinking":"{secret_thought}"}}}}\n\n'.encode()
        )
        await writer.drain()
        writer.write(
            b'event: message_delta\n'
            b'data: {"type":"message_delta","delta":{},"usage":{"output_tokens":50,'
            b'"output_tokens_details":{"thinking_tokens":42}}}\n\n'
            b'event: message_delta\n'
            b'data: {"type":"message_delta","delta":{"stop_reason":"end_turn"},"usage":{"output_tokens":135,'
            b'"output_tokens_details":{"thinking_tokens":95}}}\n\n'
            b'event: message_stop\n'
            b'data: {"type":"message_stop"}\n\n'
        )
        await writer.drain()
        writer.close()
        await asyncio.wait_for(reader.read(), 2)

        # 2. Anthropic non-streaming JSON carrying `output_tokens_details.thinking_tokens`.
        non_stream_details = json.dumps({
            "type": "message",
            "content": [
                {"type": "thinking", "thinking": secret_thought},
                {"type": "text", "text": "final answer"},
            ],
            "usage": {
                "input_tokens": 25,
                "cache_creation_input_tokens": 0,
                "cache_read_input_tokens": 175,
                "output_tokens": 80,
                "output_tokens_details": {"thinking_tokens": 55},
            },
        }).encode()
        await self.reply("/v1/messages", b'{"n":2}', 200, non_stream_details)

        # 3. Anthropic non-streaming JSON carrying top-level `usage.thinking_tokens`.
        non_stream_top = json.dumps({
            "type": "message",
            "content": [{"type": "text", "text": "ok"}],
            "usage": {
                "input_tokens": 100,
                "output_tokens": 30,
                "thinking_tokens": 18,
            },
        }).encode()
        await self.reply("/v1/messages", b'{"n":3}', 200, non_stream_top)

        rep = budget.report()
        self.assertEqual(rep["events"][0]["usage"], dict(
            input_tokens=400, cached_tokens=300, output_tokens=135, reasoning_tokens=95,
        ))
        self.assertEqual(rep["events"][1]["usage"], dict(
            input_tokens=200, cached_tokens=175, output_tokens=80, reasoning_tokens=55,
        ))
        self.assertEqual(rep["events"][2]["usage"], dict(
            input_tokens=100, cached_tokens=0, output_tokens=30, reasoning_tokens=18,
        ))
        self.assertEqual(rep["tokens"], dict(
            input_tokens=700,
            cached_tokens=475,
            output_tokens=245,
            reasoning_tokens=168,
            total_tokens=945,
            usage_events=3,
        ))
        self.assertNotIn(secret_thought, json.dumps(rep))

    def test_usage_dict_thinking_tokens_variants(self):
        self.assertEqual(
            _usage_dict({"output_tokens": 60, "output_tokens_details": {"thinking_tokens": 45}}),
            dict(input_tokens=None, cached_tokens=None, output_tokens=60, reasoning_tokens=45),
        )
        self.assertEqual(
            _usage_dict({"output_tokens": 60, "thinking_tokens": 30}),
            dict(input_tokens=None, cached_tokens=None, output_tokens=60, reasoning_tokens=30),
        )
        self.assertEqual(
            _usage_dict({
                "output_tokens": 100,
                "output_tokens_details": {"reasoning_tokens": 20, "thinking_tokens": 75},
                "thinking_tokens": 40,
            }),
            dict(input_tokens=None, cached_tokens=None, output_tokens=100, reasoning_tokens=75),
        )
        self.assertIsNone(_usage_dict({"output_tokens_details": {"thinking_tokens": True}}))

    async def test_gemini_cumulative_sse_no_double_count_and_non_streaming(self):
        import time
        budget = self.meter.budget = LatencyBudget(time.time(), time.time() + 900)
        secret_thought = "GEMINI_THOUGHT_CANARY_1122"

        # Gemini emits cumulative `usageMetadata` on every SSE chunk; must never double-count!
        reader, _ = await self.open("/v1beta/models/gemini-pro:streamGenerateContent?alt=sse")
        _, _, writer = await asyncio.wait_for(self.requests.get(), 2)
        chunks = [
            {"candidates": [{"content": {"parts": [{"text": secret_thought, "thought": True}]}}],
             "usageMetadata": {"promptTokenCount": 400, "cachedContentTokenCount": 300, "thoughtsTokenCount": 20}},
            {"candidates": [{"content": {"parts": [{"text": "part 1"}]}}],
             "usageMetadata": {"promptTokenCount": 400, "cachedContentTokenCount": 300,
                               "candidatesTokenCount": 15, "thoughtsTokenCount": 35}},
            {"candidates": [{"content": {"parts": [{"text": " part 2"}]}, "finishReason": "STOP"}],
             "usageMetadata": {"promptTokenCount": 400, "cachedContentTokenCount": 300,
                               "candidatesTokenCount": 42, "thoughtsTokenCount": 35, "totalTokenCount": 477}},
        ]
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n\r\n")
        for c in chunks:
            writer.write(b"data: " + json.dumps(c).encode() + b"\n\n")
            await writer.drain()
        writer.close()
        await asyncio.wait_for(reader.read(), 2)

        # Non-streaming `:generateContent` JSON.
        await self.reply(
            "/v1beta/models/gemini-pro:generateContent",
            b"{}",
            200,
            json.dumps({
                "candidates": [{"content": {"parts": [{"text": "done"}]}}],
                "usageMetadata": {
                    "promptTokenCount": 100,
                    "cachedContentTokenCount": 25,
                    "candidatesTokenCount": 18,
                    "thoughtsTokenCount": 5,
                },
            }).encode(),
        )

        rep = budget.report()
        self.assertEqual(rep["events"][0]["usage"], dict(
            input_tokens=400, cached_tokens=300, output_tokens=42, reasoning_tokens=35,
        ))
        self.assertEqual(rep["events"][1]["usage"], dict(
            input_tokens=100, cached_tokens=25, output_tokens=18, reasoning_tokens=5,
        ))
        self.assertEqual(rep["tokens"], dict(
            input_tokens=500,
            cached_tokens=325,
            output_tokens=60,
            reasoning_tokens=40,
            total_tokens=560,
            usage_events=2,
        ))
        self.assertNotIn(secret_thought, json.dumps(rep))

    def test_sse_discards_frames_without_accumulating_memory(self):
        captured = []
        output = _Output(captured.append)
        for i in range(50):
            frame = b'data: {"choices":[{"delta":{"content":"' + (b"x" * 4096) + b'"}}]}\n\n'
            self.assertTrue(output.feed(frame))
            self.assertEqual(len(output.buffer), 0)
            self.assertEqual(len(output.fields), 0)
        self.assertEqual(captured, [])
        self.assertFalse(output.feed(
            b'data: {"choices":[],"usage":{"prompt_tokens":10,"completion_tokens":50}}\n\n',
            eof=True,
        ))
        self.assertEqual(len(captured), 1)
        self.assertEqual(captured[0]["input_tokens"], 10)
        self.assertEqual(captured[0]["output_tokens"], 50)
