import { useEffect, useRef, useState } from 'react'
import type { SiteInfo } from '../api/types'
import { useT } from '../i18n'
import { HOUR, fmtHour, fmtHourRange, localDate, zonedParts, zonedToEpoch, parseDate } from '../lib/time'
import { useFilters } from '../state/filters'

/** Choix de l'heure affichée : date, heure, pas à pas, lecture automatique, retour au direct. */
export function TimeBar({ site }: { site: SiteInfo }) {
  const { at, setAt } = useFilters()
  const t = useT()
  const tz = site.timezone
  const m = site.measurements
  const first = m?.first ? Date.parse(m.first) : null
  const last = m?.current_hour ? Date.parse(m.current_hour) : m?.last ? Date.parse(m.last) : null
  const current = at ?? last
  const [playing, setPlaying] = useState(false)
  const currentRef = useRef(current)
  currentRef.current = current

  useEffect(() => {
    if (!playing || first === null || last === null) return
    const timer = window.setInterval(() => {
      const c = currentRef.current
      if (c === null || c >= last) { setPlaying(false); return }
      setAt(c + HOUR)
    }, 900)
    return () => window.clearInterval(timer)
  }, [playing, first, last, setAt])

  if (current === null || first === null || last === null) {
    return <div className="timebar muted">{t('time.none')}</div>
  }
  const clamp = (v: number) => Math.min(last, Math.max(first, v))
  const parts = zonedParts(current, tz)
  const date = localDate(current, tz)
  const minDate = localDate(first, tz), maxDate = localDate(last, tz)

  const setDate = (value: string) => {
    if (!value) return
    setAt(clamp(zonedToEpoch({ ...parseDate(value), h: parts.h }, tz)))
  }
  const setHour = (h: number) => setAt(clamp(zonedToEpoch({ ...parseDate(date), h }, tz)))

  return (
    <div className="timebar">
      <button className="icon-btn" onClick={() => setAt(clamp(current - HOUR))} disabled={current <= first} aria-label={t('time.prev')} title={t('time.prev')}>
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round"><path d="M15 6l-6 6 6 6" /></svg>
      </button>
      <input type="date" value={date} min={minDate} max={maxDate} onChange={(e) => setDate(e.target.value)} aria-label={t('time.day')} />
      <select value={parts.h} onChange={(e) => setHour(Number(e.target.value))} aria-label={t('time.hour')}>
        {Array.from({ length: 24 }, (_, h) => <option key={h} value={h}>{fmtHour(h)}</option>)}
      </select>
      <button className="icon-btn" onClick={() => setAt(clamp(current + HOUR))} disabled={current >= last} aria-label={t('time.next')} title={t('time.next')}>
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round"><path d="M9 6l6 6-6 6" /></svg>
      </button>
      <button className="icon-btn" aria-pressed={playing} aria-label={playing ? t('time.stop') : t('time.play')} title={playing ? t('time.stop') : t('time.play')}
        onClick={() => {
          if (playing) { setPlaying(false); return }
          if (current >= last) setAt(clamp(last - 24 * HOUR))
          setPlaying(true)
        }}>
        {playing
          ? <svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor"><path d="M7 5h3.5v14H7zM13.5 5H17v14h-3.5z" /></svg>
          : <svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor"><path d="M8 5l11 7-11 7z" /></svg>}
      </button>
      <span className="time-label" aria-live="polite">{fmtHourRange(current, tz)}</span>
      <button className={`btn live-btn${at === null ? ' is-live' : ''}`} onClick={() => { setPlaying(false); setAt(null) }} aria-pressed={at === null}>
        <span className="live-dot" />
        {at === null ? t('time.live') : t('time.backToLive')}
      </button>
    </div>
  )
}
