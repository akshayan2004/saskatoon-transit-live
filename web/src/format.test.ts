import { describe, expect, it } from 'vitest'
import { wsUrl } from './api'
import { ageText, arrivalText, backoffDelay, clockTime, delayText, readableText } from './format'

const NOW = Date.parse('2026-12-09T18:00:00Z') // noon in Saskatoon

describe('ageText', () => {
  it('uses seconds, minutes, then hours', () => {
    expect(ageText(0)).toBe('0 s')
    expect(ageText(59.4)).toBe('59 s')
    expect(ageText(60)).toBe('1 min')
    expect(ageText(3599)).toBe('59 min')
    expect(ageText(7300)).toBe('2 h')
    expect(ageText(-3)).toBe('0 s') // client clock slightly behind the server
  })
})

describe('arrivalText', () => {
  it('says Due under a minute, minutes within the hour, else the Saskatoon clock time', () => {
    expect(arrivalText('2026-12-09T18:00:30Z', NOW)).toBe('Due')
    expect(arrivalText('2026-12-09T17:59:00Z', NOW)).toBe('Due') // just passed
    expect(arrivalText('2026-12-09T18:07:59Z', NOW)).toBe('7 min')
    expect(arrivalText('2026-12-09T19:30:00Z', NOW)).toBe(clockTime('2026-12-09T19:30:00Z'))
  })

  it('shows times in Saskatoon (UTC-6), not the browser zone', () => {
    expect(clockTime('2026-12-09T19:30:00Z')).toMatch(/^1:30\s?p\.?m\.?$/i)
  })
})

describe('delayText', () => {
  it('rounds to minutes and treats under 30 s as on time', () => {
    expect(delayText(null)).toBeNull()
    expect(delayText(25)).toBe('On time')
    expect(delayText(-29)).toBe('On time')
    expect(delayText(120)).toBe('2 min late')
    expect(delayText(-95)).toBe('2 min early')
  })
})

describe('backoffDelay', () => {
  it('doubles from 1 s and caps at 30 s, plus up to 25% jitter', () => {
    expect([0, 1, 2, 3, 4, 5, 10].map((a) => backoffDelay(a, () => 0)))
      .toEqual([1000, 2000, 4000, 8000, 16000, 30000, 30000])
    expect(backoffDelay(0, () => 1)).toBe(1250)
    expect(backoffDelay(20, () => 1)).toBe(37500)
  })
})

describe('readableText', () => {
  it('picks white or black by contrast, whatever the feed says', () => {
    expect(readableText('#000080')).toBe('#ffffff') // regular routes: navy (feed says black text)
    expect(readableText('#FF8040')).toBe('#000000') // orange
    expect(readableText('#008000')).toBe('#ffffff') // green
    expect(readableText('#FFFF00')).toBe('#000000')
    expect(readableText(null)).toBe('#ffffff')
    expect(readableText('not a colour')).toBe('#ffffff')
  })
})

describe('wsUrl', () => {
  const page = { protocol: 'http:', host: 'localhost:5173' }
  it('builds ws:// or wss:// from a relative or absolute API base', () => {
    expect(wsUrl('/api', '/ws/vehicles', page)).toBe('ws://localhost:5173/api/ws/vehicles')
    expect(wsUrl('/api', '/ws/vehicles', { protocol: 'https:', host: 'bus.example.ca' }))
      .toBe('wss://bus.example.ca/api/ws/vehicles')
    expect(wsUrl('https://api.example.ca/', '/ws/vehicles', page)).toBe('wss://api.example.ca/ws/vehicles')
    expect(wsUrl('http://127.0.0.1:8000', '/ws/vehicles', page)).toBe('ws://127.0.0.1:8000/ws/vehicles')
  })
})
