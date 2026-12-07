/**
 * Évolution d'UNE ressource à travers UNE machine, période par période (vue « Jour par jour » de Couches > Par équipement).
 *
 * Même lecture que la vue « Par ressource » en mode bilan : les OUTPUT de la machine au-dessus de l'axe, les INPUT en dessous,
 * une couche par voisin (origine d'un input, destination d'un output). Les pertes ont leur propre couche, nommée « … (Perte) ».
 * Le résultat est un `LayerModel` : le même graphique (LayersChart) l'affiche.
 */
import type { SeriesFlow } from '../../api/types'
import { translate } from '../../i18n'
import type { EntityInfo, Layer, LayerModel, Side } from './buildLayers'
import { MAX_SLOTS } from './buildLayers'

export interface DailyOptions {
  /** Code de la machine au centre. */
  center: string
  hiddenEntities: ReadonlySet<string>
  showLosses: boolean
  info: ReadonlyMap<string, EntityInfo>
  palette: string[]
  othersColor: string
  /** Montants en euros : valeur absolue (un revenu compte comme un montant). */
  money?: boolean
  unit?: string
  /** Axe complet de la période ; par défaut, les seuls instants présents dans les séries. */
  times?: string[]
}

/** Les ressources présentes dans les séries de la machine, dans l'ordre de première apparition. */
export function resourcesOf(flows: SeriesFlow[]): string[] {
  return [...new Set(flows.map((f) => f.resource))]
}

export function buildMachineDaily(flows: SeriesFlow[], o: DailyOptions): LayerModel {
  const unit = o.unit ?? flows[0]?.unit ?? ''
  const stamps = new Map<number, string>()
  if (o.times) for (const t of o.times) stamps.set(Date.parse(t), t)
  else for (const f of flows) for (const p of f.points) stamps.set(Date.parse(p.t), p.t)
  const order = [...stamps.keys()].sort((a, b) => a - b)
  const times = order.map((k) => stamps.get(k)!)
  const index = new Map(order.map((k, i) => [k, i]))

  const sideOf = (f: SeriesFlow): Side | null => (f.from_entity === o.center ? 'prod' : f.to_entity === o.center ? 'cons' : null)
  const neighbourOf = (f: SeriesFlow, side: Side) => (side === 'prod' ? f.to_entity : f.from_entity)
  const val = (v: number) => (o.money ? Math.abs(v) : v)

  // Teinte par voisin, indépendante des filtres : ≤ 8 voisins, ordre alphabétique des codes ; au-delà, les 7 plus gros puis « Autres ».
  const sizes = new Map<string, number>()
  for (const f of flows) {
    const side = sideOf(f)
    if (side === null) continue
    const n = neighbourOf(f, side)
    sizes.set(n, (sizes.get(n) ?? 0) + f.points.reduce((a, p) => a + Math.abs(p.v ?? 0), 0))
  }
  const codes = [...sizes.keys()].sort()
  const slots = new Map<string, number | null>()
  if (codes.length <= MAX_SLOTS) codes.forEach((c, i) => slots.set(c, i))
  else {
    const keep = new Set([...codes].sort((a, b) => sizes.get(b)! - sizes.get(a)! || a.localeCompare(b)).slice(0, MAX_SLOTS - 1))
    let i = 0
    for (const c of codes) slots.set(c, keep.has(c) ? i++ : null)
  }

  const acc = new Map<string, Layer>()
  for (const f of flows) {
    const side = sideOf(f)
    if (side === null) continue
    const n = neighbourOf(f, side)
    if (o.hiddenEntities.has(n) || (f.is_loss && !o.showLosses)) continue
    const slot = slots.get(n) ?? null
    const entity = slot === null ? 'others' : n
    const key = `${entity}|${side}|${f.is_loss ? 'loss' : 'use'}`
    let layer = acc.get(key)
    if (!layer) {
      const base = slot === null ? translate('layers.others') : o.info.get(n)?.name ?? n
      layer = {
        key, entity, side, isOthers: slot === null,
        name: f.is_loss ? translate('layers.sideName', { name: base, side: translate('io.loss') }) : base,
        color: slot === null ? o.othersColor : o.palette[slot % o.palette.length],
        values: new Array<number>(times.length).fill(0), total: 0,
      }
      acc.set(key, layer)
    }
    const sign = side === 'cons' ? -1 : 1
    for (const p of f.points) {
      const i = index.get(Date.parse(p.t))
      if (i === undefined || p.v === null) continue
      layer.values[i] += sign * val(p.v)
      layer.total += val(p.v)
    }
  }

  const layers = [...acc.values()].filter((l) => l.total !== 0 || l.values.some((v) => v !== 0))
  layers.sort((a, b) => (a.side === b.side ? Number(a.isOthers) - Number(b.isOthers) || b.total - a.total : a.side === 'prod' ? -1 : 1))
  const totals = { prod: 0, cons: 0 }
  for (const l of layers) totals[l.side] += l.total
  return { times, layers, unit, totals }
}
