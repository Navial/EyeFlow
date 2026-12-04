import { useMemo, useState } from 'react'
import { apiUrl } from '../../api/client'
import { useCostBill, useCostByEntity, useResources } from '../../api/queries'
import type { SiteInfo } from '../../api/types'
import { useT, type TKey } from '../../i18n'
import { Prov, ShareNote } from '../../components/Provenance'
import { fmtMoney, fmtNumber, fmtPercent, prettyUnit } from '../../lib/format'
import { fmtEstMoney, hasEstimate, isMixed } from '../../lib/provenance'
import { HOUR, addDays, daysBetween, localDate } from '../../lib/time'
import { useTheme } from '../../state/theme'
import { OTHERS_COLOR } from '../layers/palette'
import { Collapsible } from '../../components/Collapsible'
import { SortableSections } from '../../components/SortableSections'
import { RefillList } from '../refills/RefillList'
import { BillChart, MachineChart } from './CostCharts'
import { CoverageBand } from './CoverageBand'
import { costGranularity, machineCosts, netEstimatedShare, stackByResource, totalsByResource, uncostedHours } from './model'

type Preset = '7d' | '30d' | '90d' | 'month' | 'custom'
const PRESETS: Preset[] = ['7d', '30d', '90d', 'month', 'custom']
const PRESET_DAYS = { '7d': 7, '30d': 30, '90d': 90 } as const
const PER_KEY: Record<'day' | 'week' | 'month', TKey> = { day: 'costs.per.day', week: 'costs.per.week', month: 'costs.per.month' }

