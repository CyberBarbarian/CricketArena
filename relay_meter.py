"""Per-seat loopback relay. No retries, redirects, request logs or body persistence."""
import asyncio
from hashlib import sha256
import json
import re
import secrets
import ssl
from urllib.parse import urlsplit

import h11


_RECOVERY = b"x-arena-signature-recovery"
_HOP = {b"connection", b"keep-alive", b"proxy-authenticate", b"proxy-authorization",
        b"te", b"trailer", b"transfer-encoding", b"upgrade", _RECOVERY}


def _headers(headers, *remove):
    skip = _HOP.union(remove)
    for name, value in headers:
        if name == b"connection":
            skip.update(k.strip().lower() for k in value.split(b","))
    return [(name, value) for name, value in headers if name not in skip]


async def _event(conn, reader):
    event = conn.next_event()
    while event is h11.NEED_DATA:
        conn.receive_data(await reader.read(65536))
        event = conn.next_event()
    return event


def _content(data):
    for choice in data.get("choices", []):
        delta = choice.get("delta") or choice.get("message") or {}
        if any(delta.get(k) for k in ("content", "reasoning", "reasoning_content", "function_call")):
            return True
        for call in delta.get("tool_calls") or []:
            if call.get("id") or call.get("function"):
                return True
    for candidate in data.get("candidates", []):
        for part in candidate.get("content", {}).get("parts", []):
            if part.get("text") or part.get("functionCall") or part.get("function_call"):
                return True
    if data.get("type") == "content_block_delta":
        return any(data["delta"].get(k) for k in ("text", "thinking", "partial_json"))
    for block in [data.get("content_block") or {}, *(data.get("content") or [])]:
        if block.get("text") or block.get("thinking") or block.get("type") in ("tool_use", "server_tool_use"):
            return True
    return False


def _num(val):
    if val is None or isinstance(val, bool):
        return None
    try:
        return max(0, int(val))
    except (TypeError, ValueError, OverflowError):
        return None


def _max_num(*vals):
    nums = [n for v in vals if (n := _num(v)) is not None]
    return max(nums) if nums else None


def _usage_dict(usage):
    if not isinstance(usage, dict):
        return None
    if any(k in usage for k in ("prompt_tokens", "completion_tokens",
                                "prompt_tokens_details", "completion_tokens_details",
                                "prompt_cache_hit_tokens")):
        p_details = usage.get("prompt_tokens_details")
        c_details = usage.get("completion_tokens_details")
        res = dict(
            input_tokens=_num(usage.get("prompt_tokens")),
            cached_tokens=_max_num(
                p_details.get("cached_tokens") if isinstance(p_details, dict) else None,
                usage.get("prompt_cache_hit_tokens"),
            ),
            output_tokens=_num(usage.get("completion_tokens")),
            reasoning_tokens=_max_num(
                c_details.get("reasoning_tokens") if isinstance(c_details, dict) else None,
                c_details.get("thinking_tokens") if isinstance(c_details, dict) else None,
                usage.get("reasoning_tokens"),
                usage.get("thinking_tokens"),
            ),
        )
        return res if any(v is not None for v in res.values()) else None
    # Anthropic `/messages` reports uncached `input_tokens` separately from
    # `cache_read_input_tokens` and `cache_creation_input_tokens`. Record
    # `input_tokens` as total prompt tokens (uncached + cache_read + cache_creation)
    # and `cached_tokens` as cache-read hits (`cache_read_input_tokens`).
    raw_in = _num(usage.get("input_tokens"))
    cache_read = _num(usage.get("cache_read_input_tokens"))
    cache_create = _num(usage.get("cache_creation_input_tokens"))
    in_details = usage.get("input_tokens_details")
    out_details = usage.get("output_tokens_details")
    if raw_in is not None or cache_read is not None or cache_create is not None:
        total_in = (raw_in or 0) + (cache_read or 0) + (cache_create or 0)
    else:
        total_in = None
    res = dict(
        input_tokens=total_in,
        cached_tokens=_max_num(
            cache_read,
            in_details.get("cached_tokens") if isinstance(in_details, dict) else None,
        ),
        output_tokens=_num(usage.get("output_tokens")),
        reasoning_tokens=_max_num(
            out_details.get("reasoning_tokens") if isinstance(out_details, dict) else None,
            out_details.get("thinking_tokens") if isinstance(out_details, dict) else None,
            usage.get("reasoning_tokens"),
            usage.get("thinking_tokens"),
        ),
    )
    return res if any(v is not None for v in res.values()) else None


