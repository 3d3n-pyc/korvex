"""Tests for `Headers` and `Response`."""

import pytest

from korvex import Headers, Response


def test_headers_get_is_case_insensitive():
    headers = Headers([("Content-Type", "text/plain")])

    assert headers.get("content-type") == "text/plain"
    assert headers.get("CONTENT-TYPE") == "text/plain"


def test_headers_get_returns_default_when_missing():
    headers = Headers()

    assert headers.get("x-missing") is None
    assert headers.get("x-missing", "fallback") == "fallback"


def test_headers_set_replaces_all_existing_values():
    headers = Headers([("X-Tag", "a"), ("X-Tag", "b")])
    headers.set("X-Tag", "c")

    assert headers.get_all("X-Tag") == ["c"]


def test_headers_add_preserves_repeated_values():
    headers = Headers()
    headers.add("Set-Cookie", "a=1")
    headers.add("Set-Cookie", "b=2")

    assert headers.get_all("Set-Cookie") == ["a=1", "b=2"]
    assert headers.get("Set-Cookie") == "a=1"


def test_headers_dunder_item_access():
    headers = Headers()
    headers["X-Custom"] = "value"

    assert headers["x-custom"] == "value"
    assert "X-CUSTOM" in headers
    assert "X-Other" not in headers
    with pytest.raises(KeyError):
        headers["X-Other"]


def test_headers_len_and_iteration():
    headers = Headers([("A", "1"), ("B", "2")])

    assert len(headers) == 2
    assert list(headers) == [("A", "1"), ("B", "2")]


def test_response_defaults_to_200_and_empty_body():
    response = Response()

    assert response.status == 200
    assert response.body == b""
    assert len(response.headers) == 0


def test_response_encodes_str_body_to_bytes():
    response = Response("hello")

    assert response.body == b"hello"


def test_response_accepts_bytes_body_unchanged():
    response = Response(b"\x00\x01")

    assert response.body == b"\x00\x01"


def test_response_text_sets_default_content_type():
    response = Response.text("hi", status=201)

    assert response.status == 201
    assert response.body == b"hi"
    assert response.headers["Content-Type"] == "text/plain; charset=utf-8"


def test_response_text_respects_explicit_content_type():
    response = Response.text("<p>hi</p>", headers=[("Content-Type", "text/html")])

    assert response.headers["Content-Type"] == "text/html"


def test_response_json_serializes_and_sets_content_type():
    response = Response.json({"id": 42})

    assert response.body == b'{"id": 42}'
    assert response.headers["Content-Type"] == "application/json"


def test_response_redirect_sets_location_and_default_status():
    response = Response.redirect("/login")

    assert response.status == 302
    assert response.headers["Location"] == "/login"
    assert response.body == b""


def test_response_redirect_accepts_custom_status():
    response = Response.redirect("/new-path", status=301)

    assert response.status == 301


def test_response_repr_is_informative():
    response = Response.text("hi", status=404)

    assert "404" in repr(response)
    assert "hi" in repr(response) or "b'hi'" in repr(response)


def test_headers_equality_compares_by_content():
    assert Headers([("A", "1")]) == Headers([("A", "1")])
    assert Headers([("A", "1")]) != Headers([("A", "2")])
    assert Headers() != "not a Headers instance"


def test_response_equality_compares_status_headers_and_body():
    a = Response.json({"id": 1})
    b = Response.json({"id": 1})
    c = Response.json({"id": 2})

    assert a == b
    assert a != c
    assert a != "not a Response instance"


def test_download_names_keep_the_header_well_formed(tmp_path):
    path = tmp_path / "report.txt"
    path.write_text("x")

    def disposition(filename):
        return Response.file(path, filename=filename).headers["Content-Disposition"]

    assert disposition("report.txt") == 'attachment; filename="report.txt"'
    assert disposition('a"b\\c\r\nX-Evil: 1\t.txt') == 'attachment; filename="abcX-Evil: 1.txt"'
    assert disposition("été\r\n.txt") == "attachment; filename*=UTF-8''%C3%A9t%C3%A9%0D%0A.txt"


