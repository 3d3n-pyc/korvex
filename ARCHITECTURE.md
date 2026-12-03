# Architecture

A map of how Korvex works, for your first hour. For the file-by-file list,
the setup and the checks to run before a PR, read
[CONTRIBUTING.md](CONTRIBUTING.md). For the rules (no API shims before 1.0,
no performance loss), read [AGENTS.md](AGENTS.md).

## Two halves

Korvex is a Python web framework with a Rust core, joined by PyO3 and built
with maturin. The Rust side compiles to one extension module, `korvex._core`.

- **Rust core** (`src/`).
  - The router: a radix tree (`tree.rs`) and the pattern syntax (`path.rs`).
    `lib.rs` is the only file that exposes it to Python, as `_core.Router`.
  - The built-in HTTP/1.1 server (`server.rs`, plus `websocket.rs` and
    `proxy.rs`), built on tokio and hyper. It exists on Unix only.
  - Only `lib.rs`, `server.rs` and `websocket.rs` use PyO3. The other
    files are plain Rust, so `cargo test` covers them without Python.
- **Python** (`korvex/`). Everything a user touches:
  - `App` (`_app.py`): dispatch, hooks, errors, lifespan, `App.run()`.
  - Route registration (`_routing.py`) and the standalone router
    (`router.py`), which subclasses the Rust router and caches matches.
  - Validation and dependencies (`_schema.py`, `_params.py`), read from a
    handler's annotations once, when the route is registered.
  - OpenAPI (`_openapi.py`), templates (`_templates/`), the ready-made hooks
    in `korvex.middleware`, and the in-process test client (`testing.py`).

The router stores handler names, not functions. `App` keeps a dict from the
name to its route (`App._routes`), and `_dispatch` looks the handler up
there.

## Two ways to serve

An `App` is a plain ASGI app: `App.__call__(scope, receive, send)`. So there
are two ways to run it.

1. **ASGI server** (uvicorn, Granian, a serverless platform). The server
   parses HTTP and calls the app. This is the only way on Windows.
2. **Built-in server** (`korvex run main:app`, or `app.run()`). Rust parses
   HTTP and hands whole requests to Python. No ASGI scope, `receive` or
   `send` is built. Linux and macOS only.

Both end in the same code: `App._respond`. The ASGI path builds a `Request`
from the scope. The built-in path builds it with `Request._from_server`,
which sets the fields directly. The built-in path is the fast one.
`korvex.testing.TestClient` uses the ASGI path, in process, with no server.

## The life of one request, in the built-in server

```
 client
   |  TCP / Unix socket
   v
 +-------------------- Rust thread "korvex-server" --------------------+
 | accept_loop (tokio, current-thread runtime)                          |
 |   -> serve_next: one task per connection                             |
 |   -> hyper http1 parses the head (header_read_timeout)               |
 |   -> handle(): trusted-proxy resolve, read the whole body            |
 |        (size limit, timeout), build Pending                          |
 |   -> Shared::push(Event::Request)                                    |
 |        queue (Mutex<VecDeque>) + 1 byte on the wake socketpair       |
 |   -> answer.await        <-------------------------------------+     |
 +---------------------------|--------------------------------- --|-----+
                             | wake byte                           |
 +---------------------------v------ Python thread (asyncio) ------|-----+
 | loop.add_reader(server.fileno(), take_requests)                  |     |
 |   -> server.take(): drain queue, list of tuples                  |     |
 |   -> handle(...) = _serve_http, started as an eager task         |     |
 |   -> Request._from_server                                        |     |
 |   -> App._respond: before hooks -> _dispatch -> handler          |     |
 |        -> after hooks                                            |     |
 |   -> responder.respond(status, headers, body)  -------------> oneshot  |
 +-----------------------------------------------------------------------+
   Rust: build the hyper response, write it to the socket.
```

Step by step:

