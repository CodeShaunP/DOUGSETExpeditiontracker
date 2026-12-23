import json
import shutil
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
RELAY = Path(__file__).parents[1] / "relay"
WRANGLER = RELAY / "node_modules" / "wrangler" / "bin" / "wrangler.js"


class Ninja:
    """Stands in for poe.ninja, for the relay, and notes what is asked of it."""
    KEEP = 3        # seconds the relay keeps prices here, instead of an hour

    def __init__(self):
        self.asked, self.down, self.rate = [], False, 300
        ninja = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                url = urlsplit(self.path)
                query = {k: v[0] for k, v in parse_qs(url.query).items()}
                tag = self.headers.get("If-None-Match")
                ninja.asked.append((url.path, query, tag, self.headers.get("User-Agent")))
                status, data = ninja.answer(url.path, query)
                etag = f'W/"{ninja.rate}"'
                if status == 200 and tag == etag:
                    status, data = 304, None
                body = b"" if data is None else json.dumps(data).encode()
                self.send_response(status)
                self.send_header("ETag", etag)
                if status != 304:
                    self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.address = f"http://127.0.0.1:{self.server.server_port}/"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def answer(self, path, query):
        if self.down:
            return 503, None
        if path == "/leagues":
            return 200, [{"id": n, "name": n} for n in ("Challenge & Co", "Standard", "Empty")]
        if query["league"] == "Empty" or query["type"] not in ("Currency", "Ritual"):
            return 404, None
        name, value = ("Divine Orb", 1) if query["type"] == "Currency" else ("Oisín's Oath", .5)
        return 200, {"core": {"primary": "divine", "rates": {"exalted": self.rate},
                              "items": [{"id": "divine", "image": "https://assets.poe.ninja/d.webp"}]},
                     "items": [{"id": "a", "name": name}, {"id": "b", "name": "Unpriced"}],
                     "lines": [{"id": "a", "primaryValue": value}, {"id": "b"}, {"id": "nameless", "primaryValue": 2}]}


@pytest.fixture(scope="session")
def ninja():
    ninja = Ninja()
    yield ninja
    ninja.server.shutdown()


@pytest.fixture(scope="session")
def relay(ninja, tmp_path_factory):
    """Address of a real relay on this computer, run by Cloudflare's own tool."""
    if not WRANGLER.exists() or not shutil.which("node"):
        pytest.skip("needs Node, and npm install in relay")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    folder = tmp_path_factory.mktemp("relay")
    with open(folder / "log.txt", "w") as log:
        process = subprocess.Popen(
            ["node", str(WRANGLER), "dev", "--port", str(port), "--ip", "127.0.0.1", "--inspector-port", "0",
             "--persist-to", str(folder), "--var", f"NINJA:{ninja.address}", f"KEEP_MS:{ninja.KEEP * 1000}"], cwd=RELAY, stdout=log, stderr=log, stdin=subprocess.DEVNULL)
        try:
            for _ in range(120):
                if "Ready on" in (folder / "log.txt").read_text("utf-8"):
                    break
                assert process.poll() is None, (folder / "log.txt").read_text("utf-8")
                time.sleep(.5)
            yield f"ws://127.0.0.1:{port}"
        finally:
            process.terminate()
            process.wait(10)
