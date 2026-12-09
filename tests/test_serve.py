import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def server(tmp_path):
    (tmp_path / "file.bin").write_bytes(bytes(range(100)))
    port = free_port()
    proc = subprocess.Popen([sys.executable, str(ROOT / "tools" / "serve.py"), str(tmp_path), "--port", str(port)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    for _ in range(50):
        try:
            httpx.get(base + "/file.bin")
            break
        except httpx.ConnectError:
            time.sleep(0.1)
    yield base
    proc.terminate()
    proc.wait()


def test_range_requests_get_partial_content(server):
    r = httpx.get(server + "/file.bin", headers={"Range": "bytes=0-9"})
    assert r.status_code == 206 and r.content == bytes(range(10))
    assert r.headers["Content-Range"] == "bytes 0-9/100"
    tail = httpx.get(server + "/file.bin", headers={"Range": "bytes=90-"})
    assert tail.status_code == 206 and tail.content == bytes(range(90, 100))


def test_plain_get_gets_everything(server):
    r = httpx.get(server + "/file.bin")
    assert r.status_code == 200 and r.content == bytes(range(100))
    assert r.headers["Accept-Ranges"] == "bytes"


def test_unsatisfiable_range(server):
    assert httpx.get(server + "/file.bin", headers={"Range": "bytes=200-300"}).status_code == 416
