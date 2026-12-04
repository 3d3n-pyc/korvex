# WebSockets

Use this when the browser and the server need to send each other messages at any time, such as a chat. A [WebSocket](glossary.md#websocket) is one open connection for that.

```python
from typing import Annotated

import msgspec

from korvex import App, Depends, HTTPException, WebSocket

app = App()


class User(msgspec.Struct):
    name: str


def current_user(token: str = "") -> User:  # your code: who is connecting
    if not token:
        raise HTTPException(401, "token needed")  # refuses the connection
    return User(name=token)


CurrentUser = Annotated[User, Depends(current_user)]


@app.websocket("/chat/{room}")
async def chat(ws: WebSocket, room: str, user: CurrentUser):
    await ws.accept()
    async for message in ws:  # text or bytes, until the client leaves
        await ws.send_text(f"{user.name} in {room}: {message}")
```

This accepts the connection, then answers every message the client sends
with a line that names the user and the room. The loop ends when the
client leaves.

## Getting the connection

The [handler](glossary.md#handler) gets the `WebSocket` by naming a parameter `ws` or
`websocket`, or annotating it.

Parameters and [dependencies](dependencies.md) work as for HTTP, without
a body. A dependency raising `HTTPException` refuses the connection.

Groups and hosts declare WebSockets too: `api.websocket(...)`.

## Receiving and sending

- `receive()` gives the next message, `receive_text()`, `receive_bytes()`
  and `receive_json()` one of that kind; they raise `WebSocketDisconnect`
  once the client is gone.
- `send_text()`, `send_bytes()`, `send_json()` and `close(code)` go the
  other way.

## In depth

- **Before `accept()`**, the handler can look at the handshake (the
  request that opens the connection): `headers`, `cookies`, `query`,
  `path_params`, `client`. `close()` before accepting refuses the
  connection (a 403).
- **After the client is gone**, `close()` does nothing.
- **Shared dependencies.** A dependency both kinds of route share takes a
  `Connection`, not a `Request`.
- **Hooks.** [Before hooks](errors-and-hooks.md#hooks-around-every-request) run on
  the handshake: check its `Origin` there, which browsers don't check for
  WebSockets. After hooks don't run: there's no response.
- **Servers.** WebSockets work the same under any [ASGI](glossary.md#asgi) server and in the
  [built-in server](server.md), which also pings idle connections and makes a
  slow client wait instead of piling messages in memory.

Next: [OpenAPI and security](openapi.md).
