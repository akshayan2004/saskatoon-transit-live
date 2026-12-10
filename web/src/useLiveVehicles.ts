import { useEffect, useState } from 'react'
import type { LiveVehicles } from './api'
import { backoffDelay } from './format'

export type LiveStatus = 'connecting' | 'live' | 'reconnecting'

/** Live bus positions pushed over /ws/vehicles. Reconnects with backoff when the
 *  connection drops (API restart, network change, server full); keeps showing the
 *  last positions meanwhile. */
export function useLiveVehicles(url: string): { data: LiveVehicles | null; status: LiveStatus } {
  const [data, setData] = useState<LiveVehicles | null>(null)
  const [status, setStatus] = useState<LiveStatus>('connecting')

  useEffect(() => {
    let ws: WebSocket | null = null
    let timer: ReturnType<typeof setTimeout> | undefined
    let attempt = 0
    let stopped = false

    const connect = () => {
      ws = new WebSocket(url)
      ws.onmessage = (event) => {
        const msg = JSON.parse(event.data as string)
        if (msg.type !== 'vehicles') return
        attempt = 0
        setData(msg as LiveVehicles)
        setStatus('live')
      }
      ws.onclose = () => {
        if (stopped) return
        setStatus('reconnecting')
        timer = setTimeout(connect, backoffDelay(attempt++))
      }
    }

    connect()
    return () => {
      stopped = true
      clearTimeout(timer)
      ws?.close()
    }
  }, [url])

  return { data, status }
}
