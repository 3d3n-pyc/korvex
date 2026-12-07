"""Tests for the built-in server (App.run), against a real server process."""

import contextlib
import hashlib
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the built-in server needs Linux or macOS")

SERVER_APP = Path(__file__).parent / "server_app.py"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def kill_group(process):
    """Kill the server and the workers it forked, then wait for it."""
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)
    process.wait()
    if process.stdout:
        process.stdout.close()


def start(port, **env):
    process = subprocess.Popen(
        [sys.executable, str(SERVER_APP), str(port)],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env={**os.environ, **env},
        start_new_session=True,
    )
    for _ in range(100):
        if process.poll() is not None:
            return process
        try:
            if "UDS" in env:
                with socket.socket(socket.AF_UNIX) as probe:
                    probe.connect(env["UDS"])
            else:
                socket.create_connection(("127.0.0.1", port), timeout=0.1).close()
            return process
        except OSError:
            time.sleep(0.05)
    kill_group(process)
    raise RuntimeError("the server did not start")


@pytest.fixture(scope="module")
def static_dir(tmp_path_factory):
    directory = tmp_path_factory.mktemp("static")
    (directory / "big.bin").write_bytes(os.urandom(3_000_000))
    return directory


@pytest.fixture(scope="module")
def server(static_dir):
    port = free_port()
    process = start(port, STATIC_DIR=str(static_dir))
    yield f"http://127.0.0.1:{port}", process
    if process.poll() is None:
        kill_group(process)


