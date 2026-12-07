<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/3d3n-pyc/korvex/main/docs/assets/banner-dark.svg">
  <img alt="Korvex" src="https://raw.githubusercontent.com/3d3n-pyc/korvex/main/docs/assets/banner-light.svg" width="380">
</picture>

*Python web apps, at Rust speed.*

[![PyPI](https://img.shields.io/pypi/v/korvex.svg)](https://pypi.org/project/korvex/)
[![Python versions](https://img.shields.io/pypi/pyversions/korvex.svg)](https://pypi.org/project/korvex/)
[![CI](https://github.com/3d3n-pyc/korvex/actions/workflows/ci.yml/badge.svg)](https://github.com/3d3n-pyc/korvex/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/3d3n-pyc/korvex/blob/main/LICENSE)

<a href="https://www.cybedefend.com/badge"><img src="https://www.cybedefend.com/badge/ship.svg" alt="CybeDefend: SHIP" height="36"></a>

<p>
  <a href="#why-korvex">Why Korvex</a> ·
  <a href="#quickstart">Quickstart</a> ·
  <a href="#the-guide">Guide</a> ·
  <a href="#performance">Performance</a> ·
  <a href="#contributing">Contributing</a>
</p>

</div>

```sh
pip install korvex
```

```python
from korvex import App, Response

app = App()


@app.get("/double/{n:int}")
def double(n: int):
    return Response.json({"double": n * 2})


if __name__ == "__main__":
    app.run()
```

Run it with `python app.py`, then open <http://127.0.0.1:8000/double/21>.
You see:

```json
{"double": 42}
```

Requests per second on the same 4 CPU cores, each server with its best
number of workers:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/3d3n-pyc/korvex/main/docs/servers-dark.svg">
  <img alt="Requests per second on the same 4 CPU cores, with 200 and 1,000 clients: Korvex built-in server 169.5k and 166.4k, Granian with the Korvex app 132.2k and 145.8k, uvicorn with the Korvex app 122.9k and 116.0k, Robyn 94.4k and 91.8k, FastrAPI 62.6k and 72.7k." src="https://raw.githubusercontent.com/3d3n-pyc/korvex/main/docs/servers-light.svg">
</picture>

## Why Korvex

A Python web framework with a router and an HTTP server written in Rust.

- **Simple**: one function per route. Its parameters say what it reads.
- **Typed**: parameters and bodies are validated with msgspec or pydantic
  and described in OpenAPI, with Swagger UI included.
- **Fast**: among the fastest Python frameworks on one core. Its own
  server serves more than uvicorn, Granian, Robyn and FastrAPI on the
  same cores, with less memory.
- **Complete**: dependencies, WebSockets, server-side HTML templates, a
  test client, ready-made middleware, and its own server with workers and
  threads.

Korvex 1.0 is out and the API is stable. Nothing breaks without a 2.0,
and a deprecated feature warns for at least two minor versions before it
goes. Every change is in the [changelog](https://github.com/3d3n-pyc/korvex/blob/main/CHANGELOG.md).

## Quickstart

`pip install korvex` is all you need. Optional extras each add one
thing, for example `pip install "korvex[brotli]"`:

- `serve`: uvicorn, to run Korvex on Windows, where the built-in server
  doesn't run (`uvicorn main:app`), or on any ASGI setup.
- `redis`: the Redis client, for `RedisStore` (rate limiting shared by workers).
- `brotli`: Brotli compression, for `compress()` and for `korvex build`.
- `minify`: korpress, so `korvex build` minifies HTML, CSS and JavaScript.

A small typed API, with Swagger UI:

```python
import msgspec                       # or pydantic: pip install korvex msgspec

from korvex import App, HTTPException


class Task(msgspec.Struct):
    id: int
    title: str


app = App()
app.docs(title="Tasks")              # Swagger UI at /docs
TASKS = {1: Task(1, "Write the docs")}


@app.get("/tasks/{id:int}")
def get_task(id: int) -> Task:
    """Get a task"""
    if id not in TASKS:
        raise HTTPException(404, "no such task")
    return TASKS[id]


if __name__ == "__main__":
    app.run()                        # http://127.0.0.1:8000/tasks/1
```

And its test:

```python
from korvex.testing import TestClient


def test_get_task():
    with TestClient(app) as client:
        assert client.get("/tasks/1").json() == {"id": 1, "title": "Write the docs"}
        assert client.get("/tasks/2").status == 404
```

## The guide

Also on the [documentation site](https://3d3n-pyc.github.io/korvex/), with
the API reference. Using an AI coding agent? Run `korvex agents` in your
project to install a Korvex skill ([more](https://3d3n-pyc.github.io/korvex/ai/)).

- [Routes](https://3d3n-pyc.github.io/korvex/routes/): path parameters, groups, hosts, links, static files, and `korvex build` to minify and precompress them.
- [Requests and responses](https://3d3n-pyc.github.io/korvex/requests-and-responses/): what a handler gets and returns, streams, Server-Sent Events, background tasks.
- [Validation](https://3d3n-pyc.github.io/korvex/validation/): typed parameters, JSON bodies, headers, cookies, forms.
- [Dependencies](https://3d3n-pyc.github.io/korvex/dependencies/): signing in, database connections, shared checks.
- [Errors and hooks](https://3d3n-pyc.github.io/korvex/errors-and-hooks/): errors, code around every request, startup and shutdown.
- [WebSockets](https://3d3n-pyc.github.io/korvex/websockets/)
- [Templates](https://3d3n-pyc.github.io/korvex/templates/): server-rendered HTML, with escaping and hashed static URLs.
- [OpenAPI and security](https://3d3n-pyc.github.io/korvex/openapi/): statuses, tags, documented errors, Bearer and API keys.
- [Ready-made middleware](https://3d3n-pyc.github.io/korvex/middleware/): CORS, request IDs, rate limiting, compression.
- [Sessions and CSRF](https://3d3n-pyc.github.io/korvex/sessions/): signed cookie sessions, flash messages, protection against cross-site forms.
- [Testing](https://3d3n-pyc.github.io/korvex/testing/)
- [The built-in server](https://3d3n-pyc.github.io/korvex/server/) and [deployment](https://3d3n-pyc.github.io/korvex/deployment/): the `korvex` command, nginx, Caddy, Docker (with a `korvex build` step), AWS Lambda.

[`examples/`](https://github.com/3d3n-pyc/korvex/tree/main/examples/) goes from a few lines to a
[complete app](https://github.com/3d3n-pyc/korvex/tree/main/examples/taskboard/).

## Performance

The chart above, with more numbers:

- On one core with uvicorn, Korvex serves 37.0k requests/s; Falcon
  30.3k, Starlette 3.0k to 31.2k, FastAPI 1.7k to 12.9k.
- With validation, a request takes 16.6 µs in Korvex, 73.5 µs in FastAPI.
- On free-threaded Python, one worker with 2 threads serves 47% more than
  one thread, with about a quarter of the memory of 4 workers.

[Performance](https://3d3n-pyc.github.io/korvex/performance/) has every benchmark and how to run them.

## Contributing

```sh
uv sync                            # the tools, and Korvex built from source
uv run pytest
```

[CONTRIBUTING.md](https://github.com/3d3n-pyc/korvex/blob/main/CONTRIBUTING.md) has the code layout and every check CI
runs; [ROADMAP.md](https://github.com/3d3n-pyc/korvex/blob/main/ROADMAP.md) what's planned. Report a vulnerability
privately, as [SECURITY.md](https://github.com/3d3n-pyc/korvex/blob/main/SECURITY.md) explains. Everyone follows the
[code of conduct](https://github.com/3d3n-pyc/korvex/blob/main/CODE_OF_CONDUCT.md).

## License

[MIT](https://github.com/3d3n-pyc/korvex/blob/main/LICENSE)
