import { useEffect, useRef, useState } from 'react'
import type { SiteInfo } from '../api/types'
import { useT } from '../i18n'
import { HOUR, addDays, floorHour, fmtClock, fmtDay, isMidnight, localDate, localHourStarts, zonedParts, zonedToEpoch, parseDate } from '../lib/time'
import { useFilters } from '../state/filters'

/** Choix de l'heure (ou de la journée) affichée : période, date, heure, pas à pas, lecture automatique, retour à la dernière heure (« direct » si des mesures arrivent ou si la simulation tourne et est à jour). */
export function TimeBar({ site }: { site: SiteInfo }) {
  const { at, setAt, span, setSpan } = useFilters()
  const t = useT()
  const tz = site.timezone
  const m = site.measurements
  const last = m?.current_hour ? Date.parse(m.current_hour) : m?.last ? Date.parse(m.last) : null
  // Sans aucune mesure, l'API donne quand même l'heure présente (dernière heure terminée) : la barre reste utilisable et permet de
  // remonter jusqu'à un an en arrière (des lectures envoyées en retard peuvent y arriver) ; les écrans montrent alors des flux sans valeur.
  const first = m?.first ? Date.parse(m.first) : last !== null ? last - 366 * 24 * HOUR : null
  const current = at ?? last
  const [playing, setPlaying] = useState(false)
  const currentRef = useRef(current)
  currentRef.current = current
  const byDay = span === 'day'
  // « En direct » : des mesures réelles arrivent (la dernière heure terminée en a), ou la simulation tourne et est à jour.
  // Sinon l'écran montre simplement les dernières données en base.
  const live = m?.fresh === true || (site.live?.enabled === true && site.live.lag_hours !== null && site.live.lag_hours <= 1)

  useEffect(() => {
    if (!playing || first === null || last === null) return
    const timer = window.setInterval(() => {
      const c = currentRef.current
      if (c === null || c >= last) { setPlaying(false); return }
      setAt(c + HOUR)
    }, 900)
    return () => window.clearInterval(timer)
  }, [playing, first, last, setAt])

  // La lecture avance heure par heure : elle n'a pas de sens sur une journée entière.
  useEffect(() => { if (byDay) setPlaying(false) }, [byDay])

  if (current === null || first === null || last === null) {
    return <div className="timebar muted">{t('time.none')}</div>
  }
  const clamp = (v: number) => Math.min(last, Math.max(first, v))
  const parts = zonedParts(current, tz)
  const date = localDate(current, tz)
  const minDate = localDate(first, tz), maxDate = localDate(last, tz)

  // Les mesures sont alignées sur l'heure UTC : dans un fuseau décalé de 30 ou 45 minutes l'heure locale 8:00 n'existe pas, la mesure commence à 8:30.
  // On garde donc heure ET minute locales en changeant de jour, et on retombe toujours sur une heure UTC pleine.
  const sameClock = (day: string) => clamp(floorHour(zonedToEpoch({ ...parseDate(day), h: parts.h, min: parts.min }, tz)))
  const setDate = (value: string) => {
    if (!value) return
    setAt(sameClock(value))
  }
  const stepDay = (n: number) => setAt(sameClock(addDays(date, n)))
  // Journée en cours : la dernière heure mesurée n'est pas la dernière heure du jour.
  const dayInProgress = date === maxDate && !isMidnight(zonedParts(last + HOUR, tz))
  const dayHours = byDay ? [] : localHourStarts(date, tz)
  const prevDisabled = byDay ? date <= minDate : current <= first
  const nextDisabled = byDay ? date >= maxDate : current >= last
  // La date et l'heure choisies se lisent déjà dans les sélecteurs : on n'écrit un libellé que pour la journée en cours (jusqu'à quelle heure).
  const label = byDay && dayInProgress
    ? t('time.dayUntil', { day: fmtDay(current, tz), hour: fmtClock(zonedParts(last + HOUR, tz).h, zonedParts(last + HOUR, tz).min) })
    : null

  return (
    <div className="timebar">
      <div className="seg" role="group" aria-label={t('time.span.label')}>
        <button className={!byDay ? 'is-on' : ''} aria-pressed={!byDay} onClick={() => setSpan('hour')}>{t('time.span.hour')}</button>
        <button className={byDay ? 'is-on' : ''} aria-pressed={byDay} onClick={() => setSpan('day')}>{t('time.span.day')}</button>
      </div>
      <button className="icon-btn" onClick={() => (byDay ? stepDay(-1) : setAt(clamp(current - HOUR)))} disabled={prevDisabled}
        aria-label={t(byDay ? 'time.prevDay' : 'time.prev')} title={t(byDay ? 'time.prevDay' : 'time.prev')}>
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round"><path d="M15 6l-6 6 6 6" /></svg>
      </button>
      <input type="date" value={date} min={minDate} max={maxDate} onChange={(e) => setDate(e.target.value)} aria-label={t('time.day')} />
      {!byDay && (
        <select value={floorHour(current)} onChange={(e) => setAt(clamp(Number(e.target.value)))} aria-label={t('time.hour')}>
          {dayHours.map((e) => { const p = zonedParts(e, tz); return <option key={e} value={e}>{fmtClock(p.h, p.min)}</option> })}
        </select>
      )}
      <button className="icon-btn" onClick={() => (byDay ? stepDay(1) : setAt(clamp(current + HOUR)))} disabled={nextDisabled}
        aria-label={t(byDay ? 'time.nextDay' : 'time.next')} title={t(byDay ? 'time.nextDay' : 'time.next')}>
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round"><path d="M9 6l6 6-6 6" /></svg>
      </button>
      {!byDay && (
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
      )}
      {label && <span className="time-label" aria-live="polite">{label}</span>}
      <button className={`btn live-btn${at === null && live ? ' is-live' : ''}`} onClick={() => { setPlaying(false); setAt(null) }} aria-pressed={at === null}>
        <span className="live-dot" />
        {at === null ? t(live ? 'time.live' : 'time.latest') : t(live ? 'time.backToLive' : 'time.backToLatest')}
      </button>
    </div>
  )
}
