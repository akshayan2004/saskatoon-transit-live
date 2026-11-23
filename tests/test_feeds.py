"""Download safety checks in feeds.fetch_raw, with a fake HTTP response."""

import pytest

from src import feeds


class FakeResponse:
    def __init__(self, body=b"\x0a\x00", ctype="application/x-protobuf", length=None, status=200):
        self.body, self.status = body, status
        self.headers = {"Content-Type": ctype}
        if length is not None:
            self.headers["Content-Length"] = str(length)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def raise_for_status(self):
        if self.status >= 400:
            raise feeds.requests.HTTPError(f"{self.status}")

    def iter_content(self, chunk_size):
        for i in range(0, len(self.body), chunk_size):
            yield self.body[i:i + chunk_size]


@pytest.fixture
def respond(monkeypatch):
    def set_response(**kwargs):
        monkeypatch.setattr(feeds._session, "get", lambda *a, **k: FakeResponse(**kwargs))
    return set_response


def test_returns_body(respond, vehicle_snapshot):
    respond(body=vehicle_snapshot)
    assert feeds.fetch_raw("vehicle_positions") == vehicle_snapshot


def test_content_type_with_charset_is_accepted(respond):
    respond(ctype="application/x-protobuf; charset=utf-8")
    assert feeds.fetch_raw("vehicle_positions") == b"\x0a\x00"


def test_rejects_html(respond):
    respond(body=b"<html>maintenance</html>", ctype="text/html")
    with pytest.raises(feeds.FeedError, match="Content-Type"):
        feeds.fetch_raw("vehicle_positions")


def test_rejects_declared_oversize(respond):
    respond(length=feeds.MAX_BYTES + 1)
    with pytest.raises(feeds.FeedError, match="Content-Length"):
        feeds.fetch_raw("vehicle_positions")


def test_rejects_oversize_body_without_length(respond, monkeypatch):
    monkeypatch.setattr(feeds, "MAX_BYTES", 100)
    respond(body=b"x" * 101)
    with pytest.raises(feeds.FeedError, match="limit"):
        feeds.fetch_raw("vehicle_positions")


def test_http_error_raises(respond):
    respond(status=503)
    with pytest.raises(feeds.requests.HTTPError):
        feeds.fetch_raw("vehicle_positions")
