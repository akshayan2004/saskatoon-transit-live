"""Saskatoon Transit GTFS-Realtime feeds: URLs, fetching and parsing."""

import requests
from google.transit import gtfs_realtime_pb2

BASE_URL = "https://saskprdtmgtfs.sasktrpcloud.com/TMGTFSRealTimeWebService"

FEEDS = {
    "vehicle_positions": f"{BASE_URL}/Vehicle/VehiclePositions.pb",
    "trip_updates": f"{BASE_URL}/TripUpdate/TripUpdates.pb",
    "alerts": f"{BASE_URL}/Alert/Alerts.pb",
}

USER_AGENT = "saskatoon-transit-live/0.1 (portfolio project)"

# Normal fetches are ~3 KB (positions) and ~200 KB (trip updates).
# Anything far bigger means a broken or hostile server: refuse it.
MAX_BYTES = 5_000_000
ALLOWED_TYPES = ("application/x-protobuf", "application/octet-stream", "application/protobuf")

_session = requests.Session()
_session.headers["User-Agent"] = USER_AGENT


class FeedError(Exception):
    """The feed answered, but not with something we accept."""


def fetch_raw(feed: str, timeout: float = 20.0) -> bytes:
    """Download one feed and return the raw protobuf bytes (size and type checked)."""
    with _session.get(FEEDS[feed], timeout=timeout, stream=True) as resp:
        resp.raise_for_status()
        ctype = resp.headers.get("Content-Type", "").split(";")[0].strip().lower()
        if ctype not in ALLOWED_TYPES:
            raise FeedError(f"{feed}: unexpected Content-Type {ctype!r}")
        declared = resp.headers.get("Content-Length")
        if declared and declared.isdigit() and int(declared) > MAX_BYTES:
            raise FeedError(f"{feed}: Content-Length {declared} over {MAX_BYTES} byte limit")
        buf = bytearray()
        for chunk in resp.iter_content(chunk_size=65536):
            buf.extend(chunk)
            if len(buf) > MAX_BYTES:
                raise FeedError(f"{feed}: response over {MAX_BYTES} byte limit")
        return bytes(buf)


def parse(raw: bytes) -> gtfs_realtime_pb2.FeedMessage:
    """Parse raw protobuf bytes into a GTFS-Realtime FeedMessage."""
    msg = gtfs_realtime_pb2.FeedMessage()
    msg.ParseFromString(raw)
    return msg


def fetch(feed: str, timeout: float = 20.0) -> gtfs_realtime_pb2.FeedMessage:
    return parse(fetch_raw(feed, timeout))
