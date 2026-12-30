"""Check the actual DSH payload, including pi-ai adapter defaults, offline."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import tempfile
from threading import Thread
import unittest

from harness import CLIENTS, _render_dsh_patch_yaml, build_client_env, command


@unittest.skipUnless((CLIENTS / "node_modules/@deepseek-ai/dsh/lib/bin.js").is_file(),
                     "local DSH installation required")
class DshRequestTest(unittest.TestCase):
    def test_no_silent_override_on_native_provider(self):
        with self.assertRaisesRegex(ValueError, "configured relay"):
            _render_dsh_patch_yaml({"dsh_reasoning_effort":"off"},
                                   api_key_env="TEST_DSH_WIRE_KEY",base_url=None)

    def test_custom_route_thinking(self):
        observed = []

        class Endpoint(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                observed.append((body.get('model'),body.get('thinking'),body.get('reasoning_effort')))
                msg = dict(id="fixture",model=body["model"],object="chat.completion.chunk",
                           choices=[dict(index=0,delta=dict(role="assistant",content="OK"),
                                         finish_reason="stop")])
                raw = ("data: "+json.dumps(msg)+"\n\ndata: [DONE]\n\n").encode()
                self.send_response(200)
                self.send_header("Content-Type","text/event-stream")
                self.send_header("Content-Length",str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        server = ThreadingHTTPServer(('127.0.0.1',0),Endpoint)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        Thread(target=server.serve_forever,daemon=True).start()
        model = 'DeepSeek-V4-Pro-0813'
        for mode in (None, 'off', 'high'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                rt = Path(tmp)
                wd = rt/'workspace'
                wd.mkdir()
                (rt/'tmp').mkdir()
                (rt/'fixture.env').write_text('TEST_DSH_WIRE_KEY=offline')
                spec=dict(client='dsh',model=model,api_key_env='TEST_DSH_WIRE_KEY',
                          env_file=str(rt/'fixture.env'),dsh_reasoning_effort=mode,
                          base_url=f'http://127.0.0.1:{server.server_port}/v1')
                env=build_client_env(rt/'tmp',rt,spec)
                args=sum(command(spec),[])[:-1]+['Reply OK. No tools.']
                result=subprocess.run(args,cwd=wd,env=env,capture_output=True,
                                      stdin=subprocess.DEVNULL,timeout=60)
                self.assertEqual(result.returncode,0)
        self.assertEqual(observed,[(model,None,None),(model,{'type':'disabled'},None),
                                   (model,{'type':'enabled'},'high')])
