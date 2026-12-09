"""Read-only HTTP API over the logged feeds and the static schedule.

Run locally:  uvicorn src.api.main:app --reload --port 8000
Docs:         http://localhost:8000/docs
Live push:    ws://localhost:8000/ws/vehicles[?route_id=...]  (see live.py)
"""

import asyncio
import re
from collections.abc import Iterator
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timezone

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Query, Request, WebSocket
from fastapi.responses import JSONResponse
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool, PoolTimeout

from .. import db
from . import models, queries
from .live import VehicleBroadcaster

FEED_FRESH_S = 120  # the logger polls every 30 s: 2 min without a good fetch = stale
_HEX = re.compile(r"[0-9A-Fa-f]{1,6}")


def _color(value: str | None) -> str | None:
    """GTFS colours are hex without '#', and this feed shortens black to '0'."""
    value = (value or "").strip().lstrip("#")
    return f"#{value.zfill(6).upper()}" if _HEX.fullmatch(value) else None


def _route(row: dict) -> models.Route:
    return models.Route(
        route_id=row["route_id"],
        short_name=row["route_short_name"],
        long_name=row["route_long_name"],
        color=_color(row["route_color"]),
        text_color=_color(row["route_text_color"]),
    )


def _stop(row: dict) -> models.Stop:
    return models.Stop(stop_id=row["stop_id"], stop_code=row["stop_code"], name=row["stop_name"],
                       lat=row["lat"], lon=row["lon"])


def _last_ok(conn: psycopg.Connection, feed: str) -> datetime | None:
    return conn.execute(queries.LAST_OK_FETCH, {"feed": feed}).fetchone()["last_ok"]


def _live_vehicles(conn: psycopg.Connection, route_id: str | None = None,
                   max_age_s: int = 120) -> models.LiveVehicles:
    rows = conn.execute(queries.LIVE_VEHICLES,
                        {"route_id": route_id, "max_age_s": max_age_s}).fetchall()
    vehicles = [
        models.Vehicle(
            vehicle_id=r["vehicle_id"], label=r["vehicle_label"], trip_id=r["trip_id"],
            route_id=r["route_id"], route_short_name=r["route_short_name"],
            route_color=_color(r["route_color"]), route_text_color=_color(r["route_text_color"]),
            # The feed sends 32-bit floats: 6 decimals (~10 cm) drops the float noise.
            headsign=r["headsign"], lat=round(r["lat"], 6), lon=round(r["lon"], 6),
            bearing=r["bearing"],
            speed_kmh=None if r["speed_mps"] is None else round(r["speed_mps"] * 3.6, 1),
            reported_at=r["reported_at"], age_s=r["age_s"],
        )
        for r in rows
    ]
    return models.LiveVehicles(as_of=_last_ok(conn, "vehicle_positions"),
                               count=len(vehicles), vehicles=vehicles)