export function CostsView({ site }: { site: SiteInfo }) {
  const t = useT()
  const { resolved } = useTheme()
  const tz = site.timezone
  const resourcesQ = useResources()
  const [preset, setPreset] = useState<Preset>('30d')
  const [custom, setCustom] = useState<{ from: string; to: string } | null>(null)

  const endExclusive = site.measurements?.end_exclusive ? Date.parse(site.measurements.end_exclusive) : null
  const lastDate = endExclusive === null ? null : localDate(endExclusive - HOUR, tz)

  const period = useMemo(() => {
    if (lastDate === null) return null
    if (preset === 'custom') {
      const c = custom ?? { from: addDays(lastDate, -29), to: lastDate }
      return { from: c.from, to: addDays(c.to, 1), days: daysBetween(c.from, c.to) + 1 }
    }
    if (preset === 'month') {
      const first = `${lastDate.slice(0, 8)}01`
      return { from: first, to: addDays(lastDate, 1), days: daysBetween(first, lastDate) + 1 }
    }
    const n = PRESET_DAYS[preset]
    return { from: addDays(lastDate, -(n - 1)), to: addDays(lastDate, 1), days: n }
  }, [preset, custom, lastDate])

  const from = period?.from ?? ''
  const to = period?.to ?? ''
  const granularity = costGranularity(period?.days ?? 30)
  const ready = period !== null
  const billQ = useCostBill(from, to, granularity, ready)
  const totalQ = useCostBill(from, to, 'total', ready)
  const entityQ = useCostByEntity(from, to, ready)

  const resources = resourcesQ.data ?? []
  const looks = useMemo(() => {
    const m = new Map<string, { name: string; color: string }>()
    for (const r of resources) m.set(r.code, { name: r.name, color: r.color })
    return m
  }, [resources])
  const unitOf = (code: string) => prettyUnit(resources.find((r) => r.code === code)?.unit ?? '')

  const currency = billQ.data?.meta.currency ?? 'EUR'
  const stack = useMemo(() => stackByResource(billQ.data?.rows ?? [], looks), [billQ.data, looks])
  const totals = useMemo(() => totalsByResource(totalQ.data?.rows ?? []), [totalQ.data])
  const missing = uncostedHours(totalQ.data?.rows ?? [])
  const machines = useMemo(() => machineCosts(entityQ.data?.rows ?? []), [entityQ.data])

  const net = totalQ.data?.meta.net_total ?? stack.net
  // Part du montant calculée sur des quantités estimées (« dont 18 % estimé ») : celle de l'API, sinon pondérée sur les lignes.
  const netShare = useMemo(() => netEstimatedShare(totalQ.data?.meta, totalQ.data?.rows ?? []), [totalQ.data])
  const anyEstimate = hasEstimate(netShare) || machines.some((m) => hasEstimate(m.estimatedShare))
  const days = period?.days ?? 1
  const biggest = totals[0]
  const presetLabel = (p: Preset) => (p === 'month' ? t('costs.preset.month') : p === 'custom' ? t('layers.range.custom') : t('layers.range.days', { n: PRESET_DAYS[p] }))
  const csv = (path: string, extra: Record<string, string>) => (ready ? apiUrl(path, { from, to, format: 'csv', ...extra }) : '#')
  // Sans aucune mesure (`ready` faux : pas de dernière date), les requêtes ne partent pas : pas de totaux, jamais « 0,00 € » à la place d'une valeur absente.
  const empty = !ready || (!billQ.isPending && stack.series.length === 0)
  const error = billQ.error ?? entityQ.error
  const money = (v: number | null) => fmtMoney(v, currency)

  return (
    <div className="layers costs">
      <div className="layers-controls">
        <div className="field">
          <span>{t('costs.period')}</span>
          <div className="seg" role="group" aria-label={t('costs.period')}>
            {PRESETS.map((p) => <button key={p} className={preset === p ? 'is-on' : ''} aria-pressed={preset === p} onClick={() => setPreset(p)}>{presetLabel(p)}</button>)}
          </div>
        </div>
        {preset === 'custom' && lastDate && (
          <div className="field">
            <span>{t('layers.fromTo')}</span>
            <div className="date-pair">
              <input type="date" aria-label={t('layers.firstDay')} value={(custom ?? { from: addDays(lastDate, -29) }).from} max={lastDate}
                onChange={(e) => e.target.value && setCustom({ from: e.target.value, to: custom?.to ?? lastDate })} />
              <input type="date" aria-label={t('layers.lastDay')} value={custom?.to ?? lastDate} max={lastDate}
                onChange={(e) => e.target.value && setCustom({ from: custom?.from ?? addDays(lastDate, -29), to: e.target.value })} />
            </div>
          </div>
        )}
      </div>
      <p className="muted layers-help">{t('costs.help')}</p>
      <CoverageBand period={ready ? { from, to } : null} resourceName={(code, fallback) => looks.get(code)?.name ?? fallback} />
      {error && <div className="overlay-msg is-error">{(error as Error).message}</div>}
      {!error && empty && <p className="muted">{t('costs.empty')}</p>}

      {!empty && (
        <>
          <div className="kpis">
            <div className="kpi" title={t('costs.kpi.net.hint')}>
              <span className="kpi-label">{t('costs.kpi.net')}</span>
              <b className="kpi-value"><Prov share={netShare}>{money(net)}</Prov></b>
              <span className="muted">{t('costs.kpi.net.hint')}</span>
              <ShareNote share={netShare} block />
            </div>
            <div className="kpi">
              <span className="kpi-label">{t('costs.kpi.perDay')}</span>
              <b className="kpi-value"><Prov share={netShare}>{money(net / days)}</Prov></b>
              <span className="muted">{t('layers.range.days', { n: days })}</span>
            </div>
            <div className="kpi">
              <span className="kpi-label">{t('costs.kpi.biggest')}</span>
              <b className="kpi-value">{biggest ? (looks.get(biggest.resource)?.name ?? biggest.resource) : '—'}</b>
              <span className="muted">{biggest?.share != null ? `${fmtEstMoney(biggest.cost, currency, biggest.estimatedShare)} · ${fmtPercent(biggest.share)}` : ''}</span>
            </div>
          </div>

          {missing > 0 && <p className="warn-note" role="status">{t('costs.uncosted', { n: missing })}</p>}
          {anyEstimate && <p className="muted prov-legend">{t('prov.legend.costs')}</p>}
        </>
      )}

      <SortableSections storageKey="flowmon.costs.order.v1" sections={[
        // Pleins (remplissages de tout stock livré) : leur prix fait le coût de la ressource livrée (les gestionnaires, sans accès à l'Administration, les chiffrent ici)
        { id: 'refills', label: t('refill.list.title'), node: <RefillList timezone={tz} /> },
        { id: 'bill', label: t('costs.bill.title'), node: empty ? null : (
          <Collapsible id="costs-bill" className="chart-card" title={t('costs.bill.title')} summary={fmtEstMoney(net, currency, netShare)}>
            <p className="muted">{t('costs.bill.help')} {t(PER_KEY[granularity])}</p>
            <BillChart model={stack} granularity={granularity} timezone={tz} currency={currency} theme={resolved} />
          </Collapsible>) },
        { id: 'resources', label: t('costs.resources.title'), node: empty ? null : (
          <Collapsible id="costs-resources" className="table-card" title={t('costs.resources.title')}
            summary={biggest ? `${looks.get(biggest.resource)?.name ?? biggest.resource}${biggest.share != null ? ` · ${fmtPercent(biggest.share)}` : ''}` : undefined}
            actions={<a className="btn" href={csv('/costs/bill', { granularity, group_by: 'resource' })} download>{t('costs.export')}</a>}>
            <table>
              <thead><tr><th>{t('costs.col.resource')}</th><th className="num">{t('costs.col.quantity')}</th><th className="num">{t('costs.col.cost')}</th><th className="num">{t('costs.col.share')}</th></tr></thead>
              <tbody>
                {totals.map((r) => (
                  <tr key={r.resource}>
                    <td><span className="sw" style={{ background: looks.get(r.resource)?.color ?? OTHERS_COLOR[resolved] }} />{looks.get(r.resource)?.name ?? r.resource}</td>
                    <td className="num"><Prov share={r.estimatedShare}>{r.quantity === null ? '—' : `${fmtNumber(r.quantity)} ${unitOf(r.resource)}`}</Prov></td>
                    <td className="num">{r.cost === null ? t('costs.noTariff') : <Prov share={r.estimatedShare}>{money(r.cost)}</Prov>}{r.cost !== null && isMixed(r.estimatedShare) && <ShareNote share={r.estimatedShare} block />}</td>
                    <td className="num">{r.share === null ? '—' : fmtPercent(r.share)}</td>
                  </tr>
                ))}
              </tbody>
              <tfoot><tr><td colSpan={2}>{t('costs.net')}</td><td className="num"><Prov share={netShare}>{money(net)}</Prov><ShareNote share={netShare} block /></td><td /></tr></tfoot>
            </table>
          </Collapsible>) },
        { id: 'machines', label: t('costs.equipment.title'), node: empty || machines.length === 0 ? null : (
          <Collapsible id="costs-machines" className="chart-card" title={t('costs.equipment.title')} summary={`${machines[0].name} · ${fmtEstMoney(machines[0].total, currency, machines[0].estimatedShare)}`}
            actions={<a className="btn" href={csv('/costs/by-entity', {})} download>{t('costs.export')}</a>}>
            <p className="muted">{t('costs.equipment.help')}</p>
            <div className="machine-costs" style={{ height: Math.max(220, machines.length * 34 + 70) }}>
              <MachineChart machines={machines} looks={looks} currency={currency} theme={resolved} />
            </div>
          </Collapsible>) },
      ]} />
    </div>
  )
}
