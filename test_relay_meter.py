import asyncio
import json
import subprocess
import unittest
from unittest.mock import Mock, call
from urllib.parse import urlsplit

from relay_meter import RelayMeter, _Output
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