def fetch(url, method="GET", data=None, headers=None):
    """Returns (status, headers, body) without raising on HTTP errors."""
    request = urllib.request.Request(url, method=method, data=data, headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, dict(response.headers), response.read()
    except urllib.error.HTTPError as error:
        return error.code, dict(error.headers), error.read()


def test_routes_with_typed_params(server):
    base, _ = server
    status, headers, body = fetch(f"{base}/users/42")
    assert (status, json.loads(body)) == (200, {"id": 42})
    assert headers["content-type"] == "application/json"


def test_after_request_hooks_apply_to_the_built_in_server(server):
    base, _ = server
    assert fetch(f"{base}/users/1")[1]["x-powered-by"] == "korvex"
    assert fetch(f"{base}/missing")[1]["x-powered-by"] == "korvex"


def test_not_found_and_method_not_allowed(server):
    base, _ = server
    assert fetch(f"{base}/users/abc")[0] == 404
    status, headers, _ = fetch(f"{base}/users/1", method="DELETE")
    assert status == 405 and headers["allow"] == "GET"


def test_waiting_handlers_run_concurrently(server):
    base, _ = server
    started = time.perf_counter()
    with ThreadPoolExecutor(20) as pool:
        results = list(pool.map(lambda _: fetch(f"{base}/wait"), range(20)))
    elapsed = time.perf_counter() - started
    assert all(r[0] == 200 and r[2] == b"waited" for r in results)
    # One at a time takes 4 s; slow CI runners need room above the 0.2 s ideal.
    assert elapsed < 3, f"20 handlers waiting 0.2 s each took {elapsed:.2f} s: they ran one at a time"


def test_many_concurrent_clients_all_get_answers(server):
    """Regression test: a lost wake-up between the Rust thread and the
    asyncio loop used to freeze the server under concurrent load."""
    base, _ = server

    def client(n):
        return [fetch(f"{base}/users/{n * 100 + i}")[0] for i in range(20)]

    with ThreadPoolExecutor(50) as pool:
        statuses = [status for batch in pool.map(client, range(50)) for status in batch]
    assert statuses == [200] * 1000


def test_streaming(server):
    base, _ = server
    assert fetch(f"{base}/stream")[2] == b"0\n1\n2\n"


def test_large_static_file_arrives_intact(server, static_dir):
    base, _ = server
    status, headers, body = fetch(f"{base}/static/big.bin")
    assert status == 200 and headers["content-length"] == "3000000"
    assert hashlib.sha256(body).digest() == hashlib.sha256((static_dir / "big.bin").read_bytes()).digest()
    assert fetch(f"{base}/static/../server_app.py")[0] == 404


def test_request_body_query_and_cookies(server):
    base, _ = server
    _, _, body = fetch(f"{base}/echo?tag=a&tag=b", method="POST", data=b"hello", headers={"Cookie": "session=abc"})
    assert json.loads(body) == {"body": "hello", "query": {"tag": ["a", "b"]}, "cookies": {"session": "abc"}}


def test_head_sends_headers_only(server):
    base, _ = server
    status, headers, body = fetch(f"{base}/users/42", method="HEAD")
    assert (status, body) == (200, b"")
    assert headers["content-length"] == str(len(b'{"id": 42}'))


def test_errors(server):
    base, _ = server
    assert fetch(f"{base}/fail")[0] == 500
    assert fetch(f"{base}/teapot")[0] == 418


def test_sigterm_runs_shutdown_hooks_and_exits():
    port = free_port()
    process = start(port)
    assert fetch(f"http://127.0.0.1:{port}/users/1")[0] == 200
    process.send_signal(signal.SIGTERM)
    output, _ = process.communicate(timeout=5)
    assert process.returncode == 0
    assert "STARTED" in output and "STOPPED" in output


def test_failing_startup_hook_prevents_serving():
    port = free_port()
    process = start(port, FAIL_STARTUP="1")
    output, _ = process.communicate(timeout=5)
    assert process.returncode != 0
    assert "database unreachable" in output
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", port), timeout=0.5)


def test_threads_each_start_and_serve():
    port = free_port()
    process = start(port, THREADS="3")
    base = f"http://127.0.0.1:{port}"
    names = set()
    deadline = time.monotonic() + 10
    while len(names) < 2 and time.monotonic() < deadline:  # the first loop ready may take them all at first
        names.add(fetch(f"{base}/thread")[2])
    assert fetch(f"{base}/users/7")[2] == b'{"id": 7}'
    assert all(fetch(f"{base}/local")[2] == b"true" for _ in range(30))  # each loop finds its own in app.local
    code, output = stop_and_collect(process)
    assert code == 0
    assert output.count("STARTED") == 3 and output.count("STOPPED") == 3  # each loop runs the hooks
    assert len(names) >= 2 and all(name.startswith(b"korvex-loop-") for name in names)


def test_a_thread_failing_to_start_stops_the_process():
    port = free_port()
    process = start(port, THREADS="2", FAIL_STARTUP="1")
    output, _ = process.communicate(timeout=10)
    assert process.returncode != 0 and "database unreachable" in output


def stop_and_collect(process):
    process.send_signal(signal.SIGTERM)
    output, _ = process.communicate(timeout=10)
    return process.returncode, output


def read_until_started(process, count, timeout=30):
    """Read the server's output until `count` workers printed STARTED, it
    ends, or `timeout` seconds pass."""
    lines = []

    def read():
        while "".join(lines).count("STARTED") < count and (line := process.stdout.readline()):
            lines.append(line)

    reader = threading.Thread(target=read, daemon=True)  # readline can't time out by itself
    reader.start()
    reader.join(timeout)
    return "".join(lines)


def test_workers_each_start_and_serve():
    port = free_port()
    process = start(port, WORKERS="3")
    base = f"http://127.0.0.1:{port}"
    # The first worker to be ready can take every request while the others
    # are still starting, so keep asking until a second one answers.
    pids = set()
    deadline = time.monotonic() + 10
    while len(pids) < 2 and time.monotonic() < deadline:
        pids.add(fetch(f"{base}/pid")[2])
    seen = read_until_started(process, 3)  # a slow machine may start the last worker late
    code, rest = stop_and_collect(process)
    output = seen + rest
    assert code == 0
    assert output.count("STARTED") == 3 and output.count("STOPPED") == 3
    assert len(pids) >= 2, "requests should be spread over the workers"


def test_crashed_worker_is_replaced():
    port = free_port()
    process = start(port, WORKERS="2", STARTUP_WINDOW="0.3")
    base = f"http://127.0.0.1:{port}"
    time.sleep(0.5)  # past the startup window: this crash isn't a startup failure
    with pytest.raises(OSError):
        urllib.request.urlopen(f"{base}/crash", timeout=5)
    time.sleep(0.5)
    assert all(fetch(f"{base}/users/1")[0] == 200 for _ in range(20))
    code, output = stop_and_collect(process)
    assert code == 0
    assert "starting a new one" in output
    assert output.count("STARTED") == 3  # 2 workers, then 1 replacement


def test_worker_failing_to_start_stops_everything():
    port = free_port()
    process = start(port, WORKERS="2", FAIL_STARTUP="1")
    output, _ = process.communicate(timeout=10)
    assert process.returncode == 1
    assert "failed to start" in output


@pytest.mark.parametrize("workers, threads", [("1", "1"), ("2", "1"), ("1", "3")])
def test_sigterm_lets_requests_in_progress_finish(workers, threads):
    port = free_port()
    process = start(port, WORKERS=workers, THREADS=threads)
    base = f"http://127.0.0.1:{port}"
    with ThreadPoolExecutor(1) as pool:
        slow = pool.submit(fetch, f"{base}/slow")
        time.sleep(0.3)  # the request is now being handled
        process.send_signal(signal.SIGTERM)
        assert _refused_within(port, 0.6)  # no new connections once stopping, the slow request still running
        assert slow.result(timeout=5) == (200, slow.result()[1], b"slow done")
    output, _ = process.communicate(timeout=10)
    assert process.returncode == 0 and "STOPPED" in output


def _refused_within(port: int, seconds: float) -> bool:
    """Whether new connections get refused within `seconds`: how long the
    sockets take to close varies with the machine (a few threads on a slow
    CI runner took more than 0.2 s)."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
        except OSError:
            return True
        time.sleep(0.02)
    return False


def test_graceful_timeout_gives_up_on_slow_requests():
    port = free_port()
    process = start(port, GRACE="0.2")
    base = f"http://127.0.0.1:{port}"
    with ThreadPoolExecutor(1) as pool:
        slow = pool.submit(fetch, f"{base}/slow")
        time.sleep(0.2)
        stopped_at = time.perf_counter()
        process.send_signal(signal.SIGTERM)
        process.communicate(timeout=10)
        assert time.perf_counter() - stopped_at < 0.8  # didn't wait for the 1 s request
        with pytest.raises(OSError):  # the connection closed under it (URLError and resets are OSErrors)
            slow.result(timeout=5)
    assert process.returncode == 0


@pytest.fixture(scope="module")
def strict_server():
    """A server with small limits: 1,000-byte bodies, 0.5 s to send them."""
    port = free_port()
    process = start(port, MAX_BODY="1000", TIMEOUT="0.5")
    yield port
    kill_group(process)


def chunked_post(port, path, chunks):
    import http.client

    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    connection.request("POST", path, body=iter(chunks), encode_chunked=True)
    response = connection.getresponse()
    return response.status, response.read()


def test_body_over_the_limit_is_rejected(strict_server):
    base = f"http://127.0.0.1:{strict_server}"
    assert fetch(f"{base}/echo", method="POST", data=b"x" * 1000)[0] == 200
    assert fetch(f"{base}/echo", method="POST", data=b"x" * 1001)[0] == 413  # Content-Length: refused before reading
    assert chunked_post(strict_server, "/echo", [b"x" * 600, b"x" * 600])[0] == 413  # no length announced


def test_the_app_answers_the_errors_the_server_decides_on(strict_server):
    # Its exception handler (413 as JSON) and after hooks (X-Powered-By) apply.
    status, headers, body = fetch(f"http://127.0.0.1:{strict_server}/echo", method="POST", data=b"x" * 1001)
    assert (status, json.loads(body)) == (413, {"error": "too large", "path": "/echo"})
    headers = {k.lower(): v for k, v in headers.items()}
    assert headers["x-powered-by"] == "korvex" and headers["connection"] == "close"
    status, body = chunked_post(strict_server, "/echo", [b"x" * 600, b"x" * 600])
    assert (status, json.loads(body)["error"]) == (413, "too large")


def test_server_errors_are_in_the_access_log():
    port = free_port()
    process = start(port, MAX_BODY="10", ACCESS_LOG="1", REQUEST_ID="1")
    fetch(f"http://127.0.0.1:{port}/echo", method="POST", data=b"x" * 11, headers={"X-Request-ID": "req-413"})
    _, output = stop_and_collect(process)
    assert '127.0.0.1 "POST /echo" 413' in output and "req-413" in output


def test_a_route_can_raise_its_limit(strict_server):
    base = f"http://127.0.0.1:{strict_server}"
    assert fetch(f"{base}/upload", method="POST", data=b"x" * 50_000)[2] == b"50000"
    assert fetch(f"{base}/api/import", method="POST", data=b"x" * 50_000)[2] == b"50000"  # in a group
    assert chunked_post(strict_server, "/upload", [b"x" * 30_000] * 2) == (200, b"60000")
    assert fetch(f"{base}/notes/hello", method="POST", data=b"x" * 50_000)[2] == b"hello: 50000"  # custom constraint


def test_slow_headers_get_the_connection_closed(strict_server):
    with socket.create_connection(("127.0.0.1", strict_server), timeout=5) as client:
        client.sendall(b"GET /users/1 HTTP/1.1\r\nHost: x\r\n")  # headers never finished
        started = time.perf_counter()
        while client.recv(1024):  # read until the server closes the connection
            pass
        assert time.perf_counter() - started < 2


def test_slow_body_gets_a_408(strict_server):
    with socket.create_connection(("127.0.0.1", strict_server), timeout=5) as client:
        client.sendall(b"POST /echo HTTP/1.1\r\nHost: x\r\nContent-Length: 100\r\n\r\n" + b"x" * 10)
        response = client.recv(1024)
    assert response.startswith(b"HTTP/1.1 408") and b"x-powered-by: korvex" in response.lower()


def test_trusted_proxy_headers_set_client_and_scheme(server):
    base, _ = server
    headers = {"X-Forwarded-For": "6.6.6.6, 203.0.113.9", "X-Forwarded-Proto": "https"}
    _, _, body = fetch(f"{base}/client", headers=headers)
    # 127.0.0.1 is trusted by default; 6.6.6.6 was written by the client itself.
    assert json.loads(body) == {
        "client": ["203.0.113.9", 0],
        "scheme": "https",
        "host": f"127.0.0.1:{base.rsplit(':', 1)[1]}",
    }
    _, _, body = fetch(f"{base}/client")
    assert json.loads(body)["client"][0] == "127.0.0.1"


def test_a_clients_own_forwarded_and_x_forwarded_host_are_not_believed(server):
    # Behind nginx or Caddy, which set X-Forwarded-For but pass these on as
    # the client wrote them: neither may choose the address or the host.
    base, _ = server
    port = base.rsplit(":", 1)[1]
    headers = {
        "X-Forwarded-For": "203.0.113.9",
        "Forwarded": "for=6.6.6.6;host=evil.example",
        "X-Forwarded-Host": "evil.example",
    }
    result = json.loads(fetch(f"{base}/client", headers=headers)[2])
    assert result == {"client": ["203.0.113.9", 0], "scheme": "http", "host": f"127.0.0.1:{port}"}


def test_forwarded_and_the_forwarded_host_when_the_proxy_sets_them():
    port = free_port()
    process = start(port, FORWARDED_HOST="1")
    try:
        base = f"http://127.0.0.1:{port}"
        assert (
            json.loads(fetch(f"{base}/client", headers={"X-Forwarded-Host": "shop.example"})[2])["host"]
            == "shop.example"
        )
        headers = {"Forwarded": 'for="[2001:db8::1]:4711";proto=https;host=shop.example'}  # no X-Forwarded-*: read
        result = json.loads(fetch(f"{base}/client", headers=headers)[2])
        assert result == {"client": ["2001:db8::1", 4711], "scheme": "https", "host": "shop.example"}
    finally:
        kill_group(process)


def test_proxy_headers_from_untrusted_addresses_are_ignored():
    port = free_port()
    process = start(port, FORWARDED_ALLOW="10.9.9.9")
    try:
        headers = {"X-Forwarded-For": "203.0.113.9", "X-Forwarded-Proto": "https", "X-Forwarded-Host": "evil.example"}
        _, _, body = fetch(f"http://127.0.0.1:{port}/client", headers=headers)
        result = json.loads(body)
        assert result["client"][0] == "127.0.0.1" and result["scheme"] == "http"
        assert result["host"] == f"127.0.0.1:{port}"
        _, _, body = fetch(
            f"http://127.0.0.1:{port}/client", headers={"Forwarded": "for=203.0.113.9;host=evil.example"}
        )
        assert json.loads(body)["host"] == f"127.0.0.1:{port}"
    finally:
        kill_group(process)


def test_unix_socket():
    import http.client
    import tempfile

    # macOS limits socket paths to 104 characters: pytest's tmp_path is too long there.
    path = os.path.join(tempfile.mkdtemp(prefix="kx", dir="/tmp"), "korvex.sock")

    class UnixConnection(http.client.HTTPConnection):
        def connect(self):
            self.sock = socket.socket(socket.AF_UNIX)
            self.sock.connect(path)

    process = start(0, UDS=path)
    assert os.stat(path).st_mode & 0o777 == 0o660  # owner and group only
    connection = UnixConnection("localhost", timeout=5)
    connection.request("GET", "/client", headers={"X-Forwarded-For": "203.0.113.9"})
    response = connection.getresponse()
    # Over a Unix socket, the proxy is trusted: only a local process can connect.
    assert (response.status, json.loads(response.read())) == (
        200,
        {"client": ["203.0.113.9", 0], "scheme": "http", "host": "localhost"},
    )
    connection.close()
    code, _ = stop_and_collect(process)
    assert code == 0
    assert not os.path.exists(path)  # removed on stop


def test_uds_mode():
    import tempfile

    from korvex import _serve

    directory = tempfile.mkdtemp(prefix="kx", dir="/tmp")
    path = os.path.join(directory, "korvex.sock")
    listener = _serve._listen_unix(path, 0o600)
    listener.close()
    assert os.stat(path).st_mode & 0o777 == 0o600
    for bad in (-1, 0o1000):
        with pytest.raises(ValueError):
            _serve._listen_unix(os.path.join(directory, "bad.sock"), bad)
    assert not os.path.exists(os.path.join(directory, "bad.sock"))


def test_access_log():
    port = free_port()
    process = start(port, ACCESS_LOG="1")
    fetch(f"http://127.0.0.1:{port}/users/1?verbose=1")
    _, output = stop_and_collect(process)
    assert '127.0.0.1 "GET /users/1?verbose=1" 200' in output


def test_command_line_serves_an_app():
    port = free_port()
    command = [sys.executable, "-m", "korvex", "run", "server_app:app", "--app-dir", str(SERVER_APP.parent)]
    process = subprocess.Popen(
        [*command, "--port", str(port), "--workers", "2", "--access-log"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        cwd=SERVER_APP.parent,  # from the repo root, `-m korvex` would import the source folder
    )
    # Both workers must have started before stopping them: the port answers
    # as soon as the first one is ready, and a slow machine can still be
    # starting the second.
    lines: list[str] = []
    reader = threading.Thread(target=lambda: lines.extend(process.stdout or ()), daemon=True)
    reader.start()
    deadline = time.monotonic() + 10
    while lines.count("STARTED\n") < 2 and time.monotonic() < deadline:
        time.sleep(0.05)
    status, _, body = fetch(f"http://127.0.0.1:{port}/users/7")
    process.send_signal(signal.SIGTERM)
    code = process.wait(timeout=10)
    reader.join(timeout=5)
    output = "".join(lines)
    assert (status, json.loads(body), code) == (200, {"id": 7}, 0)
    assert output.count("STARTED") == 2 and '"GET /users/7" 200' in output


@pytest.mark.parametrize(
    ("target", "message"),
    [("no_such_module:app", "can't find module"), ("server_app:startup", "isn't a korvex App")],
)
def test_command_line_explains_a_wrong_target(target, message):
    command = [sys.executable, "-m", "korvex", "run", target, "--app-dir", str(SERVER_APP.parent)]
    result = subprocess.run(command, capture_output=True, text=True, timeout=10, cwd=SERVER_APP.parent)
    assert result.returncode != 0 and message in result.stderr


def test_access_log_shows_the_request_id():
    port = free_port()
    process = start(port, ACCESS_LOG="1", REQUEST_ID="1")
    _, headers, _ = fetch(f"http://127.0.0.1:{port}/users/1")
    _, output = stop_and_collect(process)
    line = next(line for line in output.splitlines() if '"GET /users/1" 200' in line)
    assert line.endswith(headers["x-request-id"])


def test_rate_limit_in_the_built_in_server():
    port = free_port()
    process = start(port, RATE_LIMIT="3")
    try:
        statuses = [fetch(f"http://127.0.0.1:{port}/users/1")[0] for _ in range(4)]
        assert statuses == [200, 200, 200, 429]
    finally:
        kill_group(process)


class WebSocketClient:
    """A minimal WebSocket client (RFC 6455), so the tests need nothing
    beyond the standard library."""

    def __init__(self, port, path, protocols=()):
        import base64

        self.sock = socket.create_connection(("127.0.0.1", port), timeout=5)
        key = base64.b64encode(os.urandom(16)).decode()
        extra = f"Sec-WebSocket-Protocol: {', '.join(protocols)}\r\n" if protocols else ""
        self.sock.sendall(
            f"GET {path} HTTP/1.1\r\nHost: x\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n{extra}\r\n".encode()
        )
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = self.sock.recv(1)
            if not chunk:
                break
            head += chunk
        self.status = int(head.split(b" ")[1])
        self.headers = {
            name.strip().lower(): value.strip()
            for name, _, value in (line.decode().partition(":") for line in head.split(b"\r\n")[1:] if line)
        }

    def send(self, opcode, payload):
        mask = os.urandom(4)
        length = len(payload)
        header = bytes([0x80 | opcode])
        if length < 126:
            header += bytes([0x80 | length])
        elif length < 65536:
            header += bytes([0x80 | 126]) + length.to_bytes(2, "big")
        else:
            header += bytes([0x80 | 127]) + length.to_bytes(8, "big")
        self.sock.sendall(header + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))

    def send_text(self, text):
        self.send(1, text.encode())

    def send_bytes(self, data):
        self.send(2, data)

    def recv(self):
        """(opcode, payload), or (None, b"") once the connection is closed."""

        def exactly(n):
            data = b""
            while len(data) < n:
                chunk = self.sock.recv(n - len(data))
                if not chunk:
                    raise EOFError
                data += chunk
            return data

        try:
            first, second = exactly(2)
            length = second & 0x7F
            if length == 126:
                length = int.from_bytes(exactly(2), "big")
            elif length == 127:
                length = int.from_bytes(exactly(8), "big")
            return first & 0x0F, exactly(length)
        except (EOFError, ConnectionResetError):
            return None, b""

    def close(self, code=1000):
        self.send(8, code.to_bytes(2, "big"))
        self.sock.close()


def test_websocket_echo_on_the_built_in_server(server):
    _, process = server
    port = int(server[0].rsplit(":", 1)[1])
    client = WebSocketClient(port, "/ws/lobby?token=secret", protocols=["chat"])
    assert client.status == 101 and client.headers["sec-websocket-protocol"] == "chat"
    client.send_text("hello")
    assert client.recv() == (1, b"lobby: hello")
    client.send_bytes(b"abc")
    assert client.recv() == (2, b"cba")
    client.close()


def test_websocket_close_is_answered_with_a_close_frame(server):
    port = int(server[0].rsplit(":", 1)[1])
    client = WebSocketClient(port, "/ws/lobby?token=secret")
    client.send(8, (1000).to_bytes(2, "big"))
    opcode, payload = client.recv()
    assert (opcode, int.from_bytes(payload[:2], "big")) == (8, 1000)
    assert client.recv() == (None, b"")  # then EOF
    client.sock.close()


def test_websocket_refusals_on_the_built_in_server(server):
    port = int(server[0].rsplit(":", 1)[1])
    assert WebSocketClient(port, "/ws/lobby").status == 403  # no token: the handler refused
    assert WebSocketClient(port, "/no-such-socket").status == 403


def test_websocket_messages_over_max_body_end_the_connection(strict_server):
    client = WebSocketClient(strict_server, "/ws/x?token=secret")
    assert client.status == 101
    client.send_text("x" * 2000)  # the limit is 1,000 bytes
    opcode, payload = client.recv()
    assert opcode in (8, None)  # closed, not echoed


def test_sigterm_closes_websockets_with_1001():
    port = free_port()
    process = start(port)
    client = WebSocketClient(port, "/ws/lobby?token=secret")
    client.send_text("hi")
    assert client.recv() == (1, b"lobby: hi")
    process.send_signal(signal.SIGTERM)
    opcode, payload = client.recv()
    assert (opcode, int.from_bytes(payload[:2], "big")) == (8, 1001)  # going away
    output, _ = process.communicate(timeout=10)
    assert process.returncode == 0
    assert "WS CLOSED" in output and "STOPPED" in output  # the handler saw the disconnect


def test_a_client_that_stops_reading_holds_back_a_stream(server):
    import http.client

    base, _ = server
    port = int(base.rsplit(":", 1)[1])
    sock = socket.socket()
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 64 * 1024)  # before connecting: a small window
    sock.connect(("127.0.0.1", port))
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    connection.sock = sock
    connection.request("GET", "/firehose")
    response = connection.getresponse()
    response.read(1024)
    time.sleep(1)  # the client stops reading; without backpressure, the whole 100 MiB would be made by now
    made = json.loads(fetch(f"{base}/produced")[2])["stream"]
    assert made < 16 * 1024 * 1024
    assert len(response.read()) + 1024 == 100 * 1024 * 1024  # then it all arrives, intact
    connection.close()


def test_a_websocket_client_that_stops_reading_holds_back_the_handler(server):
    base, _ = server
    port = int(base.rsplit(":", 1)[1])
    client = WebSocketClient(port, "/ws-firehose")
    assert client.status == 101
    time.sleep(1)
    made = json.loads(fetch(f"{base}/produced")[2])["ws"]
    assert made < 32 * 1024 * 1024
    received = 0
    while received < 100 * 1024 * 1024:
        opcode, payload = client.recv()
        assert opcode == 2
        received += len(payload)
    client.close()


def test_websocket_pings_close_clients_that_went_silent():
    port = free_port()
    process = start(port, WS_PING="0.3")
    try:
        # One that answers each ping stays connected.
        alive = WebSocketClient(port, "/ws/lobby?token=secret")
        deadline = time.monotonic() + 1.2
        while time.monotonic() < deadline:
            opcode, payload = alive.recv()
            assert opcode == 9  # a ping
            alive.send(10, payload)  # the pong
        alive.send_text("still here")
        while (frame := alive.recv())[0] == 9:
            alive.send(10, frame[1])
        assert frame == (1, b"lobby: still here")
        alive.close()

        # One that never answers is closed with 1011 after a ping goes unanswered.
        silent = WebSocketClient(port, "/ws/lobby?token=secret")
        started = time.monotonic()
        while (frame := silent.recv())[0] == 9:
            pass  # pings, left unanswered
        assert frame[0] == 8 and int.from_bytes(frame[1][:2], "big") == 1011
        assert time.monotonic() - started < 2
    finally:
        kill_group(process)


def cpu_seconds(pid):
    """CPU time (user + system, all threads) of a process, from /proc."""
    fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")


@pytest.mark.skipif(sys.platform != "linux", reason="needs /proc and RLIMIT_NOFILE")
def test_accept_errors_do_not_spin_the_cpu():
    """Out of file descriptors, the accept loop backs off, then recovers."""
    import resource

    port = free_port()
    process = subprocess.Popen(
        [sys.executable, str(SERVER_APP), str(port)],
        stdout=subprocess.DEVNULL,
        preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64)),
        start_new_session=True,
    )
    clients = []
    try:
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.1).close()
                break
            except OSError:
                time.sleep(0.05)
        clients = [socket.create_connection(("127.0.0.1", port)) for _ in range(100)]
        time.sleep(0.2)
        before = cpu_seconds(process.pid)
        time.sleep(1)
        assert cpu_seconds(process.pid) - before < 0.3
        for client in clients:
            client.close()
        time.sleep(0.3)
        assert fetch(f"http://127.0.0.1:{port}/")[0] in (200, 404)
    finally:
        for client in clients:
            client.close()
        kill_group(process)
        process.wait()


def _ask(port):
    """Opens a connection and sends a keep-alive request; returns the socket."""
    client = socket.create_connection(("127.0.0.1", port), timeout=5)
    client.sendall(b"GET /users/1 HTTP/1.1\r\nHost: t\r\n\r\n")
    return client


def test_max_connections_makes_further_clients_wait_for_a_slot():
    port = free_port()
    process = start(port, MAX_CONNECTIONS="2")
    try:
        first, second = _ask(port), _ask(port)
        assert first.recv(4096).startswith(b"HTTP/1.1 200")
        assert second.recv(4096).startswith(b"HTTP/1.1 200")
        third = _ask(port)  # waits in the backlog: the two are idle but open
        third.settimeout(0.5)
        with pytest.raises(socket.timeout):
            third.recv(4096)
        first.close()
        third.settimeout(3)
        assert third.recv(4096).startswith(b"HTTP/1.1 200")
        second.close()
        third.close()
    finally:
        kill_group(process)


def test_negative_max_connections_is_refused():
    from korvex import App

    with pytest.raises(ValueError, match="max_connections"):
        App().run(max_connections=-1)


def _pids_over_requests(port, count):
    pids = set()
    for _ in range(count):
        status, _, body = fetch(f"http://127.0.0.1:{port}/pid")
        assert status == 200
        pids.add(body)
    return pids


@pytest.mark.parametrize("workers", ["1", "2"])
def test_max_requests_replaces_workers(workers):
    port = free_port()
    process = start(port, WORKERS=workers, MAX_REQUESTS="20")
    try:
        assert len(_pids_over_requests(port, 100)) > int(workers)
    finally:
        kill_group(process)


def test_negative_max_requests_is_refused():
    from korvex import App

    with pytest.raises(ValueError, match="max_requests"):
        App().run(max_requests=-1)


def test_max_requests_never_resets_a_fresh_connection():
    port = free_port()
    process = start(port, WORKERS="1", MAX_REQUESTS="5")
    try:
        for _ in range(60):
            client = _ask(port)
            assert client.recv(4096).startswith(b"HTTP/1.1 200")
            client.close()
    finally:
        kill_group(process)


def test_sigterm_still_serves_a_request_already_on_the_way():
    port = free_port()
    process = start(port)
    try:
        client = socket.create_connection(("127.0.0.1", port), timeout=5)
        time.sleep(0.3)  # accepted by the worker, nothing sent yet
        process.send_signal(signal.SIGTERM)
        time.sleep(0.3)
        client.sendall(b"GET /users/1 HTTP/1.1\r\nHost: t\r\n\r\n")
        reply = b""
        while chunk := client.recv(4096):
            reply += chunk
        assert reply.startswith(b"HTTP/1.1 200")
        assert process.wait(timeout=10) is not None
        client.close()
    finally:
        kill_group(process)


def test_sigterm_waits_only_briefly_for_a_connection_that_sends_nothing():
    """A browser's unused preconnection delays the stop by about 1 s, not
    by the read timeout."""
    port = free_port()
    process = start(port)
    try:
        client = socket.create_connection(("127.0.0.1", port), timeout=5)
        time.sleep(0.3)  # accepted by the worker, nothing sent
        started = time.monotonic()
        process.send_signal(signal.SIGTERM)
        process.wait(timeout=10)
        assert 0.8 < time.monotonic() - started < 3
        client.close()
    finally:
        kill_group(process)


def test_root_path_prefixes_links_and_routes_the_received_path_as_is():
    port = free_port()
    process = start(port, ROOT_PATH="/api")
    try:
        base = f"http://127.0.0.1:{port}"
        assert json.loads(fetch(base + "/link")[2])["url"] == "/api/link"
        assert fetch(base + "/api/status")[2] == b"status"
        for path in ("/api/link", "/api/admin", "/api%2Fadmin"):
            assert fetch(base + path)[2] != b"admin"
    finally:
        kill_group(process)
