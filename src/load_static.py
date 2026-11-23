"""Load the static GTFS schedule from the City of Saskatoon open data catalogue.

The city publishes each GTFS file as its own dataset (no single zip). This
downloads all 7 as CSV, skips the load if nothing changed since the last
version, and otherwise upserts every table in one transaction.

Run:  python -m src.load_static           (load if changed)
      python -m src.load_static --force   (load even if unchanged)
Re-run weekly; the current schedule ends 2027-01-02.
"""

import argparse
import csv
import hashlib
import io
import json

import requests

from . import db
from .feeds import USER_AGENT

DOWNLOAD_URL = "https://opendata.saskatoon.ca/api/download/v1/items/{item}/csv?layers=0"
MAX_BYTES = 50_000_000  # stop_times is ~7 MB

# table -> (catalogue item id, conflict key or None to replace the whole table)
TABLES = {
    "gtfs_agency":     ("fef6cfd997f64dfabb58ea984a8b57e1", None),
    "gtfs_routes":     ("7f98542548a146779a1101d47e00280d", ("route_id",)),
    "gtfs_stops":      ("657bed1e360b45cb8cfb21e3144244fc", ("stop_id",)),
    "gtfs_calendar":   ("62ca52c12e5f4083a941d7898fb7684b", ("service_id", "start_date")),
    "gtfs_trips":      ("7cde815acb8e4cef94df9e306ae4abc1", ("trip_id",)),
    "gtfs_stop_times": ("780db661f1114f09850cc30748fc1403", ("trip_id", "stop_sequence")),
    "gtfs_shapes":     ("b895d9b3bf4b45f0a614af1204421e3b", ("shape_id", "shape_pt_sequence")),
}


def download(item: str) -> bytes:
    url = DOWNLOAD_URL.format(item=item)
    with requests.get(url, timeout=120, stream=True, headers={"User-Agent": USER_AGENT}) as resp:
        resp.raise_for_status()
        buf = bytearray()
        for chunk in resp.iter_content(chunk_size=1 << 16):
            buf.extend(chunk)
            if len(buf) > MAX_BYTES:
                raise ValueError(f"{url}: over {MAX_BYTES} bytes")
    return bytes(buf)


def column_types(conn, table: str) -> dict[str, str]:
    """Target column -> SQL type, excluding generated columns and version_id."""
    rows = conn.execute(
        "SELECT column_name, data_type FROM information_schema.columns "
        "WHERE table_name = %s AND is_generated = 'NEVER' AND column_name <> 'version_id'",
        (table,),
    ).fetchall()
    return dict(rows)


def load_table(conn, table: str, key, data: bytes, version_id: int) -> int:
    text = data.decode("utf-8-sig")
    reader = csv.reader(io.StringIO(text))
    header = next(reader)
    types = column_types(conn, table)
    cols = [c for c in header if c in types]          # drops ArcGIS's ObjectId
    idx = [header.index(c) for c in cols]

    tmp = f"tmp_{table}"
    conn.execute(f"DROP TABLE IF EXISTS {tmp}")
    conn.execute(f"CREATE TEMP TABLE {tmp} ({', '.join(f'{c} text' for c in cols)}) ON COMMIT DROP")
    with conn.cursor() as cur, cur.copy(f"COPY {tmp} ({', '.join(cols)}) FROM STDIN") as copy:
        for row in reader:
            copy.write_row([row[i] if row[i] != "" else None for i in idx])

    select = ", ".join(f"NULLIF(btrim({c}), '')::{types[c]}" for c in cols)
    insert = f"INSERT INTO {table} ({', '.join(cols)}, version_id) SELECT {select}, %s FROM {tmp}"
    if key is None:
        conn.execute(f"DELETE FROM {table}")
    else:
        updates = ", ".join(f"{c} = EXCLUDED.{c}" for c in cols if c not in key)
        insert += f" ON CONFLICT ({', '.join(key)}) DO UPDATE SET {updates}, version_id = EXCLUDED.version_id"
    with conn.cursor() as cur:
        cur.execute(insert, (version_id,))
        return cur.rowcount


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--force", action="store_true", help="load even if the data has not changed")
    args = ap.parse_args()

    files = {}
    for table, (item, _) in TABLES.items():
        files[table] = download(item)
        print(f"downloaded {table}: {len(files[table]):,} bytes")
    digest = hashlib.sha256(b"".join(files[t] for t in TABLES)).hexdigest()

    with db.connect() as conn:
        last = conn.execute(
            "SELECT version_id, content_sha256 FROM gtfs_versions ORDER BY version_id DESC LIMIT 1"
        ).fetchone()
        if last and last[1] == digest and not args.force:
            print(f"unchanged since version {last[0]}, nothing to do")
            return

        version_id = conn.execute(
            "INSERT INTO gtfs_versions (content_sha256, row_counts) VALUES (%s, '{}') RETURNING version_id",
            (digest,),
        ).fetchone()[0]
        counts = {}
        for table, (_, key) in TABLES.items():
            counts[table] = load_table(conn, table, key, files[table], version_id)
            print(f"  {table}: {counts[table]:,} rows")
        conn.execute(
            "UPDATE gtfs_versions SET row_counts = %s, "
            "calendar_start = (SELECT min(start_date) FROM gtfs_calendar WHERE version_id = %s), "
            "calendar_end = (SELECT max(end_date) FROM gtfs_calendar WHERE version_id = %s) "
            "WHERE version_id = %s",
            (json.dumps(counts), version_id, version_id, version_id),
        )
        print(f"loaded version {version_id}")


if __name__ == "__main__":
    main()
