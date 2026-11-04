import { useEffect, useMemo, useState } from 'react'
import { apiUrl } from '../../api/client'
import { useResources, useSeries } from '../../api/queries'
import type { Resource, SiteInfo, TreeNodeDto } from '../../api/types'
import { useT, type TKey } from '../../i18n'
import { kindLabel } from '../factory/nodes'
import { fmtNumber, fmtPercent, prettyUnit } from '../../lib/format'
import { HOUR, addDays, daysBetween, localDate, toApiTime } from '../../lib/time'
import { useFilters } from '../../state/filters'
import { useTheme } from '../../state/theme'
import { buildLayers, type EntityInfo, type Mode } from './buildLayers'
import { resolveEntity, selectableGroups } from './entityOptions'
import { LayersChart, type ChartStyle } from './LayersChart'
import { MachineView } from './MachineView'
import { CATEGORICAL, OTHERS_COLOR } from './palette'

type Preset = '24h' | '7d' | '30d' | '90d' | 'custom'
type Gran = 'auto' | 'hour' | 'day' | 'week' | 'month'

const PRESETS: Preset[] = ['24h', '7d', '30d', '90d', 'custom']
const PRESET_DAYS: Record<'7d' | '30d' | '90d', number> = { '7d': 7, '30d': 30, '90d': 90 }
const GRANS: Gran[] = ['auto', 'hour', 'day', 'week', 'month']
const GRAN_KEY: Record<Gran, TKey> = {
  auto: 'layers.gran.auto', hour: 'layers.gran.hour', day: 'layers.gran.day', week: 'layers.gran.week', month: 'layers.gran.month',
}
const PER_KEY: Record<Exclude<Gran, 'auto'>, TKey> = {
  hour: 'layers.per.hour', day: 'layers.per.day', week: 'layers.per.week', month: 'layers.per.month',
}
const MODES: { id: Mode; label: TKey; help: TKey }[] = [
  { id: 'balance', label: 'layers.mode.balance', help: 'layers.help.balance' },
  { id: 'consumption', label: 'layers.mode.consumption', help: 'layers.help.consumption' },
  { id: 'production', label: 'layers.mode.production', help: 'layers.help.production' },
]

function collectInfo(node: TreeNodeDto, out: Map<string, EntityInfo>): Map<string, EntityInfo> {
  if (node.type === 'entity' && node.kind) out.set(node.code, { name: node.name, kind: node.kind })
  for (const c of node.children ?? []) collectInfo(c, out)
  return out
}

function autoGranularity(days: number): Exclude<Gran, 'auto'> {
  if (days <= 3) return 'hour'
  if (days <= 100) return 'day'
  if (days <= 400) return 'week'
  return 'month'
}

interface Props {
  site: SiteInfo
  tree: TreeNodeDto
  /** Lien `#/couches?resource=` : ouvre la vue par ressource sur cette ressource. */
  initialResource?: string
  /** Lien `#/couches?entity=` : ouvre la vue par machine sur cette entité. */
  initialEntity?: string
}

