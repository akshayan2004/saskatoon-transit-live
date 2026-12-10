import L from 'leaflet'
import { useEffect, useMemo, useState } from 'react'
import { CircleMarker, MapContainer, Polyline, Popup, TileLayer, useMap, useMapEvents } from 'react-leaflet'
import { api, API_BASE, wsUrl, type Route, type Shape, type Stop } from './api'
import { BusMarker } from './BusMarker'
import { FALLBACK_COLOR } from './format'
import { Sidebar } from './Sidebar'
import { StopArrivals } from './StopArrivals'
import { useLiveVehicles } from './useLiveVehicles'

const SASKATOON: [number, number] = [52.1332, -106.67]
const LIVE_URL = wsUrl(API_BASE, '/ws/vehicles', window.location)
const ALL_STOPS_ZOOM = 15   // ~1,400 stops: only worth drawing when zoomed in
const ROUTE_STOPS_ZOOM = 13

interface RouteDetail {
  routeId: string
  shapes: Shape[]
  stops: Stop[]
}

function ZoomWatcher({ onZoom }: { onZoom: (zoom: number) => void }) {
  useMapEvents({ zoomend: (e) => onZoom(e.target.getZoom()) })
  return null
}

function FitToShapes({ shapes }: { shapes: Shape[] }) {
  const map = useMap()
  useEffect(() => {
    const points = shapes.flatMap((s) => s.points)
    if (points.length) map.fitBounds(L.latLngBounds(points), { padding: [40, 40], maxZoom: 15 })
  }, [shapes, map])
  return null
}

export default function App() {
  const { data: live, status } = useLiveVehicles(LIVE_URL)
  const [routes, setRoutes] = useState<Route[] | null>(null)
  const [routesError, setRoutesError] = useState(false)
  const [selected, setSelected] = useState<string | null>(null)
  const [detail, setDetail] = useState<RouteDetail | null>(null)
  const [allStops, setAllStops] = useState<Stop[] | null>(null)
  const [openStop, setOpenStop] = useState<Stop | null>(null)
  const [zoom, setZoom] = useState(12)

  useEffect(() => {
    const ctrl = new AbortController()
    api.routes(ctrl.signal).then(setRoutes).catch((e: unknown) => {
      if (!ctrl.signal.aborted) { console.error(e); setRoutesError(true) }
    })
    return () => ctrl.abort()
  }, [])

  const selectRoute = (routeId: string | null) => {
    setSelected(routeId)
    setOpenStop(null)
  }

  useEffect(() => {
    if (selected === null) return
    const ctrl = new AbortController()
    Promise.all([api.routeShapes(selected, ctrl.signal), api.routeStops(selected, ctrl.signal)])
      .then(([shapes, stops]) => setDetail({ routeId: selected, shapes: shapes.shapes, stops }))
      .catch((e: unknown) => { if (!ctrl.signal.aborted) console.error(e) })
    return () => ctrl.abort()
  }, [selected])

  const wantAllStops = selected === null && zoom >= ALL_STOPS_ZOOM
  useEffect(() => {
    if (!wantAllStops || allStops !== null) return
    const ctrl = new AbortController()
    api.stops(ctrl.signal).then(setAllStops).catch((e: unknown) => {
      if (!ctrl.signal.aborted) console.error(e)
    })
    return () => ctrl.abort()
  }, [wantAllStops, allStops])

  const route = routes?.find((r) => r.route_id === selected) ?? null
  const routeColor = route?.color ?? FALLBACK_COLOR
  const shown = detail && detail.routeId === selected ? detail : null
  const vehicles = useMemo(
    () => (live?.vehicles ?? []).filter((v) => selected === null || v.route_id === selected),
    [live, selected])
  const stops = shown ? (zoom >= ROUTE_STOPS_ZOOM ? shown.stops : []) : (wantAllStops ? allStops ?? [] : [])

  return (
    <div className="app">
      <Sidebar routes={routes} routesError={routesError} live={live} status={status}
               selected={selected} onSelect={selectRoute} />
      <MapContainer className="map" center={SASKATOON} zoom={12} minZoom={10} preferCanvas>
        <TileLayer url="https://tile.openstreetmap.org/{z}/{x}/{y}.png" maxZoom={19}
                   attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors' />
        <ZoomWatcher onZoom={setZoom} />
        {shown && <FitToShapes shapes={shown.shapes} />}
        {shown?.shapes.map((s) => (
          <Polyline key={`casing-${s.shape_id}`} positions={s.points} interactive={false}
                    pathOptions={{ color: '#ffffff', weight: 8, opacity: 0.9 }} />
        ))}
        {shown?.shapes.map((s) => (
          <Polyline key={s.shape_id} positions={s.points} interactive={false}
                    pathOptions={{ color: routeColor, weight: 4, opacity: 0.85 }} />
        ))}
        {stops.map((s) => (
          <CircleMarker key={s.stop_id} center={[s.lat, s.lon]} radius={shown ? 5 : 4}
                        pathOptions={{ color: shown ? routeColor : '#6b7280', weight: 2,
                                       fillColor: '#ffffff', fillOpacity: 1 }}
                        eventHandlers={{ click: () => setOpenStop(s) }} />
        ))}
        {vehicles.map((v) => <BusMarker key={v.vehicle_id} vehicle={v} />)}
        {openStop && (
          <Popup key={openStop.stop_id} position={[openStop.lat, openStop.lon]}
                 eventHandlers={{ remove: () => setOpenStop(null) }}>
            <StopArrivals stop={openStop} />
          </Popup>
        )}
      </MapContainer>
    </div>
  )
}
