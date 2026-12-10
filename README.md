# Saskatoon Transit Live

[![tests](https://github.com/akshayan2004/saskatoon-transit-live/actions/workflows/tests.yml/badge.svg)](https://github.com/akshayan2004/saskatoon-transit-live/actions/workflows/tests.yml)

A real-time map of every Saskatoon Transit bus. A Python logger polls the city's
GTFS-Realtime feeds every 30 seconds into PostgreSQL, a FastAPI backend serves routes,
stops and arrival predictions and pushes live positions over a WebSocket, and a React +
Leaflet map shows buses moving across the city. One `docker compose up` runs all of it.

![Live map of Saskatoon with every bus on the road](docs/screenshots/map.png)

## Features

- **Live buses**: every bus on the road in its route colour, with route number and heading,
  gliding to each new position as the feed updates. Status line shows how fresh the data is.
- **Routes**: pick a route (or search by number or name) to see its path, its stops and only
  its buses. The sidebar counts how many buses are out on each route.
- **Stop arrivals**: click a stop for the next buses: live predictions where a bus is assigned
  ("2 min late"), the schedule otherwise, and stops skipped by detours.
- **Resilient**: if the connection drops, the map keeps the last positions, says so, and
  reconnects with backoff. The API answers 503 (not a crash) when the database is down.
- **History**: everything the logger sees is kept, for later delay and reliability analysis.

![Route 8 with its stops and the next arrivals at 8th Street / Preston](docs/screenshots/route-stop-arrivals.png)

<img src="docs/screenshots/phone.png" alt="The map on a phone" width="260">

## How it works

```mermaid
flowchart LR
    feeds["City of Saskatoon<br/>GTFS-Realtime feeds"] -- "every 30 s" --> logger
    static["Open data portal<br/>static schedule CSVs"] -- "load_static" --> db
    logger["logger<br/>(Python)"] --> db[("PostgreSQL")]
    db --> api["api<br/>(FastAPI)"]
    api -- "REST + WebSocket" --> web["web<br/>(nginx + React/Leaflet)"]
    web --> browser["Browser"]
```

Four Docker Compose services: `db`, `logger`, `api` and `web`. nginx serves the built map
and forwards `/api` (REST and the WebSocket) to FastAPI, so the browser talks to one origin.

### Design notes

- **Storing predictions without 12M rows a day.** The trip-updates feed carries ~4,400 stop
  predictions per fetch. Stored raw at 2 fetches a minute that is ~12 million rows a day.
  Instead the logger upserts one row per stop event (service day, trip, stop) holding the
  first and the latest prediction. Once a bus passes a stop, the stop drops out of the feed and
  the last prediction approximates the actual arrival time.
- **Cleaning up the feed.** 48 of 133 trips appeared 2-3 times in one snapshot: a copy with a
  bus attached (real predictions), a schedule-only copy, and a detour copy that marks skipped
  stops. The logger keeps the real-time copy and never lets a schedule-only row overwrite it.
  The feed has no `delay` field, so delay is computed as predicted minus scheduled time.
- **One query, many clients.** A single background task reads the latest positions every
  15 seconds and fans the result out to every WebSocket client, so database load does not grow
  with the number of open maps. It pushes only when the logger made a new fetch, serialises each
  message once, and gives each client a one-slot mailbox: a slow client skips to the newest
  update instead of queueing old ones or holding up the others.
- **Schedule versions.** The static schedule (no GTFS zip, just seven CSV datasets) is
  loaded as a new version only when its content changes, and queries read the newest version.
  Checked against ~4,650 live stop events: route and trip ids match 100%, stop ids 99.8%.
- **Readable colours.** The feed lists black text on navy for regular routes, so the map picks
  black or white text by WCAG contrast instead of trusting it.

## Results

Measured on a laptop (Windows, Docker Desktop), December 2026:

| What | Result |
|---|---|
| Live buses tracked | 31-48 at a time (evenings), 54 routes, 1,375 stops |
| Logger cycle | 0.3-0.8 s per 30 s poll (both feeds) |
| Logged so far | 58,000 bus positions, 56,000 stop events (49,000 with live predictions), 65 MB |
| REST endpoints | 4-12 ms each, locally (3 runs per endpoint) |
| WebSocket message | ~9.4 KB for 32 buses; first message 40 ms after connecting |
| Fan-out | 200 simultaneous clients (one test process) all received each push within 24-39 ms of each other |
| Recovery | map back live 4.7 s after the API restarted; logger reconnects to Postgres in 5 s |
| Tests | 54 Python (pytest, against a real Postgres) + 7 frontend (Vitest), all run in CI |

## Run it

Requires Docker.

```bash
cp .env.example .env              # local database credentials
docker compose up -d --build      # db, logger, api, web
docker compose exec api python -m src.load_static      # load the static schedule (~20 s; re-run weekly)
```

- Map: http://localhost:8080
- API docs (OpenAPI): http://localhost:8080/api/docs
- Logger output: `docker compose logs -f logger` (one line per 30 s cycle)

The schema is created on the first start of an empty database volume. Live positions appear
within 30 seconds; route names, shapes and stops appear once the static schedule is loaded.

### Develop

```bash
python -m venv .venv && .venv/Scripts/pip install -r requirements.txt   # bin/ on Linux/macOS
docker compose up -d db logger
uvicorn src.api.main:app --reload --port 8000

cd web && npm install && npm run dev      # http://localhost:5173, proxies /api to :8000
```

Tests: `python -m pytest` (DB tests use a separate `transit_test` database and are skipped if
Postgres is not reachable) and `npm test && npm run lint && npm run build` in `web/`.
GitHub Actions runs the Python tests against a Postgres service, the frontend checks, and
builds both Docker images on every push.

## API

| Endpoint | Returns |
|---|---|
| `GET /health` | database status and how long since each feed was last fetched |
| `GET /routes` | all routes, by number |
| `GET /routes/{id}/shapes` | the paths a route's buses drive |
| `GET /routes/{id}/stops` | the stops a route serves |
| `GET /stops`, `GET /stops/{id}` | stops, and the routes serving one |
| `GET /stops/{id}/arrivals` | next buses at a stop (live prediction or schedule) |
| `GET /vehicles/live` | latest position of every bus (`?route_id=` to filter) |
| `WS /ws/vehicles` | the `/vehicles/live` body, pushed on connect and after each feed fetch |

Times are UTC (ISO 8601). Saskatoon is UTC-6 all year.

## Project layout

```
src/            logger: feed client, ingestion, poller, static schedule loader
src/api/        FastAPI app, SQL queries, response models, WebSocket broadcaster
sql/            schema (runs on first database start)
tests/          pytest suite, with real feed snapshots in tests/fixtures/
web/            React + TypeScript + Vite + Leaflet map, nginx config, Dockerfile
```

## Data

Real-time and schedule data: [City of Saskatoon / Saskatoon Transit](https://saskatoontransit.ca/node/562)
open data. Map tiles: © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors.
