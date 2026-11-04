import { Fragment } from 'react'
import { useT } from '../../i18n'
import type { TKey } from '../../i18n/core'
import type { ConsistencyStatus } from '../../api/types'
import { fmtNumber, fmtPercent, prettyUnit } from '../../lib/format'
import { useConsistency } from './hooks'

const STATUS_KEYS: Record<ConsistencyStatus, TKey> = {
  ok: 'consistency.status.ok',
  warning: 'consistency.status.warning',
  alert: 'consistency.status.alert',
  unknown: 'consistency.status.unknown',
}

/** Signe explicite : « +45 » / « −12 » (le signe moins typographique, pas le trait d'union). */
const signed = (v: number): string => `${v > 0 ? '+' : v < 0 ? '−' : ''}${fmtNumber(Math.abs(v))}`

/**
 * Recoupement des deux capteurs d'un stock : sur les heures sans remplissage, la baisse du niveau relevé doit valoir ce que le
 * débitmètre de sortie a mesuré. L'écart (et son pourcentage) dit si les deux racontent la même histoire.
 */
export function ConsistencySection({ entity, unit }: { entity: string; unit: string }) {
  const t = useT()
  const q = useConsistency(entity, true)
  const c = q.data
  if (!c?.available || !c.status || c.level_drop === undefined || c.flow_out === undefined || c.difference === undefined) return null
  const u = prettyUnit(unit)
  return (
    <section className="panel-sec">
      <h3>{t('consistency.title')}</h3>
      <p>
        <span className={`badge consistency-badge is-${c.status}`}>{t(STATUS_KEYS[c.status])}</span>
        {c.difference_pct != null && c.status !== 'unknown' && <span className="consistency-pct"> {signed(Math.round(c.difference_pct * 10) / 10)}&nbsp;%</span>}
      </p>
      <dl className="kv">
        {([['consistency.drop', fmtNumber(c.level_drop)], ['consistency.flow', fmtNumber(c.flow_out)], ['consistency.diff', signed(c.difference)]] as const)
          .map(([k, v]) => (<Fragment key={k}><dt>{t(k)}</dt><dd>{v} {u}</dd></Fragment>))}
      </dl>
      <p className="muted">{t('consistency.hint', { tolerance: fmtPercent((c.tolerance_pct ?? 3) / 100) })}</p>
    </section>
  )
}
