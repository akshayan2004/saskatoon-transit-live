"""API tests: a small hand-made schedule and live data in the transit_test database,
with times relative to now so the "live" filters see them as current."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from src.api.main import create_app

NOW = datetime.now(timezone.utc)


def ago(seconds: float) -> datetime:
    return NOW - timedelta(seconds=seconds)


def ahead(seconds: float) -> datetime:
    return NOW + timedelta(seconds=seconds)


@pytest.fixture(scope="module")
def client(test_db):
    with TestClient(create_app(test_db)) as c:
        yield c


def _insert(conn, table: str, rows: list[dict]) -> None:
    cols = list(rows[0])
    sql = f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))})"
    conn.cursor().executemany(sql, [tuple(r[c] for c in cols) for r in rows])


def seed_schedule(conn) -> None:
    """Version 1 is an old schedule (must be hidden); version 2 is current."""
    for v in (1, 2):
        conn.execute("INSERT INTO gtfs_versions (version_id, content_sha256, row_counts) "
                     "VALUES (%s, 'x', '{}')", (v,))
    _insert(conn, "gtfs_routes", [
        dict(route_id="R10", route_short_name="10", route_long_name="Centre Mall / University",
             route_color="000080", route_text_color="0", version_id=2),
        dict(route_id="R8", route_short_name="8", route_long_name="8th Street",
             route_color="FF8040", route_text_color="ffffff", version_id=2),
        dict(route_id="ROLD", route_short_name="99", route_long_name="Retired",
             route_color="", route_text_color=None, version_id=1),
    ])
    _insert(conn, "gtfs_stops", [
        dict(stop_id="S1", stop_code="1001", stop_name="Downtown Terminal", stop_lat=52.13, stop_lon=-106.66, version_id=2),
        dict(stop_id="S2", stop_code="1002", stop_name="Acadia / Taylor", stop_lat=52.10, stop_lon=-106.60, version_id=2),
        dict(stop_id="SOLD", stop_code="9999", stop_name="Removed stop", stop_lat=52.0, stop_lon=-106.0, version_id=1),
    ])
    _insert(conn, "gtfs_trips", [
        dict(trip_id="T1", route_id="R8", trip_headsign="Downtown", direction_id=0, shape_id="SH1", version_id=2),
        dict(trip_id="T2", route_id="R8", trip_headsign="Downtown", direction_id=0, shape_id="SH1", version_id=2),
        dict(trip_id="T3", route_id="R8", trip_headsign="Uptown", direction_id=1, shape_id="SH2", version_id=2),
        dict(trip_id="T4", route_id="R10", trip_headsign="University", direction_id=0, shape_id="SH3", version_id=2),
        dict(trip_id="TOLD", route_id="ROLD", trip_headsign="Old", direction_id=0, shape_id="SH3", version_id=1),
    ])
    _insert(conn, "gtfs_stop_times", [
        dict(trip_id="T1", stop_sequence=1, stop_id="S1", arrival_time="08:00:00", version_id=2),
        dict(trip_id="T1", stop_sequence=2, stop_id="S2", arrival_time="08:10:00", version_id=2),
        dict(trip_id="T4", stop_sequence=1, stop_id="S2", arrival_time="09:00:00", version_id=2),
        dict(trip_id="TOLD", stop_sequence=1, stop_id="S2", arrival_time="09:00:00", version_id=1),
    ])
    _insert(conn, "gtfs_shapes", [  # inserted out of order: the API must sort by sequence
        dict(shape_id="SH1", shape_pt_sequence=3, shape_pt_lat=52.3, shape_pt_lon=-106.3, version_id=2),
        dict(shape_id="SH1", shape_pt_sequence=1, shape_pt_lat=52.1, shape_pt_lon=-106.1, version_id=2),
        dict(shape_id="SH1", shape_pt_sequence=2, shape_pt_lat=52.2, shape_pt_lon=-106.2, version_id=2),
        dict(shape_id="SH2", shape_pt_sequence=1, shape_pt_lat=52.4, shape_pt_lon=-106.4, version_id=2),
        dict(shape_id="SH2", shape_pt_sequence=2, shape_pt_lat=52.5, shape_pt_lon=-106.5, version_id=2),
    ])


def seed_live(conn, *, trip_fetch_age_s: float = 10) -> datetime:
    """Vehicle reports, fetch log and stop predictions. Returns the trip-updates as_of."""
    def pos(vehicle_id, label, route_id, trip_id, age_s, lat, speed_mps=None):
        return dict(vehicle_id=vehicle_id, reported_at=ago(age_s), vehicle_label=label, trip_id=trip_id,
                    route_id=route_id, latitude=lat, longitude=-106.6, bearing=90.0,
                    speed_mps=speed_mps, fetched_at=ago(age_s))

    _insert(conn, "vehicle_positions", [
        pos("A", "1001", "R8", "T1", 60, 52.10),               # older report of bus A
        pos("A", "1001", "R8", "T1", 10, 52.11, 10.0),          # latest report of bus A
        pos("B", "1002", "R10", "T4", 20, 52.12),
        pos("C", "1003", "R8", "T2", 600, 52.13),               # silent for 10 min
    ])
    as_of = ago(trip_fetch_age_s)
    _insert(conn, "feed_fetches", [
        dict(feed="vehicle_positions", fetched_at=ago(5), error=None),
        dict(feed="vehicle_positions", fetched_at=ago(1), error="HTTPError: 503"),  # ignored
        dict(feed="trip_updates", fetched_at=ago(trip_fetch_age_s + 30), error=None),  # older snapshot
        dict(feed="trip_updates", fetched_at=as_of, error=None),
    ])

    def pred(trip_id, sched, predicted, *, seen=as_of, realtime=True, skipped=False,
             start_date="2026-12-06", stop_id="S1", seq=1):
        return dict(start_date=start_date, trip_id=trip_id, stop_sequence=seq, stop_id=stop_id,
                    route_id=None if trip_id == "T3" else "R8", vehicle_id="A" if realtime else None,
                    is_realtime=realtime, is_modified_trip=skipped, skipped=skipped,
                    scheduled_arrival=sched, predicted_arrival=predicted,
                    first_seen_at=ago(600), last_seen_at=seen)

    _insert(conn, "stop_predictions", [
        pred("T1", ahead(300), ahead(420)),                              # 2 min late
        pred("T2", ahead(180), None, realtime=False),                    # schedule only
        pred("T3", ahead(60), ahead(60), seen=as_of - timedelta(seconds=30)),  # left the feed: gone
        pred("T1", ago(900), ago(600), start_date="2026-12-05"),         # already passed
        pred("T4", ahead(900), ahead(900), skipped=True),                # detour skips the stop
        pred("T1", ahead(30), ahead(30), stop_id="S2", seq=2),           # other stop
    ])
    return as_of


@pytest.fixture
def seeded(conn):
    seed_schedule(conn)
    as_of = seed_live(conn)
    conn.commit()
    return as_of


def test_routes_current_schedule_by_number(client, seeded):
    routes = client.get("/routes").json()
    assert [r["route_id"] for r in routes] == ["R8", "R10"]  # 8 before 10; retired route hidden
    r8 = routes[0]
    assert r8 == {"route_id": "R8", "short_name": "8", "long_name": "8th Street",
                  "color": "#FF8040", "text_color": "#FFFFFF"}
    assert routes[1]["text_color"] == "#000000"  # feed sends black as "0"


def test_route_shapes_most_used_first_points_in_order(client, seeded):
    body = client.get("/routes/R8/shapes").json()
    assert body["route"]["short_name"] == "8"
    assert [(s["shape_id"], s["trips"], s["headsign"], s["direction_id"]) for s in body["shapes"]] == [
        ("SH1", 2, "Downtown", 0), ("SH2", 1, "Uptown", 1)]
    assert body["shapes"][0]["points"] == [[52.1, -106.1], [52.2, -106.2], [52.3, -106.3]]


@pytest.mark.parametrize("path", ["/routes/NOPE/shapes", "/routes/ROLD/shapes", "/routes/NOPE/stops",
                                  "/stops/NOPE", "/stops/SOLD", "/stops/NOPE/arrivals"])
def test_unknown_or_retired_ids_404(client, seeded, path):
    assert client.get(path).status_code == 404


def test_route_stops(client, seeded):
    stops = client.get("/routes/R8/stops").json()
    assert [s["stop_id"] for s in stops] == ["S2", "S1"]  # by name: Acadia before Downtown
    assert stops[1] == {"stop_id": "S1", "stop_code": "1001", "name": "Downtown Terminal",
                        "lat": 52.13, "lon": -106.66}


def test_stops_and_stop_detail(client, seeded):
    assert [s["stop_id"] for s in client.get("/stops").json()] == ["S1", "S2"]
    detail = client.get("/stops/S2").json()
    assert detail["name"] == "Acadia / Taylor"
    assert [r["route_id"] for r in detail["routes"]] == ["R8", "R10"]  # not the retired route


def test_live_vehicles_latest_report_per_bus(client, seeded):
    body = client.get("/vehicles/live").json()
    assert body["count"] == 2
    by_id = {v["vehicle_id"]: v for v in body["vehicles"]}
    assert set(by_id) == {"A", "B"}  # C has been silent for 10 min
    a = by_id["A"]
    assert (a["lat"], a["label"], a["route_short_name"], a["headsign"]) == (52.11, "1001", "8", "Downtown")
    assert a["speed_kmh"] == 36.0 and by_id["B"]["speed_kmh"] is None
    assert 9 <= a["age_s"] <= 30
    assert a["route_color"] == "#FF8040"
    as_of = datetime.fromisoformat(body["as_of"].replace("Z", "+00:00"))
    assert abs((as_of - ago(5)).total_seconds()) < 0.01  # last good fetch, not the failed one


def test_live_vehicles_filters(client, seeded):
    only_r10 = client.get("/vehicles/live", params={"route_id": "R10"}).json()
    assert [v["vehicle_id"] for v in only_r10["vehicles"]] == ["B"]
    wider = client.get("/vehicles/live", params={"max_age_s": 900}).json()
    assert wider["count"] == 3
    assert client.get("/vehicles/live", params={"max_age_s": 5}).status_code == 422


def test_arrivals_from_latest_snapshot_soonest_first(client, seeded):
    body = client.get("/stops/S1/arrivals").json()
    assert body["stop"]["stop_id"] == "S1"
    as_of = datetime.fromisoformat(body["as_of"].replace("Z", "+00:00"))
    assert as_of == seeded
    arrivals = body["arrivals"]
    # T2 (schedule, +3 min), T1 (predicted +7 min), T4 (skipped, +15 min).
    # T3 left the feed, yesterday's T1 already passed, and the S2 event is another stop.
    assert [a["trip_id"] for a in arrivals] == ["T2", "T1", "T4"]
    t2, t1, t4 = arrivals
    assert (t2["is_realtime"], t2["predicted_arrival"], t2["delay_s"]) == (False, None, None)
    assert t2["expected_arrival"] == t2["scheduled_arrival"]
    assert (t1["is_realtime"], t1["delay_s"], t1["route_short_name"], t1["headsign"]) == (True, 120, "8", "Downtown")
    assert t4["skipped"] is True
    assert t4["route_short_name"] == "8"  # route from the prediction row, not the trip (T4 is R10)


def test_arrivals_limit(client, seeded):
    body = client.get("/stops/S1/arrivals", params={"limit": 1}).json()
    assert [a["trip_id"] for a in body["arrivals"]] == ["T2"]
    assert client.get("/stops/S1/arrivals", params={"limit": 0}).status_code == 422


def test_arrivals_empty_before_first_fetch(client, conn):
    seed_schedule(conn)
    conn.commit()
    body = client.get("/stops/S1/arrivals").json()
    assert body["as_of"] is None and body["arrivals"] == []


def test_health_ok_when_feeds_fresh(client, seeded):
    body = client.get("/health").json()
    assert body["status"] == "ok" and body["database"] is True
    assert body["feeds"]["vehicle_positions"]["fresh"] is True
    assert 4 <= body["feeds"]["vehicle_positions"]["age_s"] <= 30


def test_health_stale_when_a_feed_stops(client, conn):
    seed_schedule(conn)
    seed_live(conn, trip_fetch_age_s=600)
    conn.commit()
    body = client.get("/health").json()
    assert body["status"] == "stale"
    assert body["feeds"]["trip_updates"]["fresh"] is False
    assert body["feeds"]["vehicle_positions"]["fresh"] is True


def test_database_down_returns_503():
    with TestClient(create_app("database_that_does_not_exist", pool_timeout=0.5)) as c:
        assert c.get("/routes").status_code == 503
        resp = c.get("/health")
        assert resp.status_code == 503 and resp.json()["database"] is False
