"""Fetch the live feeds once and report what they contain.

Used to design the database schema: which fields are filled in, how many
vehicles/trips are in a snapshot, and how often the feed timestamps change.

Run:  python -m src.inspect_feed              (one snapshot of each feed)
      python -m src.inspect_feed --polls 5    (also poll vehicle positions 5x, 15 s apart)
      python -m src.inspect_feed --save       (keep raw .pb files in data/raw/ for test fixtures)
"""

import argparse
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from . import feeds

RAW_DIR = Path(__file__).resolve().parent.parent / "data" / "raw"


def ts(epoch: int) -> str:
    if not epoch:
        return "-"
    return datetime.fromtimestamp(epoch, timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")


def fill_rate(counter: Counter, total: int) -> str:
    return "\n".join(f"    {name:<28} {n:>5}/{total} ({100 * n / total:.0f}%)" for name, n in counter.most_common())


def header(msg, raw_len: int) -> None:
    age = int(time.time()) - msg.header.timestamp if msg.header.timestamp else None
    print(f"  GTFS-RT version {msg.header.gtfs_realtime_version}, {len(msg.entity)} entities, {raw_len:,} bytes")
    print(f"  feed timestamp {ts(msg.header.timestamp)} (age {age} s)")


def inspect_vehicles(msg) -> None:
    fields, routes, statuses = Counter(), Counter(), Counter()
    ages = []
    now = int(time.time())
    vehicles = [e.vehicle for e in msg.entity if e.HasField("vehicle")]
    for v in vehicles:
        for name in ("trip", "vehicle", "position", "current_stop_sequence", "stop_id",
                     "current_status", "timestamp", "congestion_level", "occupancy_status"):
            if v.HasField(name):
                fields[name] += 1
        for name in ("trip_id", "route_id", "direction_id", "start_time", "start_date"):
            if v.trip.HasField(name):
                fields[f"trip.{name}"] += 1
        for name in ("id", "label"):
            if v.vehicle.HasField(name):
                fields[f"vehicle.{name}"] += 1
        for name in ("latitude", "longitude", "bearing", "speed", "odometer"):
            if v.position.HasField(name):
                fields[f"position.{name}"] += 1
        routes[v.trip.route_id or "(none)"] += 1
        statuses[v.current_status] += 1
        if v.timestamp:
            ages.append(now - v.timestamp)
    if not vehicles:
        print("  no vehicles in feed")
        return
    print("  field fill rates:")
    print(fill_rate(fields, len(vehicles)))
    print(f"  distinct routes: {len(routes)} -> {dict(sorted(routes.items()))}")
    print(f"  current_status counts: {dict(statuses)}")
    if ages:
        ages.sort()
        print(f"  vehicle timestamp age (s): min {ages[0]}, median {ages[len(ages) // 2]}, max {ages[-1]}")
    print("  sample entity:")
    print("    " + str(vehicles[0]).replace("\n", "\n    ").rstrip())


def inspect_trip_updates(msg) -> None:
    updates = [e.trip_update for e in msg.entity if e.HasField("trip_update")]
    if not updates:
        print("  no trip updates in feed")
        return
    fields = Counter()
    stus = 0
    delays = []
    rel = Counter()
    for tu in updates:
        for name in ("trip_id", "route_id", "direction_id", "start_time", "start_date", "schedule_relationship"):
            if tu.trip.HasField(name):
                fields[f"trip.{name}"] += 1
        for name in ("vehicle", "timestamp", "delay"):
            if tu.HasField(name):
                fields[name] += 1
        rel[tu.trip.schedule_relationship] += 1
        stus += len(tu.stop_time_update)
        for stu in tu.stop_time_update:
            for kind in ("arrival", "departure"):
                if stu.HasField(kind):
                    ev = getattr(stu, kind)
                    if ev.HasField("delay"):
                        fields[f"stu.{kind}.delay"] += 1
                        delays.append(ev.delay)
                    if ev.HasField("time"):
                        fields[f"stu.{kind}.time"] += 1
    print(f"  {len(updates)} trip updates, {stus:,} stop_time_updates ({stus / len(updates):.1f} per trip)")
    print("  field counts (trip-level out of trips, stu.* out of stop_time_updates):")
    print("\n".join(f"    {k:<28} {v:>6}" for k, v in fields.most_common()))
    print(f"  trip schedule_relationship counts: {dict(rel)}")
    if delays:
        delays.sort()
        print(f"  stop delays (s): min {delays[0]}, median {delays[len(delays) // 2]}, max {delays[-1]}, "
              f"zero {sum(d == 0 for d in delays)}/{len(delays)}")
    print("  sample trip update (first 2 stop_time_updates):")
    sample = type(updates[0])()
    sample.CopyFrom(updates[0])
    del sample.stop_time_update[2:]
    print("    " + str(sample).replace("\n", "\n    ").rstrip())


def inspect_alerts(msg) -> None:
    alerts = [e.alert for e in msg.entity if e.HasField("alert")]
    print(f"  {len(alerts)} alerts")
    for a in alerts[:3]:
        text = a.header_text.translation[0].text if a.header_text.translation else "(no header)"
        print(f"    - {text[:100]}")


def poll_vehicles(polls: int, interval: int) -> None:
    print(f"\n== polling vehicle_positions {polls}x every {interval}s")
    prev = None
    for i in range(polls):
        msg = feeds.fetch("vehicle_positions")
        snap = {e.vehicle.vehicle.id: (e.vehicle.timestamp, e.vehicle.position.latitude,
                                       e.vehicle.position.longitude) for e in msg.entity}
        line = f"  poll {i + 1}: feed ts {ts(msg.header.timestamp)}, {len(snap)} vehicles"
        if prev is not None:
            moved = sum(1 for vid, s in snap.items() if vid in prev and s[1:] != prev[vid][1:])
            new_ts = sum(1 for vid, s in snap.items() if vid in prev and s[0] != prev[vid][0])
            line += f", {new_ts} new vehicle timestamps, {moved} moved"
        print(line)
        prev = snap
        if i < polls - 1:
            time.sleep(interval)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--polls", type=int, default=0, help="extra vehicle-position polls to measure update rate")
    ap.add_argument("--interval", type=int, default=15, help="seconds between polls")
    ap.add_argument("--save", action="store_true", help="save raw .pb snapshots to data/raw/")
    args = ap.parse_args()

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    for name, inspect in (("vehicle_positions", inspect_vehicles),
                          ("trip_updates", inspect_trip_updates),
                          ("alerts", inspect_alerts)):
        print(f"\n== {name}: {feeds.FEEDS[name]}")
        raw = feeds.fetch_raw(name)
        if args.save:
            RAW_DIR.mkdir(parents=True, exist_ok=True)
            (RAW_DIR / f"{name}-{stamp}.pb").write_bytes(raw)
        msg = feeds.parse(raw)
        header(msg, len(raw))
        inspect(msg)

    if args.polls:
        poll_vehicles(args.polls, args.interval)


if __name__ == "__main__":
    main()
