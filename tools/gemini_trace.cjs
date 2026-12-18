'use strict';

// Preload for the bundled Gemini CLI. Retry rejected generations only before
// the CLI sees a response. Never replay tool execution or mutate CLI history.
// Never print URLs, headers, bodies, exception messages, tool names or hashes.
const {createHash} = require('node:crypto');
const {getSystemErrorMap} = require('node:util');
const tracing = process.env.ARENA_GEMINI_TRACE === '1';
const codes = new Set([...getSystemErrorMap().values()].map(([code]) => code));
for (const code of ['UND_ERR_SOCKET', 'UND_ERR_CONNECT_TIMEOUT', 'UND_ERR_BODY_TIMEOUT',
  'UND_ERR_HEADERS_TIMEOUT', 'ABORT_ERR', 'CERT_HAS_EXPIRED', 'ECONNRESET',
  'ENOTFOUND', 'EAI_AGAIN', 'ERR_TLS_CERT_ALTNAME_INVALID']) codes.add(code);

function cause(error) {
  for (let i = 0; i < 5 && error; i++, error = error.cause) {
    if (codes.has(error.code)) return error.code;
    if (['AbortError', 'TimeoutError'].includes(error.name)) return error.name;
  }
  return 'unknown';
}

let request = 0, serial = 0;
const seen = new Map();
const {setTimeout: delay} = require('node:timers/promises');
function signature(value) {
  if (typeof value !== 'string' || !value) return null;
  if (value === 'skip_thought_signature_validator') return 'placeholder';
  const key = createHash('sha256').update(value).digest('hex');
  if (!seen.has(key)) {
    if (seen.size >= 4096) seen.delete(seen.keys().next().value);
    seen.set(key, ++serial);
  }
  return seen.get(key);
}

// Preserve part order, including unsigned parallel calls and signed empty text.
function describe(parts) {
  return parts.flatMap((p, index) => {
    const sig = signature(p.thoughtSignature ?? p.thought_signature);
    const call = !!(p.functionCall || p.function_call);
    const fc = p.functionCall ?? p.function_call ?? p.functionResponse;
    if (!sig && !fc) return [];
    const meta = fc ? {argsId: signature(JSON.stringify([fc.name,fc.args])), wireId: signature(fc.id),
        partial: !!(fc.partialArgs || fc.willContinue)} : {};
    return [{index, kind: call ? 'call' : fc ? 'reply' : p.thought ? 'thought' : p.text ? 'text' : 'other', sig, ...meta}];
  }).slice(-32);
}

function observeStream(body, emit, pending) {
  // @google/genai 1.30 consumes SSE via getReader(). Observe its reads in
  // place. Do not clone/tee the stream, pull ahead or change cancellation.
  const getReader = body.getReader;
  body.getReader = function (...args) {
    const reader = getReader.apply(this, args);
    const read = reader.read;
    const decoder = new TextDecoder();
    let buffer = '', bytes = 0, events = 0;
    reader.read = async function (...args) {
      const timer = pending('read');
      let result;
      try {
        result = await read.apply(this, args);
      } catch (error) {
        emit('read_error', {bytes, events, cause: cause(error)});
        throw error;
      } finally {
        clearTimeout(timer);
      }
      try {
        if (result.done) {
          emit('end', {bytes, events, incomplete: !!buffer.trim()});
        } else {
          if (!bytes) emit('first_byte');
          bytes += result.value.byteLength;
          const frames = (buffer + decoder.decode(result.value, {stream:true})).split(/\r\n\r\n|\n\n|\r\r/);
          buffer = frames.pop();
          if (buffer.length > 2 ** 20) {
            buffer = '';
            emit('oversize_frame');
          }
          for (const frame of frames) {
            const data = frame.trim().match(/^data:\s*([\s\S]+)/)?.[1];
            if (!data || data === '[DONE]') continue;
            events++;
            const packet = JSON.parse(data);
            const parts = packet?.candidates?.[0]?.content?.parts;
            if (events === 1 && packet?.modelVersion) emit('version', {versionId:signature(packet.modelVersion)});
            const details = tracing ? describe(parts ?? []) : [];
            if (details.length) emit('parts', {events, details});
          }
        }
      } catch { emit('unparsed_frame'); }
      return result;
    };
    return reader;
  };
}

