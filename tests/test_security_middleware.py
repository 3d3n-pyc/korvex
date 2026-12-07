"""Security regression tests from the cybedefend audit (security middleware).

Each test failed on its own assertion before its fix, and guards it now.
"""

from korvex import App, Response
from korvex.middleware import rate_limit
from korvex.testing import TestClient


def _peer_from_header(inner):
    """Stands in for the network: puts the address of the test header in
    `scope["client"]`, as the server does with the peer's (or a trusted
    proxy's X-Forwarded-For) address. Nothing else changes."""

    async def asgi(scope, receive, send):
        if scope["type"] == "http":
            peer = dict(scope["headers"]).get(b"x-test-peer")
            if peer is not None:
                scope = {**scope, "client": (peer.decode(), 4242)}
        await inner(scope, receive, send)

    return asgi


def test_security_rate_limit_holds_for_one_ipv6_client():
    app = App()
    rate_limit(app, requests=2, per=60)

    @app.post("/login")
    def login() -> Response:
        return Response.json({"ok": True})

    client = TestClient(_peer_from_header(app))
    # One home connection or one VPS gets a whole /64: every address in it is the same client.
    statuses = [client.post("/login", headers={"x-test-peer": f"2001:db8:1:1::{n:x}"}).status for n in range(1, 11)]
    allowed = statuses.count(200)
    assert allowed <= 2, f"one IPv6 /64 client got {allowed} of 10 requests through a limit of 2 per minute"
