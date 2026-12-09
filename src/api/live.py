"""Push live bus positions to WebSocket clients (/ws/vehicles).

One background task reads the latest positions from the database every
`interval_s` seconds and hands them to every connected client, so the database
sees one query per interval however many maps are open. A snapshot is pushed only
when the logger has fetched the feed again (its as_of changed); a new client gets
the latest snapshot straight away.

Each client has a one-slot mailbox: a slow client skips to the newest snapshot
instead of queueing old ones or holding up the others.
"""

import asyncio
import logging
from collections.abc import Callable

import psycopg
from fastapi import WebSocket, WebSocketDisconnect
from psycopg_pool import PoolTimeout

from . import models

log = logging.getLogger(__name__)

TRY_AGAIN_LATER = 1013  # WebSocket close code: server overloaded


class Snapshot:
    """One read of the live vehicles, serialised once per route filter."""

    def __init__(self, data: models.LiveVehicles):
        self.data = data
        self._json: dict[str | None, str] = {}

    def message(self, route_id: str | None = None) -> str:
        if route_id not in self._json:
            vehicles = [v for v in self.data.vehicles if route_id is None or v.route_id == route_id]
            msg = models.VehiclesMessage(as_of=self.data.as_of, count=len(vehicles), vehicles=vehicles)
            self._json[route_id] = msg.model_dump_json()
        return self._json[route_id]


class VehicleBroadcaster:
    """fetch: blocking function returning all live vehicles (runs in a worker thread)."""

    def __init__(self, fetch: Callable[[], models.LiveVehicles], *,
                 interval_s: float = 15, max_clients: int = 500):
        self._fetch = fetch
        self.interval_s = interval_s
        self.max_clients = max_clients
        self.latest: Snapshot | None = None
        self._mailboxes: set[asyncio.Queue[Snapshot]] = set()

    @property
    def clients(self) -> int:
        return len(self._mailboxes)

    def subscribe(self) -> asyncio.Queue[Snapshot] | None:
        """A mailbox holding the latest snapshot (if any), or None when full up."""
        if len(self._mailboxes) >= self.max_clients:
            return None
        box: asyncio.Queue[Snapshot] = asyncio.Queue(maxsize=1)
        if self.latest is not None:
            box.put_nowait(self.latest)
        self._mailboxes.add(box)
        return box

    def unsubscribe(self, box: asyncio.Queue[Snapshot]) -> None:
        self._mailboxes.discard(box)

    def publish(self, snapshot: Snapshot) -> None:
        self.latest = snapshot
        for box in self._mailboxes:
            if box.full():
                box.get_nowait()  # the client has not taken the last one: replace it
            box.put_nowait(snapshot)

    async def refresh(self) -> bool:
        """Read the database once; publish if there is a newer feed fetch. True if published."""
        try:
            data = await asyncio.to_thread(self._fetch)
        except (PoolTimeout, psycopg.OperationalError) as exc:
            log.warning("live vehicles: database unavailable (%s)", exc)
            return False
        if self.latest is not None and data.as_of == self.latest.data.as_of:
            return False
        self.publish(Snapshot(data))
        return True

    async def run(self) -> None:
        while True:
            try:
                await self.refresh()
            except Exception:
                log.exception("live vehicles: refresh failed")
            await asyncio.sleep(self.interval_s)

    async def serve(self, websocket: WebSocket, route_id: str | None = None) -> None:
        """Stream snapshots to one client until it disconnects."""
        await websocket.accept()
        box = self.subscribe()
        if box is None:
            await websocket.close(code=TRY_AGAIN_LATER, reason="too many clients, try again later")
            return

        async def send() -> None:
            while True:
                snapshot = await box.get()
                await websocket.send_text(snapshot.message(route_id))

        async def wait_for_close() -> None:  # clients send nothing; this notices them leaving
            while (await websocket.receive())["type"] != "websocket.disconnect":
                pass

        tasks = [asyncio.create_task(send()), asyncio.create_task(wait_for_close())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            self.unsubscribe(box)
            for task in tasks:
                task.cancel()
            for result in await asyncio.gather(*tasks, return_exceptions=True):
                if isinstance(result, Exception) and not isinstance(
                        result, (WebSocketDisconnect, OSError, RuntimeError)):
                    log.error("live vehicles: client stream failed", exc_info=result)
