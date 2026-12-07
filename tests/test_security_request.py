"""Security regression tests from the cybedefend audit (request path).

Each test failed on its own assertion before its fix, and guards it now.
"""

from support import make_scope, request, response_from, run_app

from korvex import App, Request, Response
from korvex._requests import WebSocketDisconnect
from korvex.testing import TestClient


def test_security_before_hook_prefix_check_cannot_be_bypassed_by_a_leading_double_slash():
    app = App()

    @app.before_request
    def admin_only(request):
        if request.path.startswith("/admin") and request.headers.get("x-admin-token") != "s3cret":
            return Response.text("forbidden", status=403)

    @app.get("/admin/users")
    def users():
        return Response.text("PRIVATE USER LIST")

    # What a server sends for `GET //admin/users HTTP/1.1` (the built-in one passes it on as is).
    status, _, body = response_from(run_app(app, make_scope("GET", "//admin/users")))
    assert b"PRIVATE USER LIST" not in body, f"the hook never saw /admin: the route answered {status}"


def test_security_invalid_json_body_is_a_400_not_a_server_error():
    app = App()

    @app.post("/echo")
    async def echo(request: Request):
        return Response.json({"got": type(await request.json()).__name__})

    headers = {"content-type": "application/json"}
    deep = request(app, "POST", "/echo", body=b"[" * 200_000, headers=headers)
    assert deep.status == 400, f"a body nested too deeply answered {deep.status}"
    big = request(app, "POST", "/echo", body=b'{"n": ' + b"9" * 5000 + b"}", headers=headers)
    assert big.status == 400, f"a 5000-digit number answered {big.status}"


def test_security_docs_page_pins_its_cdn_scripts_with_an_integrity_hash():
    app = App()
    app.docs()
    page = request(app, "GET", "/docs").text
    assert "<script src=" in page
    assert 'integrity="sha' in page, "the Swagger UI script is loaded from a CDN with no integrity hash"


def test_security_before_hook_prefix_check_cannot_be_bypassed_on_a_websocket_by_a_leading_double_slash():
    app = App()
    opened = []

    @app.before_request
    async def guard(connection):
        if connection.path.startswith("/admin"):
            return Response.json({"error": "forbidden"}, status=403)

    @app.websocket("/admin/feed")
    async def feed(ws):
        await ws.accept()
        opened.append(ws.path)
        await ws.send_text("private")
        await ws.close()

    with TestClient(app) as client:
        try:
            with client.websocket("//admin/feed") as ws:
                ws.receive()
        except WebSocketDisconnect:
            pass
    assert opened == [], "the guarded WebSocket opened through //admin/feed"
