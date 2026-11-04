import { useMemo } from 'react'
import { useBill } from '../../api/queries'
import type { GraphResponse, SiteInfo } from '../../api/types'
import { Icon } from '../../components/Icon'
import { translateOptional, useT } from '../../i18n'
import { fmtMoney, fmtUnitPrice, prettyUnit } from '../../lib/format'
import { resourceIcon } from '../../lib/icons'
import { addDays, localDate } from '../../lib/time'
import { useFilters } from '../../state/filters'
import { useIconColor } from '../../state/theme'
import { MONEY_EPS } from './model'

/** Plage tarifaire (HP, HC, spot, unique...) dans la langue courante ; une plage inconnue s'écrit telle quelle. */
export const periodLabel = (period: string): string => translateOptional(`tariff.period.${period}`) ?? period

/**
 * Bandeau « argent » au-dessus du diagramme : prix en vigueur, coût de l'heure affichée et de la journée, pour les ressources
 * valorisées en euros (l'électricité pour l'instant ; les autres suivront, avec des prix saisis par commande ou livraison).
 * Coût = facture nette du site : achats moins injection du surplus solaire (flux qui sortent des sources).
 */
export function CostStrip({ graph, site }: { graph: GraphResponse; site: SiteInfo }) {
  const t = useT()
  const { at: pinned } = useFilters()
  const tint = useIconColor()
  const tz = site.timezone
  const valued = useMemo(() => graph.resources.filter((r) => r.valuation === 'tariff'), [graph.resources])
  const hourMs = Date.parse(graph.at)
  const day = localDate(hourMs, tz)
  const isToday = day === localDate(Date.now(), tz)
  const billQ = useBill(day, addDays(day, 1), valued.length > 0, pinned === null)

  const stats = useMemo(() => {
    const kind = new Map(graph.nodes.map((n) => [n.code, n.kind]))
    return valued.map((r) => {
      const edges = graph.edges.filter((e) => e.resource === r.code)
      const bill = edges.filter((e) => kind.get(e.from_entity) === 'source' && e.cost !== null && e.cost !== undefined)
      const hour = bill.length ? bill.reduce((sum, e) => sum + (e.cost ?? 0), 0) : null
      // Prix du réseau : le plus gros achat de l'heure (hors injection vers une source).
      const buy = edges
        .filter((e) => kind.get(e.from_entity) === 'source' && kind.get(e.to_entity) !== 'source' && (e.unit_price ?? 0) > 0)
        .sort((a, b) => (b.quantity ?? 0) - (a.quantity ?? 0))[0]
      const dayCost = billQ.data?.rows.find((x) => x.resource === r.code)?.cost ?? null
      return { r, hour, price: buy?.unit_price ?? null, period: buy?.price_period ?? null, dayCost }
    })
  }, [graph, valued, billQ.data])

  if (valued.length === 0) return null
  const cur = graph.currency ?? site.currency
  return (
    <div className="cost-strip" role="status" aria-label={t('cost.label')}>
      {stats.map(({ r, hour, price, period, dayCost }) => (
        <div className="cost-res" key={r.code}>
          <span className="cost-name" style={{ color: tint(r.color) }}><Icon icon={resourceIcon(r)} size={18} stroke={2.1} /><span>{r.name}</span></span>
          <span className="cost-stat" title={t('cost.priceHint', { unit: prettyUnit(r.unit) })}>
            <span className="cost-k">{t('cost.price')}</span><b>{fmtUnitPrice(price, cur, r.unit)}</b>{period && <em>{periodLabel(period)}</em>}
          </span>
          <span className="cost-stat" title={t('cost.hourHint')}>
            <span className="cost-k"><span className="cost-long">{t('cost.hour')}</span><span className="cost-short">{t('cost.hourShort')}</span></span><b className={(hour ?? 0) < -MONEY_EPS ? 'gain' : undefined}>{fmtMoney(hour, cur)}</b>
          </span>
          <span className="cost-stat" title={t('cost.dayHint')}>
            <span className="cost-k">{isToday ? t('cost.today') : t('cost.thatDay')}</span><b className={(dayCost ?? 0) < -MONEY_EPS ? 'gain' : undefined}>{fmtMoney(dayCost, cur)}</b>
          </span>
        </div>
      ))}
    </div>
  )
}
