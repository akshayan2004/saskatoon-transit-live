"""Load saved .pb snapshots (from `inspect_feed --save`) into Postgres.

Run:  python -m src.load_snapshot data/raw/vehicle_positions-*.pb data/raw/trip_updates-*.pb
The feed type comes from the file name prefix. Loading the same file twice must
add no new vehicle rows (the dedupe check for the schema).
"""

import sys
from datetime import datetime, timezone
from pathlib import Path

from . import db, feeds, ingest


def main(paths: list[str]) -> None:
    with db.connect() as conn:
        for p in map(Path, paths):
            feed = next((f for f in ingest.WRITERS if p.name.startswith(f)), None)
            if feed is None:
                print(f"skip {p.name}: no writer for this feed")
                continue
            raw = p.read_bytes()
            msg = feeds.parse(raw)
            fetched_at = datetime.fromtimestamp(p.stat().st_mtime, timezone.utc)
            n = ingest.WRITERS[feed](conn, msg, fetched_at)
            ingest.record_fetch(conn, feed, fetched_at, msg, len(raw), n)
            print(f"{p.name}: {len(msg.entity)} entities -> {n} rows written")


if __name__ == "__main__":
    main(sys.argv[1:])
