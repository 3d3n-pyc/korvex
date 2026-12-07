"""The README's hello world and Quickstart run and give what it promises."""

import re
from pathlib import Path

from korvex.testing import TestClient

README = Path(__file__).parent.parent / "README.md"
BLOCK = re.compile(r"^```python\n(.*?)^```", re.S | re.M)


def blocks() -> list[str]:
    """Return the README's Python blocks, in order."""
    return BLOCK.findall(README.read_text(encoding="utf-8"))


def run(code: str, namespace: dict | None = None) -> dict:
    """Run a block as a module (not as __main__) and return its names."""
    namespace = {"__name__": "readme"} if namespace is None else namespace
    exec(compile(code, "README.md", "exec"), namespace)
    return namespace


def test_hello_world():
    """The hello world answers the JSON the README shows."""
    app = run(blocks()[0])["app"]
    with TestClient(app) as client:
        assert client.get("/double/21").json() == {"double": 42}


def test_quickstart_and_its_test():
    """The Quickstart app and its own test pass."""
    namespace = run(blocks()[1])
    run(blocks()[2], namespace)
    namespace["test_get_task"]()
