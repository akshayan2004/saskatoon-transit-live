import L from 'leaflet'
import { useEffect, useMemo, useRef } from 'react'
import { Marker, Popup } from 'react-leaflet'
import type { Vehicle } from './api'
import { ageText, FALLBACK_COLOR, readableText, secondsSince } from './format'
import { useNow } from './useNow'

const escapeHtml = (s: string) =>
  s.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`)

function busIcon(label: string, bg: string): L.DivIcon {
  return L.divIcon({
    className: 'bus-marker',
    html: `<div class="bus" style="--route:${bg};--route-fg:${readableText(bg)}">` +
      `<div class="bus-heading"></div><span>${escapeHtml(label)}</span></div>`,
    iconSize: [28, 28],
    iconAnchor: [14, 14],
    popupAnchor: [0, -16],
  })
}

/** Rendered only while the popup is open, so the 1 s timer runs only then. */
function Ago({ iso }: { iso: string }) {
  return <>{ageText(secondsSince(iso, useNow(1000)))} ago</>
}

/** A bus: a route-coloured disc with the route number and a heading arrow. The icon is
 *  only rebuilt when the route changes; position updates move the same element, so the
 *  CSS transition in index.css glides it to the new spot instead of jumping. */
export function BusMarker({ vehicle }: { vehicle: Vehicle }) {
  const ref = useRef<L.Marker>(null)
  const label = vehicle.route_short_name ?? '?'
  const color = vehicle.route_color ?? FALLBACK_COLOR
  const icon = useMemo(() => busIcon(label, color), [label, color])
  const { bearing } = vehicle

  useEffect(() => {
    const arrow = ref.current?.getElement()?.querySelector<HTMLElement>('.bus-heading')
    if (!arrow) return
    arrow.style.display = bearing === null ? 'none' : ''
    arrow.style.transform = `rotate(${bearing ?? 0}deg)`
  }, [bearing, icon])

  return (
    <Marker ref={ref} position={[vehicle.lat, vehicle.lon]} icon={icon}
            title={`Route ${label}${vehicle.headsign ? ` to ${vehicle.headsign}` : ''}`}>
      <Popup>
        <div className="popup">
          <div className="popup-title">
            <span className="chip" style={{ background: color, color: readableText(color) }}>{label}</span>
            {vehicle.headsign ?? 'Not in service'}
          </div>
          <div className="muted">
            Bus {vehicle.label ?? vehicle.vehicle_id}
            {vehicle.speed_kmh !== null && ` · ${Math.round(vehicle.speed_kmh)} km/h`}
            {' · reported '}<Ago iso={vehicle.reported_at} />
          </div>
        </div>
      </Popup>
    </Marker>
  )
}
