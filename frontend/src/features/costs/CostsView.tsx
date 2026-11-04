import { useCallback, useMemo, useState } from 'react'
import { apiUrl } from '../../api/client'
import { useCostBill, useCostByEntity, useCostCompare, useResources } from '../../api/queries'
import type { SiteInfo } from '../../api/types'
import { useT, type TKey } from '../../i18n'
import { fmtMoney, fmtNumber, fmtPercent, prettyUnit } from '../../lib/format'
import { HOUR, addDays, daysBetween, localDate } from '../../lib/time'
import { useTheme } from '../../state/theme'
import { OTHERS_COLOR } from '../layers/palette'
import { RefillList } from '../refills/RefillList'
import { BillChart, CompareChart, MachineChart } from './CostCharts'
import {
  compareModel, costGranularity, humanizeScenario, machineCosts, stackByResource, totalsByResource, uncostedHours,
} from './model'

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
  const compareQ = useCostCompare(from, to, granularity, ready)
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
  const compare = useMemo(() => compareModel(compareQ.data), [compareQ.data])
  const machines = useMemo(() => machineCosts(entityQ.data?.rows ?? []), [entityQ.data])
  const scenarioName = useCallback((code: string) => (code === 'actual' ? t('costs.scenario.actual') : humanizeScenario(code)), [t])

  const net = totalQ.data?.meta.net_total ?? stack.net
  const days = period?.days ?? 1
  const biggest = totals[0]
  const presetLabel = (p: Preset) => (p === 'month' ? t('costs.preset.month') : p === 'custom' ? t('layers.range.custom') : t('layers.range.days', { n: PRESET_DAYS[p] }))
  const csv = (path: string, extra: Record<string, string>) => (ready ? apiUrl(path, { from, to, format: 'csv', ...extra }) : '#')
  const empty = !billQ.isPending && stack.series.length === 0
  const error = billQ.error ?? compareQ.error ?? entityQ.error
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
      {error && <div className="overlay-msg is-error">{(error as Error).message}</div>}
      {!error && empty && <div className="overlay-msg">{t('costs.empty')}</div>}

      {!empty && (
        <>
          <div className="kpis">
            <div className="kpi" title={t('costs.kpi.net.hint')}>
              <span className="kpi-label">{t('costs.kpi.net')}</span>
              <b className="kpi-value">{money(net)}</b>
              <span className="muted">{t('costs.kpi.net.hint')}</span>
            </div>
            <div className="kpi">
              <span className="kpi-label">{t('costs.kpi.perDay')}</span>
              <b className="kpi-value">{money(net / days)}</b>
              <span className="muted">{t('layers.range.days', { n: days })}</span>
            </div>
            <div className="kpi">
              <span className="kpi-label">{t('costs.kpi.biggest')}</span>
              <b className="kpi-value">{biggest ? (looks.get(biggest.resource)?.name ?? biggest.resource) : '—'}</b>
              <span className="muted">{biggest?.share != null ? `${money(biggest.cost)} · ${fmtPercent(biggest.share)}` : ''}</span>
            </div>
            <div className="kpi">
              <span className="kpi-label">{t('costs.kpi.best')}</span>
              <b className="kpi-value">{compare.best ? scenarioName(compare.best.scenario) : compare.contracts.length > 1 ? t('costs.kpi.best.none') : '—'}</b>
              <span className="muted">{compare.best ? t('costs.kpi.best.saving', { amount: money(-compare.best.diff) }) : ''}</span>
            </div>
          </div>

          {missing > 0 && <p className="warn-note" role="status">{t('costs.uncosted', { n: missing })}</p>}

          <section className="chart-card">
            <h2 className="card-title">{t('costs.bill.title')}</h2>
            <p className="muted">{t('costs.bill.help')} {t(PER_KEY[granularity])}</p>
            <BillChart model={stack} granularity={granularity} timezone={tz} currency={currency} theme={resolved} />
          </section>

          <section className="table-card">
            <div className="table-head">
              <h2>{t('costs.resources.title')}</h2>
              <a className="btn" href={csv('/costs/bill', { granularity, group_by: 'resource' })} download>{t('costs.export')}</a>
            </div>
            <table>
              <thead><tr><th>{t('costs.col.resource')}</th><th className="num">{t('costs.col.quantity')}</th><th className="num">{t('costs.col.cost')}</th><th className="num">{t('costs.col.share')}</th></tr></thead>
              <tbody>
                {totals.map((r) => (
                  <tr key={r.resource}>
                    <td><span className="sw" style={{ background: looks.get(r.resource)?.color ?? OTHERS_COLOR[resolved] }} />{looks.get(r.resource)?.name ?? r.resource}</td>
                    <td className="num">{r.quantity === null ? '—' : `${fmtNumber(r.quantity)} ${unitOf(r.resource)}`}</td>
                    <td className="num">{r.cost === null ? t('costs.noTariff') : money(r.cost)}</td>
                    <td className="num">{r.share === null ? '—' : fmtPercent(r.share)}</td>
                  </tr>
                ))}
              </tbody>
              <tfoot><tr><td colSpan={2}>{t('costs.net')}</td><td className="num">{money(net)}</td><td /></tr></tfoot>
            </table>
          </section>

          <section className="chart-card">
            <h2 className="card-title">{t('costs.compare.title')}</h2>
            <p className="muted">{t('costs.compare.help')}</p>
            {compare.contracts.length < 2 ? (
              <p className="muted">{t('costs.compare.single')}</p>
            ) : (
              <>
                <p className="verdict">
                  {compare.best
                    ? t('costs.compare.best', { name: scenarioName(compare.best.scenario), amount: money(-compare.best.diff), pct: compare.best.diffRatio === null ? '—' : fmtPercent(Math.abs(compare.best.diffRatio)) })
                    : t('costs.compare.none')}
                </p>
                <table>
                  <thead><tr><th>{t('costs.compare.col.contract')}</th><th className="num">{t('costs.compare.col.total')}</th><th className="num">{t('costs.compare.col.diff')}</th></tr></thead>
                  <tbody>
                    {compare.contracts.map((c) => (
                      <tr key={c.scenario}>
                        <td>{scenarioName(c.scenario)}{c.isReference && <span className="tag">{t('costs.compare.reference')}</span>}</td>
                        <td className="num">{money(c.net)}</td>
                        <td className={`num${c.diff < -0.005 ? ' is-good' : ''}`}>
                          {c.isReference ? '—' : `${c.diff > 0 ? '+' : c.diff < 0 ? '−' : ''}${money(Math.abs(c.diff))}${c.diffRatio === null ? '' : ` (${fmtPercent(Math.abs(c.diffRatio))})`}`}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <h3 className="card-subtitle">{t('costs.compare.chart')}</h3>
                <CompareChart model={compare} labelOf={scenarioName} granularity={granularity} timezone={tz} currency={currency} theme={resolved} />
                <div className="table-head"><span /><a className="btn" href={csv('/costs/compare', { granularity })} download>{t('costs.export')}</a></div>
              </>
            )}
          </section>

          {machines.length > 0 && (
            <section className="chart-card">
              <h2 className="card-title">{t('costs.machines.title')}</h2>
              <p className="muted">{t('costs.machines.help')}</p>
              <div className="machine-costs" style={{ height: Math.max(220, machines.length * 34 + 70) }}>
                <MachineChart machines={machines} looks={looks} currency={currency} theme={resolved} />
              </div>
              <div className="table-head"><span /><a className="btn" href={csv('/costs/by-entity', {})} download>{t('costs.export')}</a></div>
            </section>
          )}
        </>
      )}
      {/* Pleins de citerne : leur prix fait le coût du mazout (les gestionnaires, sans accès à l'Administration, les chiffrent ici) */}
      <RefillList timezone={tz} titleId="costs-refills-title" />
    </div>
  )
}
