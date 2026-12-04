# Errors and hooks

Use this when you need to answer an error your way, run code on every
request, or open and close something (a database pool) with the app. A
[hook](glossary.md#hook) is a function Korvex calls for you at a set
moment: before a request, after it, or when the app starts or stops.

The simplest case is an error. Raise `HTTPException` and the client gets
a JSON error with that status:

```python
from korvex import App, HTTPException

app = App()


@app.get("/tasks/{id}")
def task(id: int):
    raise HTTPException(404, "no such task")  # {"detail": "no such task"}, a 404
```

## Errors

- Raise it in a [handler](glossary.md#handler), a [dependency](glossary.md#dependency) or a before hook. Without a
  message, the standard one is used (`"Not Found"`). `headers=` adds
  headers: `{"WWW-Authenticate": "Bearer"}`.
- Every error Korvex answers is JSON with a `detail`: these, routing's 404
  and 405, validation's 422.
- Any other exception gives a 500, `{"detail": "Internal Server Error"}`.
  The error itself is logged to the `korvex` logger, never sent.

### Sending an exact response: `Abort`

`Abort` sends an exact response instead, past the exception handlers:

```python
from typing import Optional

from korvex import Abort, Cookie, Depends, Response


def signed_in(session: Optional[str] = Cookie(None)) -> None:
    if session is None:
        raise Abort(Response.redirect("/login"))


@app.get("/private", dependencies=[Depends(signed_in)])
def private():
    return Response.text("secret")
```

### Answering errors your way

```python
@app.exception_handler(404)  # a status
def not_found(request, exc):
    return Response.text("Nothing here", status=404)


@app.exception_handler(ValueError)  # an exception class, and its subclasses
def bad_value(request, exc: ValueError):
    return Response.json({"detail": str(exc)}, status=400)


@app.get("/boom")
def boom():
    raise ValueError("bad value")  # answered by bad_value: a 400
```

## Hooks around every request

```python
from korvex import Response


@app.before_request
def block_bots(connection):
    if "bot" in (connection.headers.get("user-agent") or ""):
        return Response.text("no bots", status=403)  # answers right away
    # returning None carries on


@app.after_request
def add_header(request, response):
    response.headers.set("X-Served-By", "korvex")  # change it, or return another
```

- A before hook runs before routing. Return a response to answer right
  away, or `None` to carry on.
- An after hook gets every response, errors included, and may change it
  or return another.
- Both can be sync or async. Ready-made ones are in
  [korvex.middleware](middleware.md).

## Startup and shutdown

```python
import asyncpg  # pip install asyncpg

DATABASE_URL = "postgresql://localhost/mydb"  # your code


@app.on_startup
async def connect():
    app.local.pool = await asyncpg.create_pool(DATABASE_URL)


@app.on_shutdown
async def disconnect():
    await app.local.pool.close()
```

- Startup hooks run before the first request; shutdown hooks run when
  the app stops.
- Keep what a startup hook opens in `app.local`, not in a module global,
  and read it from handlers and dependencies:

```python
async def db():  # a dependency, used with Depends(db)
    async with app.local.pool.acquire() as connection:
        yield connection
```

## In depth

### Errors and `Abort`

- After hooks still see the response an `Abort` sends.
- In a WebSocket's dependency, `Abort` refuses the connection (a 403).

### Order and reach of hooks

- Before hooks run before routing, so for unknown paths too (and with
  `path_params` still empty), in the order declared. They also run for
  WebSocket handshakes: they get a `Connection`, and
  `isinstance(connection, WebSocket)` tells a handshake apart.
  Answering refuses the connection.
- After hooks run in reverse order, like layers.

### Startup, shutdown and `app.local`

- If a startup hook raises, the server doesn't start. Shutdown hooks run
  last declared first.
- `app.local` keeps attributes per event loop: with the built-in server's
  threads, each [event loop](glossary.md#event-loop) gets its own pool, as asyncio needs. That is why it
  replaces module globals for what a startup hook opens.

Next: [WebSockets](websockets.md).