def create_app(dbname: str | None = None, pool_timeout: float = 5,
               push_interval_s: float = 15, max_ws_clients: int = 500) -> FastAPI:
    """dbname: database to serve (tests pass their own); default POSTGRES_DB.
    pool_timeout: seconds a request waits for a connection before answering 503.
    push_interval_s: how often /ws/vehicles checks for a new feed fetch.
    max_ws_clients: open /ws/vehicles connections allowed at once."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        pool = ConnectionPool(db.conninfo(dbname), min_size=1, max_size=10, timeout=pool_timeout,
                              kwargs={"autocommit": True, "row_factory": dict_row}, open=True)

        def fetch_all_live() -> models.LiveVehicles:
            with pool.connection() as conn:
                return _live_vehicles(conn)

        broadcaster = VehicleBroadcaster(fetch_all_live, interval_s=push_interval_s,
                                         max_clients=max_ws_clients)
        app.state.pool = pool
        app.state.broadcaster = broadcaster
        task = asyncio.create_task(broadcaster.run())
        yield
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        pool.close()

    app = FastAPI(
        title="Saskatoon Transit Live API",
        version="0.2.0",
        description="Live bus positions, routes, stops and arrival predictions for Saskatoon Transit, "
                    "from the city's GTFS-Realtime feeds.\n\n"
                    "Live updates: WebSocket `/ws/vehicles` (optional `?route_id=`) sends the "
                    "`/vehicles/live` body plus `\"type\": \"vehicles\"` on connect and after "
                    "every new feed fetch.",
        lifespan=lifespan,
    )

    def get_conn(request: Request) -> Iterator[psycopg.Connection]:
        with request.app.state.pool.connection() as conn:
            yield conn

    @app.exception_handler(PoolTimeout)
    @app.exception_handler(psycopg.OperationalError)
    async def db_unavailable(request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": "database unavailable"})

    @app.get("/health", response_model=models.Health, tags=["meta"])
    def health(request: Request):
        """Database reachable, and how long since each feed was last fetched successfully."""
        try:
            with request.app.state.pool.connection() as conn:
                last = {feed: _last_ok(conn, feed) for feed in ("vehicle_positions", "trip_updates")}
        except (PoolTimeout, psycopg.OperationalError):
            return JSONResponse(status_code=503,
                                content={"status": "down", "database": False, "feeds": {}})
        now = datetime.now(timezone.utc)
        feeds = {}
        for feed, ts in last.items():
            age = int((now - ts).total_seconds()) if ts else None
            feeds[feed] = models.FeedHealth(last_ok=ts, age_s=age,
                                            fresh=age is not None and age <= FEED_FRESH_S)
        status = "ok" if all(f.fresh for f in feeds.values()) else "stale"
        return models.Health(status=status, database=True, feeds=feeds)

    @app.get("/routes", response_model=list[models.Route], tags=["schedule"])
    def list_routes(conn: psycopg.Connection = Depends(get_conn)):
        """All routes in the current schedule, by route number."""
        return [_route(r) for r in conn.execute(queries.ROUTES)]

    def _get_route(conn: psycopg.Connection, route_id: str) -> models.Route:
        row = conn.execute(queries.ROUTE, {"route_id": route_id}).fetchone()
        if row is None:
            raise HTTPException(404, f"route {route_id} not found")
        return _route(row)

    @app.get("/routes/{route_id}/shapes", response_model=models.RouteShapes, tags=["schedule"])
    def route_shapes(route_id: str, conn: psycopg.Connection = Depends(get_conn)):
        """The paths a route's buses drive, for drawing on a map (most-used first)."""
        route = _get_route(conn, route_id)
        shapes = conn.execute(queries.ROUTE_SHAPES, {"route_id": route_id}).fetchall()
        points: dict[str, list[tuple[float, float]]] = {s["shape_id"]: [] for s in shapes}
        for p in conn.execute(queries.SHAPE_POINTS, {"shape_ids": list(points)}):
            points[p["shape_id"]].append((p["lat"], p["lon"]))
        return models.RouteShapes(route=route, shapes=[
            models.Shape(shape_id=s["shape_id"], direction_id=s["direction_id"],
                         headsign=s["headsign"], trips=s["trips"], points=points[s["shape_id"]])
            for s in shapes
        ])

    @app.get("/routes/{route_id}/stops", response_model=list[models.Stop], tags=["schedule"])
    def route_stops(route_id: str, conn: psycopg.Connection = Depends(get_conn)):
        """Every stop served by the route (either direction), by name."""
        _get_route(conn, route_id)
        return [_stop(r) for r in conn.execute(queries.ROUTE_STOPS, {"route_id": route_id})]

    @app.get("/stops", response_model=list[models.Stop], tags=["schedule"])
    def list_stops(conn: psycopg.Connection = Depends(get_conn)):
        """All stops in the current schedule."""
        return [_stop(r) for r in conn.execute(queries.STOPS)]

    def _get_stop(conn: psycopg.Connection, stop_id: str) -> models.Stop:
        row = conn.execute(queries.STOP, {"stop_id": stop_id}).fetchone()
        if row is None:
            raise HTTPException(404, f"stop {stop_id} not found")
        return _stop(row)

    @app.get("/stops/{stop_id}", response_model=models.StopDetail, tags=["schedule"])
    def stop_detail(stop_id: str, conn: psycopg.Connection = Depends(get_conn)):
        """One stop and the routes that serve it."""
        stop = _get_stop(conn, stop_id)
        routes = [_route(r) for r in conn.execute(queries.STOP_ROUTES, {"stop_id": stop_id})]
        return models.StopDetail(**stop.model_dump(), routes=routes)

    @app.get("/stops/{stop_id}/arrivals", response_model=models.StopArrivals, tags=["live"])
    def stop_arrivals(stop_id: str, limit: int = Query(10, ge=1, le=50),
                      conn: psycopg.Connection = Depends(get_conn)):
        """Next buses at a stop, soonest first: real-time predictions where a bus is
        assigned, otherwise the schedule. Empty if the logger has not fetched recently."""
        stop = _get_stop(conn, stop_id)
        as_of = _last_ok(conn, "trip_updates")
        rows = [] if as_of is None else conn.execute(
            queries.STOP_ARRIVALS, {"stop_id": stop_id, "as_of": as_of, "limit": limit}).fetchall()
        arrivals = [models.Arrival(**{**r, "route_color": _color(r["route_color"]),
                                      "route_text_color": _color(r["route_text_color"])})
                    for r in rows]
        return models.StopArrivals(stop=stop, as_of=as_of, arrivals=arrivals)

    @app.get("/vehicles/live", response_model=models.LiveVehicles, tags=["live"])
    def live_vehicles(route_id: str | None = None,
                      max_age_s: int = Query(120, ge=10, le=3600,
                                             description="Ignore buses silent for longer than this"),
                      conn: psycopg.Connection = Depends(get_conn)):
        """Latest position of every bus on the road (optionally one route)."""
        return _live_vehicles(conn, route_id, max_age_s)

    @app.websocket("/ws/vehicles")
    async def ws_vehicles(websocket: WebSocket, route_id: str | None = None):
        """Same body as /vehicles/live, pushed on connect and after each new feed fetch."""
        await websocket.app.state.broadcaster.serve(websocket, route_id)

    return app


app = create_app()
