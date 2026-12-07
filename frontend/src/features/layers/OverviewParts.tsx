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
  /** Précision sous le nom (« aucun compteur »). */
  sub?: string
  /** Précision sous la valeur (données incomplètes). */
  note?: string
  /** Aucune valeur à montrer (en euros : aucun prix). */
  missing?: boolean
}

interface RankingProps {
  rows: RankRow[]
  silent: string[]
  unpriced: string[]
  fmt: (v: number) => string
  /** Valeur sans son unité, écrite dans l'en-tête de colonne `column`. */
  bare: (v: number) => string
  column: string
  showClosed: boolean
  conclusion?: string
  notes?: string
}

/** Classement en colonnes : la partie claire d'une barre est consommée usine fermée. Les libellés sont écrits : la couleur n'est qu'un appui. */
export function Ranking({ rows, silent, unpriced, fmt, bare, column, showClosed, conclusion, notes }: RankingProps) {
  const t = useT()
  const sum = rows.reduce((a, r) => a + r.total, 0)
  const max = Math.max(...rows.map((r) => r.total), 0)
  const share = (part: number, whole: number) => (whole > 0 ? Math.max(0, Math.min(1, part / whole)) : 0)
  const row = `rank-row${showClosed ? ' has-closed' : ''}`
  const foot = [silent.length > 0 ? t('cons.silent', { names: silent.join(', ') }) : '', unpriced.length > 0 ? t('cons.unpriced', { names: unpriced.join(', ') }) : '', notes ?? '']
    .filter(Boolean).join(' ')
  return (
    <section className="chart-card rank-card">
      <div className="card-head">
        <h2>{t('cons.who')}</h2>
        <span className="muted">{showClosed ? t('cons.who.hint') : t('cons.who.hintOpen')}</span>
      </div>
      <div className={`${row} rank-columns`} aria-hidden="true">
        <span>{t('layers.equipment')}</span><span /><span className="rank-value">{column}</span><span className="rank-share">{t('fiche.col.share')}</span>
        {showClosed && <span className="rank-closed">{t('cons.col.closed')}</span>}
      </div>
      <ol className="rank">
        {rows.map((r) => {
          const closed = share(r.closed, r.total)
          const paint = r.hatched ? undefined : { background: r.color }
          return (
            <li key={r.key} className={`${row}${r.hatched ? ' is-gap' : ''}`}>
              <span className="rank-name">
                {r.entity ? <a href={routeHref('consommations', { entity: r.entity })}>{r.name}</a> : r.name}
                {r.sub && <small>{r.sub}</small>}
              </span>
              <span className="rank-track" aria-hidden="true">
                <span className="rank-bar" style={{ width: `${share(r.total, max) * 100}%` }}>
                  <i className={r.hatched ? 'is-hatched' : ''} style={{ ...paint, width: `${(1 - closed) * 100}%` }} />
                  <i className={`is-closed${r.hatched ? ' is-hatched' : ''}`} style={{ ...paint, width: `${closed * 100}%` }} />
                </span>
              </span>
              <span className="rank-value">
                <b>{r.missing ? '—' : <Prov share={r.estimated}>{bare(r.total)}</Prov>}</b>
                {r.note && <small>{r.note}</small>}
              </span>
              <span className="rank-share">{!r.missing && sum > 0 ? fmtPercent(r.total / sum) : '—'}</span>
              {showClosed && <span className="rank-closed" data-label={t('cons.col.closed')}>{r.missing ? '—' : <>{fmt(r.closed)}<small>{fmtPercent(closed)}</small></>}</span>}
            </li>
          )
        })}
      </ol>
      {conclusion && <p className="rank-conclusion">{conclusion}</p>}
      {foot && <p className="muted rank-foot">{foot}</p>}
    </section>
  )
}

export function Sources({ title, note, sources, total, nameOf, fmt }: { title: string; note?: string; sources: Source[]; total: number; nameOf: (entity: string) => string; fmt: (v: number) => string }) {
  const t = useT()
  return (
    <section className="chart-card source-card">
      <div className="card-head"><h2>{title}</h2>{note && <span className="muted">{note}</span>}</div>
      <ul className="sources">
        {sources.map((s) => (
          <li key={s.entity}>
            <span><a href={routeHref('consommations', { entity: s.entity })}>{nameOf(s.entity)}</a></span>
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
