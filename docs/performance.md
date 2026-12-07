# Performance

This page compares Korvex with other Python web frameworks and servers:
requests per second, response time and memory. Use it to see where Korvex
stands, and to repeat the measures on your own machine.

To measure the main comparison yourself (needs
[oha](https://github.com/hatoo/oha), installed with `cargo install oha`):

```sh
uv run --group bench python benches/servers.py
```

It runs each server in turn with the same app and load, and saves the
results in `benches/servers_results.json`. On the 4 CPU
cores of our test machine, the built-in server serves about 166k requests per
second, more than the other servers tested. Every number below comes from a
script in [`benches/`](https://github.com/3d3n-pyc/korvex/tree/main/benches), on one machine. Results
depend on the machine: measure your own workload.

On this page:

- [Servers](#servers): the built-in server against uvicorn, Granian, Robyn and FastrAPI
- [Under load](#under-load): frameworks on one CPU core
- [Validation](#validation) and [Dependencies](#dependencies)
- [Templates](#templates)
- [With a database](#with-a-database)
- [In depth](#in-depth): [router alone](#router-alone), [threads on free-threaded Python](#threads-on-free-threaded-python), [memory under steady load](#memory-under-steady-load)

## Servers

The same app on the same 4 CPU cores, each server with its best number of
workers. Measured with Korvex's main branch before 1.0.0 and FastrAPI 0.2.11. Every
server served a little more than in our previous run (the machine was
quieter), and Korvex gained more than the others:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="servers-dark.svg">
  <img alt="Requests per second on the same 4 CPU cores, with 200 and 1,000 clients: Korvex built-in server 169.5k and 166.4k, Granian + Korvex app 132.2k and 145.8k, uvicorn + Korvex app 122.9k and 116.0k, Robyn 94.4k and 91.8k, FastrAPI 62.6k and 72.7k." src="servers-light.svg">
</picture>

| Server | Requests/s, 200 clients | 1,000 clients | RAM |
|---|---|---|---|
| **Korvex built-in** (2 workers) | **169.5k** | **166.4k** | **111 MB** |
| Granian + Korvex app (4 workers) | 132.2k | 145.8k | 255 MB |
| uvicorn + Korvex app (4 workers) | 122.9k | 116.0k | 210 MB |
| Robyn (4 processes, 2 threads each) | 94.4k | 91.8k | 230 MB |
| FastrAPI (1 process) | 62.6k | 72.7k | 118 MB |

- Granian is a Rust ASGI server too, and comes second: the built-in
  server serves 14 to 28% more, because it skips the ASGI layer, with 56%
  less memory.
- Robyn and FastrAPI run their own version of the app on their own Rust
  server. FastrAPI runs one process (no workers option, and a second process
  can't share the port): its Rust side uses the 4 cores, but one Python
  process, under the GIL, runs every handler. Its handlers are sync: in
  0.2.11, async ones answer a 500.
- No request failed.
- Per-request Python work between the server and the handler was cut
  (handler plan checked once per route, headers no longer checked one by
  one, no lookup before each Content-Type, no ASGI scope built and read
  back). In an earlier side-by-side run (not repeated for this page), one
  worker on one core served 39.7k requests/s with code from the 1.0.0
  release candidate, 47% more than 0.14.0 (26.9k). On 4 cores the server's Rust
  threads and the kernel take a bigger share, so the gain is smaller.

Reproduce with `uv run --group bench python benches/servers.py` (needs `cargo install oha`,
takes about 5 minutes).

## Under load

The same small app (1,000 routes, one JSON endpoint) in each framework, on
uvicorn with one worker and one CPU core, flooded with requests to random
URLs by [oha](https://github.com/hatoo/oha). Measured with Korvex's main
branch before 1.0.0. The p99 latency is the time that 99% of requests
stayed under.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="load-dark.svg">
  <img alt="Requests per second on one CPU core with 200 clients: Korvex 37.0k, Falcon 30.3k, Starlette 3.0k to 31.2k, Litestar 19.0k, Sanic 16.4k, FastAPI 1.7k to 12.9k, BlackSheep 7.1k, Django 1.2k to 2.4k." src="load-light.svg">
</picture>

| Framework | Requests/s, 200 clients | p99 latency, 1,000 clients | RAM at rest, peak |
|---|---|---|---|
| **Korvex** | **37.0k** | **23 ms** | **40 MB, 51 MB** |
| Falcon | 30.3k | 32 ms | 61 MB, 64 MB |
| Starlette | 3.0k to 31.2k | 30 to 215 ms | 41 MB, 50 MB |
| Litestar | 19.0k | 69 ms | 86 MB, 93 MB |
| Sanic | 16.4k | 92 ms | 63 MB, 106 MB |
| FastAPI | 1.7k to 12.9k | 56 to 362 ms | 67 MB, 78 MB |
| BlackSheep | 7.1k | 92 ms | 52 MB, 60 MB |
| Django | 1.2k to 2.4k | 1.0 s to 1.5 s | 53 MB, 148 MB |

- Every framework uses a full CPU core, so requests per second is the work
  each gets out of that core.
- Falcon, and Starlette in its best case, serve 16 to 18% less than
  Korvex.
- Starlette, FastAPI and Django try routes one by one: the ranges go from
  the tested route declared after the 1,000 others to declared first.
  BlackSheep also tries them one by one, but sorts them deepest first, so
  the tested route always comes last.
- No request failed. Throughput holds as clients are added; latency grows
  because requests queue. After the flood, memory stays flat and speed is
  back to normal.

Robyn and FastrAPI can't run on uvicorn, so they're compared with Korvex's
built-in server above.

Reproduce with `uv run --group bench python benches/load_test.py` (needs
`cargo install oha`, takes about 11 minutes).

## Validation

One POST with a small JSON body, answered with JSON, run through the app
in-process (no server). Median time per request, Korvex's main branch after 0.14.0:

| Handler | Time |
|---|---|
| **Korvex, msgspec models in and out** | **16.6 µs** |
| Korvex, no annotations (`request.json()`, `Response.json()`) | 19.8 µs |
| Korvex, pydantic models in and out | 20.4 µs |
| FastAPI, the same pydantic models | 73.5 µs |

- With msgspec, validating is faster than not validating: it decodes and
  encodes JSON in compiled code, while `request.json()` and
  `Response.json()` use Python's `json` module. pydantic costs about the
  same as not validating.

Reproduce with `uv run --group bench pytest benches/bench_validation.py --benchmark-only`.

## Dependencies

One GET whose handler reads the user from a header and opens then closes a
session, run in-process. Median time per request, Korvex's main branch
after 0.14.0:

| Handler | Time |
|---|---|
| Korvex, the handler does it itself | 16.2 µs |
| **Korvex, two dependencies (one with `yield`) and `Header()`** | **23.7 µs** |
| FastAPI, the same dependencies, async | 93.8 µs |
| FastAPI, the same dependencies, sync | 405 µs |

- FastAPI runs sync dependencies in a thread pool: a blocking one can't
  stop the event loop, but it costs a lot. Korvex calls them on the loop,
  like sync handlers: keep blocking work out of them, or make them async.
- Dependencies are resolved when the route is registered; a handler
  without them pays nothing.

Reproduce with `uv run --group bench pytest benches/bench_dependencies.py --benchmark-only`.

## Templates

Rendering a template with autoescape on, precompiled and cached, against
Jinja2 and minijinja (a Rust engine). Median time per render, in µs, on one
machine:

| Template | Korvex | Jinja2 | minijinja |
|---|---|---|---|
| A table of 100 rows | **88.5** | 444 | 86 |
| A layout with `extends` and `include` | **9.7** | 59 | 11.7 |
| An escape-heavy form | **43** | 190 | 40 |

- Korvex is 4 to 6 times faster than Jinja2, and on par with minijinja.
- The outputs are checked equal to Jinja2's before timing.
- The time is spent in the template: the app, the server and the request
  are not part of it.

Reproduce with `uv run --group bench python benches/bench_templates.py`.

## With a database

Each request reads one row from PostgreSQL through an asyncpg pool and
answers with JSON. PostgreSQL gets 2 cores, the server 4, with 3 workers
each. Two runs:

| Server | Requests/s | p99 | Memory |
|---|---|---|---|
| Korvex, built-in server | 30,836 / 31,093 | 25.0 / 26.6 ms | 141 to 142 MiB |
| Korvex on uvicorn | 27,097 / 26,996 | 21.5 / 26.3 ms | 172 to 173 MiB |
| FastAPI on uvicorn | 16,648 / 16,541 | 38.5 / 37.9 ms | 229 MiB |

- The database slows every server, but the built-in server still leads
  uvicorn by about 14% in both runs, and uses the least memory. The p99
  of the two Korvex servers is close.
- FastAPI serves 39% less than Korvex on the same uvicorn (46% less than
  the built-in server): its own cost per request adds to the database's.

Reproduce with `uv run --group bench python benches/database.py` (needs podman or
docker for PostgreSQL, and oha).

## In depth

The router on its own, threads on free-threaded Python, and memory over time.

### Router alone

Route matching only, without any server:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="benchmark-dark.svg">
  <img alt="Time per route lookup at 10,000 routes. Without cache: Korvex 347 ns, Litestar 732 ns, Sanic 3.5 µs, Flask 3.5 µs, Django 1.3 ms, Starlette 1.5 ms. With each router's cache and repeated URLs: Korvex 67 ns, Litestar 92 ns, Sanic 211 ns." src="benchmark-light.svg">
</picture>

Median time per lookup, 10,000 routes:

| Router | First time a URL is seen | Same URL again (cached) |
|---|---|---|
| **Korvex** | **347 ns** | **67 ns** |
| Litestar | 732 ns | 92 ns |
| Sanic | 3.5 µs | 211 ns |
| Flask | 3.5 µs | (no cache) |
| Django | 1.3 ms | (no cache) |
| Starlette / FastAPI | 1.5 ms | (no cache) |

- Korvex is the fastest in both cases, and its time stays flat as routes
  are added. Django and Starlette try routes one by one, so they slow
  down linearly.
- Korvex, Litestar and Sanic cache the last 1,024 lookups. It helps most
  with static URLs; URLs with parameters (`/users/1`, `/users/2`, ...)
  differ often, so they hit it less.
- With few routes, the server and handler cost more than the router. With
  many, a router that tries routes one by one becomes the main cost (see
  Under load).

Reproduce with `uv run --group bench pytest benches/bench_router.py --benchmark-only
--benchmark-json=benches/results.json`, then `uv run --group bench python benches/plot.py`
to redraw both charts.

### Threads on free-threaded Python

Free-threaded Python (3.14t) is a build of Python without the GIL, the lock
that lets only one thread run Python code at a time.

The built-in server on the same 4 cores, app and load (200 connections) as
above, with more threads or workers. One run:

| Python, workers, threads | Requests/s | p99 | Memory |
|---|---|---|---|
| 3.14t, 1 worker, 1 thread | 108,318 | 2.0 ms | 43 MiB |
| **3.14t, 1 worker, 2 threads** | **159,433** | **1.4 ms** | **49 MiB** |
| 3.14t, 1 worker, 3 threads | 151,353 | 8.1 ms | 52 MiB |
| 3.14t, 1 worker, 4 threads | 148,058 | 7.1 ms | 53 MiB |
| 3.14t, 2 workers, 1 thread | 186,972 | 1.4 ms | 112 MiB |
| 3.14t, 4 workers, 1 thread | 178,374 | 3.5 ms | 181 MiB |
| 3.14 (GIL), 1 worker, 1 thread | 101,411 | 2.3 ms | 37 MiB |
| 3.14 (GIL), 1 worker, 2 threads | 97,094 | 1.2 ms | 38 MiB |
| 3.14 (GIL), 4 workers, 1 thread | 164,032 | 2.7 ms | 142 MiB |

- On 3.14t, 2 threads serve 47% more than one, within 15% of 2 workers
  and 11% of 4 workers, with about a quarter of the memory of 4 workers.
  A third or fourth thread gains nothing, and the p99 gets worse.
- With the GIL, threads don't help: use workers.
- Workers still serve the most; threads are for when memory counts (one
  copy of the app, caches and connection pools per process).
- `compress()` leaves brotli out on 3.14t: the `brotli` package turns the
  GIL back on for the whole process. CI checks that nothing else does.

Reproduce with `KORVEX_FT_PYTHON=/path/to/3.14t/python uv run --group bench python
benches/threads.py` (see the file for the setup).

### Memory under steady load

`benches/soak.py` runs the built-in server with 2 workers for 10 minutes of
mixed load: keep-alive and new connections, JSON POST, streams, files,
WebSocket echo, slow clients and clients that hang up mid-stream. It samples
each worker's memory every 5 seconds. It fails if a worker grows over 10%
and 4 MiB after warm-up, on any error, or if a worker restarts. A nightly CI
run uses it. Over 10 minutes (900,000 HTTP requests, 3.8 million
WebSocket messages, 870,000 streams cut off), the workers grew +0.7% and
+0.1%, at 27 MiB each. With a deliberate leak (`SOAK_LEAK=1`), they grew
+150% and the test failed.

Run it with `uv run python benches/soak.py --duration 60` (Linux, needs `oha`).
