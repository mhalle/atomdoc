"""WebSocket transport using the ``websockets`` library."""

from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from ._transport import ClientConnection, Transport

if TYPE_CHECKING:
    from websockets.asyncio.server import ServerConnection

logger = logging.getLogger(__name__)


def _serve() -> Any:
    """``websockets``' ``serve``, imported on use: the package comes with the
    ``server`` extra, and ``import atomdoc`` must work without it."""
    try:
        from websockets.asyncio.server import serve
    except ImportError as exc:
        raise ImportError(
            "The websockets package is required for WebSocketTransport. "
            "Install it with: pip install 'websockets>=13.0'"
        ) from exc
    return serve


class WebSocketClient(ClientConnection):
    """A client connected via WebSocket."""

    def __init__(self, ws: ServerConnection) -> None:
        self._ws = ws
        self._client_id = str(uuid4())
        request = getattr(ws, "request", None)
        path = getattr(request, "path", None) or ""
        query = parse_qs(urlsplit(path).query)
        self._partial = query.get("partial", ["0"])[0] in ("1", "true")

    @property
    def client_id(self) -> str:
        return self._client_id

    @property
    def wants_partial(self) -> bool:
        return self._partial

    async def send(self, message: dict[str, Any]) -> None:
        await self._ws.send(json.dumps(message))

    async def close(self) -> None:
        await self._ws.close()


class WebSocketTransport(Transport):
    """WebSocket server transport.

    Usage::

        transport = WebSocketTransport(host="localhost", port=8765)
        await session.bind(transport)
    """

    def __init__(self, host: str = "localhost", port: int = 8765) -> None:
        self._serve = _serve()  # fail here, not when the server starts
        self._host = host
        self._port = port
        self._server: Any = None

    async def start(
        self,
        on_connect: Callable[[ClientConnection], Awaitable[None]],
        on_message: Callable[[ClientConnection, dict[str, Any]], Awaitable[None]],
        on_disconnect: Callable[[ClientConnection], Awaitable[None]],
    ) -> None:
        async def handler(ws: ServerConnection) -> None:
            client = WebSocketClient(ws)
            await on_connect(client)
            try:
                async for raw in ws:
                    try:
                        msg = json.loads(raw)
                    except ValueError:
                        # A malformed frame is the client's problem, not a
                        # reason to drop the connection.
                        await client.send({
                            "type": "error",
                            "ref": None,
                            "code": "invalid_op",
                            "message": "Malformed JSON frame",
                        })
                        continue
                    try:
                        await on_message(client, msg)
                    except Exception:
                        # A session-side failure must be visible, and one
                        # request must not take the connection down.
                        logger.exception(
                            "Error handling message from %s", client.client_id
                        )
            except Exception:
                logger.debug("Connection %s ended", client.client_id, exc_info=True)
            finally:
                await on_disconnect(client)

        self._server = await self._serve(handler, self._host, self._port)

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None
