import { useEffect, useState } from 'react'
import { api, type Stop, type StopArrivals as Arrivals } from './api'
import { useNow } from './useNow'
import { arrivalText, clockTime, delayText, FALLBACK_COLOR, readableText } from './format'

const REFRESH_MS = 30_000 // the logger fetches predictions every 30 s

/** Popup body for a stop: the next buses, refreshed while the popup is open. */
export function StopArrivals({ stop }: { stop: Stop }) {
  const [data, setData] = useState<Arrivals | null>(null)
  const [error, setError] = useState(false)

  useEffect(() => {
    const ctrl = new AbortController()
    const load = () =>
      api.arrivals(stop.stop_id, 6, ctrl.signal)
        .then((d) => { setData(d); setError(false) })
        .catch((e: unknown) => { if (!ctrl.signal.aborted) { console.error(e); setError(true) } })
    load()
    const timer = setInterval(load, REFRESH_MS)
    return () => { ctrl.abort(); clearInterval(timer) }
  }, [stop.stop_id])

  const now = useNow(15_000)
  return (
    <div className="popup arrivals">
      <div className="popup-title">{stop.name ?? 'Stop'}</div>
      <div className="muted">Stop {stop.stop_code ?? stop.stop_id}</div>
      {error && !data && <p className="error">Could not load arrivals.</p>}
      {!data && !error && <p className="muted">Loading…</p>}
      {data && data.arrivals.length === 0 && (
        <p className="muted">{data.as_of ? 'No buses in the next while.' : 'No live data yet.'}</p>
      )}
      {data && data.arrivals.length > 0 && (
        <ul>
          {data.arrivals.map((a) => {
            const color = a.route_color ?? FALLBACK_COLOR
            const delay = a.is_realtime ? delayText(a.delay_s) : null
            return (
              <li key={`${a.trip_id}-${a.expected_arrival}`} className={a.skipped ? 'skipped' : undefined}>
                <span className="chip" style={{ background: color, color: readableText(color) }}>
                  {a.route_short_name ?? '?'}
                </span>
                <span className="arrival-main">
                  <span className="headsign">{a.headsign ?? 'Unknown'}</span>
                  <span className="muted">
                    {a.skipped ? 'Skips this stop (detour)'
                      : a.is_realtime ? <><span className="live-dot" />Live{delay && ` · ${delay}`}</>
                      : `Scheduled ${a.scheduled_arrival ? clockTime(a.scheduled_arrival) : ''}`}
                  </span>
                </span>
                <span className="arrival-time">{arrivalText(a.expected_arrival, now)}</span>
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}