def _usages(data):
    out = []
    meta = data.get("usageMetadata")
    if isinstance(meta, dict):
        res = dict(
            input_tokens=_num(meta.get("promptTokenCount")),
            cached_tokens=_num(meta.get("cachedContentTokenCount")),
            output_tokens=_num(meta.get("candidatesTokenCount")),
            reasoning_tokens=_num(meta.get("thoughtsTokenCount")),
        )
        if any(v is not None for v in res.values()):
            out.append(res)
    msg = data.get("message")
    if isinstance(msg, dict):
        u = _usage_dict(msg.get("usage"))
        if u is not None:
            out.append(u)
    u = _usage_dict(data.get("usage"))
    if u is not None:
        out.append(u)
    return out


class _Output:
    """Inspect SSE frames line-by-line or bounded JSON without persisting bodies."""
    def __init__(self, on_usage=None):
        self.buffer = bytearray()
        self.fields = bytearray()
        self.on_usage = on_usage
        self.mode = None
        self.overflow = False
        self.drop_line = False
        self.drop_event = False

    def feed(self, chunk, eof=False):
        if self.mode == "json":
            if self.overflow:
                return False
            self.buffer.extend(chunk)
            if len(self.buffer) > 4 << 20:
                self.overflow = True
                self.buffer.clear()
                return False
        else:
            self.buffer.extend(chunk)
            if self.mode is None:
                stripped = self.buffer.lstrip()
                if not stripped:
                    if len(self.buffer) > 4 << 20:
                        self.buffer.clear()
                    return False
                self.mode = "json" if stripped[:1] in (b"{", b"[") else "sse"
                if self.mode == "json" and len(self.buffer) > 4 << 20:
                    self.overflow = True
                    self.buffer.clear()
                    return False

        if self.mode == "json":
            stripped = self.buffer.lstrip()
            if not stripped:
                return False
            end_byte = b"}" if stripped[:1] == b"{" else b"]"
            if eof or self.buffer.rstrip().endswith(end_byte):
                try:
                    data = json.loads(self.buffer)
                except (ValueError, TypeError, RecursionError):
                    if eof:
                        self.buffer.clear()
                    return False
                self.buffer.clear()
                return self._inspect_data(data)
            return False

        found = False
        while (pos := self.buffer.find(b"\n")) >= 0:
            if self.drop_line:
                del self.buffer[:pos+1]
                self.drop_line = False
                continue
            line = bytes(self.buffer[:pos]).rstrip(b"\r")
            del self.buffer[:pos+1]
            if line.startswith(b"data:"):
                if not self.drop_event and len(self.fields) + len(line) <= 4 << 20:
                    self.fields.extend(line[5:] + b"\n")
                else:
                    self.fields.clear()
                    self.drop_event = True
            elif not line:
                if self.fields and not self.drop_event:
                    found = self._inspect_payload(self.fields) or found
                self.fields.clear()
                self.drop_event = False
        if len(self.buffer) > 4 << 20:
            self.buffer.clear()
            self.fields.clear()
            self.drop_line = True
            self.drop_event = True
        if eof:
            if not self.drop_line and self.buffer:
                line = bytes(self.buffer).rstrip(b"\r")
                self.buffer.clear()
                if line.startswith(b"data:") and not self.drop_event and len(self.fields) + len(line) <= 4 << 20:
                    self.fields.extend(line[5:])
            else:
                self.buffer.clear()
            if self.fields and not self.drop_event:
                found = self._inspect_payload(self.fields) or found
            self.fields.clear()
            self.drop_line = False
            self.drop_event = False
        return found

    def _inspect_item(self, item):
        if not isinstance(item, dict):
            return False
        if self.on_usage is not None:
            try:
                for u in _usages(item):
                    self.on_usage(u)
            except (ValueError, TypeError, AttributeError, KeyError, RecursionError):
                pass
        try:
            return _content(item)
        except (ValueError, TypeError, AttributeError, KeyError, RecursionError):
            return False

    def _inspect_data(self, data):
        if isinstance(data, dict):
            return self._inspect_item(data)
        if isinstance(data, list):
            found = False
            for item in data:
                found = self._inspect_item(item) or found
            return found
        return False

    def _inspect_payload(self, payload):
        try:
            data = json.loads(payload)
        except (ValueError, TypeError, RecursionError):
            return False
        return self._inspect_data(data)

    @staticmethod
    def parse(payload):
        try:
            return _content(json.loads(payload))
        except (ValueError, TypeError, AttributeError, KeyError, RecursionError):
            return False


