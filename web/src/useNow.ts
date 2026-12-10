import { useEffect, useState } from 'react'

/** The current time, re-rendering every `intervalMs` so "N s ago" labels keep counting. */
export function useNow(intervalMs: number): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), intervalMs)
    return () => clearInterval(t)
  }, [intervalMs])
  return now
}
