/**
 * Écran Consommations (le dossier garde son nom d'origine, `layers`) : les réglages (ressource, période, unité), puis la vue d'ensemble d'une ressource (`Overview`), ou, pour un
 * équipement ouvert depuis une ligne ou un lien `#/consommations?entity=`, sa fiche (`EquipmentSheet`).
 */
import { useEffect, useMemo } from 'react'
import { apiUrl } from '../../api/client'
import { useResources } from '../../api/queries'
import type { Resource, SiteInfo, TreeNodeDto } from '../../api/types'
import { useAuth } from '../../auth/AuthContext'
import { canSeeCosts } from '../../auth/model'
import { useT } from '../../i18n'
import { currencySymbol, prettyUnit } from '../../lib/format'
import { HOUR, addDays, daysBetween, localDate, toApiTime } from '../../lib/time'
import { useRemembered } from '../../state/remember'
import { replaceHash, routeHref } from '../../state/route'
import { MAX_PERIOD_DAYS, isDrawableRange } from './buckets'
import type { EntityInfo } from './buildLayers'
import { selectableGroups } from './entityOptions'
import { EquipmentSheet } from './EquipmentSheet'
import { Overview, pickGranularity } from './Overview'

type Preset = '24h' | '7d' | '30d' | '90d' | 'custom'

const PRESETS: Preset[] = ['24h', '7d', '30d', '90d', 'custom']
const PRESET_DAYS: Record<'7d' | '30d' | '90d', number> = { '7d': 7, '30d': 30, '90d': 90 }
/** Ressources en accès direct (les premières de la configuration) ; les autres sont dans la liste. */
const PILLS = 6

function collectInfo(node: TreeNodeDto, out: Map<string, EntityInfo>): Map<string, EntityInfo> {
  if (node.type === 'entity') out.set(node.code, { name: node.name })
  for (const c of node.children ?? []) collectInfo(c, out)
  return out
}

interface Props {
  site: SiteInfo
  tree: TreeNodeDto
  /** Lien `#/consommations?resource=` : ouvre la vue d'ensemble sur cette ressource. */
  initialResource?: string
  /** Lien `#/consommations?entity=` : ouvre la fiche de cet équipement. */
  initialEntity?: string
}