def test_headers_take_a_dict_or_pairs():
    from korvex import HTTPException

    assert list(Response.json({}, headers={"X-Total": "3"}).headers) == [
        ("X-Total", "3"),
        ("Content-Type", "application/json"),
    ]
    pairs = Response(headers=[("Set-Cookie", "a=1"), ("Set-Cookie", "b=2")]).headers
    assert pairs.get_all("set-cookie") == ["a=1", "b=2"]  # pairs can repeat a name
    assert HTTPException(401, headers={"WWW-Authenticate": "Bearer"}).headers == [("WWW-Authenticate", "Bearer")]
    with pytest.raises(TypeError, match="a dict or \\(name, value\\) pairs"):
        Response(headers=["X-Total: 3"])


def test_websocket_accept_takes_a_dict_of_headers():
    from korvex import App, WebSocket
    from korvex.testing import TestClient

    app = App()

    @app.websocket("/ws")
    async def ws(ws: WebSocket):
        await ws.accept(headers={"X-Room": "lobby"})

    with TestClient(app) as client, client.websocket("/ws") as connection:
        assert connection.headers["x-room"] == "lobby"


_JSON_CORPUS = [
    {"a": [1, 2.5, {"b": None, "c": True}], "é": 'ü€\n"', "": {}},
    [],
    {},
    [[], {}, [[]]],
    "héllo",
    "",
    0,
    -3,
    1.5,
    True,
    False,
    None,
    10**40,
    [float("nan"), float("inf"), float("-inf")],
    {"1": 1, 2: "two", None: 0},
]


@pytest.mark.parametrize("data", _JSON_CORPUS)
def test_response_json_matches_json_dumps(data):
    import json

    response = Response.json(data)
    assert response.body == json.dumps(data).encode()
    assert response.status == 200
    assert response.headers.get_all("Content-Type") == ["application/json"]


def test_response_json_circular_reference_raises_value_error():
    data = []
    data.append(data)
    with pytest.raises(ValueError, match="Circular reference"):
        Response.json(data)
    assert Response.json([1]).body == b"[1]"


def test_response_json_unserialisable_raises_type_error():
    with pytest.raises(TypeError, match="not JSON serializable"):
        Response.json({"a": object()})


def test_response_json_subclass_goes_through_init():
    class Mine(Response):
        __slots__ = ("seen",)

        def __init__(self, body=b"", *, status=200, headers=()):
            super().__init__(body, status=status, headers=headers)
            self.seen = True

    response = Mine.json({"a": 1}, status=201)
    assert isinstance(response, Mine) and response.seen
    assert (response.status, response.body) == (201, b'{"a": 1}')
    assert response.headers.get_all("Content-Type") == ["application/json"]


def test_response_json_custom_headers_keep_their_content_type():
    response = Response.json({}, headers=[("Content-Type", "application/x+json"), ("X-A", "1")])
    assert response.headers.get_all("Content-Type") == ["application/x+json"]


def test_response_json_honours_a_patched_encoder_default(monkeypatch):
    """Apps that patch JSONEncoder.default (to serialize dates, say) keep their patch."""
    import datetime
    import json

    original = json.JSONEncoder.default

    def default(self, o):
        return o.isoformat() if isinstance(o, datetime.date) else original(self, o)

    monkeypatch.setattr(json.JSONEncoder, "default", default)
    assert Response.json({"d": datetime.date(2026, 1, 2)}).body == b'{"d": "2026-01-02"}'


def test_response_json_honours_a_patched_dumps(monkeypatch):
    """Apps that replace json.dumps keep their replacement."""
    import json

    monkeypatch.setattr(json, "dumps", lambda data: '"patched"')
    assert Response.json({"a": 1}).body == b'"patched"'
