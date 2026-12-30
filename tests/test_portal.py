import base64
import json
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from urllib.error import HTTPError

from arena import ROOT, encode, read
from league import cli
from portal import data, export, server


class PortalTest(unittest.TestCase):
    def test_upload_and_review_boundary(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            p = cli(home, "init")["players"][0]
            cli(home, "open")
            with server(home, 0) as http:
                thread = threading.Thread(target=http.serve_forever, daemon=True)
                thread.start()
                try:
                    base = f"http://127.0.0.1:{http.server_port}"
                    payload = dict(player=p, round=1, deck=read(ROOT / "starter/deck.json"),
                                   files={"main.py": base64.b64encode(b"# private contents").decode()})
                    def send():
                        req = urllib.request.Request(base + "/submit", data=encode(payload),
                            headers={"Content-Type": "application/json", "Origin": base})
                        with urllib.request.urlopen(req, timeout=5) as f:
                            return json.load(f)
                    receipt = send()
                    self.assertTrue(receipt["ok"])
                    payload["deck"]["main"] = {"Swamp": 99}
                    with self.assertRaises(HTTPError) as err:
                        send()
                    self.assertEqual(err.exception.code, 400)
                    err.exception.close()
                    self.assertEqual(data(home)["rounds"][0]["entries"][p], receipt["sha256"])
                    with urllib.request.urlopen(base + "/data.js", timeout=5) as page:
                        js = page.read()
                    self.assertNotIn(b"main.py", js)
                    self.assertNotIn(b"Plains", js)
                    self.assertEqual(js, (export(home).parent / "data.js").read_bytes())
                finally:
                    http.shutdown()
                    thread.join()
