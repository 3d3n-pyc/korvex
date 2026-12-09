# Glossary

Short meanings for the words the guide uses, each with where Korvex covers it.

## Annotation

The type written after a name in Python, like `: int` in `page: int`. Korvex reads it to know where a value comes from and what it must be.

In Korvex: an annotation on a handler parameter drives [validation](validation.md): `id: int` is converted, and a wrong value gets a 422. See [Validation](validation.md).

## API

Application programming interface: the requests a program accepts and the answers it gives, so that other programs can use it. A web API is made of [routes](#route).

In Korvex: an `App` with routes is your API. See [Routes](routes.md).

## ASGI

The standard way a Python web server talks to a web app: the server calls the app with a request and the app sends back a response. Because of it, one app can run on many servers.

In Korvex: an `App` is an ASGI app, so the built-in server, uvicorn, Granian or a serverless platform can run it. See [The built-in server](server.md).

## Back-pressure

Slowing a sender down when the receiver cannot keep up, so data does not pile up in memory.

In Korvex: `Response.stream()` waits once 1 MiB is waiting for a slow client. See [back-pressure](requests-and-responses.md#streams-and-files-back-pressure-caching-and-types).

## Background task

Work started during a request but run after the response is sent, such as sending an email, so the client does not wait for it.

In Korvex: `tasks.add(func, ...)`; a coroutine function is awaited and a plain function runs in a thread. See [Background tasks](requests-and-responses.md#background-tasks).

## BREACH

An attack that guesses a secret in a compressed page by watching how the size changes, when the page also holds something the attacker sent.

In Korvex: do not compress a page with a secret (a CSRF token) next to client input. See [Compression details](middleware.md#compression-details).

## Constraint

A rule on a path parameter, such as "digits only", so that a route matches only some values.

In Korvex: `{id:int}` is one, and `app.constraint(name, regex)` defines your own. See [Your own constraints](routes.md#your-own-constraints).

## Cookie

A small piece of data the server asks the browser to keep and send back with each later request. It is how a site recognises a visitor.

In Korvex: `response.set_cookie(...)` sets one and `request.cookies` reads them. See [Cookies](requests-and-responses.md#cookies).

## CORS

Cross-Origin Resource Sharing: browsers block a page on one site from calling the API of another unless that API says it may. It is a browser rule; curl and other servers are not affected.

In Korvex: `cors(app, allow_origins=[...])`. See [CORS](middleware.md#cors-corsapp-allow_origins).

## CSRF

Cross-site request forgery: a page on another site makes the visitor's browser send a request to yours, with the visitor's cookies. It matters for any app that signs users in with a cookie.

In Korvex: `csrf(app)` refuses such requests with a 403. See [CSRF](sessions.md#csrf-csrfapp).

## Dataclass

A Python class made with `@dataclass` that holds named fields. It can describe the shape of data like a [model](#model).

In Korvex: a dataclass works as a body, a return annotation or `Form()`. See [Dataclasses and TypedDict](validation.md#dataclasses-and-typeddict).

## Dependency

A function whose result a handler receives, for code that several routes share: who is signed in, a database connection.

In Korvex: `Depends(func)`. See [Dependencies](dependencies.md).

## Dependency override

A replacement for a [dependency](#dependency), used in a test so it does not call the real thing (a database, a sign-in).

In Korvex: `app.dependency_overrides[current_user] = lambda: User(id=1, name="test")`. See [Replacing a dependency](testing.md#replacing-a-dependency).

## ETag

A label (a fingerprint) the server puts on a file's content. The browser sends it back, and if the file is unchanged the server answers 304 with no body, which saves bandwidth.

In Korvex: static files get an `ETag` and a `Last-Modified` on their own. See [Static files](routes.md#static-files).

## Event loop

The loop that runs async code: it switches between tasks whenever one waits (for the network, a database). A sync handler runs on the event loop too, so blocking code in it (a slow sync database call, `time.sleep`) holds up every other request in that worker. Use async libraries, or move the blocking call to a thread with `await asyncio.to_thread(...)`.

In Korvex: the built-in server runs one loop per worker, or per thread with `--threads`. See [Threads](server.md#threads).

## Exception handler

A function that turns an error raised in your code into a response.

In Korvex: `@app.exception_handler(404)` or `@app.exception_handler(ValueError)`. See [Answering errors your way](errors-and-hooks.md#answering-errors-your-way).

## Fixture

In pytest, a function that prepares something a test needs (such as a client) and hands it to the test by name.

In Korvex: put the `TestClient` in a fixture in `conftest.py`. See [With pytest](testing.md#with-pytest).

## Free-threaded Python

A build of Python (3.14t or 3.15t) without the [GIL](#gil), so several threads run Python code at the same time.

In Korvex: the built-in server can then use several cores in one process with `--threads`. See [Threads on free-threaded Python](performance.md#threads-on-free-threaded-python).

## Generator

A function that `yield`s values one at a time instead of returning them all at once. It can be sync or async.

In Korvex: `Response.stream(chunks)` sends what a generator yields as it comes. See [Streams and files](requests-and-responses.md#streams-and-files).

## GIL

The Global Interpreter Lock of standard Python: it lets only one thread run Python code at a time, so threads take turns.

In Korvex: with the GIL, use [workers](#worker) to use several cores. See [Threads](server.md#threads).

## Graceful shutdown

Stopping a server by letting the requests in progress finish first, instead of cutting them off.

In Korvex: after SIGTERM or Ctrl+C, requests get `--graceful-timeout` seconds (30 by default). See [Options](server.md#options).

## Handler

The function that answers a request: it gets what it asks for as parameters and returns the response. It can be sync (`def`) or async (`async def`).

In Korvex: `@app.get("/users")` above a function. See [Routes](routes.md) and [Requests and responses](requests-and-responses.md#what-a-handler-gets).

## Handshake

The first request of a [WebSocket](#websocket), which asks the server to turn the connection into a WebSocket.

In Korvex: a handler can read its headers, cookies and query, and refuse it with `close()` before `accept()`. See [WebSockets](websockets.md#in-depth).

## Hook

A function Korvex calls at a set moment, so you can act on every request without editing each handler.

In Korvex: `@app.before_request`, `@app.after_request`, `@app.on_startup`, `@app.on_shutdown`. See [Errors and hooks](errors-and-hooks.md#hooks-around-every-request).

## Host

The site name in a request (`api.example.com`), sent in the `Host` header. One app can answer differently for each host.

In Korvex: `app.host("api.example.com")` makes a group of routes for one host. See [Hosts](routes.md#hosts).

## HTTP server

The program that listens on a port, reads requests from clients and sends the responses back.

In Korvex: Korvex has its own, written in Rust. See [The built-in server](server.md).

## JSON

A text format for data (`{"id": 1, "tags": ["a"]}`) that nearly every language reads. Most web APIs speak it.

In Korvex: `Response.json(...)` sends it, and a returned [model](#model) is sent as JSON. See [Responses](requests-and-responses.md#responses).

## Lifespan

The life of the app from start to stop. Things you open once, like a database pool, are created at its start and closed at its end, not per request.

In Korvex: `@app.on_startup` and `@app.on_shutdown`; the state they keep goes in `app.local`. See [Startup and shutdown](errors-and-hooks.md#startup-and-shutdown).

## Middleware

Code that sits between the server and your handlers and sees every request and response: logging, compression, rate limiting.

In Korvex: ready-made ones are functions like `cors(app, ...)` that register a hook on the app. See [Ready-made middleware](middleware.md).

## Minify

Making HTML, CSS or JavaScript smaller without changing what it does, by removing spaces, comments and the like. Smaller files download faster.

In Korvex: `korvex build` does it with korpress (`pip install "korvex[minify]"`). See [Precompressed files](routes.md#precompressed-files).

## Model

A class that describes the shape of some data (`name: str`, `age: int`). Korvex uses one to check an incoming body and to describe the API. It can be a msgspec struct, a pydantic model, a dataclass or a `TypedDict`. To choose: msgspec is the fastest, pydantic is the most common. Install one (`pip install msgspec` or `pip install pydantic`). Korvex needs neither, unless you validate bodies (a dataclass or `TypedDict` is checked by whichever is installed).

In Korvex: a `msgspec.Struct` or a pydantic `BaseModel` as a parameter or a return annotation. See [Validation](validation.md).

## OpenAPI

A standard JSON description of an API: its routes, parameters and answers. Tools use it to make documentation and clients.

In Korvex: `app.docs(...)` builds it from your routes at `/openapi.json`. See [OpenAPI and security](openapi.md).

## Origin

The site a request comes from: scheme, host and port, like `https://example.com`. Browsers send it in the `Origin` header.

In Korvex: [CORS](#cors) lists the allowed ones, and a WebSocket hook can check it. See [CORS](middleware.md#cors-corsapp-allow_origins) and [WebSockets](websockets.md#in-depth).

## p99 latency

The time that 99% of requests stayed under. It shows the slow cases that an average hides.

In Korvex: the benchmarks report it next to [requests per second](#requests-per-second). See [Performance](performance.md#under-load).

## Path parameter

A changing part of the URL that the handler receives, like the `7` in `/users/7`.

In Korvex: `"/users/{id:int}"`, then `def get_user(id: int)`. See [Path parameters](routes.md#path-parameters).

## Precompressed file

A copy of a file compressed ahead of time (`app.css.gz`, `app.css.br`), kept next to the original. The server sends it as it is, so no compression runs per request, and it can use the highest level.

In Korvex: `korvex build` writes `.gz` and `.br` files, and `app.static(..., precompressed=True)` serves them. See [Precompressed files](routes.md#precompressed-files).

## Preflight request

A check a browser sends before a cross-site request that could change something: an `OPTIONS` request that asks if it is allowed.

In Korvex: `cors()` answers it before routing. See [CORS preflight](middleware.md#cors-preflight).

## Query string

What follows the `?` in a URL, like `?page=2&tag=a`. It carries optional settings of the request.

In Korvex: a parameter of a simple type (`page: int = 1`) comes from it, and `request.query` reads it. See [Where a parameter comes from](validation.md#where-a-parameter-comes-from).

## Range request

A request for only part of a file (`Range: bytes=0-999`). It allows resumable downloads and seeking in a video.

In Korvex: static files and `Response.file(path, request=request)` answer it with a 206. See [Static files](routes.md#static-files).

## Rate limit

A cap on how many requests a client can make in a period. Beyond it the server answers 429.

In Korvex: `rate_limit(app, requests=100, per=60)`. See [Rate limiting](middleware.md#rate-limiting-rate_limitapp-requests100-per60).

## Regex

A regular expression: a short pattern that describes which strings match, like `[a-z0-9]+`.

In Korvex: a [constraint](#constraint) is a regex, matched in Rust in linear time. See [Regex limits](routes.md#regex-limits).

## Request body

The data a client sends after the headers, usually with `POST`, `PUT` or `PATCH`: JSON, a form or a file. It is read from the connection, so a very large one is limited.

In Korvex: a model parameter reads the JSON body, and `await request.body()`, `.json()` and `.form()` read it by hand. See [The request](requests-and-responses.md#the-request).

## Requests per second

How many requests a server answers each second. A higher number means more load handled.

In Korvex: the benchmarks report it. See [Performance](performance.md#under-load).

## Reverse proxy

A server (nginx, Caddy, Traefik) in front of your app. It takes the traffic from the internet, handles HTTPS, and forwards requests to the app.

In Korvex: run the built-in server behind one, and tell it which proxies to trust with `--forwarded-allow-ips`. See [Deployment](deployment.md#1-built-in-server-behind-a-reverse-proxy).

## root_path

The URL prefix an app is served under, like `/api`, when a proxy strips it before forwarding or when an app is mounted. The app needs it to build correct links.

In Korvex: `--root-path` on the server, `request.root_path` in a handler, and `app.mount(prefix, other_app)`. See [Options](server.md#options) and [Mounting another app](routes.md#mounting-another-app).

## Route

A rule that links a method (`GET`, `POST`...) and a URL path to a handler. Korvex picks the route that matches each request.

In Korvex: `@app.get`, `@app.post` and the like. See [Routes](routes.md).

## Router

The part that decides which [handler](#handler) answers a request, from its path and method.

In Korvex: `App` has one inside, and `korvex.router` offers it alone, in Rust. See [The standalone router](router.md).

## Server-Sent Events

A stream of events from the server to the browser over one HTTP response, one way only. Simpler than a WebSocket when the client only listens.

In Korvex: `Response.sse(events())`, with a generator that yields `ServerSentEvent`s. See [Server-Sent Events](requests-and-responses.md#server-sent-events).

## Session

Data kept for one visitor between requests, such as who is signed in. The browser holds a cookie that links its requests together.

In Korvex: `sessions(app, secret_key=...)` stores it in a signed cookie, and `current_session()` reads it. See [What a session is](sessions.md#what-a-session-is).

## Session fixation

An attack where someone sets a visitor's session before sign-in, then uses it after the visitor signs in.

In Korvex: call `session.clear()` when a user signs in. See [Sessions and CSRF](sessions.md).

## Signed cookie

A [cookie](#cookie) with a signature made from a secret key. The browser can read it but a changed one is refused.

In Korvex: a session is kept in one, so put no secret in it. See [What a session is](sessions.md#what-a-session-is).

## SIGTERM

The signal that asks a program to stop. systemd, Docker and Kubernetes send it before they kill a process.

In Korvex: requests in progress get up to `--graceful-timeout` to finish. See [Deployment](deployment.md#1-built-in-server-behind-a-reverse-proxy).

## Status code

The number at the start of a response that says how it went: 200 worked, 404 not found, 422 invalid input, 500 server error.

In Korvex: `Response(..., status=201)`, or raise an error with a status. See [Responses](requests-and-responses.md#responses) and [Errors](errors-and-hooks.md#errors).

## Swagger UI

A web page that shows an [OpenAPI](#openapi) description and lets you try each route from the browser.

In Korvex: `app.docs()` serves it at `/docs`, with an "Authorize" button. See [Signing in from Swagger UI](openapi.md#signing-in-from-swagger-ui).

## Teardown

The cleanup that runs after use: closing a connection, releasing a resource.

In Korvex: a dependency that `yield`s is torn down after the handler. See [Setup and teardown](dependencies.md#setup-and-teardown).

## Template

An HTML file with holes in it (`{{ post.title }}`) that is filled in with your data for each response.

In Korvex: see [Templates](templates.md).

## Template engine

The code that fills a [template](#template) in.

In Korvex: Korvex has its own, with no extra package. See [Templates](templates.md).

## Test client

A tool that sends requests to your app inside a test, without starting a server.

In Korvex: `korvex.testing.TestClient`. See [Testing](testing.md).

## TypedDict

A Python `dict` type with named keys and typed values. It can describe the shape of data like a [model](#model).

In Korvex: it works like a struct for bodies and `Form()`. See [Dataclasses and TypedDict](validation.md#dataclasses-and-typeddict).

## Unix socket

A file that two programs on the same machine use to talk, instead of a network port. Used for a [reverse proxy](#reverse-proxy) on the same machine.

In Korvex: `--uds PATH`. See [Options](server.md#options) and [Deployment](deployment.md#1-built-in-server-behind-a-reverse-proxy).

## Validation

Checking that incoming data is what you expect (a number where a number is due, a required field present) before your code runs. Without it, every handler must check by hand.

In Korvex: type annotations do it, and a wrong value gets a 422 error with no code of yours. See [Validation](validation.md) and its [Errors](validation.md#errors).

## WebSocket

A connection that stays open so the client and the server can send messages to each other at any time, like a chat.

In Korvex: `@app.websocket("/chat")` and a `WebSocket` parameter. See [WebSockets](websockets.md).

## Worker

A process that runs your app and answers requests. Several workers share one port, so the app uses several CPU cores, and one that crashes is restarted.

In Korvex: `korvex run main:app --workers 3` or `app.run(workers=3)`. See [Options](server.md#options).