1. **Accept.** `Server(fd)` (in `server.rs`) takes a listening socket that
   Python opened, and starts a thread named `korvex-server`. That thread
   runs a tokio current-thread runtime in `accept_loop`. Each connection
   gets its own task (`serve_connection`).
2. **Parse and read.** hyper parses the request head. `handle()` then reads
   the whole body, within the size limit (`max_body`, or a per-route limit
   kept in a second radix tree) and the read timeout. Python never sees a
   slow or huge upload.
3. **Errors decided in Rust.** A body that is too big (413), too slow (408)
   or broken (400) still goes to Python, with an `error` status and no body.
   The app answers it, so hooks and error handlers see it.
4. **Queue and wake.** `Shared::push` adds the event to a queue and writes
   one byte to a socketpair, but only if no byte is already on its way
   (`woken`). A burst of requests costs one wake-up.
5. **Take.** The asyncio loop watches the socketpair's read end
   (`server.fileno()`). It calls `take_requests`, which calls
   `server.take()`. That empties the socket, clears `woken`, then drains the
   queue, in that order, so a wake-up is never lost. The result is a list of
   tuples: `"http"`, `"ws"`, `"ws_message"`, `"ws_closed"`, `"writable"`.
6. **Run.** For `"http"`, `take_requests` starts `_serve_http` as a task.
   On Python 3.12 and later it is an eager task (`_start_task`): a handler
   that never waits finishes without going through the loop's queue.
7. **Dispatch.** `_serve_http` builds the `Request` and awaits
   `App._respond`. `_respond` runs the `before_request` hooks, then
   `_dispatch`, then the `after_request` hooks, and turns exceptions into
   responses (`_handle_error`). `_dispatch` matches the route in the Rust
   router, then takes one of three paths: a direct call (`route.fast`, for a
   handler that reads nothing), a call with no binding, or the full plan
   (bind parameters, run dependencies, call, convert the return value).
8. **Answer.** `_serve_http` calls `responder.respond(...)`, or
   `start_stream` / `send_chunk` / `end_stream` for a streamed body. A
   `Responder` is handed to Python in the tuple; it sends the reply through
   a `oneshot` channel to the waiting `handle()`. A streamed body goes
   through a channel too, with a backlog: past 1 MiB waiting for a slow
   client, `send_chunk` returns 2 and Python waits for a `"writable"` event.
9. **Write.** `handle()` wakes, builds the hyper response, and hyper writes
   it. If Python drops the `Responder` without answering, the client gets a
   500.

The server's own doc comment in `server.rs` and
[docs/server.md](docs/server.md) say the same in fewer words.

## Process model

`korvex run` goes through `App.run()` into `_serve.run`.

- The listening socket is opened in Python (`_listen_tcp`, `_listen_unix`).
- With one worker and no `max_requests`, the current process serves
  (`serve_process`). Otherwise `supervise` runs a `_Supervisor`: it forks the
  workers with `os.fork()`, and every worker accepts on the same socket. The
  kernel spreads the connections.
- A worker that crashes is restarted after a growing delay. One that dies
  within `STARTUP_WINDOW` (5 s) of starting stops everything, because it
  would only fail again. A clean exit (`max_requests`) is replaced at once.
- Each worker runs `serve_process`: one asyncio loop, or `threads` loops,
  each in its own thread, each with its own `Server` on a `dup`ed copy of
  the socket. So each loop has its own Rust thread too.
- `app.local` (`LoopLocal`) holds one value per loop, for what the startup
  hooks open.

## Free-threaded Python (3.14t)

- With `--threads N` on 3.14t, the N loops run in parallel in one process.
  With the GIL on, they share one core, and `run()` logs a warning.
- Nothing may turn the GIL back on. CI runs the tests on 3.14t with
  `-W error::RuntimeWarning` to catch it. Optional C extensions are the
  usual cause: `docs/performance.md` notes that the `brotli` package does
  it, so `compress()` leaves brotli out on 3.14t.
