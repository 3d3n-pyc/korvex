"""Request headers through the built-in server: the server decodes them as latin-1."""

import json
import socket
import subprocess
import sys
import textwrap

import pytest
from test_server import free_port

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the built-in server needs Linux or macOS")

APP = textwrap.dedent(
    """
    import sys
    from korvex import App, Response

    app = App()

    @app.get("/headers")
    def headers(request):
        return Response.json(request.headers._items)

    if __name__ == "__main__":
        app.run(port=int(sys.argv[1]))
    """
)


def raw_request(port, head):
    """Sends raw header bytes, returns the decoded JSON body of the answer."""
    with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
        sock.sendall(b"GET /headers HTTP/1.1\r\nHost: x\r\nConnection: close\r\n" + head + b"\r\n")
        data = b""
        while chunk := sock.recv(65536):
            data += chunk
    return json.loads(data.split(b"\r\n\r\n", 1)[1])


def test_headers_decoded_as_latin1(tmp_path):
    script = tmp_path / "headers_app.py"
    script.write_text(APP)
    port = free_port()
    process = subprocess.Popen([sys.executable, str(script), str(port)], stdout=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.1).close()
                break
            except OSError:
                import time

                time.sleep(0.05)
        head = b"X-Mixed-Case: v1\r\nX-High: caf\xe9 \x80\xff\r\nX-Rep: a\r\nX-Rep: b\xe9\r\nX-Empty:\r\n"
        got = raw_request(port, head)
    finally:
        process.kill()
        process.wait()
    sent = [(b"x-mixed-case", b"v1"), (b"x-high", b"caf\xe9 \x80\xff"), (b"x-rep", b"a"), (b"x-rep", b"b\xe9")]
    sent.append((b"x-empty", b""))
    expected = [[k.decode("latin-1"), v.decode("latin-1")] for k, v in sent]
    assert [h for h in got if h[0] not in ("host", "connection")] == expected
