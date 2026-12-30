import json
from pathlib import Path
import shutil
import subprocess
import unittest


ROOT = Path(__file__).resolve().parent.parent
BUNDLED = ROOT / ".cache/clients/node_modules/node-win-x64/bin/node.exe"
NODE = str(BUNDLED) if BUNDLED.is_file() else shutil.which("node")


@unittest.skipUnless(NODE, "Node required for CLI tracing")
class GeminiTraceTest(unittest.TestCase):
    def test_relay_history_fallback_after_repeated_rejection(self):
        script = r"""
const assert = require('node:assert/strict');
const relay = process.env.GOOGLE_GEMINI_BASE_URL = 'https://lightingtheword.com';
const url = relay + '/v1beta/models/x:streamGenerateContent';
const step = id => [
  {role:'model', parts:[{functionCall:{id,name:'tool',args:{x:1}},thoughtSignature:id},
                        {functionCall:{id:id+'b',name:'parallel'}}]},
  {role:'user', parts:[{functionResponse:{id,response:{ok:true}}},
                        {functionResponse:{id:id+'b',response:{ok:true}}}]}
];
const contents = [...step('past'),{role:'user',parts:[{text:'task'}]},...step('a'),...step('b')];
const original = JSON.stringify({contents});
const init = {body:original};
const attempts = [];
require('node:timers/promises').setTimeout = async () => {};
let accept = 6;
globalThis.fetch = async (target,arg) => {
  attempts.push(arg.body);
  if (attempts.length >= accept) return new Response('data: [DONE]\n\n');
  return Response.json({error:{message:'Invalid thought signature.'}}, {status:400});
};
require('./tools/gemini_trace.cjs');
(async()=>{
  assert.equal((await fetch(url,init)).status,400);
  assert.equal(init.body,original);
  for (const i of [3,5]) contents[i].parts[0].thoughtSignature='skip_thought_signature_validator';
  assert.deepEqual(attempts,[original,original,JSON.stringify({contents})]);
  assert.equal(await (await fetch(url,init)).text(),'data: [DONE]\n\n');
  assert.deepEqual(attempts.slice(3),attempts.slice(0,3));
  assert.equal(init.body,original);
  const raw = JSON.parse(original).contents;
  async function check(input,expected=input,target=url) {
    const body = JSON.stringify({contents:input});
    const options = Object.freeze({body});
    const before = attempts.length;
    await fetch(target,options);
    assert.deepEqual(attempts.slice(before),[JSON.stringify({contents:expected})]);
  }
  await check(raw,raw,url.replace('/x:', '/y:'));
  const changed = JSON.parse(original).contents;
  changed.at(-1).parts[1].functionResponse.response.ok = false;
  await check(changed);
  await check([...raw,{role:'user',parts:[{text:'next'}]},...step('d')]);
  for (const id of ['c','d']) {
    raw.push(...step(id));
    contents.push(...step(id));
    await check(raw,contents);
  }
  accept = attempts.length + 3;
  await fetch(url,{body:JSON.stringify({contents:raw})});
  const partial = JSON.stringify({contents});
  for (const i of [7,9]) contents[i].parts[0].thoughtSignature='skip_thought_signature_validator';
  assert.deepEqual(attempts.slice(-3),[partial,partial,JSON.stringify({contents})]);
  await check([...raw,...step('e')],[...contents,...step('e')]);
  accept = Infinity;
  for (const body of ['{', JSON.stringify({contents:[...raw,null]}),
                      JSON.stringify({contents:[...raw,{role:'model',parts:[null]},step('f')[1]]})]) {
    const before = attempts.length;
    assert.equal((await fetch(url,{body})).status,400);
    assert.deepEqual(attempts.slice(before),[body,body]);
  }
})();
"""
        subprocess.run([NODE, "-"], cwd=ROOT, input=script, capture_output=True,
                       encoding="utf-8", timeout=10, check=True)

    def test_retry_rejected_generation_only(self):
        script = r"""
const assert = require('node:assert/strict');
process.env.ARENA_GEMINI_TRACE = '1';
const url = 'https://example.invalid/models/x:streamGenerateContent';
const init = {body:JSON.stringify({contents:[{role:'model',parts:[{thoughtSignature:'sig'}]}]})};
const original = init.body;
let calls = 0;
globalThis.fetch = async (_,arg) => {
  assert.equal(arg.body,original);
  calls++;
  if (calls === 2) return new Response('success');
  return Response.json({error:{message:'Invalid thought signature.'}}, {status:400});
};
require('./tools/gemini_trace.cjs');
(async()=>{
  assert.equal(await (await fetch(url,init)).text(),'success');
  assert.equal(calls,2);
  assert.equal((await fetch(url,init)).status,400);
  assert.equal(calls,5);
})();
"""
        result = subprocess.run([NODE, "-"], cwd=ROOT, input=script, capture_output=True,
                                encoding="utf-8", timeout=10, check=True)
        rows = [json.loads(line.removeprefix("[gemini-trace] ")) for line in result.stderr.splitlines()
                if line.startswith("[gemini-trace] ")]
        self.assertEqual([(r["id"], r["attempt"]) for r in rows if r["event"] == "signature_rejected"],
                         [(1, 1), (2, 1), (2, 2)])

    def test_wire_metadata(self):
        # All requests use the mock, including those outside the SDK path.
        script = r"""
const assert = require('node:assert/strict');
const secret = 'PRIVATE_FIXTURE';
process.env.ARENA_GEMINI_TRACE = '1';
const url = 'https://example.invalid/models/gemini-4-carbon:streamGenerateContent?key=' + secret;
const parts = [{functionCall:{name:secret}, thoughtSignature:secret},
               {functionCall:{name:secret}}, {text:'', thoughtSignature:secret+'2'}];
const data = 'data: ' + JSON.stringify({modelVersion:secret,candidates:[{content:{parts}}]}) + '\r\n\r\n';
const wire = Buffer.from(data);
const first = new Response(new ReadableStream({start(c) {
  c.enqueue(wire.subarray(0, 50)); c.enqueue(wire.subarray(50)); c.close();
}}));
const failure = new Error(secret, {cause:{code:'UND_ERR_SOCKET'}});
const broken = new Response(new ReadableStream({start(c) { c.error(failure); }}));
const init = {body:JSON.stringify({contents:[]})};
let reply = first;
globalThis.fetch = async (u, options) => {
  assert.equal(options, init);
  if (reply instanceof Error) throw reply;
  return reply;
};
require('./tools/gemini_trace.cjs');
(async () => {
  assert.equal(await fetch('https://example.invalid/', init), first);
  assert.equal(await fetch(url, init), first);
  const reader = first.body.getReader();
  let text = '';
  for (;;) {
    const {done,value} = await reader.read();
    if (done) break;
    text += Buffer.from(value).toString();
  }
  reader.releaseLock();
  assert.equal(text, data);
  const history = JSON.stringify({contents:[{role:'model',parts}]});
  init.body = history;
  reply = new Response(secret, {status:400});
  assert.equal(await (await fetch(url, init)).text(), secret);
  assert.equal(init.body, history);
  reply = failure;
  await assert.rejects(fetch(url, init), err => err === failure);
  reply = broken;
  await assert.rejects((await fetch(url, init)).body.getReader().read(), err => err === failure);
})();
"""
        result = subprocess.run([NODE, "-"], cwd=ROOT, input=script, capture_output=True,
                                encoding="utf-8", timeout=10, check=True)
        self.assertEqual(result.stdout, "")
        self.assertNotIn("PRIVATE_FIXTURE", result.stderr)
        rows = [json.loads(line.removeprefix("[gemini-trace] ")) for line in result.stderr.splitlines()]
        self.assertEqual([r["status"] for r in rows if r["event"] == "headers"], [200, 400, 200])
        observed = next(r["details"] for r in rows if r["event"] == "parts")
        self.assertEqual([p["sig"] is not None for p in observed], [True, False, True])
        sent = next(r for r in rows if r["id"] == 2 and r["event"] == "request")
        self.assertEqual(sent["route"], "gemini-4-carbon")
        self.assertIsInstance(next(r["versionId"] for r in rows if r["event"] == "version"), int)
        self.assertEqual(sent["turns"][0]["details"], observed)
        self.assertEqual([(r["event"], r["cause"]) for r in rows if "cause" in r],
                         [("fetch_error", "UND_ERR_SOCKET"), ("read_error", "UND_ERR_SOCKET")])

