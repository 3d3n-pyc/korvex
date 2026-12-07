# Deploying a Korvex app

This page shows how to put a Korvex app on a real server or a hosting
platform. An `App` runs on Korvex's built-in server (Linux and macOS) or on
any [ASGI](glossary.md#asgi) server, including serverless platforms.

The simplest way to run it, on your own machine or server:

```sh
pip install --pre korvex
korvex run main:app --workers 3
```

This starts the built-in server on the `app` in your `main.py`, with 3
worker processes. For real traffic, put a reverse proxy in front, as in the
sections below.

On this page:

- [Production checklist](#production-checklist)
- [1. Built-in server behind a reverse proxy](#1-built-in-server-behind-a-reverse-proxy)
- [2. uvicorn behind a reverse proxy](#2-uvicorn-behind-a-reverse-proxy)
- [3. Docker](#3-docker)
- [4. AWS Lambda](#4-aws-lambda)
- [5. Vercel](#5-vercel)
- [Running in production](#running-in-production): logging, blocking code, health route
- [In depth](#in-depth): default limits, keep-alive timeouts, Kubernetes, file descriptors

The files are in
[`examples/deploy/`](https://github.com/3d3n-pyc/korvex/tree/main/examples/deploy), around a small
[`main.py`](https://github.com/3d3n-pyc/korvex/blob/main/examples/deploy/main.py).

| Setup | When | Checked |
|---|---|---|
| [Built-in server behind a reverse proxy](#1-built-in-server-behind-a-reverse-proxy) | Your own server or VM, Linux or macOS | Yes, behind Caddy and nginx over a Unix socket, in containers, WebSockets included |
| [uvicorn behind a reverse proxy](#2-uvicorn-behind-a-reverse-proxy) | The same, or Windows | Yes, behind Caddy and nginx, in containers |
| [Docker](#3-docker) | Fly.io, Railway, Render, Cloud Run, Kubernetes... | Yes, image built and run, stops cleanly on SIGTERM |
| [AWS Lambda](#4-aws-lambda) | Serverless on AWS | Locally: handler called with an API Gateway event, not on AWS |
| [Vercel](#5-vercel) | Serverless on Vercel | Yes, deployed and tested |

With your own server, put a [reverse proxy](glossary.md#reverse-proxy) in
front: it handles HTTPS, HTTP/2 and HTTP/3, then forwards each request to
Korvex in HTTP/1.1.

If the proxy serves the app under a path prefix (`example.com/api/`), give
Korvex that prefix so links come out right: `--root-path /api` for uvicorn
or the built-in server (`app.run(root_path="/api")`). See the
[server guide](server.md).

## Production checklist

Before you open the app to real traffic:

- Run it behind a [reverse proxy](glossary.md#reverse-proxy) that serves
  HTTPS, and tell Korvex which proxies to trust with
  `--forwarded-allow-ips`: [section 1](#1-built-in-server-behind-a-reverse-proxy).
- Set `--workers` to about 3 per 4 CPU cores (the default is 1):
  [section 1](#1-built-in-server-behind-a-reverse-proxy).
- Read secrets, such as the sessions `secret_key`, from the environment,
  never from the code: [Sessions](sessions.md).
- Keep the sessions cookie `secure=True` (the default): it is sent over
  HTTPS only, so a plain `http://` setup needs the proxy's HTTPS first:
  [Sessions](sessions.md#what-a-session-is).
- Call `csrf(app)` if the app has HTML forms that use cookies:
  [CSRF](sessions.md#csrf-csrfapp).
- Call `security_headers(app)`:
  [Security headers](middleware.md#security-headers-security_headersapp).
- Configure logging, and turn on `--access-log` if you want one line per
  request: [Logging](#logging).
- Add a health route for the proxy or orchestrator:
  [A health route](#a-health-route).
- On Kubernetes, add a `preStop` sleep and a long enough grace period:
  [Kubernetes and containers](#kubernetes-and-containers).
- Keep blocking code out of plain `def` handlers, which run on the event
  loop: [Blocking code](#blocking-code).
- Make the proxy's idle timeout shorter than Korvex's:
  [Keep-alive timeouts](#keep-alive-timeouts).
- Review the [default limits](#default-limits) (body size, timeouts,
  connections) and raise or lower them for your app.
- Raise the file descriptor limit if you expect many clients:
  [File descriptors](#file-descriptors).
- Minify and precompress static files at build time with `korvex build`:
  [Docker](#3-docker).

## 1. Built-in server behind a reverse proxy

The fastest setup (see the server comparison in the README). With the
proxy on the same machine, use a Unix socket (a file that two programs on
the same machine talk through, instead of a network port):

```sh
pip install --pre korvex
korvex run main:app --workers 3 --uds /run/korvex/korvex.sock
```

- `--workers`: about 3 per 4 CPU cores. Each [worker](glossary.md#worker) is a
  separate process, restarted if it crashes.
- `--uds`: only processes on the machine can reach the app. The socket
  file has mode `660`, so only its owner and group can connect: run the
  proxy as the socket's owner, or add its user to the socket's group. To let
  any user connect instead, pass `--uds-mode 666`, and restrict access with
  the permissions of the directory (`/run/korvex` here). Keep the path
  short: macOS allows 104 characters.
- Requests through the socket are trusted: `request.client` and
  `request.scheme` come from the proxy's `X-Forwarded-For` and
  `X-Forwarded-Proto`. `Host` is the one nginx sets
  (`proxy_set_header Host $host`) or Caddy passes on. Use
  `--forwarded-host` (read `X-Forwarded-Host`) only if your proxy sets that
  header; this nginx configuration doesn't, so it would pass a client's on.
- WebSockets get a ping every 20 seconds (`--ws-ping-interval`), which
  also keeps them open through nginx's 60-second `proxy_read_timeout`. A
  client that stops answering is closed.
- On SIGTERM (the stop signal that systemd, Docker and Kubernetes send), requests in progress get up
  to 30 seconds to finish (`--graceful-timeout`).
- To listen on TCP instead, use `--host 127.0.0.1 --port 8000` with the
  proxy configurations of section 2.

With [Caddy](https://github.com/3d3n-pyc/korvex/blob/main/examples/deploy/Caddyfile-unix):

```
example.com {
	reverse_proxy unix//run/korvex/korvex.sock
}
```

With [nginx](https://github.com/3d3n-pyc/korvex/blob/main/examples/deploy/nginx-unix.conf):

```nginx
# Passes WebSocket upgrades on, and keeps plain requests as they were.
map $http_upgrade $connection_upgrade {
    default upgrade;
    ''      close;
}

upstream korvex {
    server unix:/run/korvex/korvex.sock;
}

server {
    listen 80;
    server_name example.com;

    location / {
        proxy_pass http://korvex;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection $connection_upgrade;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

Caddy passes WebSockets on by itself. nginx needs the `map` and the
`Upgrade` / `Connection` headers above, or WebSocket connections reach the
app as plain requests and fail.

Keep `korvex run` running with systemd, or use Docker (section 3).

## 2. uvicorn behind a reverse proxy

For Windows, where the built-in server isn't available, or to keep an
ASGI server:

```sh
pip install --pre "korvex[serve]"
uvicorn main:app --host 127.0.0.1 --port 8000 --workers 4 \
    --proxy-headers --forwarded-allow-ips 127.0.0.1
```

- `--workers`: one per CPU core. Each worker is a separate process.
- `--proxy-headers` with `--forwarded-allow-ips`: uvicorn trusts the
  proxy's `X-Forwarded-*` headers, so `request.client`, `request.scheme`
  and its logs show the client's.
- Listen on `127.0.0.1`, not `0.0.0.0`, so only the proxy can reach the app.

With [Caddy](https://github.com/3d3n-pyc/korvex/blob/main/examples/deploy/Caddyfile), which gets and renews the
HTTPS certificate itself:

```
example.com {
	reverse_proxy 127.0.0.1:8000
}
```

With [nginx](https://github.com/3d3n-pyc/korvex/blob/main/examples/deploy/nginx.conf), use the
configuration of section 1 without the `upstream` block, and point
`proxy_pass` at the TCP address:

```nginx
        proxy_pass http://127.0.0.1:8000;
```

Add a certificate, for example with certbot, to serve HTTPS.

## 3. Docker

```dockerfile
FROM python:3.14-slim
WORKDIR /app

# Korvex ships prebuilt wheels: no Rust toolchain needed.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY main.py .

# Run as an unprivileged user, not root.
RUN useradd --no-create-home --shell /usr/sbin/nologin app
USER app

EXPOSE 8000
CMD ["korvex", "run", "main:app", "--host", "0.0.0.0", "--port", "8000"]
```

`requirements.txt` contains `korvex`. Wheels exist for Linux x86_64 and
ARM64, so the image builds on both.

To minify and precompress your static files, add a build step. It runs once,
when the image is built, so the server does no compression work per request:

```dockerfile
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt "korvex[minify,brotli]"

COPY main.py .
COPY static static
RUN korvex build static --in-place
```

In `main.py`, serve them with `app.static("/static", "static",
precompressed=True)`. Run the build before the server starts: hashed
`static_url()` links are computed from the files the server sees. In CI,
the same line works as a step before you package the app. See
[Precompressed files](routes.md#precompressed-files).

- Set `--workers` to about 3/4 of the container's CPUs (the default, 1, fits
  a single CPU).
- `docker stop` sends SIGTERM: requests in progress finish, then the
  container exits (in 0.1 s when idle, in our test).

Hosting platforms (Fly.io, Railway, Render, Cloud Run...) put their own
proxy in front, handle HTTPS and add containers when traffic grows. On
your own server, put Caddy or nginx in front as in section 1.

## 4. AWS Lambda

[Mangum](https://pypi.org/project/mangum/) turns Lambda events into ASGI
calls. [`lambda_handler.py`](https://github.com/3d3n-pyc/korvex/blob/main/examples/deploy/lambda_handler.py):

```python
from mangum import Mangum

from main import app

handler = Mangum(app)
```

Package `korvex` and `mangum` with your code, set the Lambda handler to
`lambda_handler.handler`, and put an API Gateway (HTTP API) or a function
URL in front.

**Startup hooks run on every request here.** Mangum replays the startup
and shutdown events around each Lambda call, so `@app.on_startup` and
`@app.on_shutdown` run every time. Don't open expensive resources there
(a database pool): create them once at module level or on first use, so a
warm Lambda instance reuses them.

## 5. Vercel

Vercel finds the app itself: put it in `main.py` (or `app.py`) as a
top-level `app` variable and list `korvex` in `requirements.txt`, as
`examples/deploy/main.py` does. Then deploy:

```sh
npx vercel deploy --prod
```

If Vercel doesn't find the app, point to it in `pyproject.toml`:

```toml
[tool.vercel]
entrypoint = "main:app"
```

Vercel runs the app as ASGI in its own runtime, so the server options
above don't apply. Checked on a real deployment:

- Typed path parameters, cookies, forms (urlencoded and multipart, with
  a file), streaming, `HTTPException`, 404, 405 and `HEAD` behave as they
  do locally.
- **Startup hooks run once per instance**, not on every request (unlike
  Lambda with Mangum): 20 requests in a row saw one startup. Opening a
  database pool in `@app.on_startup` is fine here.
- Each new instance starts with an empty lookup cache.

## Running in production

Things that work in a quick test but break under real traffic. Keep-alive
timeouts, Kubernetes and file descriptors are in [In depth](#in-depth).

### Logging

Korvex logs through Python's `logging`. Configure it once, at the top of
`main.py`, and turn on the access log (one line per request, to the
`korvex.access` logger) when you start the server:

```python
import logging

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
```

```sh
korvex run main:app --workers 3 --access-log
```

Without `--access-log`, requests aren't logged. If logging is already
configured when it starts, Korvex doesn't add its own handler for the
access log, so your format applies. In a container, log to stdout and let
the platform collect it.

### Blocking code

A plain `def` handler runs on the [event loop](glossary.md#event-loop), not
in a thread. A blocking call in it (a synchronous database driver,
`requests`, `time.sleep`) holds up every other request of that
[worker](glossary.md#worker) until it returns. Use async libraries, or move
the blocking part to a thread:

```python
import asyncio

@app.get("/report")
async def report():
    data = await asyncio.to_thread(build_report)  # build_report blocks
    return Response.json(data)
```

More workers help, but they don't fix a handler that blocks for seconds.

### A health route

Proxies and orchestrators need a URL that answers 200 when the app is up:

```python
@app.get("/health", include_in_schema=False)
def health():
    return Response.json({"ok": True})
```

## In depth

Exact limits and the details that matter under real traffic.

### Default limits

The built-in server's limits, with what a client sees when it goes over.
Set them with the CLI flag, or the keyword of `app.run()`:

| Limit | Default | The client sees |
|---|---|---|
| Request body: `--max-body`, `max_body=` (a route can set its own) | 1 MiB (1,048,576 bytes) | `413`. A WebSocket message over it closes the connection. |
| Read time: `--read-timeout`, `read_timeout=` | 30 seconds | A body that takes longer gets a `408`. Headers that take longer, or an idle keep-alive connection, are closed with no response. |
| Request headers (not an option) | More than 100 headers, or about 400 KB of them | `431`, and the connection closes. |
| Stop time: `--graceful-timeout`, `graceful_timeout=` | 30 seconds | After a SIGTERM or Ctrl+C, requests still running when it ends are cut off. |
| WebSocket ping: `--ws-ping-interval`, `ws_ping_interval=` | 20 seconds (`0`: off) | A client that doesn't answer by the next ping is closed. |
| Connections: `--max-connections`, `max_connections=` | `0` (no limit), per worker and thread | New clients wait in the listen backlog until a connection closes; they aren't refused. |
| Worker life: `--max-requests`, `max_requests=` | `0` (never restart) | Nothing: the worker stops gracefully after about that many requests, and a new one replaces it. |

The header limits come from the HTTP library the server uses, not from a
Korvex option. A `413` or `408` is still answered by the app, so your
exception handlers and the access log see it. All options are in the
[server guide](server.md#options).

### Keep-alive timeouts

Korvex closes a connection idle for `--read-timeout` (30 seconds by
default). If the proxy keeps idle connections open longer, it can send a
request on one Korvex just closed, and the client gets a sporadic 502.
**The proxy must close idle connections before Korvex does.**

- **nginx.** The configurations above send `Connection: close` for plain
  requests, so nginx opens a new connection each time and this can't
  happen. If you turn on upstream keepalive, set `keepalive_timeout` below
  30 seconds:

  ```nginx
  map $http_upgrade $connection_upgrade {
      default upgrade;
      ''      '';       # not "close": lets nginx reuse the connection
  }

  upstream korvex {
      server 127.0.0.1:8000;
      keepalive 32;
      keepalive_timeout 25s;
  }
  ```

  Keep `proxy_http_version 1.1;` and `Connection $connection_upgrade` in
  the `location` block.

- **Caddy.** It keeps idle upstream connections for 2 minutes. Lower it:

  ```
  example.com {
  	reverse_proxy 127.0.0.1:8000 {
  		transport http {
  			keepalive 25s
  		}
  	}
  }
  ```

- **AWS Application Load Balancer.** Its idle timeout is 60 seconds by
  default. Set it below 30 seconds, or start Korvex with
  `--read-timeout 65` or more (which also gives slow clients longer to
  send their request).

### Kubernetes and containers

On SIGTERM, Korvex stops accepting connections at once, then gives
requests in progress up to `--graceful-timeout` (30 seconds) to finish.
Kubernetes removes the pod from its Service at the same moment, so the
load balancer may still send it a few requests. A short `preStop` sleep
keeps the pod serving until the balancer catches up. The grace period must
cover the sleep and the graceful timeout:

```yaml
spec:
  terminationGracePeriodSeconds: 45   # preStop 5 + graceful timeout 30 + margin
  containers:
    - name: app
      image: example/app:latest
      lifecycle:
        preStop:
          exec:
            command: ["sleep", "5"]
      readinessProbe:
        httpGet:
          path: /health
          port: 8000
```

The `sleep` command must exist in the image (`python:slim` has it).

### File descriptors

Each open connection, WebSockets included, uses one file descriptor, and
the default limit is often 1024 per process. Past it, new connections
fail. Raise it if you expect many clients:

- systemd: `LimitNOFILE=65536` in the `[Service]` section.
- Docker: `docker run --ulimit nofile=65536:65536 ...`.
