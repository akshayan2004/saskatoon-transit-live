// Small pure helpers for display; unit-tested in format.test.ts.

const SASKATOON = 'America/Regina' // UTC-6 all year, no daylight saving

/** "5 s", "3 min", "2 h" */
export function ageText(seconds: number): string {
  const s = Math.max(0, Math.round(seconds))
  if (s < 60) return `${s} s`
  if (s < 3600) return `${Math.floor(s / 60)} min`
  return `${Math.floor(s / 3600)} h`
}

/** Seconds from `iso` to `now` (positive = in the past). */
export function secondsSince(iso: string, now: number): number {
  return (now - Date.parse(iso)) / 1000
}

/** When a bus is expected: "Due" under a minute, "7 min" within the hour, else the clock time. */
export function arrivalText(iso: string, now: number): string {
  const s = -secondsSince(iso, now)
  if (s < 60) return 'Due'
  if (s < 3600) return `${Math.floor(s / 60)} min`
  return clockTime(iso)
}

/** "6:42 p.m." style local Saskatoon time. */
export function clockTime(iso: string): string {
  return new Date(iso).toLocaleTimeString('en-CA', { timeZone: SASKATOON, hour: 'numeric', minute: '2-digit' })
}

/** "On time" within a minute either way, else "3 min late" / "2 min early". */
export function delayText(delayS: number | null): string | null {
  if (delayS === null) return null
  const min = Math.round(Math.abs(delayS) / 60)
  if (min < 1) return 'On time'
  return `${min} min ${delayS > 0 ? 'late' : 'early'}`
}

/** Reconnect wait: 1 s, 2 s, 4 s ... capped at 30 s, with up to 25% random jitter so
 *  clients that dropped together don't all come back in the same instant. */
export function backoffDelay(attempt: number, random: () => number = Math.random): number {
  const base = Math.min(30_000, 1000 * 2 ** Math.max(0, attempt))
  return Math.round(base * (1 + 0.25 * random()))
}

/** Black or white, whichever reads better on `bg` (WCAG relative luminance). The feed's own
 *  text colours can't be trusted: regular routes come as black text on navy. */
export function readableText(bg: string | null): string {
  const m = /^#?([0-9a-f]{6})$/i.exec(bg ?? '')
  if (!m) return '#ffffff'
  const [r, g, b] = [0, 2, 4].map((i) => {
    const c = parseInt(m[1].slice(i, i + 2), 16) / 255
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
  })
  const lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
  // Contrast with white is (1.05)/(lum+0.05); with black (lum+0.05)/0.05. Pick the larger.
  return 1.05 / (lum + 0.05) >= (lum + 0.05) / 0.05 ? '#ffffff' : '#000000'
}

export const FALLBACK_COLOR = '#4b5563'