// A relay can reject even a verbatim signature from its preceding response.
// Rebuild only the current tool loop as imported history, using the same
// synthetic marker as Gemini CLI's HistoryHardener. Never change earlier
// user turns, unsigned parallel calls, arguments, or function responses.
const recovered = new Set();
const marker = 'skip_thought_signature_validator';
function toolLoop(path, body) {
  const data = JSON.parse(body);
  const turns = data?.contents;
  if (!Array.isArray(turns)) return null;
  let start = turns.length;
  while (start >= 2) {
    const reply = turns[start-1], model = turns[start-2];
    if (!Array.isArray(reply?.parts) || !reply.parts.some(p => p?.functionResponse)) break;
    if ((reply.role !== undefined && reply.role !== 'user') ||
        model?.role !== 'model' || !Array.isArray(model.parts)) return null;
    const calls = model.parts.filter(p => p.functionCall);
    if (!calls.length || calls.length !== reply.parts.length ||
        !reply.parts.every(p => p.functionResponse && typeof p.functionResponse === 'object') ||
        !calls.every(p => typeof p.functionCall.name === 'string')) return null;
    start -= 2;
  }
  if (start === turns.length) return null;

  // Hash the original history through the last complete reply. A continuation
  // may append pairs but must reproduce the whole previously accepted prefix.
  const hash = createHash('sha256').update(JSON.stringify([path, data.model]));
  let through = start, key;
  for (let i = 0; i < turns.length; i++) {
    hash.update('\n').update(JSON.stringify(turns[i]));
    if (i >= start && (i - start) % 2 === 1) {
      key = hash.copy().digest('hex');
      if (recovered.has(key)) through = i + 1;
    }
  }
  function replace(from, end) {
    let changed = false;
    for (let i = from; i < end; i += 2) {
      for (const part of turns[i].parts) {
        if (part.functionCall && typeof part.thoughtSignature === 'string' &&
            part.thoughtSignature && part.thoughtSignature !== marker) {
          part.thoughtSignature = marker;
          changed = true;
        }
      }
    }
    return changed ? JSON.stringify(data) : null;
  }
  return {key, cached: replace(start, through), rebuild: () => replace(through, turns.length)};
}

const fetch = globalThis.fetch;
globalThis.fetch = async function (url, init) {
  const path = String(url).split(/[?#]/, 1)[0];
  if (!/:(streamGenerateContent|generateContent)$/.test(path)) return fetch.apply(this, arguments);
  const id = ++request, start = performance.now();
  function emit(event, fields) {
    if (!tracing) return;
    try {
      const record = {id, event, time: Date.now(), ms: Math.round(performance.now() - start), ...fields};
      process.stderr.write('[gemini-trace] ' + JSON.stringify(record) + '\n');
    } catch { /* Diagnostics must never interrupt a generation. */ }
  }
  const pending = stage => setTimeout(() => emit('pending', {stage}), 30000).unref();
  const stream = path.endsWith(':streamGenerateContent');
  const relay = process.env.GOOGLE_GEMINI_BASE_URL?.replace(/\/+$/, '');
  const direct = relay === 'https://lightingtheword.com' && path.startsWith(relay + '/');
  const local = /^http:\/\/127\.0\.0\.1:\d+\/[a-f0-9]{48}$/.test(relay) && path.startsWith(relay + '/');
  let loop;
  if ((direct || local) && typeof init?.body === 'string') {
    try { loop = toolLoop(path, init.body); } catch { /* Leave malformed bodies alone. */ }
    if (loop?.cached) {
      init = {...init, body:loop.cached};
      emit('recovered_prefix');
    }
  }
  if (tracing) try {
    const {contents} = JSON.parse(init.body);
    const turns = contents.slice(-4).flatMap(({parts}, index) => {
      const turn = Math.max(0,contents.length-4)+index;
      const details = describe(parts);
      return details.length ? [{turn, details}] : [];
    });
    const route = path.match(/\/models\/(gemini-4-carbon|gemini-3\.8-flash|gemini-3-flash-preview):/)?.[1];
    emit('request', {stream, route, count: contents.length, turns});
  } catch { emit('request', {stream, unparsed: true}); }
  const timer = pending('headers');
  let response;
  try {
    response = await fetch.call(this, url, init);
    for (let retry = 1; retry <= 2 && response.status === 400 &&
         typeof init?.body === 'string' && !init.signal?.aborted; retry++) {
      const body = await response.clone().json().catch(() => null);
      if (!/^Invalid thought signature\b/i.test(body?.error?.message ?? '')) break;
      emit('signature_rejected', {attempt:retry});
      const trusted = direct || (local && response.headers.get('x-arena-signature-recovery') === '1');
      if (retry === 2 && trusted) {
        const rebuilt = loop?.rebuild();
        if (!rebuilt || init.signal?.aborted) break;
        process.stderr.write('[arena] Gemini signature recovery: imported tool history\n');
        response = await fetch.call(this, url, {...init, body:rebuilt});
        if (response.ok) {
          if (recovered.size >= 128) recovered.delete(recovered.values().next().value);
          recovered.add(loop.key);
        }
        break;
      }
      process.stderr.write('[arena] Gemini signature rejection, retry ' + retry + '/' + (trusted ? 1 : 2) + '\n');
      await delay(500 * retry, undefined, {signal:init.signal});
      response = await fetch.call(this, url, init);
    }
  } catch (error) {
    emit('fetch_error', {cause: cause(error)});
    throw error;
  } finally {
    clearTimeout(timer);
  }
  emit('headers', {status: response.status});
  if (tracing && stream && response.ok && response.body) {
    try { observeStream(response.body, emit, pending); }
    catch { emit('unobserved_stream'); }
  }
  return response;
};
