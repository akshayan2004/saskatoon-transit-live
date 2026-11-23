"""Shared fixtures.

Database tests run against a separate `transit_test` database on the same
Postgres server as the logger (created fresh each run from sql/*.sql); the
live `transit` database is never touched. They are skipped if Postgres is
not reachable. Pure parsing tests need no database.
"""

import os
from pathlib import Path

import psycopg
import pytest
from google.transit import gtfs_realtime_pb2

from src import db

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).parent / "fixtures"
TEST_DB = "transit_test"
SKIPPED = gtfs_realtime_pb2.TripUpdate.StopTimeUpdate.SKIPPED

ALL_TABLES = (
    "feed_fetches, vehicle_positions, stop_predictions, gtfs_agency, gtfs_routes, gtfs_stops, "
    "gtfs_calendar, gtfs_trips, gtfs_stop_times, gtfs_shapes, gtfs_versions"
)


@pytest.fixture(scope="session")
def test_db():
    assert os.environ.get("POSTGRES_DB") != TEST_DB, "tests must not run against the live database"
    try:
        admin = db.connect("postgres", autocommit=True, connect_timeout=3)
    except psycopg.OperationalError as exc:
        pytest.skip(f"Postgres not reachable: {exc}")
    with admin:
        admin.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")
        admin.execute(f"CREATE DATABASE {TEST_DB}")
    with db.connect(TEST_DB) as conn:
        for sql_file in sorted((ROOT / "sql").glob("*.sql")):
            conn.execute(sql_file.read_text())
    return TEST_DB


@pytest.fixture
def conn(test_db):
    with db.connect(test_db) as c:
        c.execute(f"TRUNCATE {ALL_TABLES} RESTART IDENTITY")
        c.commit()
        yield c


@pytest.fixture(scope="session")
def vehicle_snapshot():
    return (FIXTURES / "vehicle_positions.pb").read_bytes()


@pytest.fixture(scope="session")
def trip_snapshot():
    return (FIXTURES / "trip_updates.pb").read_bytes()


# ---------- builders for small hand-made feeds ----------

def new_feed(ts: int = 1_795_390_000) -> gtfs_realtime_pb2.FeedMessage:
    msg = gtfs_realtime_pb2.FeedMessage()
    msg.header.gtfs_realtime_version = "2.0"
    msg.header.timestamp = ts
    return msg


def add_trip_update(msg, trip_id, *, vehicle=None, modified=False, route_id="R1",
                    start_date="20261122", stops=((1, 1_795_390_000, 1_795_390_060),)):
    """stops: (stop_sequence, scheduled_epoch, predicted_epoch or None for SKIPPED)."""
    e = msg.entity.add()
    e.id = f"{trip_id}-{len(msg.entity)}"
    tu = e.trip_update
    if modified:  # detour copy: no trip_id / route_id, like the real feed
        tu.trip.modified_trip.affected_trip_id = trip_id
        tu.trip.modified_trip.start_date = start_date
    else:
        tu.trip.trip_id = trip_id
        tu.trip.start_date = start_date
        tu.trip.route_id = route_id
    if vehicle:
        tu.vehicle.id = vehicle
    for seq, sched, pred in stops:
        stu = tu.stop_time_update.add()
        stu.stop_sequence = seq
        stu.stop_id = f"S{seq}"
        if pred is None:
            stu.schedule_relationship = SKIPPED
        else:
            for ev in (stu.arrival, stu.departure):
                ev.time = pred
                ev.scheduled_time = sched
    return tu


def add_vehicle(msg, vehicle_id, *, ts=1_795_390_000, lat=52.13, lon=-106.67, route_id="R1"):
    e = msg.entity.add()
    e.id = vehicle_id
    v = e.vehicle
    v.vehicle.id = vehicle_id
    v.timestamp = ts
    v.trip.trip_id = "T1"
    v.trip.route_id = route_id
    v.position.latitude = lat
    v.position.longitude = lon
    return v