- Module-level state shared by loops needs thought. Prefer `app.local` for
  anything tied to an event loop.

## Where speed lives, and what guards it

The hot path is the request path of the built-in server and the App:
`_app.py`, `_requests.py`, `_response.py`, `_serve.py`, and in Rust
`server.rs` and `tree.rs`. Examples of choices made for speed: `route.fast`,
`Request._from_server` skipping the ASGI scope, headers decoded to `str` in
Rust (`text_header_list`), one wake-up per burst, the router's match cache.
Before you add a call, a lookup or an allocation per request, measure it.

CI gates, from `.github/workflows/`:

| Workflow | What it checks |
|---|---|
| `ci.yml` | `cargo fmt`, `clippy -D warnings`, `cargo test`, ruff, pyright, pytest on 3.10 to 3.14, and on 3.14t with `-W error::RuntimeWarning`. |
| `perf.yml` | On each PR, builds the head and its base, and fails if the head is more than 10% slower. `benches/perf_check.py` times the App in process; `benches/server_check.py` floods the built-in server with `oha`. |
| `fuzz.yml`, `soak.yml` | Scheduled runs: fuzzers (`fuzz/`) and a memory and error soak test (`benches/soak.py`). |
| `docs.yml` | Builds the docs. A broken link fails. |

Other benchmarks in `benches/` are for comparison and are not gates.

## Deploy time and run time

Most of Korvex runs when the app serves. One part is meant to run once,
before deploying: `korvex build SRC --out DIR` (or `--in-place`). It lives
in `_build.py` and is wired in `_cli.py` (`_run_build`). It minifies HTML,
CSS and JS (optional `korpress`) and writes `.gz` and `.br` copies next to
each file (`.br` needs the optional `brotli`).

At run time, `App.static()` serves such a folder. `_precompressed.variant`
picks the sibling file the client prefers (`.zst`, `.br`, `.gz`) from
`Accept-Encoding`, only if it is a regular file inside the root and not
older than the original. So the server never compresses these files per
request.

The other commands are `korvex run` and `korvex agents` (installs the agent
skill).

## To change X, start in file Y

| To change | Start in |
|---|---|
| Route matching, pattern syntax, constraints | `src/tree.rs`, `src/path.rs`; Python binding in `src/lib.rs` |
| The `get`/`post` decorators, groups, hosts | `korvex/_routing.py` |
| What happens between request and handler (hooks, errors, dispatch) | `korvex/_app.py`: `_respond`, `_dispatch`, `_handle_error` |
| Parameter binding, validation, `Depends` | `korvex/_schema.py`, `korvex/_params.py` |
| `Request`, forms, uploads, WebSocket objects | `korvex/_requests.py` |
| `Response`, headers, streaming | `korvex/_response.py` |
| OpenAPI document, Swagger page | `korvex/_openapi.py` |
| HTTP parsing, limits, timeouts, keep-alive, shutdown | `src/server.rs` |
| WebSockets in the built-in server | `src/websocket.rs`, `_serve_websocket` in `korvex/_serve.py` |
| Trusted `X-Forwarded-*` headers | `src/proxy.rs` |
| Workers, threads, signals, restarts | `korvex/_serve.py`: `_Supervisor`, `serve_process`, `serve` |
| Server options | `App.run()` in `_app.py`, `Config` in `_serve.py`, the parser in `_cli.py`, and `docs/server.md` |
| CORS, rate limit, compression, sessions | `korvex/middleware/` |
| Static files: ranges, conditional requests, precompressed | `_conditional.py`, `_precompressed.py`, `App.static` |
| `korvex build` | `korvex/_build.py`, `_add_build_parser` in `_cli.py` |
| The test client | `korvex/testing.py` |

Every change needs a test, a line in `CHANGELOG.md` under `## Unreleased`,
and docs kept in step: see [AGENTS.md](AGENTS.md).
