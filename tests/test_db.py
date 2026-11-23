"""Database tests: schema, upsert rules, poller error handling, static loader.

Run against the `transit_test` database (see conftest.py).
"""

from datetime import datetime, timedelta, timezone

import requests
from conftest import add_trip_update, new_feed

from src import feeds, ingest, load_static, poller

T0 = datetime(2026, 11, 22, 23, 35, tzinfo=timezone.utc)


def one(conn, sql, *params):
    return conn.execute(sql, params).fetchone()


# ---------- vehicle positions ----------

def test_same_snapshot_twice_adds_no_duplicates(conn, vehicle_snapshot):
    msg = feeds.parse(vehicle_snapshot)
    assert ingest.write_vehicles(conn, msg, T0) == 32
    assert ingest.write_vehicles(conn, msg, T0 + timedelta(seconds=30)) == 0
    assert one(conn, "SELECT count(*) FROM vehicle_positions")[0] == 32


# ---------- stop predictions ----------

def poll(conn, *trip_updates, at=T0):
    """Write one poll made of (trip_id, kwargs) trip updates."""
    msg = new_feed()
    for trip_id, kwargs in trip_updates:
        add_trip_update(msg, trip_id, **kwargs)
    return ingest.write_predictions(conn, msg, at)


def prediction(conn):
    return one(conn, "SELECT is_realtime, extract(epoch FROM first_predicted_arrival)::int, "
                     "extract(epoch FROM predicted_arrival)::int, arrival_delay_s, updates, vehicle_id "
                     "FROM stop_predictions")


def test_latest_prediction_updates_and_first_is_kept(conn):
    poll(conn, ("T1", {"vehicle": "BUS1", "stops": ((1, 1000, 1100),)}))
    poll(conn, ("T1", {"vehicle": "BUS1", "stops": ((1, 1000, 1200),)}), at=T0 + timedelta(seconds=30))
    assert prediction(conn) == (True, 1100, 1200, 200, 2, "BUS1")


def test_schedule_only_poll_does_not_erase_real_prediction(conn):
    poll(conn, ("T1", {"vehicle": "BUS1", "stops": ((1, 1000, 1100),)}))
    poll(conn, ("T1", {"stops": ((1, 1000, 1000),)}), at=T0 + timedelta(seconds=30))
    assert prediction(conn) == (True, 1100, 1100, 100, 2, "BUS1")


def test_schedule_only_then_real_prediction(conn):
    poll(conn, ("T1", {"stops": ((1, 1000, 1000),)}))
    assert prediction(conn) == (False, None, None, None, 1, None)
    poll(conn, ("T1", {"vehicle": "BUS1", "stops": ((1, 1000, 1045),)}), at=T0 + timedelta(seconds=30))
    assert prediction(conn) == (True, 1045, 1045, 45, 2, "BUS1")


def test_last_seen_tracks_latest_poll(conn):
    poll(conn, ("T1", {"vehicle": "BUS1"}))
    poll(conn, ("T1", {"vehicle": "BUS1"}), at=T0 + timedelta(minutes=5))
    first, last = one(conn, "SELECT first_seen_at, last_seen_at FROM stop_predictions")
    assert (first, last) == (T0, T0 + timedelta(minutes=5))


def test_real_snapshot_loads(conn, trip_snapshot):
    assert ingest.write_predictions(conn, feeds.parse(trip_snapshot), T0) == 3019


# ---------- poller ----------

def test_poll_feed_stores_data_and_logs_fetch(conn, monkeypatch, vehicle_snapshot):
    monkeypatch.setattr(feeds, "fetch_raw", lambda feed: vehicle_snapshot)
    assert "32 rows" in poller.poll_feed(conn, "vehicle_positions")
    assert one(conn, "SELECT entities, rows_written, error FROM feed_fetches") == (32, 32, None)


def test_poll_feed_records_failed_fetch_and_carries_on(conn, monkeypatch):
    def boom(feed):
        raise requests.ConnectionError("feed down")
    monkeypatch.setattr(feeds, "fetch_raw", boom)
    assert "FAILED" in poller.poll_feed(conn, "trip_updates")
    feed, error = one(conn, "SELECT feed, error FROM feed_fetches")
    assert feed == "trip_updates" and "feed down" in error


def test_poll_feed_records_garbage_response(conn, monkeypatch):
    monkeypatch.setattr(feeds, "fetch_raw", lambda feed: b"\xff\xff not protobuf")
    assert "FAILED" in poller.poll_feed(conn, "vehicle_positions")
    assert "DecodeError" in one(conn, "SELECT error FROM feed_fetches")[0]


# ---------- static GTFS loader ----------

def new_version(conn):
    return one(conn, "INSERT INTO gtfs_versions (content_sha256, row_counts) "
                     "VALUES ('x', '{}') RETURNING version_id")[0]


def csv_bytes(text):
    return "﻿".encode() + text.encode()           # BOM, like the city's downloads


def test_static_upsert_keeps_rows_from_older_schedules(conn):
    key = load_static.TABLES["gtfs_routes"][1]
    v1, v2 = new_version(conn), new_version(conn)
    load_static.load_table(conn, "gtfs_routes", key, csv_bytes(
        "route_long_name,route_type,route_id,route_short_name,ObjectId\n"
        "Old Route,3,A,1,1\nRiversdale,3,B,9,2\n"), v1)
    load_static.load_table(conn, "gtfs_routes", key, csv_bytes(
        "route_long_name,route_type,route_id,route_short_name,ObjectId\n"
        "Riversdale / City Centre,3,B,9,1\nNew Route,3,C,30,2\n"), v2)
    rows = conn.execute("SELECT route_id, route_long_name, version_id FROM gtfs_routes ORDER BY 1").fetchall()
    assert rows == [("A", "Old Route", v1), ("B", "Riversdale / City Centre", v2), ("C", "New Route", v2)]


def test_stop_times_after_midnight_and_empty_values(conn):
    key = load_static.TABLES["gtfs_stop_times"][1]
    v = new_version(conn)
    load_static.load_table(conn, "gtfs_stop_times", key, csv_bytes(
        "trip_id,arrival_time,departure_time,stop_id,stop_sequence,shape_dist_traveled,ObjectId\n"
        "T1,25:10:05,25:10:05,4484,1,,1\n"), v)
    assert one(conn, "SELECT arrival_s, shape_dist_traveled FROM gtfs_stop_times") == (90605, None)


def test_calendar_dates_parse(conn):
    key = load_static.TABLES["gtfs_calendar"][1]
    v = new_version(conn)
    load_static.load_table(conn, "gtfs_calendar", key, csv_bytes(
        "service_id,start_date,end_date,monday,tuesday,wednesday,thursday,friday,saturday,sunday,ObjectId\n"
        "1,20260830,20270102,1,1,1,1,1,0,0,1\n"), v)
    start, end = one(conn, "SELECT start_date, end_date FROM gtfs_calendar")
    assert (start.isoformat(), end.isoformat()) == ("2026-08-30", "2027-01-02")
