"""WebSocket /ws/vehicles: end to end against transit_test (same hand-made data as
test_api.py), plus the broadcaster's fan-out rules with a fake fetch (no database)."""

import asyncio
import time
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from psycopg_pool import PoolTimeout
from starlette.websockets import WebSocketDisconnect

from src.api import models
from src.api.live import Snapshot, VehicleBroadcaster
from src.api.main import create_app
from test_api import _insert, seed_live, seed_schedule

FAST = 0.05  # push interval for tests, seconds


@pytest.fixture
def seeded(conn):
    seed_schedule(conn)
    seed_live(conn)
    conn.commit()


def live_app(test_db, **kwargs):
    return TestClient(create_app(test_db, push_interval_s=FAST, **kwargs))


def wait_until(check, timeout=3.0):
    deadline = time.monotonic() + timeout
    while not check():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.01)


# ---------- end to end ----------

def test_ws_sends_live_vehicles_on_connect(test_db, seeded):
    with live_app(test_db) as client, client.websocket_connect("/ws/vehicles") as ws:
        msg = ws.receive_json()
        rest = client.get("/vehicles/live").json()
    assert msg["type"] == "vehicles"
    assert msg["count"] == 2 and msg["as_of"] == rest["as_of"]
    by_id = {v["vehicle_id"]: v for v in msg["vehicles"]}
    assert set(by_id) == {"A", "B"}  # C has been silent for 10 min
    assert (by_id["A"]["lat"], by_id["A"]["route_short_name"]) == (52.11, "8")


def test_ws_route_filter(test_db, seeded):
    with live_app(test_db) as client, client.websocket_connect("/ws/vehicles?route_id=R10") as ws:
        msg = ws.receive_json()
    assert msg["count"] == 1 and [v["vehicle_id"] for v in msg["vehicles"]] == ["B"]


def test_ws_pushes_after_a_new_feed_fetch(test_db, seeded, conn):
    with live_app(test_db) as client, client.websocket_connect("/ws/vehicles") as ws:
        first = ws.receive_json()
        now = datetime.now(timezone.utc)
        _insert(conn, "vehicle_positions", [dict(
            vehicle_id="A", reported_at=now, vehicle_label="1001", trip_id="T1", route_id="R8",
            latitude=52.2, longitude=-106.6, bearing=90.0, speed_mps=None, fetched_at=now)])
        _insert(conn, "feed_fetches", [dict(feed="vehicle_positions", fetched_at=now, error=None)])
        conn.commit()
        second = ws.receive_json()
    as_of = [datetime.fromisoformat(m["as_of"].replace("Z", "+00:00")) for m in (first, second)]
    assert as_of[1] > as_of[0]
    assert {v["vehicle_id"]: v["lat"] for v in second["vehicles"]}["A"] == 52.2


def test_ws_client_removed_on_disconnect(test_db, seeded):
    with live_app(test_db) as client:
        broadcaster = client.app.state.broadcaster
        with client.websocket_connect("/ws/vehicles") as ws:
            ws.receive_json()
            assert broadcaster.clients == 1
        wait_until(lambda: broadcaster.clients == 0)


def test_ws_refuses_clients_over_the_limit(test_db, seeded):
    with live_app(test_db, max_ws_clients=1) as client, client.websocket_connect("/ws/vehicles") as ws1:
        ws1.receive_json()
        with client.websocket_connect("/ws/vehicles") as ws2:
            with pytest.raises(WebSocketDisconnect) as closed:
                ws2.receive_json()
        assert closed.value.code == 1013
        assert client.app.state.broadcaster.clients == 1


# ---------- broadcaster rules (no database) ----------

T0 = datetime(2026, 12, 8, 18, 0, tzinfo=timezone.utc)


def live(as_of, *route_ids):
    vehicles = [models.Vehicle(vehicle_id=f"V{i}", label=None, trip_id=None, route_id=r,
                               route_short_name=None, route_color=None, route_text_color=None,
                               headsign=None, lat=52.1, lon=-106.6, bearing=None, speed_kmh=None,
                               reported_at=T0, age_s=5)
                for i, r in enumerate(route_ids)]
    return models.LiveVehicles(as_of=as_of, count=len(vehicles), vehicles=vehicles)


def test_broadcaster_pushes_only_new_fetches():
    results = iter([live(T0, "R1"), live(T0, "R1"), live(T0 + timedelta(seconds=30), "R1")])
    b = VehicleBroadcaster(lambda: next(results))

    async def scenario():
        box = b.subscribe()
        published = [await b.refresh() for _ in range(3)]
        return published, (await box.get()).data.as_of

    published, latest = asyncio.run(scenario())
    assert published == [True, False, True]
    assert latest == T0 + timedelta(seconds=30)


def test_slow_client_gets_only_the_latest_snapshot():
    b = VehicleBroadcaster(lambda: None)

    async def scenario():
        box = b.subscribe()
        for i in range(3):
            b.publish(Snapshot(live(T0 + timedelta(seconds=i))))
        return box.qsize(), (await box.get()).data.as_of

    assert asyncio.run(scenario()) == (1, T0 + timedelta(seconds=2))


def test_new_client_starts_with_the_latest_snapshot():
    b = VehicleBroadcaster(lambda: None)

    async def scenario():
        b.publish(Snapshot(live(T0)))
        return (await b.subscribe().get()).data.as_of

    assert asyncio.run(scenario()) == T0


def test_refresh_survives_database_errors():
    calls = iter([PoolTimeout("down"), live(T0, "R1")])

    def fetch():
        result = next(calls)
        if isinstance(result, Exception):
            raise result
        return result

    b = VehicleBroadcaster(fetch)

    async def scenario():
        return [await b.refresh(), await b.refresh()]

    assert asyncio.run(scenario()) == [False, True]
    assert b.latest.data.as_of == T0


def test_snapshot_filters_by_route_and_serialises_once():
    snap = Snapshot(live(T0, "R1", "R2", "R1"))
    assert models.VehiclesMessage.model_validate_json(snap.message()).count == 3
    only_r1 = models.VehiclesMessage.model_validate_json(snap.message("R1"))
    assert only_r1.count == 2 and {v.route_id for v in only_r1.vehicles} == {"R1"}
    assert snap.message("R1") is snap.message("R1")  # cached
    assert models.VehiclesMessage.model_validate_json(snap.message("NOPE")).vehicles == []
