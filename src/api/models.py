"""Response models: they define the JSON shape and the OpenAPI docs at /docs.
All times are UTC (ISO 8601); Saskatoon is UTC-6 all year (America/Regina)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class Route(BaseModel):
    route_id: str = Field(description="Internal id, the one the real-time feed uses")
    short_name: str | None = Field(description="Number shown on the bus, e.g. '8'")
    long_name: str | None
    color: str | None = Field(description="Hex colour like '#000080'")
    text_color: str | None


class Shape(BaseModel):
    shape_id: str
    direction_id: int | None
    headsign: str | None
    trips: int = Field(description="Scheduled trips using this path")
    points: list[tuple[float, float]] = Field(description="[lat, lon] pairs in travel order")


class RouteShapes(BaseModel):
    route: Route
    shapes: list[Shape]


class Stop(BaseModel):
    stop_id: str
    stop_code: str | None
    name: str | None
    lat: float
    lon: float


class StopDetail(Stop):
    routes: list[Route]


class Vehicle(BaseModel):
    vehicle_id: str
    label: str | None = Field(description="Bus number painted on the bus")
    trip_id: str | None
    route_id: str | None
    route_short_name: str | None
    route_color: str | None
    route_text_color: str | None
    headsign: str | None
    lat: float
    lon: float
    bearing: float | None = Field(description="Degrees clockwise from north")
    speed_kmh: float | None
    reported_at: datetime
    age_s: int = Field(description="Seconds since the bus reported this position")


class LiveVehicles(BaseModel):
    as_of: datetime | None = Field(description="Last successful vehicle feed fetch")
    count: int
    vehicles: list[Vehicle]


class VehiclesMessage(LiveVehicles):
    """What /ws/vehicles sends: the /vehicles/live body plus a message type."""
    type: Literal["vehicles"] = "vehicles"


class Arrival(BaseModel):
    trip_id: str
    route_id: str | None
    route_short_name: str | None
    route_color: str | None
    route_text_color: str | None
    headsign: str | None
    vehicle_id: str | None
    is_realtime: bool = Field(description="False: no bus assigned yet, the time is the schedule")
    skipped: bool = Field(description="The bus will not stop here (detour)")
    scheduled_arrival: datetime | None
    predicted_arrival: datetime | None
    expected_arrival: datetime = Field(description="Prediction if there is one, else the schedule")
    delay_s: int | None = Field(description="Predicted minus scheduled, seconds (negative = early)")


class StopArrivals(BaseModel):
    stop: Stop
    as_of: datetime | None = Field(description="Trip-updates snapshot the predictions come from")
    arrivals: list[Arrival]


class FeedHealth(BaseModel):
    last_ok: datetime | None
    age_s: int | None
    fresh: bool


class Health(BaseModel):
    status: str = Field(description="'ok', or 'stale' when a feed has not updated recently")
    database: bool
    feeds: dict[str, FeedHealth]