export function LayersView({ site, tree, initialResource, initialEntity }: Props) {
  const t = useT()
  const resourcesQ = useResources()
  const { hiddenEntities, showLosses, layersView, setLayersView, layersEntity, setLayersEntity } = useFilters()
  const { resolved } = useTheme()
  const tz = site.timezone

  // Lien profond : `?resource=` (bouton « historique en couches » de l'usine) ouvre la vue par ressource, `?entity=` la vue par machine.
  // Il ne vaut qu'à l'ouverture de l'écran (tant que `boot` existe) ; ensuite la personne garde la main et son choix est mémorisé.
  const [boot, setBoot] = useState<{ resource?: string; entity?: string } | null>(initialResource || initialEntity ? { resource: initialResource, entity: initialEntity } : null)
  useEffect(() => {
    if (boot?.resource) setLayersView('resource')
    else if (boot?.entity) setLayersView('machine')
    if (boot?.entity && !boot.resource) setLayersEntity(boot.entity)
    setBoot(null)
  }, [])
  const view = boot ? (boot.resource ? 'resource' : 'machine') : layersView

  const [resource, setResource] = useState(initialResource ?? 'elec')
  const [mode, setMode] = useState<Mode>('balance')
  const [preset, setPreset] = useState<Preset>('7d')
  const [gran, setGran] = useState<Gran>('auto')
  const [styleChoice, setStyleChoice] = useState<'auto' | ChartStyle>('auto')

  const endExclusive = site.measurements?.end_exclusive ? Date.parse(site.measurements.end_exclusive) : null
  const lastDate = endExclusive === null ? null : localDate(endExclusive - HOUR, tz)
  const [custom, setCustom] = useState<{ from: string; to: string } | null>(null)

  const period = useMemo(() => {
    if (endExclusive === null || lastDate === null) return null
    if (preset === 'custom') {
      const c = custom ?? { from: addDays(lastDate, -13), to: lastDate }
      return { from: c.from, to: addDays(c.to, 1), days: daysBetween(c.from, c.to) + 1 }
    }
    if (preset === '24h') return { from: toApiTime(endExclusive - 24 * HOUR), to: toApiTime(endExclusive), days: 1 }
    const n = PRESET_DAYS[preset]
    return { from: addDays(lastDate, -(n - 1)), to: addDays(lastDate, 1), days: n }
  }, [preset, custom, endExclusive, lastDate])

  const granularity = gran === 'auto' ? autoGranularity(period?.days ?? 7) : gran
  // Des totaux par jour, semaine ou mois sont des quantités par période : des barres, pas une courbe qui relie des points.
  const style: ChartStyle = styleChoice === 'auto' ? (granularity === 'hour' ? 'area' : 'bar') : styleChoice
  const seriesQ = useSeries({ resource, from: period?.from ?? '', to: period?.to, granularity, enabled: view === 'resource' })
  const info = useMemo(() => collectInfo(tree, new Map()), [tree])
  const groups = useMemo(() => selectableGroups(tree), [tree])
  const entity = resolveEntity(boot?.resource ? null : boot?.entity, layersEntity, groups)
  const resources: Resource[] = resourcesQ.data ?? []
  const current = resources.find((r) => r.code === resource)

  const model = useMemo(
    () => buildLayers(seriesQ.data?.series ?? [], {
      mode, hiddenEntities, showLosses, info, palette: CATEGORICAL[resolved], othersColor: OTHERS_COLOR[resolved],
    }),
    [seriesQ.data, mode, hiddenEntities, showLosses, info, resolved, t],
  )

  const csv = period ? apiUrl('/series', { resource, from: period.from, to: period.to, granularity, include_losses: true, format: 'csv' }) : '#'
  const unit = current ? prettyUnit(current.unit) : ''
  const sideTotal = (side: 'prod' | 'cons') => model.totals[side]
  const modeHelp = t(MODES.find((m) => m.id === mode)!.help)
  const presetLabel = (p: Preset) => (p === '24h' ? t('layers.range.24h') : p === 'custom' ? t('layers.range.custom') : t('layers.range.days', { n: PRESET_DAYS[p] }))
  const byResource = view === 'resource'

  return (
    <div className="layers">
      <div className="layers-controls">
        <div className="field">
          <span>{t('layers.view')}</span>
          <div className="seg" role="group" aria-label={t('layers.view.label')}>
            <button className={byResource ? 'is-on' : ''} aria-pressed={byResource} onClick={() => setLayersView('resource')}>{t('layers.view.resource')}</button>
            <button className={!byResource ? 'is-on' : ''} aria-pressed={!byResource} onClick={() => setLayersView('machine')}>{t('layers.view.machine')}</button>
          </div>
        </div>
        {byResource ? (
          <label className="field">
            <span>{t('layers.resource')}</span>
            <select value={resource} onChange={(e) => setResource(e.target.value)}>
              {resources.map((r) => <option key={r.code} value={r.code}>{r.name} ({prettyUnit(r.unit)})</option>)}
            </select>
          </label>
        ) : (
          <label className="field">
            <span>{t('layers.machine')}</span>
            <select value={entity ?? ''} onChange={(e) => setLayersEntity(e.target.value)} disabled={entity === null}>
              {groups.map((g) => (
                <optgroup key={g.key} label={g.label}>
                  {g.entities.map((e) => <option key={e.code} value={e.code}>{e.kind === 'machine' ? e.name : `${e.name} (${kindLabel(e.kind)})`}</option>)}
                </optgroup>
              ))}
            </select>
          </label>
        )}
        {byResource && (
          <div className="field">
            <span>{t('layers.reading')}</span>
            <div className="seg" role="group" aria-label={t('layers.reading.label')}>
              {MODES.map((m) => <button key={m.id} className={mode === m.id ? 'is-on' : ''} aria-pressed={mode === m.id} onClick={() => setMode(m.id)}>{t(m.label)}</button>)}
            </div>
          </div>
        )}
        <div className="field">
          <span>{t('layers.period')}</span>
          <div className="seg" role="group" aria-label={t('layers.period')}>
            {PRESETS.map((p) => <button key={p} className={preset === p ? 'is-on' : ''} aria-pressed={preset === p} onClick={() => setPreset(p)}>{presetLabel(p)}</button>)}
          </div>
        </div>
        {preset === 'custom' && lastDate && (
          <div className="field">
            <span>{t('layers.fromTo')}</span>
            <div className="date-pair">
              <input type="date" aria-label={t('layers.firstDay')} value={(custom ?? { from: addDays(lastDate, -13) }).from} max={lastDate}
                onChange={(e) => e.target.value && setCustom({ from: e.target.value, to: custom?.to ?? lastDate })} />
              <input type="date" aria-label={t('layers.lastDay')} value={custom?.to ?? lastDate} max={lastDate}
                onChange={(e) => e.target.value && setCustom({ from: custom?.from ?? addDays(lastDate, -13), to: e.target.value })} />
            </div>
          </div>
        )}
        {byResource && (
          <>
            <div className="field">
              <span>{t('layers.step')}</span>
              <div className="seg" role="group" aria-label={t('layers.step.label')}>
                {GRANS.map((g) => <button key={g} className={gran === g ? 'is-on' : ''} aria-pressed={gran === g} onClick={() => setGran(g)}>{t(GRAN_KEY[g])}</button>)}
              </div>
            </div>
            <div className="field">
              <span>{t('layers.chart')}</span>
              <div className="seg" role="group" aria-label={t('layers.chart.label')}>
                <button className={styleChoice === 'auto' ? 'is-on' : ''} aria-pressed={styleChoice === 'auto'} onClick={() => setStyleChoice('auto')}>{t('layers.chart.auto')}</button>
                <button className={styleChoice === 'area' ? 'is-on' : ''} aria-pressed={styleChoice === 'area'} onClick={() => setStyleChoice('area')}>{t('layers.chart.area')}</button>
                <button className={styleChoice === 'bar' ? 'is-on' : ''} aria-pressed={styleChoice === 'bar'} onClick={() => setStyleChoice('bar')}>{t('layers.chart.bar')}</button>
              </div>
            </div>
          </>
        )}
      </div>

      {byResource ? (
        <>
          <p className="muted layers-help">
            {modeHelp} {t(PER_KEY[granularity])} {t('layers.filterNote')}
          </p>

          <section className="chart-card">
            {seriesQ.isError && <div className="overlay-msg is-error">{(seriesQ.error as Error).message}</div>}
            {!seriesQ.isError && !seriesQ.isPending && model.layers.length === 0 && (
              <div className="overlay-msg">{t('layers.empty')}</div>
            )}
            <LayersChart model={model} granularity={granularity} timezone={tz} style={style} mode={mode} theme={resolved} />
          </section>

          {model.layers.length > 0 && (
            <section className="table-card">
              <div className="table-head">
                <h2>{t('layers.totals')}</h2>
                <a className="btn" href={csv} download>{t('layers.exportCsv')}</a>
              </div>
              <table>
                <thead>
                  <tr><th>{t('layers.col.layer')}</th><th>{t('layers.col.direction')}</th><th className="num">{t('layers.col.total')}</th><th className="num">{t('layers.col.share')}</th></tr>
                </thead>
                <tbody>
                  {model.layers.map((l) => (
                    <tr key={l.key}>
                      <td><span className="sw" style={{ background: l.color }} />{l.name}</td>
                      <td>{t(l.side === 'prod' ? 'io.output' : 'io.input')}</td>
                      <td className="num">{fmtNumber(l.total)} {unit}</td>
                      <td className="num">{sideTotal(l.side) > 0 ? fmtPercent(l.total / sideTotal(l.side)) : '—'}</td>
                    </tr>
                  ))}
                </tbody>
                <tfoot>
                  {mode !== 'consumption' && <tr><td colSpan={2}>{t('layers.total.output')}</td><td className="num">{fmtNumber(model.totals.prod)} {unit}</td><td /></tr>}
                  {mode !== 'production' && <tr><td colSpan={2}>{t('layers.total.input')}</td><td className="num">{fmtNumber(model.totals.cons)} {unit}</td><td /></tr>}
                </tfoot>
              </table>
            </section>
          )}
        </>
      ) : (
        <>
          <p className="muted layers-help">{t('layers.help.machine')}</p>
          <MachineView site={site} entity={entity} period={period} info={info} resources={resources} onSelect={setLayersEntity} />
        </>
      )}
    </div>
  )
}
