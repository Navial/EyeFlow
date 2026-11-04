import { Info } from 'lucide-react'
import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { apiUrl } from '../../api/client'
import { useEntityFlows } from '../../api/queries'
import type { Resource, SiteInfo } from '../../api/types'
import { ErrorText } from '../../components/ErrorText'
import { Icon } from '../../components/Icon'
import { useT } from '../../i18n'
import { fmtMoney, fmtPercent, fmtQty, prettyUnit } from '../../lib/format'
import { resourceIcon } from '../../lib/icons'
import { useFilters } from '../../state/filters'
import { useIconColor, useTheme } from '../../state/theme'
import { kindLabel, NodeIcon } from '../factory/nodes'
import { buildSankey, type EntityInfo, type ResourceInfo, type SankeyModel, type SankeyRow } from './buildSankey'
import { MachineSankey } from './MachineSankey'

interface Props {
  site: SiteInfo
  entity: string | null
  period: { from: string; to: string } | null
  info: ReadonlyMap<string, EntityInfo>
  resources: Resource[]
  /** Recentre le diagramme sur une autre entité (clic sur un nœud voisin ou sur son nom dans le tableau). */
  onSelect: (entity: string) => void
}

/** « L'épaisseur n'est pas comparable entre ressources » + une bulle d'explication (survol, focus ou clic : le toucher n'a pas de survol). */
function ScaleNote() {
  const t = useT()
  const id = useId()
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const onDown = (e: PointerEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false) }
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('pointerdown', onDown)
    document.addEventListener('keydown', onKey)
    return () => { document.removeEventListener('pointerdown', onDown); document.removeEventListener('keydown', onKey) }
  }, [open])
  return (
    <div className="sk-scale" ref={box} onMouseLeave={() => setOpen(false)}>
      <span className="muted">{t('sankey.scaleNote')}</span>
      <button type="button" className="sk-info" aria-label={t('sankey.scaleHelp.open')} aria-expanded={open} aria-controls={id}
        onClick={() => setOpen((o) => !o)} onMouseEnter={() => setOpen(true)}>
        <Icon icon={Info} size={15} />
      </button>
      {open && <div id={id} role="note" className="sk-scale-pop">{t('sankey.scaleHelp')}</div>}
    </div>
  )
}

function Neighbour({ row, onSelect }: { row: SankeyRow; onSelect: (entity: string) => void }) {
  const t = useT()
  return row.selectable
    ? <button type="button" className="link-btn" title={t('sankey.recentre', { name: row.entityName })} onClick={() => onSelect(row.entity)}>{row.entityName}</button>
    : <>{row.entityName}</>
}

function Legend({ model }: { model: SankeyModel }) {
  const t = useT()
  const tint = useIconColor()
  return (
    <ul className="sk-legend" aria-label={t('sankey.legend.label')}>
      {model.resources.map((r) => (
        <li key={r.code}>
          <span className="sk-sw" style={{ background: tint(r.color) }} />
          <span className="sk-leg-ico" style={{ color: tint(r.color) }}><Icon icon={resourceIcon(r)} size={14} stroke={2.1} /></span>
          {r.name} <span className="muted">({prettyUnit(r.unit)})</span>
        </li>
      ))}
      {model.hasLoss && <li><span className="sk-sw is-loss" />{t('sankey.legend.loss')}</li>}
    </ul>
  )
}