def _digest(body, imported=False):
    if imported:
        # Only the signature-rejection path may match a rebuilt tool loop.
        try:
            data = json.loads(body)
            turns = data["contents"]
            for i in range(len(turns)-1, 0, -2):
                model = turns[i-1]
                if model.get("role") != "model" or not any(p.get("functionResponse") for p in turns[i]["parts"]):
                    break
                for part in model["parts"]:
                    if part.get("functionCall") and part.get("thoughtSignature"):
                        part["thoughtSignature"] = "skip_thought_signature_validator"
            body = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()
        except (ValueError, KeyError, AttributeError, TypeError, RecursionError):
            pass
    return sha256(body).digest()


class RelayMeter:
    def __init__(self, budget, spec):
        self.budget = budget
        self.base = urlsplit(spec["base_url"])
        if (self.base.scheme != "https" or not self.base.hostname or self.base.username is not None
                or self.base.query or self.base.fragment):
            raise ValueError("Expected an HTTPS relay base URL without credentials, query or fragment")
        self.recovery = spec["base_url"].rstrip("/") == "https://lightingtheword.com"
        self.route = "/" + secrets.token_hex(24)
        self.tasks = set()
        self.pending = {}
        self.interrupted_stream = False
        self._latest_generation = None
        self.server = None
        self.context = ssl.create_default_context()

    async def start(self):
        self.server = await asyncio.start_server(self._accept, "127.0.0.1", 0)
        port = self.server.sockets[0].getsockname()[1]
        return f"http://127.0.0.1:{port}{self.route}{self.base.path.rstrip('/')}"

    async def close(self):
        if self.server:
            self.server.close()
            for task in self.tasks:
                task.cancel()
            await asyncio.gather(*self.tasks, return_exceptions=True)
            await self.server.wait_closed()
        for key in list(self.pending):
            self._expire(key)

    def _expire(self, key):
        self.pending.pop(key)[2].cancel()
        self.budget.end(key)

    def _begin(self, target, body):
        digest = _digest(body)
        for key, (path, matches, timer) in self.pending.items():
            if path == target and digest in matches:
                timer.cancel()
                del self.pending[key]
                self.budget.retry(key)
                return key
        key = secrets.token_hex(12)
        self.budget.begin(key)
        return key

    def _fail(self, key, target, body, retryable, signature=False):
        self.budget.fail(key, retryable)
        if retryable:
            matches = {_digest(body)}
            if signature and self.recovery:
                matches.add(_digest(body, imported=True))
            timer = asyncio.get_running_loop().call_later(120, self._expire, key)
            self.pending[key] = target, matches, timer

    def _accept(self, reader, writer):
        task = asyncio.create_task(self._serve(reader, writer))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        task.add_done_callback(lambda _: writer.close())

    async def _connect(self):
        return await asyncio.open_connection(self.base.hostname, self.base.port or 443, ssl=self.context)

    async def _serve(self, reader, writer):
        local = h11.Connection(h11.SERVER)
        exchange = disconnected = None
        try:
            request = await _event(local, reader)
            prefix = (self.route + self.base.path.rstrip("/") + "/").encode()
            if not isinstance(request, h11.Request) or not request.target.startswith(prefix):
                writer.write(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n")
                return
            body = bytearray()
            while isinstance(event := await _event(local, reader), h11.Data):
                body.extend(event.data)
                if len(body) > 64 << 20:
                    writer.write(b"HTTP/1.1 413 Too Large\r\nContent-Length: 0\r\n\r\n")
                    return
            if not isinstance(event, h11.EndOfMessage):
                return
            exchange = asyncio.create_task(self._forward(local, writer, request, body))
            disconnected = asyncio.create_task(reader.read(1))
            await asyncio.wait((exchange, disconnected), return_when=asyncio.FIRST_COMPLETED)
            if exchange.done():
                await exchange
        except Exception:
            # Never propagate upstream URLs, headers or payloads to asyncio logs.
            if local.our_state is h11.SEND_RESPONSE:
                writer.write(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n")
        finally:
            tasks = [t for t in (exchange, disconnected) if t]
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _forward(self, local, writer, request, body):
        target = request.target[len(self.route):]
        path = target.split(b"?", 1)[0].rstrip(b"/")
        generation = request.method == b"POST" and path.endswith(
            (b"/chat/completions", b"/messages", b":generateContent", b":streamGenerateContent"))
        key = self._begin(target, body) if generation else None
        stream = generation and path.endswith(b":streamGenerateContent")
        if generation:
            self._latest_generation = key
            self.interrupted_stream = False
        generation_id = key
        first_event = None
        complete = False
        upstream = None
        try:
            reader, upstream = await self._connect()
            remote = h11.Connection(h11.CLIENT)
            headers = _headers(request.headers, b"host", b"accept-encoding", b"content-length", b"expect")
            headers.extend([(b"host", self.base.netloc.encode()), (b"accept-encoding", b"identity"),
                            (b"content-length", str(len(body)).encode()), (b"connection", b"close")])
            upstream.write(remote.send(h11.Request(method=request.method, target=target, headers=headers)))
            upstream.write(remote.send(h11.Data(data=body)))
            upstream.write(remote.send(h11.EndOfMessage()))
            await upstream.drain()
            response = await _event(remote, reader)
            while isinstance(response, h11.InformationalResponse):
                response = await _event(remote, reader)
            status = response.status_code
            if key:
                self.budget.transport(key, status=status)
            if 300 <= status < 400:
                raise ValueError("Relay redirect refused")
            headers = _headers(response.headers)
            headers.append((b"connection", b"close"))
            signature = status == 400 and path.endswith((b":generateContent", b":streamGenerateContent"))
            if signature and self.recovery:
                headers.append((_RECOVERY, b"1"))
            writer.write(local.send(h11.Response(status_code=status, headers=headers, reason=response.reason)))
            output = _Output(lambda u: self.budget.usage(generation_id, **u))
            error = bytearray()
            while True:
                try:
                    event = await _event(remote, reader)
                except (OSError, h11.RemoteProtocolError):
                    # Only an interrupted upstream HTTP response counts. A local
                    # cancellation or a failed write to the client does not.
                    if stream and status == 200 and generation_id == self._latest_generation:
                        self.interrupted_stream = True
                    raise
                eof = isinstance(event, h11.EndOfMessage)
                chunk = b"" if eof else event.data
                if generation_id and status < 300:
                    if output.feed(chunk, eof) and key:
                        first_event = self.budget.first(key)
                        key = None
                elif key and signature and len(error) < 65536:
                    error.extend(chunk)
                if eof:
                    complete = True
                    if key:
                        if signature:
                            try:
                                signature = bool(re.match(r"Invalid thought signature\b",
                                                          json.loads(error)["error"]["message"], re.I))
                            except (ValueError, TypeError, KeyError, RecursionError):
                                signature = False
                        self.budget.transport(key, status=status, signature=signature)
                        self._fail(key, target, body, status == 429 or status >= 500 or signature, signature)
                        key = None
                    writer.write(local.send(h11.EndOfMessage()))
                    await writer.drain()
                    return
                writer.write(local.send(h11.Data(data=chunk)))
                await writer.drain()
        except (OSError, h11.RemoteProtocolError):
            if key:
                self._fail(key, target, body, True)
                key = None
            raise
        finally:
            if first_event is not None:
                self.budget.stream_end(first_event, complete)
            if upstream:
                upstream.close()
            if key:
                self.budget.end(key)
