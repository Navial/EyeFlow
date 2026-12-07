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
import { CoverageChip } from '../costs/CoverageBand'
import { Prov } from '../../components/Provenance'
import { normShare } from '../../lib/provenance'
import { MONEY_EPS, hourBill, hourBillShare, nodeRoles, stripPrice } from './model'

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
  const hourMs = graph.at ? Date.parse(graph.at) : Date.now()   // (pas rendu sans mesure : voir FactoryView)
  const day = localDate(hourMs, tz)
  const isToday = day === localDate(Date.now(), tz)
  const byDay = graph.span === 'day'            // cumul de la journée : pas de « coût de l'heure », et le prix est le prix moyen du jour
  const billQ = useBill(day, addDays(day, 1), valued.length > 0, pinned === null)
  // Une journée sans ligne de facture ne vaut 0 € que si l'usine a des mesures ce jour-là ; sinon le coût est inconnu (« — »), jamais 0.
  const m = site.measurements
  const dayMeasured = !!m?.first && !!m?.last && day >= localDate(Date.parse(m.first), tz) && day <= localDate(Date.parse(m.last), tz)

  const stats = useMemo(() => {
    const roles = nodeRoles(graph)
    return valued.map((r) => {
      const edges = graph.edges.filter((e) => e.resource === r.code)
      const hour = hourBill(edges, roles)
      const { price, period } = stripPrice(edges, roles)
      // Aucune ligne de facture ce jour-là (pas de livraison de mazout) : rien n'a été acheté, 0 € ; une ligne sans tarif reste « — ».
      const row = billQ.data?.rows.find((x) => x.resource === r.code)
      const dayCost = billQ.data ? (row ? row.cost : dayMeasured ? 0 : null) : null
      // Part estimée de l'heure (flux de l'heure) et de la journée (ligne de facture, champ facultatif de l'API).
      const hourShare = hourBillShare(edges, roles)
      const dayShare = normShare((row as { estimated_share?: number } | undefined)?.estimated_share)
      return { r, hour, price, period, dayCost, hourShare, dayShare }
    })
  }, [graph, valued, billQ.data, dayMeasured])

  const dayPeriod = useMemo(() => ({ from: day, to: addDays(day, 1) }), [day])
  if (valued.length === 0) return null
  const cur = graph.currency ?? site.currency
  return (
    <div className="cost-strip" role="status" aria-label={t('cost.label')}>
      {stats.map(({ r, hour, price, period, dayCost, hourShare, dayShare }) => (
        <div className="cost-res" key={r.code}>
          <span className="cost-name" style={{ color: tint(r.color) }}><Icon icon={resourceIcon(r)} size={18} stroke={2.1} /><span>{r.name}</span></span>
          <span className="cost-stat" title={t(byDay ? 'cost.priceDayHint' : 'cost.priceHint', { unit: prettyUnit(r.unit) })}>
            <span className="cost-k">{t(byDay ? 'cost.priceAvg' : 'cost.price')}</span><b>{fmtUnitPrice(price, cur, r.unit)}</b>{period && <em>{periodLabel(period)}</em>}
          </span>
          {!byDay && (
            <span className="cost-stat" title={t('cost.hourHint')}>
              <span className="cost-k"><span className="cost-long">{t('cost.hour')}</span><span className="cost-short">{t('cost.hourShort')}</span></span><b className={(hour ?? 0) < -MONEY_EPS ? 'gain' : undefined}><Prov share={hourShare}>{fmtMoney(hour, cur)}</Prov></b>
            </span>
          )}
          <span className="cost-stat" title={t('cost.dayHint')}>
            <span className="cost-k">{isToday ? t('cost.today') : t('cost.thatDay')}</span><b className={(dayCost ?? 0) < -MONEY_EPS ? 'gain' : undefined}><Prov share={dayShare}>{fmtMoney(dayCost, cur)}</Prov></b>
          </span>
        </div>
      ))}
      {/* Part mesurée / estimée de la journée : seulement s'il y a des quantités estimées (sinon rien ne change). */}
      <CoverageChip period={dayPeriod} live={pinned === null} />
    </div>
  )
}
