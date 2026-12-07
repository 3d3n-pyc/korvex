# Security policy

## Supported versions

Korvex is at 1.0 release candidates: fixes go into the latest release
only. Upgrade to it to get them.

| Version                         | Supported |
| ------------------------------- | --------- |
| latest 1.0 release candidate    | yes       |
| older                           | no        |

## Reporting a vulnerability

Please don't open a public issue. Report it privately on GitHub instead:
[Security → Report a vulnerability](https://github.com/3d3n-pyc/korvex/security/advisories/new).
Only the maintainer sees it.

Say what's affected (the router, the built-in server, the App, a
middleware...), which version, and how to reproduce it, with a minimal
app if you can.

You'll get an answer within a week. Once a fix is ready, it's released,
then the advisory is published, crediting you unless you'd rather not
be named.

## Scope

Korvex is meant to run behind a reverse proxy (nginx, Caddy, Traefik, a
cloud load balancer) that handles TLS; see the
[deployment guide](docs/deployment.md). Reports about the built-in
server exposed directly to the internet are welcome, but are judged
with that in mind.

## What Korvex guarantees

An audit in December 2026 checked these points, and tests cover them.

- Each request is read one way only. Smuggling attempts (two lengths, a
  length with chunked encoding, bad chunk sizes, bare CR, NUL bytes) get a 400.
- With the built-in server, a handler never receives a body larger than its
  route's `max_body` (or the server default), even if the path is
  percent-encoded.
- A client that stops sending or reading holds a connection for a bounded
  time only. A silent WebSocket client is closed after the ping interval.
- Forwarded headers count only from trusted proxies. Behind one,
  `request.client` is the address the nearest proxy saw.
- The `--uds` socket is created with mode 660, so only its owner and group
  can connect.
- A path with an empty segment (`//admin`) answers 404, so a hook that
  checks `request.path` sees what the router serves.
- Your app cannot send a response header that contains CR or LF.
- `app.static()` serves files only from inside its folder, precompressed
  variants included.
- An invalid JSON body always answers 400. An unhandled error answers a
  fixed 500 with no traceback.
- A session cookie is accepted only with a valid signature from a
  configured key and within `max_age`. It is HttpOnly, Secure and
  SameSite=Lax by default.
- `csrf()` refuses cross-site requests with a body and cross-site WebSocket
  handshakes. `cors()` allows only the origins you list.
- `rate_limit()` allows one client `requests` per `per` seconds. IPv6
  clients are counted by /64 network, so changing the last bits of an
  address does not reset the count.
- Templates escape every value unless you mark it safe, and request data
  never becomes template code.
- The `/docs` page loads a pinned script version with integrity hashes.
