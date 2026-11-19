import { Fragment } from 'react'
import { useT } from '../../i18n'
import type { TKey } from '../../i18n/core'
import type { ConsistencyStatus } from '../../api/types'
import { fmtNumber, fmtPercent, prettyUnit } from '../../lib/format'
import { addDays, localDate } from '../../lib/time'
import { fmtInstant } from '../admin/model'
import { useConsistency } from './hooks'

const STATUS_KEYS: Record<ConsistencyStatus, TKey> = {
  ok: 'consistency.status.ok',
  warning: 'consistency.status.warning',
  alert: 'consistency.status.alert',
  unknown: 'consistency.status.unknown',
}

/** Signe explicite : « +45 » / « −12 » (le signe moins typographique, pas le trait d'union). */
const signed = (v: number): string => `${v > 0 ? '+' : v < 0 ? '−' : ''}${fmtNumber(Math.abs(v))}`

/** Les relevés de jauge sont rares (un par mois) : le recoupement d'un stock sans capteur regarde les trois derniers mois. */
const GAUGE_WINDOW_DAYS = 92

/**
 * Recoupement d'un stock. Avec un capteur de niveau : sur les heures sans remplissage, la baisse du niveau relevé doit valoir ce que le
 * débitmètre de sortie a mesuré. Sans capteur (`deduced`) : à chaque relevé de jauge, le niveau que la déduction annonçait doit valoir le niveau lu.
 * L'écart (et son pourcentage) dit si les deux racontent la même histoire.
 */
export function ConsistencySection({ entity, resource, unit, deduced = false, timezone }: {
  entity: string; resource: string; unit: string; deduced?: boolean; timezone: string
}) {
  const t = useT()
  const range = deduced ? (() => {
    const today = localDate(Date.now(), timezone)
    return { from: addDays(today, -GAUGE_WINDOW_DAYS), to: addDays(today, 1) }
  })() : undefined
  const q = useConsistency(entity, resource, true, range)
  const c = q.data
  if (!c?.available || !c.status || c.level_drop === undefined || c.flow_out === undefined || c.difference === undefined) return null
  const u = prettyUnit(unit)
  const gauge = c.mode === 'gauge'
  const checks = (c.gauges ?? []).filter((g) => g.deduced !== null)
  if (gauge && checks.length === 0) return null
  const pct = c.difference_pct != null && c.status !== 'unknown'
    ? <span className="consistency-pct"> {signed(Math.round(c.difference_pct * 10) / 10)}&nbsp;%</span> : null
  return (
    <section className="panel-sec">
      <h3>{t(gauge ? 'consistency.gauge.title' : 'consistency.title')}</h3>
      <p>
        <span className={`badge consistency-badge is-${c.status}`}>{t(STATUS_KEYS[c.status])}</span>
        {pct}
      </p>
      {gauge ? (
        <div className="refill-scroll">
          <table className="gauge-checks">
            <thead>
              <tr>
                <th scope="col">{t('consistency.gauge.when')}</th>
                <th scope="col" className="num">{t('consistency.gauge.read')}</th>
                <th scope="col" className="num">{t('consistency.gauge.deduced')}</th>
                <th scope="col" className="num">{t('consistency.diff')}</th>
              </tr>
            </thead>
            <tbody>
              {checks.slice(-4).reverse().map((g) => (
                <tr key={g.t}>
                  <td>{fmtInstant(g.t, timezone)}</td>
                  <td className="num">{fmtNumber(g.level)} {u}</td>
                  <td className="num">≈ {fmtNumber(g.deduced ?? 0)} {u}</td>
                  <td className="num">{g.difference === null ? '—' : `${signed(g.difference)} ${u}`}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <dl className="kv">
          {([['consistency.drop', fmtNumber(c.level_drop)], ['consistency.flow', fmtNumber(c.flow_out)], ['consistency.diff', signed(c.difference)]] as const)
            .map(([k, v]) => (<Fragment key={k}><dt>{t(k)}</dt><dd>{v} {u}</dd></Fragment>))}
        </dl>
      )}
      <p className="muted">{t(gauge ? 'consistency.gauge.hint' : 'consistency.hint', { tolerance: fmtPercent((c.tolerance_pct ?? 3) / 100) })}</p>
    </section>
  )
}