/** Tableau « Totaux » : les mêmes flux que le diagramme (et ceux de total nul), en colonnes Input / Output, par ressource. */
function FlowTable({ model, currency, csv, onSelect }: { model: SankeyModel; currency: string; csv: string; onSelect: (entity: string) => void }) {
  const t = useT()
  const tint = useIconColor()
  const cols = model.hasEuro ? 5 : 4
  return (
    <section className="table-card">
      <div className="table-head">
        <h2>{t('layers.totals')}</h2>
        <a className="btn" href={csv} download>{t('layers.exportCsv')}</a>
      </div>
      <div className="table-scroll">
        <table className="sk-table">
          <caption className="sr-only">{t('sankey.table.caption', { name: model.center.name })}</caption>
          <thead>
            <tr>
              <th scope="col">{t('io.input')}</th><th scope="col">{t('io.output')}</th>
              <th scope="col" className="num">{t('layers.col.total')}</th><th scope="col" className="num">{t('layers.col.share')}</th>
              {model.hasEuro && <th scope="col" className="num">{t('sankey.col.value')}</th>}
            </tr>
          </thead>
          {model.groups.map(({ resource: r, rows }) => (
            <tbody key={r.code}>
              <tr className="sk-group">
                <th scope="colgroup" colSpan={cols}>
                  <span className="sw" style={{ background: tint(r.color) }} />
                  {r.name} <span className="muted">({prettyUnit(r.unit)})</span>
                  <span className="sk-group-totals">
                    {r.totalIn > 0 && <span>{t('io.input')} <b>{fmtQty(r.totalIn, r.unit)}</b></span>}
                    {r.totalOut > 0 && <span>{t('io.output')} <b>{fmtQty(r.totalOut, r.unit)}</b></span>}
                  </span>
                </th>
              </tr>
              {rows.map((row) => (
                <tr key={row.id}>
                  <td>{row.direction === 'in' && <Neighbour row={row} onSelect={onSelect} />}</td>
                  <td>
                    {row.direction === 'out' && <Neighbour row={row} onSelect={onSelect} />}
                    {row.isLoss && <span className="sk-loss-tag">{t('io.loss')}</span>}
                  </td>
                  <td className="num">{fmtQty(row.total, row.unit)}</td>
                  <td className="num">{row.share === null ? '—' : fmtPercent(row.share)}</td>
                  {model.hasEuro && <td className="num">{r.valued ? fmtMoney(row.cost, currency) : ''}</td>}
                </tr>
              ))}
            </tbody>
          ))}
        </table>
      </div>
    </section>
  )
}

export function MachineView({ site, entity, period, info, resources, onSelect }: Props) {
  const t = useT()
  const { resolved } = useTheme()
  const { hiddenEntities, showLosses } = useFilters()
  const flowsQ = useEntityFlows(entity, period?.from ?? '', period?.to)
  const data = flowsQ.data

  const resMap = useMemo(
    () => new Map<string, ResourceInfo>(resources.map((r) => [r.code, { code: r.code, name: r.name, unit: r.unit, color: r.color, category: r.category, icon: r.icon, valuation: r.valuation }])),
    [resources],
  )
  const model = useMemo(
    () => (data
      ? buildSankey({ rows: data.rows, center: { entity: data.entity.code, name: data.entity.name, kind: data.entity.kind }, hiddenEntities, showLosses, info, resources: resMap })
      : null),
    [data, hiddenEntities, showLosses, info, resMap],
  )

  if (entity === null) return <section className="chart-card"><div className="sk-empty">{t('sankey.noMachine')}</div></section>

  const csv = period ? apiUrl(`/entities/${entity}/flows`, { from: period.from, to: period.to, format: 'csv' }) : '#'
  const stale = flowsQ.isPlaceholderData
  const emptyKey = model?.empty === 'noData' ? 'sankey.empty.noData' : model?.empty === 'stopped' ? 'sankey.empty.stopped' : 'sankey.empty.filtered'

  return (
    <>
      <section className={`chart-card sk-card${stale ? ' is-stale' : ''}`} aria-busy={flowsQ.isFetching}>
        {model && model.empty === null && <ScaleNote />}
        {flowsQ.isError && <div className="sk-empty is-error"><ErrorText error={flowsQ.error} /></div>}
        {!flowsQ.isError && !model && <div className="sk-empty">{t('app.loading.title')}</div>}
        {model && model.empty !== null && <div className="sk-empty">{t(emptyKey)}</div>}
        {model && model.empty === null && (
          <>
            <div className="sk-cols" aria-hidden="true">
              <span className="sk-col-title">{t('io.input')}</span>
              <span className="sk-col-center"><NodeIcon kind={model.center.kind ?? 'machine'} size={15} /> {model.center.name}
                {model.center.kind && <span className="muted"> · {kindLabel(model.center.kind)}</span>}</span>
              <span className="sk-col-title">{t('io.output')}</span>
            </div>
            <MachineSankey model={model} theme={resolved} currency={site.currency} onSelect={onSelect} />
            <Legend model={model} />
          </>
        )}
      </section>
      {model && model.groups.length > 0 && <FlowTable model={model} currency={site.currency} csv={csv} onSelect={onSelect} />}
    </>
  )
}
