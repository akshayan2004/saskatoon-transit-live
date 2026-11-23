"""Parsing tests: feed messages -> rows. No database needed."""

from datetime import datetime, timezone

from conftest import add_trip_update, add_vehicle, new_feed

from src import feeds, ingest

NOW = datetime(2026, 11, 22, 23, 35, tzinfo=timezone.utc)
COLS = ingest.PREDICTION_COLS


def as_dicts(rows):
    return [dict(zip(COLS, r)) for r in rows]


# ---------- vehicle positions ----------

def test_vehicle_rows_from_real_snapshot(vehicle_snapshot):
    rows = ingest.vehicle_rows(feeds.parse(vehicle_snapshot), NOW)
    assert len(rows) == 32
    ids = [r[0] for r in rows]
    assert len(set(ids)) == len(ids)
    for r in rows:
        assert r[1].tzinfo is not None                     # reported_at is timezone-aware
        assert 51.9 < r[7] < 52.3 and -106.9 < r[8] < -106.4  # inside Saskatoon


def test_vehicle_without_id_or_position_is_skipped():
    msg = new_feed()
    add_vehicle(msg, "A")
    msg.entity.add().vehicle.position.latitude = 52.1   # no vehicle id
    e = msg.entity.add()
    e.vehicle.vehicle.id = "C"                           # no position
    assert [r[0] for r in ingest.vehicle_rows(msg, NOW)] == ["A"]


def test_vehicle_without_timestamp_uses_feed_header_time():
    msg = new_feed(ts=1_795_390_123)
    add_vehicle(msg, "A", ts=0)
    assert ingest.vehicle_rows(msg, NOW)[0][1] == datetime.fromtimestamp(1_795_390_123, timezone.utc)


# ---------- trip updates ----------

def test_prediction_rows_from_real_snapshot(trip_snapshot):
    rows = as_dicts(ingest.prediction_rows(feeds.parse(trip_snapshot), NOW))
    keys = [(r["start_date"], r["trip_id"], r["stop_sequence"]) for r in rows]
    assert len(keys) == len(set(keys)) == 3019          # 4,396 stop updates, duplicates merged
    assert all(r["route_id"] for r in rows)              # detour copies get the route from another copy
    assert all(r["predicted_arrival"] is None for r in rows if not r["is_realtime"])
    assert sum(r["skipped"] for r in rows) > 0


def test_realtime_copy_wins_whatever_the_order():
    for realtime_first in (True, False):
        msg = new_feed()
        if realtime_first:
            add_trip_update(msg, "T1", vehicle="BUS1", stops=((1, 1000, 1090),))
            add_trip_update(msg, "T1", stops=((1, 1000, 1000),))
        else:
            add_trip_update(msg, "T1", stops=((1, 1000, 1000),))
            add_trip_update(msg, "T1", vehicle="BUS1", stops=((1, 1000, 1090),))
        (row,) = as_dicts(ingest.prediction_rows(msg, NOW))
        assert row["is_realtime"] and row["vehicle_id"] == "BUS1"
        assert row["predicted_arrival"] == datetime.fromtimestamp(1090, timezone.utc)


def test_schedule_only_copy_stores_no_prediction():
    msg = new_feed()
    add_trip_update(msg, "T1", stops=((1, 1000, 1000),))
    (row,) = as_dicts(ingest.prediction_rows(msg, NOW))
    assert not row["is_realtime"]
    assert row["predicted_arrival"] is None and row["first_predicted_arrival"] is None
    assert row["scheduled_arrival"] == datetime.fromtimestamp(1000, timezone.utc)


def test_detour_copy_marks_skipped_stop_and_modified_trip():
    msg = new_feed()
    add_trip_update(msg, "T1", vehicle="BUS1", route_id="R9", stops=((1, 1000, 1030), (2, 1100, 1130)))
    add_trip_update(msg, "T1", modified=True, stops=((1, 1000, 1000), (2, 1100, None)))
    rows = {r["stop_sequence"]: r for r in as_dicts(ingest.prediction_rows(msg, NOW))}
    assert rows[1]["is_modified_trip"] and rows[2]["is_modified_trip"]
    assert not rows[1]["skipped"] and rows[2]["skipped"]
    assert rows[1]["route_id"] == rows[2]["route_id"] == "R9"
    assert rows[2]["is_realtime"]                        # real-time row kept, skip flag merged in


def test_trip_without_id_is_ignored():
    msg = new_feed()
    tu = add_trip_update(msg, "T1")
    tu.trip.trip_id = ""
    assert ingest.prediction_rows(msg, NOW) == []
