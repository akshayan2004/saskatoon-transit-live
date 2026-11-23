"""Turn parsed GTFS-Realtime messages into rows and write them to Postgres.

Feed quirks handled here (see the feed findings in the project notes):
- A trip can appear up to 3 times in TripUpdates: with a bus attached (real
  predictions), without a bus (times just repeat the schedule), and as a
  detour copy (`modified_trip`) that marks skipped stops. Real-time rows win
  and are never overwritten by schedule-only rows.
- Detour copies have no trip_id/route_id; the id comes from
  `modified_trip.affected_trip_id`.
"""

from datetime import date, datetime, timezone

import psycopg

# ---------- parsing helpers ----------


def _ts(epoch: int):
    return datetime.fromtimestamp(epoch, timezone.utc) if epoch else None


def _date(yyyymmdd: str):
    return datetime.strptime(yyyymmdd, "%Y%m%d").date() if yyyymmdd else None


def _opt(msg, field):
    return getattr(msg, field) if msg.HasField(field) else None


# ---------- vehicle positions ----------

VEHICLE_COLS = (
    "vehicle_id", "reported_at", "vehicle_label", "trip_id", "route_id", "direction_id",
    "start_date", "latitude", "longitude", "bearing", "speed_mps", "odometer_m",
    "stop_id", "current_stop_sequence", "current_status", "fetched_at",
)


def vehicle_rows(msg, fetched_at: datetime) -> list[tuple]:
    rows = []
    for e in msg.entity:
        if not e.HasField("vehicle"):
            continue
        v = e.vehicle
        if not v.vehicle.id or not v.HasField("position"):
            continue
        rows.append((
            v.vehicle.id,
            _ts(v.timestamp or msg.header.timestamp),
            v.vehicle.label or None,
            v.trip.trip_id or None,
            v.trip.route_id or None,
            _opt(v.trip, "direction_id"),
            _date(v.trip.start_date),
            v.position.latitude,
            v.position.longitude,
            _opt(v.position, "bearing"),
            _opt(v.position, "speed"),
            _opt(v.position, "odometer"),
            v.stop_id or None,
            _opt(v, "current_stop_sequence"),
            _opt(v, "current_status"),
            fetched_at,
        ))
    return rows


# ---------- trip updates ----------

PREDICTION_COLS = (
    "start_date", "trip_id", "stop_sequence", "stop_id", "route_id", "vehicle_id",
    "is_realtime", "is_modified_trip", "skipped", "scheduled_arrival",
    "first_predicted_arrival", "predicted_arrival", "predicted_departure",
    "first_seen_at", "last_seen_at",
)

SKIPPED = 1  # StopTimeUpdate.ScheduleRelationship.SKIPPED


def _trip_key(tu):
    t = tu.trip
    if t.HasField("modified_trip"):
        m = t.modified_trip
        return (m.affected_trip_id or tu.trip_properties.trip_id,
                _date(m.start_date or tu.trip_properties.start_date), True)
    return (t.trip_id or tu.trip_properties.trip_id,
            _date(t.start_date or tu.trip_properties.start_date), False)


def prediction_rows(msg, fetched_at: datetime) -> list[tuple]:
    """One row per (start_date, trip_id, stop_sequence), best copy of the trip wins."""
    routes, modified_trips = {}, set()
    best = {}  # key -> (priority, row dict)
    skipped_keys = set()

    for e in msg.entity:
        if not e.HasField("trip_update"):
            continue
        tu = e.trip_update
        trip_id, start_date, is_mod = _trip_key(tu)
        if not trip_id or not start_date:
            continue
        if tu.trip.route_id:
            routes[(start_date, trip_id)] = tu.trip.route_id
        if is_mod:
            modified_trips.add((start_date, trip_id))
        realtime = bool(tu.vehicle.id)
        priority = 2 if realtime else (1 if is_mod else 0)

        for stu in tu.stop_time_update:
            stop_seq = stu.stop_sequence
            key = (start_date, trip_id, stop_seq)
            if stu.schedule_relationship == SKIPPED:
                skipped_keys.add(key)
            if key in best and best[key][0] >= priority:
                continue
            sched = (_opt(stu.arrival, "scheduled_time") if stu.HasField("arrival") else None) \
                or (_opt(stu.departure, "scheduled_time") if stu.HasField("departure") else None)
            pred_arr = _opt(stu.arrival, "time") if stu.HasField("arrival") else None
            pred_dep = _opt(stu.departure, "time") if stu.HasField("departure") else None
            best[key] = (priority, {
                "start_date": start_date,
                "trip_id": trip_id,
                "stop_sequence": stop_seq,
                "stop_id": stu.stop_id or None,
                "vehicle_id": tu.vehicle.id or None,
                "is_realtime": realtime,
                "skipped_here": stu.schedule_relationship == SKIPPED,
                "scheduled_arrival": _ts(sched),
                # schedule-only copies just echo the timetable: not a prediction
                "predicted_arrival": _ts(pred_arr or pred_dep) if realtime else None,
                "predicted_departure": _ts(pred_dep or pred_arr) if realtime else None,
            })

    rows = []
    for key, (_, r) in best.items():
        trip = (r["start_date"], r["trip_id"])
        rows.append((
            r["start_date"], r["trip_id"], r["stop_sequence"], r["stop_id"],
            routes.get(trip), r["vehicle_id"], r["is_realtime"],
            trip in modified_trips, r["skipped_here"] or key in skipped_keys,
            r["scheduled_arrival"], r["predicted_arrival"], r["predicted_arrival"],
            r["predicted_departure"], fetched_at, fetched_at,
        ))
    return rows


