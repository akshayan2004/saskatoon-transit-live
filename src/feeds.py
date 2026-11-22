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


def fetch_raw(feed: str, timeout: float = 20.0) -> bytes:
    """Download one feed and return the raw protobuf bytes."""
    resp = requests.get(FEEDS[feed], timeout=timeout, headers={"User-Agent": USER_AGENT})
    resp.raise_for_status()
    return resp.content


def parse(raw: bytes) -> gtfs_realtime_pb2.FeedMessage:
    """Parse raw protobuf bytes into a GTFS-Realtime FeedMessage."""
    msg = gtfs_realtime_pb2.FeedMessage()
    msg.ParseFromString(raw)
    return msg


def fetch(feed: str, timeout: float = 20.0) -> gtfs_realtime_pb2.FeedMessage:
    return parse(fetch_raw(feed, timeout))
