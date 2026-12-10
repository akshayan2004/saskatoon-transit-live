import { useMemo, useState } from 'react'
import type { LiveVehicles, Route } from './api'
import { ageText, FALLBACK_COLOR, readableText, secondsSince } from './format'
import type { LiveStatus } from './useLiveVehicles'
import { useNow } from './useNow'

const STALE_S = 90 // the logger fetches every 30 s: 3 missed fetches = delayed

function StatusLine({ live, status }: { live: LiveVehicles | null; status: LiveStatus }) {
  const now = useNow(1000)
  if (status === 'connecting') return <div className="status">Connecting…</div>
  if (status === 'reconnecting') {
    return <div className="status warn">Connection lost, reconnecting{live && ' (showing last positions)'}</div>
  }
  if (!live?.as_of) return <div className="status warn">No live data yet</div>
  const age = secondsSince(live.as_of, now)
  if (age > STALE_S) return <div className="status warn">No new data for {ageText(age)}</div>
  return (
    <div className="status ok">
      <span className="live-dot" />Live · {live.count} buses · updated {ageText(age)} ago
    </div>
  )
}

interface Props {
  routes: Route[] | null
  routesError: boolean
  live: LiveVehicles | null
  status: LiveStatus
  selected: string | null
  onSelect: (routeId: string | null) => void
}

export function Sidebar({ routes, routesError, live, status, selected, onSelect }: Props) {
  const [query, setQuery] = useState('')

  const busesByRoute = useMemo(() => {
    const counts = new Map<string, number>()
    for (const v of live?.vehicles ?? []) {
      if (v.route_id) counts.set(v.route_id, (counts.get(v.route_id) ?? 0) + 1)
    }
    return counts
  }, [live])

  const shown = useMemo(() => {
    const q = query.trim().toLowerCase()
    return (routes ?? []).filter((r) =>
      !q || r.short_name?.toLowerCase().startsWith(q) || r.long_name?.toLowerCase().includes(q))
  }, [routes, query])

  return (
    <aside className="sidebar">
      <header>
        <h1>Saskatoon Transit Live</h1>
        <StatusLine live={live} status={status} />
      </header>
      <input className="search" type="search" placeholder="Find a route (number or name)"
             value={query} onChange={(e) => setQuery(e.target.value)} aria-label="Find a route" />
      <ul className="routes" aria-label="Routes">
        <li>
          <button className={selected === null ? 'route active' : 'route'} onClick={() => onSelect(null)}>
            <span className="chip all">All</span>
            <span className="route-name">All routes</span>
            <span className="route-count">{live ? live.count : ''}</span>
          </button>
        </li>
        {shown.map((r) => {
          const color = r.color ?? FALLBACK_COLOR
          const buses = busesByRoute.get(r.route_id) ?? 0
          return (
            <li key={r.route_id}>
              <button className={selected === r.route_id ? 'route active' : 'route'}
                      onClick={() => onSelect(selected === r.route_id ? null : r.route_id)}>
                <span className="chip" style={{ background: color, color: readableText(color) }}>
                  {r.short_name ?? '?'}
                </span>
                <span className="route-name">{r.long_name ?? ''}</span>
                <span className="route-count" title={`${buses} on the road`}>{buses || ''}</span>
              </button>
            </li>
          )
        })}
        {routesError && <li className="error">Could not load routes. Is the API running?</li>}
        {routes === null && !routesError && <li className="muted">Loading routes…</li>}
      </ul>
      <footer className="muted">
        Data: City of Saskatoon GTFS-Realtime · map © OpenStreetMap contributors
      </footer>
    </aside>
  )
}
