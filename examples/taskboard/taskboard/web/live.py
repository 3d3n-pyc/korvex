"""Live updates: each open page keeps a WebSocket on /live and gets every
change as it happens (from any window or device), plus how many pages are
open. Signed-in users only: the same `current_user` dependency as the
API refuses anyone else before the connection opens (a 403)."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Optional

import msgspec

from korvex import App, Depends, HTTPException, WebSocket
from taskboard.services.events import EventBus, Message
from taskboard.web.auth import SESSION, CurrentUser

log = logging.getLogger(__name__)


class Presence(msgspec.Struct, frozen=True, tag_field="event", tag="presence"):
    """How many pages are open; sent when one opens or closes."""

    open: int


def register(app: App, events: EventBus, current_user: CurrentUser) -> None:
    @app.websocket("/live", dependencies=[Depends(current_user)])
    async def live(ws: WebSocket, token: Optional[str] = Depends(SESSION)) -> None:
        await ws.accept()
        queue = events.subscribe()
        events.publish(Presence(events.listeners))
        sending = asyncio.create_task(_send_all(queue, ws, lambda: _signed_in(current_user, token)))
        waiting = asyncio.create_task(_wait_gone(ws))
        try:  # ends when the page goes away or the server closes the socket
            await asyncio.wait({sending, waiting}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            sending.cancel()
            waiting.cancel()
            events.unsubscribe(queue)
            events.publish(Presence(events.listeners))


async def _wait_gone(ws: WebSocket) -> None:
    """Returns once the page has gone away (pages send nothing)."""
    async for _ in ws:
        pass


async def _signed_in(current_user: CurrentUser, token: Optional[str]) -> bool:
    """Whether the page's session is still live (not signed out or expired)."""
    try:
        await current_user(token)
    except HTTPException:
        return False
    return True


async def _send_all(
    queue: "asyncio.Queue[Optional[Message]]", ws: WebSocket, signed_in: Callable[[], Awaitable[bool]]
) -> None:
    """Forwards the page's queue to its socket. A page that fell behind
    is closed with 1013 ("try again later"); it reconnects and reloads.
    A page whose session ended is closed with 1008."""
    try:
        while (message := await queue.get()) is not None:
            if not await signed_in():
                await ws.close(1008)
                return
            await ws.send_text(msgspec.json.encode(message).decode())
        await ws.close(1013)
    except asyncio.CancelledError:
        raise
    except Exception:  # the page left mid-send; what a server raises for that varies
        log.debug("live page gone while sending", exc_info=True)
