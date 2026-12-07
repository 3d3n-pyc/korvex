"""Security regression tests from the cybedefend audit (taskboard example).

Each test failed on its own assertion before its fix, and guards it now.
"""

import sys
from pathlib import Path

import pytest

from korvex import WebSocketDisconnect
from korvex.testing import TestClient

TASKBOARD = Path(__file__).parent.parent / "examples" / "taskboard"
PASSWORD = "s3cret"
OTHER_SITE = {"Origin": "https://evil.example", "Sec-Fetch-Site": "same-site"}


@pytest.fixture
def taskboard(monkeypatch, tmp_path):
    """The taskboard example's own app factory and settings, with a fresh database."""
    monkeypatch.syspath_prepend(str(TASKBOARD))
    from taskboard.app import create_app
    from taskboard.config import Settings

    class Board:
        data_dir = str(tmp_path)
        create = staticmethod(create_app)
        settings = staticmethod(Settings)
        from_env = staticmethod(Settings.from_env)

    yield Board
    for name in [name for name in sys.modules if name == "taskboard" or name.startswith("taskboard.")]:
        del sys.modules[name]


@pytest.fixture
def client(taskboard):
    """The app as the operator configured it, signed in as its only user."""
    with TestClient(taskboard.create(taskboard.settings(data_dir=taskboard.data_dir, admin_password=PASSWORD))) as c:
        assert c.post("/login", form={"password": PASSWORD}).status == 303
        yield c


@pytest.fixture
def inbox(client):
    return client.get("/api/lists").json()[0]


def test_security_default_admin_password_does_not_sign_in(taskboard):
    """An instance whose operator set no password must not accept the one printed in the README."""
    settings = taskboard.from_env({"TASKBOARD_DATA_DIR": taskboard.data_dir})
    try:
        with TestClient(taskboard.create(settings)) as client:
            client.post("/login", form={"password": "korvex"})
            assert client.get("/api/me").json() == {"user": None}, "signed in with the default password"
    except (SystemExit, ValueError, RuntimeError):
        return  # refusing to start without a password is a fix too


def test_security_sign_in_attempts_are_limited(taskboard):
    """After a hundred wrong passwords in a row, the right one is no longer accepted straight away."""
    with TestClient(taskboard.create(taskboard.settings(data_dir=taskboard.data_dir, admin_password=PASSWORD))) as c:
        for guess in range(100):
            c.post("/login", form={"password": f"guess-{guess}"})
        c.post("/login", form={"password": PASSWORD})
        assert c.get("/api/me").json() == {"user": None}, "100 failed attempts did not slow the next one down"


def test_security_live_page_stops_receiving_after_sign_out(client, inbox):
    """A page whose session was ended with POST /logout gets no more of the board's changes."""
    with client.websocket("/live") as page:
        assert page.receive_json() == {"event": "presence", "open": 1}
        assert client.post("/logout").status == 303
        assert client.post("/login", form={"password": PASSWORD}).status == 303  # a new session, to make a change
        client.post("/api/tasks", json={"list_id": inbox["id"], "title": "Private after sign-out"})
        try:
            event = page.receive_json(timeout=1)
        except (TimeoutError, WebSocketDisconnect):
            return
        pytest.fail(f"the signed-out page still received {event['event']}")


def test_security_changes_from_another_origin_are_refused(client, inbox):
    """A state-changing request a browser marks as coming from another origin, even a same-site one
    that carries the session cookie, deletes nothing."""
    task = client.post("/api/tasks", json={"list_id": inbox["id"], "title": "Finished work"}).json()
    client.patch(f"/api/tasks/{task['id']}", json={"done": True})
    client.post(f"/api/lists/{inbox['id']}/clear-done", headers=OTHER_SITE)
    assert client.get(f"/api/tasks/{task['id']}").status == 200, "a request from another origin deleted a task"


def test_security_live_socket_refuses_another_origin(client):
    """The live socket does not open for a page of another origin, even a same-site one."""
    try:
        with client.websocket("/live", headers=OTHER_SITE) as page:
            event = page.receive_json(timeout=1)
    except WebSocketDisconnect:
        return
    pytest.fail(f"a page of another origin received {event['event']}")
