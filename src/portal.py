"""Read-only season export and optional loopback organizer submission console."""
import argparse
import base64
import json
import ntpath
import shutil
import sqlite3
import tempfile
import time
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PureWindowsPath

from arena import ROOT, check, encode, main, read, unique, seat_deadlines

STATIC = {"index.html": "text/html", "style.css": "text/css", "app.js": "text/javascript"}


def data(home):
    db = home / "season.sqlite"
    check(db.is_file(), "initialize a season first")
    rounds = []
    with closing(sqlite3.connect(db)) as conn:
        cfg = json.loads(conn.execute("SELECT config FROM season").fetchone()[0])
        for n, deadline, plan, report in conn.execute("SELECT * FROM rounds ORDER BY id"):
            entries = dict(conn.execute("SELECT player,digest FROM entries WHERE round=? ORDER BY id", (n,)))
            deadlines = seat_deadlines(conn, n, cfg["players"], deadline)
            state = "frozen" if plan else "expired" if time.time() >= max(deadlines.values()) else "open"
            row = dict(round=n, state=state, entries=entries, deadline_unix=deadline)
            if cfg.get("latency_compensation"):
                row["seat_deadlines"] = deadlines
            if report:
                row.update(state="review", timelines={})
                row.update(json.loads(report))
                for game in row.get("games", []):
                    folder = home / f"round-{n}" / game["id"]
                    path = folder / "timeline.json"
                    if path.exists() and (folder / "trace.jsonl").is_file():
                        with (folder / "trace.jsonl").open("rb") as trace:
                            if json.loads(trace.readline())["game"]["plan_id"] == row["plan_id"]:
                                row["timelines"][game["id"]] = read(path)
            rounds.append(row)
    return {"title": cfg.get("title", home.name), "players": cfg["players"], "rounds": rounds}


def javascript(home):
    return b"window.ARENA=" + encode(data(home)) + b";\n"


def export(home):
    dest = home / "dashboard"
    dest.mkdir(exist_ok=True)
    for name in STATIC:
        shutil.copyfile(ROOT / "src" / "web" / name, dest / name)
    payload = javascript(home)
    (dest / "data.js").write_bytes(payload)
    page = (dest / "index.html").read_text(encoding="utf-8")
    css = (dest / "style.css").read_text(encoding="utf-8")
    app = (dest / "app.js").read_text(encoding="utf-8")
    page = page.replace('<link rel="stylesheet" href="style.css">', f"<style>{css}</style>")
    page = page.replace('<script src="app.js"></script>', f"<script>{app}</script>")
    page = page.replace('<script src="data.js"></script>',
                        "<script>" + payload.decode().replace("<", r"\u003c") + "</script>")
    (home / "CricketArena.html").write_text(page, encoding="utf-8")
    return dest / "index.html"


def accept(home, body):
    files = body["files"]
    check(isinstance(files, dict) and 1 <= len(files) <= 256, "invalid bot files")
    check(type(body["round"]) is int and isinstance(body["player"], str), "invalid participant")
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        (folder / "deck.json").write_bytes(encode(body["deck"]))
        for name, payload in files.items():
            parts = name.split("/")
            check(all(part and part not in (".", "..") and not part.endswith((" ", "."))
                      and not (ntpath.isreserved(part) if hasattr(ntpath, "isreserved")
                               else PureWindowsPath(part).is_reserved()) for part in parts)
                  and "\\" not in name and ":" not in name, "invalid file name")
            target = folder.joinpath("bot", *parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as fp:
                fp.write(base64.b64decode(payload, validate=True))
        return main(["--db", str(home / "season.sqlite"), "submit", str(body["round"]),
                     body["player"], temp], errors=True)


class Console(BaseHTTPRequestHandler):
    def reply(self, code, body, mime="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        name = self.path.split("?")[0][1:] or "index.html"
        if name == "data.js":
            return self.reply(200, javascript(self.server.home), "text/javascript")
        if name in STATIC:
            return self.reply(200, (ROOT / "src" / "web" / name).read_bytes(), STATIC[name])
        self.send_error(404)

    def do_POST(self):
        host = f"127.0.0.1:{self.server.server_port}"
        if (self.path != "/submit" or self.headers.get("Host") != host
                or self.headers.get("Origin") != "http://" + host
                or self.headers.get_content_type() != "application/json"):
            return self.send_error(403)
        try:
            length = int(self.headers["Content-Length"])
            check(0 < length <= 12 * 1024 * 1024, "invalid size")
            body = json.loads(self.rfile.read(length), object_pairs_hook=unique)
            result = accept(self.server.home, body)
            self.reply(200, encode({"ok": True, **result}))
        except (OSError, ValueError, TypeError, KeyError, SyntaxError, sqlite3.Error) as exc:
            self.reply(400, encode({"error": str(exc)}))


def server(home, port):
    data(home)
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Console)
    httpd.home = home
    return httpd


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("home", type=Path)
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--export", action="store_true")
    args = parser.parse_args()
    if args.export:
        print(export(args.home))
    else:
        with server(args.home, args.port) as httpd:
            print(f"http://127.0.0.1:{httpd.server_port}", flush=True)
            httpd.serve_forever()
