import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
RELAY = Path(__file__).parents[1] / "relay"
WRANGLER = RELAY / "node_modules" / "wrangler" / "bin" / "wrangler.js"


@pytest.fixture(scope="session")
def relay(tmp_path_factory):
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
             "--persist-to", str(folder)], cwd=RELAY, stdout=log, stderr=log, stdin=subprocess.DEVNULL)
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
