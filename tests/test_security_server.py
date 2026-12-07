"""Security regression tests from the cybedefend audit (built-in server).

Each test failed on its own assertion before its fix, and guards it now.
"""

import contextlib
import json
import os
import re
import socket
import subprocess
import sys
import textwrap
import time

import pytest
from test_server import free_port, kill_group, start

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the built-in server needs Linux or macOS")

HOST = b"Host: x\r\n"


def read_all(sock, wait):
    """Reads until the server closes the connection or `wait` seconds pass."""
    sock.settimeout(wait)
    data = b""
    with contextlib.suppress(TimeoutError, ConnectionResetError, socket.timeout):
        while chunk := sock.recv(65536):
            data += chunk
    return data


def raw(port, data, wait=3.0):
    """Sends raw bytes and returns everything the server answered."""
    with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
        with contextlib.suppress(BrokenPipeError, ConnectionResetError):
            sock.sendall(data)
        return read_all(sock, wait)


def statuses(response):
    return [int(code) for code in re.findall(rb"HTTP/1\.[01] (\d{3}) ", response)]


def body_of(response):
    return response.split(b"\r\n\r\n", 1)[-1]


def start_script(tmp_path, port, source):
    """Starts a small app written for one proof, the way test_server.start does."""
    script = tmp_path / "proof_app.py"
    script.write_text(textwrap.dedent(source))
    process = subprocess.Popen(
        [sys.executable, str(script), str(port)],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=dict(os.environ),
        start_new_session=True,
    )
    for _ in range(100):
        if process.poll() is not None:
            raise RuntimeError(process.stdout.read())
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.1).close()
            return process
        except OSError:
            time.sleep(0.05)
    kill_group(process)
    raise RuntimeError("the proof app did not start")


def slow_reader(port, request):
    """A client that sends `request` and then never reads: a tiny receive
    window, so the server's writes stall as soon as the kernel buffers fill."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 2048)
    sock.connect(("127.0.0.1", port))
    sock.sendall(request)
    return sock


# --- Per-route body limit vs. percent-encoded path -------------------------

LIMITED_APP = """
    import sys
    from korvex import App, Response

    app = App()

    @app.post("/small", max_body=16)
    async def small(request):
        return Response.text(str(len(await request.body())))

    if __name__ == "__main__":
        app.run(port=int(sys.argv[1]), max_body=1024 * 1024, read_timeout=5)
"""


# The body-limit tree in Rust matches the raw path (server.rs:773), the router
# in Python the percent-decoded one (_serve.py:440).
def test_security_route_body_limit_holds_for_percent_encoded_path(tmp_path):
    port = free_port()
    process = start_script(tmp_path, port, LIMITED_APP)
    try:
        body = b"x" * 1000
        head = b"Content-Length: %d\r\nConnection: close\r\n\r\n" % len(body)
        plain = raw(port, b"POST /small HTTP/1.1\r\n" + HOST + head + body)
        assert statuses(plain) == [413]  # the route's own limit, as configured
        encoded = raw(port, b"POST /sm%61ll HTTP/1.1\r\n" + HOST + head + body)
        # The same route, reached through an encoded letter, must keep its limit.
        assert statuses(encoded) == [413], f"handler read {body_of(encoded)!r} bytes past its 16-byte limit"
    finally:
        kill_group(process)


# --- Trusted proxy: X-Forwarded-For with a non-ASCII byte -------------------


@pytest.fixture(scope="module")
def proxied():
    """The test server, trusting 127.0.0.1 as its proxy (the default)."""
    port = free_port()
    process = start(port)
    yield port
    kill_group(process)


# nginx's `X-Forwarded-For $proxy_add_x_forwarded_for` (docs/deployment.md)
# appends the address it saw to the client's own header, on the same line. The
# test plays that proxy: it connects from 127.0.0.1 and sends that line.
def test_security_client_behind_proxy_cannot_take_the_proxys_address(proxied):
    line = b"X-Forwarded-For: \xff, 203.0.113.7\r\n"  # client wrote "\xff", the proxy appended its peer
    response = raw(proxied, b"GET /client HTTP/1.1\r\n" + HOST + line + b"Connection: close\r\n\r\n")
    client = json.loads(body_of(response))["client"]
    assert client[0] == "203.0.113.7", f"the app sees the client as {client[0]}, the proxy's own address"


# --- Slow readers: a client that never reads its response -------------------


def test_security_client_that_stops_reading_does_not_hold_a_connection_forever(tmp_path):
    (tmp_path / "big.bin").write_bytes(os.urandom(20_000_000))
    port = free_port()
    process = start(port, STATIC_DIR=str(tmp_path), MAX_CONNECTIONS="1", TIMEOUT="1")
    stalled = slow_reader(port, b"GET /static/big.bin HTTP/1.1\r\n" + HOST + b"\r\n")
    try:
        time.sleep(4)  # four read timeouts
        answer = raw(port, b"GET /users/1 HTTP/1.1\r\n" + HOST + b"Connection: close\r\n\r\n", wait=4)
        assert statuses(answer) == [200], "a client that stopped reading still holds the only connection slot"
    finally:
        stalled.close()
        kill_group(process)


WS_HANDSHAKE = (
    b"GET /ws-firehose HTTP/1.1\r\n" + HOST + b"Upgrade: websocket\r\nConnection: Upgrade\r\n"
    b"Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\nSec-WebSocket-Version: 13\r\n\r\n"
)


# docs/server.md, --read-timeout: a connection whose writes make no progress is closed.
def test_security_silent_websocket_client_is_closed_after_read_timeout():
    port = free_port()
    process = start(port, MAX_CONNECTIONS="1", WS_PING="30", TIMEOUT="1")
    silent = slow_reader(port, WS_HANDSHAKE)  # never reads, never sends, never answers a ping
    try:
        time.sleep(4)  # four read timeouts
        answer = raw(port, b"GET /users/1 HTTP/1.1\r\n" + HOST + b"Connection: close\r\n\r\n", wait=4)
        assert statuses(answer) == [200], "a silent WebSocket client was never closed and holds the only slot"
    finally:
        silent.close()
        kill_group(process)
