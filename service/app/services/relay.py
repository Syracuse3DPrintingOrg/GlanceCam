"""A camera's own web page, for someone who cannot reach the camera.

A camera on the camera port is reachable from this device only, yet some makers
set the first password nowhere but on the camera's page. This passes TCP
connections on one port through to that camera, for one browser (the address
that asked for it) and for half an hour.
"""
from __future__ import annotations

import asyncio
import time
from typing import Callable, Optional

PORT = 9293
LIFETIME = 30 * 60
MAX_CONNECTIONS = 32


class Relay:
    # Called when a page that was open is closed. The camera has seen the
    # browser's cookies for this host by then: main.py ends the sign-ins.
    after: Callable[[], None] = staticmethod(lambda: None)

    def __init__(self) -> None:
        self.server: Optional[asyncio.AbstractServer] = None
        self.target: tuple = ("", 0)
        self.client = ""
        self.until = 0.0
        self._tasks: set = set()
        self._timer: Optional[asyncio.TimerHandle] = None

    @property
    def active(self) -> bool:
        return self.server is not None and time.monotonic() < self.until

    async def open(self, host: str, port: int, client: str) -> None:
        """Pass PORT through to ``host:port`` for the browser at ``client``."""
        await self.close()
        self.target, self.client = (host, port), client
        self.until = time.monotonic() + LIFETIME
        self.server = await asyncio.start_server(self._serve, "0.0.0.0", PORT)
        self._timer = asyncio.get_running_loop().call_later(
            LIFETIME, lambda: asyncio.ensure_future(self.close()))

    async def close(self) -> None:
        if self._timer:
            self._timer.cancel()
            self._timer = None
        server, self.server = self.server, None
        for task in list(self._tasks):
            task.cancel()
        if server:
            server.close()
            self.after()

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = (writer.get_extra_info("peername") or ("",))[0]
        if peer != self.client or not self.active or len(self._tasks) >= MAX_CONNECTIONS:
            writer.close()
            return
        task = asyncio.current_task()
        self._tasks.add(task)
        out = None
        try:
            far, out = await asyncio.wait_for(asyncio.open_connection(*self.target), 10)
            await asyncio.wait([asyncio.ensure_future(self._pipe(reader, out)),
                                asyncio.ensure_future(self._pipe(far, writer))],
                               return_when=asyncio.ALL_COMPLETED)
        except (OSError, asyncio.TimeoutError, asyncio.CancelledError):
            pass
        finally:
            self._tasks.discard(task)
            for end in (writer, out):
                if end:
                    end.close()

    @staticmethod
    async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while data := await reader.read(65536):
                writer.write(data)
                await writer.drain()
            writer.write_eof()
        except (OSError, RuntimeError):
            writer.close()


relay = Relay()