# ---------- writes ----------

_INSERT_VEHICLES = (
    f"INSERT INTO vehicle_positions ({', '.join(VEHICLE_COLS)}) "
    f"VALUES ({', '.join(['%s'] * len(VEHICLE_COLS))}) "
    "ON CONFLICT (vehicle_id, reported_at) DO NOTHING"
)

_UPSERT_PREDICTIONS = f"""
INSERT INTO stop_predictions AS sp ({', '.join(PREDICTION_COLS)})
VALUES ({', '.join(['%s'] * len(PREDICTION_COLS))})
ON CONFLICT (start_date, trip_id, stop_sequence) DO UPDATE SET
    last_seen_at            = EXCLUDED.last_seen_at,
    updates                 = sp.updates + 1,
    stop_id                 = COALESCE(EXCLUDED.stop_id, sp.stop_id),
    route_id                = COALESCE(EXCLUDED.route_id, sp.route_id),
    vehicle_id              = COALESCE(EXCLUDED.vehicle_id, sp.vehicle_id),
    scheduled_arrival       = COALESCE(EXCLUDED.scheduled_arrival, sp.scheduled_arrival),
    is_modified_trip        = sp.is_modified_trip OR EXCLUDED.is_modified_trip,
    skipped                 = CASE WHEN EXCLUDED.is_realtime OR NOT sp.is_realtime
                                   THEN EXCLUDED.skipped ELSE sp.skipped END,
    is_realtime             = sp.is_realtime OR EXCLUDED.is_realtime,
    first_predicted_arrival = COALESCE(sp.first_predicted_arrival, EXCLUDED.predicted_arrival),
    predicted_arrival       = CASE WHEN EXCLUDED.is_realtime
                                   THEN EXCLUDED.predicted_arrival ELSE sp.predicted_arrival END,
    predicted_departure     = CASE WHEN EXCLUDED.is_realtime
                                   THEN EXCLUDED.predicted_departure ELSE sp.predicted_departure END
"""


def _executemany(conn: psycopg.Connection, sql: str, rows: list[tuple]) -> int:
    if not rows:
        return 0
    with conn.cursor() as cur:
        cur.executemany(sql, rows)
        return cur.rowcount


def write_vehicles(conn, msg, fetched_at) -> int:
    """Insert new position reports; returns how many were new."""
    return _executemany(conn, _INSERT_VEHICLES, vehicle_rows(msg, fetched_at))


def write_predictions(conn, msg, fetched_at) -> int:
    """Upsert stop predictions; returns rows inserted or updated."""
    return _executemany(conn, _UPSERT_PREDICTIONS, prediction_rows(msg, fetched_at))


WRITERS = {"vehicle_positions": write_vehicles, "trip_updates": write_predictions}


def record_fetch(conn, feed, fetched_at, msg=None, nbytes=None, rows_written=None, error=None):
    conn.execute(
        "INSERT INTO feed_fetches (feed, fetched_at, header_ts, entities, bytes, rows_written, error) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s)",
        (feed, fetched_at, _ts(msg.header.timestamp) if msg else None,
         len(msg.entity) if msg else None, nbytes, rows_written, error),
    )
