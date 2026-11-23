"""Poll the GTFS-Realtime feeds on a fixed interval and store them in Postgres.

Run locally:   python -m src.poller
In Docker:     docker compose up -d   (service "logger")

Settings (env): POLL_INTERVAL_S (default 30), plus the POSTGRES_* values.
A failed fetch is logged in feed_fetches and the loop carries on. If the
database is unreachable it reconnects with exponential backoff (max 5 min).
Stops cleanly on Ctrl+C / SIGTERM (docker stop).
"""

import logging
import os
import signal
import threading
import time
from datetime import datetime, timezone

import psycopg

from . import db, feeds, ingest

POLL_INTERVAL_S = int(os.getenv("POLL_INTERVAL_S", "30"))
FEEDS_TO_LOG = ("vehicle_positions", "trip_updates")
MAX_DB_BACKOFF_S = 300

log = logging.getLogger("poller")
stop = threading.Event()


def poll_feed(conn: psycopg.Connection, feed: str) -> str:
    """Fetch, store and log one feed. Returns a short status for the log line."""
    fetched_at = datetime.now(timezone.utc)
    try:
        raw = feeds.fetch_raw(feed)
        msg = feeds.parse(raw)
    except Exception as exc:  # network error, HTTP error, bad content, bad protobuf
        ingest.record_fetch(conn, feed, fetched_at, error=f"{type(exc).__name__}: {exc}"[:500])
        conn.commit()
        return f"{feed} FAILED ({type(exc).__name__})"
    try:
        n = ingest.WRITERS[feed](conn, msg, fetched_at)
        ingest.record_fetch(conn, feed, fetched_at, msg, len(raw), n)
        conn.commit()
    except psycopg.OperationalError:
        raise  # connection problem: let the main loop reconnect
    except Exception as exc:  # bad row etc.: keep the error, keep polling
        conn.rollback()
        ingest.record_fetch(conn, feed, fetched_at, msg, len(raw), error=f"write: {exc}"[:500])
        conn.commit()
        log.exception("write failed for %s", feed)
        return f"{feed} WRITE FAILED"
    return f"{feed} {len(msg.entity)} ent -> {n} rows"


def run() -> None:
    conn = None
    backoff = 5
    next_run = time.monotonic()
    log.info("starting: %s every %ss", ", ".join(FEEDS_TO_LOG), POLL_INTERVAL_S)

    while not stop.is_set():
        try:
            if conn is None or conn.closed:
                conn = db.connect()
                log.info("connected to database")
            started = time.monotonic()
            parts = [poll_feed(conn, f) for f in FEEDS_TO_LOG]
            log.info("%s | %.1fs", " | ".join(parts), time.monotonic() - started)
            backoff = 5
        except psycopg.OperationalError as exc:
            log.error("database unavailable (%s), retrying in %ss", str(exc).strip()[:200], backoff)
            if conn is not None:
                conn.close()
            conn = None
            stop.wait(backoff)
            backoff = min(backoff * 2, MAX_DB_BACKOFF_S)
            next_run = time.monotonic()
            continue

        # fixed schedule: start every POLL_INTERVAL_S, skip missed slots if a cycle ran long
        next_run += POLL_INTERVAL_S
        now = time.monotonic()
        if next_run < now:
            next_run = now
        stop.wait(next_run - now)

    if conn is not None:
        conn.close()
    log.info("stopped")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    run()


if __name__ == "__main__":
    main()
