/** Les blocs de la vue d'ensemble : chiffres clés, « qui consomme ? », « d'où vient la ressource ? ». */
import type { ReactNode } from 'react'
import { Prov } from '../../components/Provenance'
import { useT } from '../../i18n'
import { fmtPercent } from '../../lib/format'
import { routeHref } from '../../state/route'
import type { Source } from './figures'

export interface Kpi { key: string; label: string; value: ReactNode; note?: string; hatched?: boolean }

export function KpiCards({ items }: { items: Kpi[] }) {
  const t = useT()
  return (
    <section className="kpi-row" aria-label={t('cons.kpi.label')}>
      {items.map((k) => (
        <div key={k.key} className={`kpi-card${k.hatched ? ' is-gap' : ''}`}>
          <div className="kpi-title">{k.hatched && <span className="sw is-hatched" />}{k.label}</div>
          <div className="kpi-number">{k.value}</div>
          {k.note && <div className="kpi-note">{k.note}</div>}
        </div>
      ))}
    </section>
  )
}

export interface RankRow {
  key: string
  name: string
  /** Équipement ouvert au clic ; absent : ligne sans lien. */
  entity?: string
  total: number
  closed: number
  estimated: number
  color: string
  hatched?: boolean
}

/** Classement en barres : la partie claire d'une barre est consommée usine fermée. Les libellés sont écrits : la couleur n'est qu'un appui. */
export function Ranking({ rows, silent, unpriced, fmt, showClosed }: { rows: RankRow[]; silent: string[]; unpriced: string[]; fmt: (v: number) => string; showClosed: boolean }) {
  const t = useT()
  const sum = rows.reduce((a, r) => a + r.total, 0)
  const max = Math.max(...rows.map((r) => r.total), 0)
  const share = (part: number, whole: number) => (whole > 0 ? Math.max(0, Math.min(1, part / whole)) : 0)
  return (
    <section className="chart-card rank-card">
      <div className="card-head">
        <h2>{t('cons.who')}</h2>
        <span className="muted">{showClosed ? t('cons.who.hint') : t('cons.who.hintOpen')}</span>
      </div>
      <ol className="rank">
        {rows.map((r) => {
          const closed = share(r.closed, r.total)
          const paint = r.hatched ? undefined : { background: r.color }
          return (
            <li key={r.key} className={showClosed ? 'has-closed' : ''}>
              <span className="rank-name">{r.entity ? <a href={routeHref('couches', { entity: r.entity })}>{r.name}</a> : r.name}</span>
              <span className="rank-track" aria-hidden="true">
                <span className="rank-bar" style={{ width: `${share(r.total, max) * 100}%` }}>
                  <i className={r.hatched ? 'is-hatched' : ''} style={{ ...paint, width: `${(1 - closed) * 100}%` }} />
                  <i className={`is-closed${r.hatched ? ' is-hatched' : ''}`} style={{ ...paint, width: `${closed * 100}%` }} />
                </span>
              </span>
              <b className="rank-value"><Prov share={r.estimated}>{fmt(r.total)}</Prov></b>
              <span className="rank-share">{sum > 0 ? fmtPercent(r.total / sum) : '—'}</span>
              {showClosed && <span className="rank-closed">{t('cons.closedPart', { q: fmt(r.closed), pct: fmtPercent(closed) })}</span>}
            </li>
          )
        })}
      </ol>
      {unpriced.length > 0 && <p className="muted rank-foot">{t('cons.unpriced', { names: unpriced.join(', ') })}</p>}
      {silent.length > 0 && <p className="muted rank-foot">{t('cons.silent', { names: silent.join(', ') })}</p>}
    </section>
  )
}

export function Sources({ title, sources, total, nameOf, fmt }: { title: string; sources: Source[]; total: number; nameOf: (entity: string) => string; fmt: (v: number) => string }) {
  const t = useT()
  return (
    <section className="chart-card source-card">
      <div className="card-head"><h2>{title}</h2></div>
      <ul className="sources">
        {sources.map((s) => (
          <li key={s.entity}>
            <span><a href={routeHref('couches', { entity: s.entity })}>{nameOf(s.entity)}</a></span>
            {s.silent
              ? <span className="muted">{t(s.unpriced ? 'cons.noPrice' : 'cons.noValue')}</span>
              : <b><Prov share={s.estimated}>{fmt(s.total)}</Prov>{total > 0 && ` · ${fmtPercent(s.total / total)}`}</b>}
            <span className="source-bar" aria-hidden="true"><i style={{ width: `${total > 0 ? Math.max(0, (s.total / total) * 100) : 0}%` }} /></span>
          </li>
        ))}
      </ul>
    </section>
  )
}
