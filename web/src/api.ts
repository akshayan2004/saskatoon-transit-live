// Types and calls for the FastAPI backend (src/api/models.py). All times are UTC ISO strings.

export interface Route {
  route_id: string
  short_name: string | null
  long_name: string | null
  color: string | null
  text_color: string | null
}

export interface Shape {
  shape_id: string
  direction_id: number | null
  headsign: string | null
  trips: number
  points: [number, number][]
}

export interface RouteShapes {
  route: Route
  shapes: Shape[]
}

export interface Stop {
  stop_id: string
  stop_code: string | null
  name: string | null
  lat: number
  lon: number
}

export interface Vehicle {
  vehicle_id: string
  label: string | null
  trip_id: string | null
  route_id: string | null
  route_short_name: string | null
  route_color: string | null
  route_text_color: string | null
  headsign: string | null
  lat: number
  lon: number
  bearing: number | null
  speed_kmh: number | null
  reported_at: string
  age_s: number
}

export interface LiveVehicles {
  as_of: string | null
  count: number
  vehicles: Vehicle[]
}

export interface Arrival {
  trip_id: string
  route_id: string | null
  route_short_name: string | null
  route_color: string | null
  route_text_color: string | null
  headsign: string | null
  vehicle_id: string | null
  is_realtime: boolean
  skipped: boolean
  scheduled_arrival: string | null
  predicted_arrival: string | null
  expected_arrival: string
  delay_s: number | null
}

export interface StopArrivals {
  stop: Stop
  as_of: string | null
  arrivals: Arrival[]
}

// Same-origin by default: Vite (dev) and the web server (compose) proxy /api to FastAPI.
export const API_BASE: string = import.meta.env.VITE_API_BASE ?? '/api'

/** WebSocket URL for a path under the API base, which may be relative ('/api') or absolute. */
export function wsUrl(base: string, path: string, page: { protocol: string; host: string }): string {
  const url = /^https?:\/\//.test(base) ? new URL(base) : new URL(base, `${page.protocol}//${page.host}`)
  url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:'
  return url.toString().replace(/\/$/, '') + path
}

async function get<T>(path: string, signal?: AbortSignal): Promise<T> {
  const res = await fetch(API_BASE + path, { signal })
  if (!res.ok) throw new Error(`${path}: HTTP ${res.status}`)
  return res.json() as Promise<T>
}

const enc = encodeURIComponent

export const api = {
  routes: (signal?: AbortSignal) => get<Route[]>('/routes', signal),
  routeShapes: (id: string, signal?: AbortSignal) => get<RouteShapes>(`/routes/${enc(id)}/shapes`, signal),
  routeStops: (id: string, signal?: AbortSignal) => get<Stop[]>(`/routes/${enc(id)}/stops`, signal),
  stops: (signal?: AbortSignal) => get<Stop[]>('/stops', signal),
  arrivals: (stopId: string, limit = 6, signal?: AbortSignal) =>
    get<StopArrivals>(`/stops/${enc(stopId)}/arrivals?limit=${limit}`, signal),
}