export function LayersView({ site, tree, initialResource, initialEntity }: Props) {
  const t = useT()
  const resourcesQ = useResources()
  const tz = site.timezone
  const resources: Resource[] = resourcesQ.data ?? []

  const [picked, setPicked] = useRemembered('conso.resource', 'elec', initialResource)
  useEffect(() => { if (initialResource) setPicked(initialResource) }, [initialResource, setPicked])
  const pick = (code: string) => { setPicked(code); replaceHash('consommations', { resource: code }) }
  const current = resources.find((r) => r.code === picked) ?? resources[0]
  // Quantités (kWh, kg…) ou prix (euros) : le prix demande le droit de voir les montants, et une ressource valorisée par un tarif.
  const costsAllowed = canSeeCosts(useAuth().state)
  const [value, setValue] = useRemembered<'quantity' | 'cost'>('conso.value', 'quantity')
  const [preset, setPreset] = useRemembered<Preset>('conso.preset', '7d')
  const [detail, setDetail] = useRemembered<'day' | 'hour' | null>('conso.detail', null)

  const endExclusive = site.measurements?.end_exclusive ? Date.parse(site.measurements.end_exclusive) : null
  const lastDate = endExclusive === null ? null : localDate(endExclusive - HOUR, tz)
  const [custom, setCustom] = useRemembered<{ from: string; to: string } | null>('conso.custom', null)

  const period = useMemo(() => {
    if (endExclusive === null || lastDate === null) return null
    if (preset === 'custom') {
      const c = custom ?? { from: addDays(lastDate, -13), to: lastDate }
      if (!isDrawableRange(c.from, c.to)) return null
      return { from: c.from, to: addDays(c.to, 1), days: daysBetween(c.from, c.to) + 1 }
    }
    if (preset === '24h') return { from: toApiTime(endExclusive - 24 * HOUR), to: toApiTime(endExclusive), days: 1 }
    const n = PRESET_DAYS[preset]
    return { from: addDays(lastDate, -(n - 1)), to: addDays(lastDate, 1), days: n }
  }, [preset, custom, endExclusive, lastDate])
  const invalidPeriod = period === null && preset === 'custom' && lastDate !== null

  const info = useMemo(() => collectInfo(tree, new Map()), [tree])
  const groups = useMemo(() => selectableGroups(tree), [tree])
  // Un lien vers un équipement inconnu ramène à la vue d'ensemble : jamais une fiche choisie au hasard.
  const entity = initialEntity && info.has(initialEntity) ? initialEntity : null
  const sheet = entity !== null
  // Vue d'ensemble : seul un tarif donne un prix. La fiche montre quantités et montants côte à côte, sans bascule.
  const priceAvailable = costsAllowed && current?.valuation === 'tariff'
  const money = value === 'cost' && priceAvailable
  const symbol = currencySymbol(site.currency)

  const csv = period && current
    ? apiUrl('/series', { resource: current.code, from: period.from, to: period.to, granularity: pickGranularity(period.days, detail), include_losses: true, format: 'csv', ...(money ? { value: 'cost' } : {}) })
    : null
  const presetLabel = (p: Preset) => (p === '24h' ? t('layers.range.24h') : p === 'custom' ? t('layers.range.custom') : t('layers.range.days', { n: PRESET_DAYS[p] }))
  const quantityLabel = current ? prettyUnit(current.unit) : ''

  return (
    <div className="layers">
      {sheet && <p className="crumbs"><a href={routeHref('consommations')}>← {t('cons.back')}</a></p>}
      <div className="layers-controls">
        {sheet ? (
          <label className="field">
            <span>{t('layers.equipment')}</span>
            <select value={entity} onChange={(e) => { window.location.hash = routeHref('consommations', { entity: e.target.value }).slice(1) }}>
              {groups.map((g) => (
                <optgroup key={g.key} label={g.label}>
                  {g.entities.map((e) => <option key={e.code} value={e.code}>{e.name}</option>)}
                </optgroup>
              ))}
            </select>
          </label>
        ) : (
          <div className="pills" role="group" aria-label={t('layers.resource')}>
            {resources.slice(0, PILLS).map((r) => (
              <button key={r.code} type="button" className={current?.code === r.code ? 'is-on' : ''} aria-pressed={current?.code === r.code} onClick={() => pick(r.code)}>{r.name}</button>
            ))}
            {resources.length > PILLS && (
              <select aria-label={t('cons.allResources', { n: resources.length })}
                className={resources.slice(PILLS).some((r) => r.code === current?.code) ? 'is-on' : ''}
                value={resources.slice(PILLS).some((r) => r.code === current?.code) ? current!.code : ''}
                onChange={(e) => e.target.value && pick(e.target.value)}>
                <option value="">{t('cons.allResources', { n: resources.length })}</option>
                {resources.slice(PILLS).map((r) => <option key={r.code} value={r.code}>{r.name}</option>)}
              </select>
            )}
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
        {!sheet && <div className="field">
          <span>{t('layers.value')}</span>
          <div className="seg" role="group" aria-label={t('layers.value.label')}>
            <button className={!money ? 'is-on' : ''} aria-pressed={!money} onClick={() => setValue('quantity')}>{quantityLabel}</button>
            <button className={money ? 'is-on' : ''} aria-pressed={money} disabled={!priceAvailable} onClick={() => setValue('cost')}>{symbol}</button>
          </div>
          {!priceAvailable && <small className="muted">{t(!costsAllowed ? 'layers.value.noRight' : 'layers.value.noTariff')}</small>}
        </div>}
        {!sheet && csv && <a className="btn csv-link" href={csv} download>{t('layers.exportCsv')}</a>}
      </div>

      {invalidPeriod
        ? <p className="period-note" role="alert">{t('layers.period.invalid', { n: MAX_PERIOD_DAYS })}</p>
        : sheet
          ? <EquipmentSheet key={entity} site={site} entity={entity} period={period} info={info} resources={resources} costsAllowed={costsAllowed} detail={detail} onDetail={setDetail} />
          : <Overview site={site} resource={current} period={period} info={info} money={money} detail={detail} onDetail={setDetail} />}
    </div>
  )
}
