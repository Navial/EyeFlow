/**
 * Construit les couches du graphe « consommation / production » à partir des séries de l'API.
 *
 * Pour une ressource donnée, chaque flux est lu des deux côtés :
 *  - l'entité d'origine PRODUIT (fournit) ce flux ;
 *  - l'entité de destination le CONSOMME (le reçoit), seulement si elle l'utilise en « consommation ».
 * Un relais (équipement qui reçoit cette ressource en « transit » ou en « stockage » : tableau de distribution, cuve) n'a pas de
 * couche de production, et ce qu'il reçoit n'est pas une consommation : sinon la même énergie serait comptée deux fois
 * (une fois à l'entrée du tableau, une fois à sa sortie).
 */
import type { SeriesFlow } from '../../api/types'
import { translate } from '../../i18n'

export type Mode = 'balance' | 'consumption' | 'production'
export type Side = 'prod' | 'cons'

export interface EntityInfo { name: string }

export interface Layer {
  key: string
  entity: string
  name: string
  side: Side
  color: string
  /** Valeurs signées telles que tracées (consommation négative en mode bilan). */
  values: number[]
  /** Total en valeur absolue sur la période. */
  total: number
  isOthers: boolean
  /** Couche « Non attribué » (hachurée) : ce qu'aucune mesure ne retrouve à la sortie d'un relais. */
  unattributed?: boolean
}

export interface LayerModel {
  times: string[]
  layers: Layer[]
  unit: string
  totals: { prod: number; cons: number }
}

export const MAX_SLOTS = 8

interface Contribution { entity: string; side: Side; flow: SeriesFlow }

function contributions(flows: SeriesFlow[], info: ReadonlyMap<string, EntityInfo>): Contribution[] {
  const out: Contribution[] = []
  // Relais d'une ressource : reçoit cette ressource autrement qu'en consommation.
  const relay = new Set(flows.filter((f) => f.usage !== 'consumption').map((f) => `${f.to_entity}|${f.resource}`))
  for (const flow of flows) {
    if (info.has(flow.from_entity) && !relay.has(`${flow.from_entity}|${flow.resource}`)) out.push({ entity: flow.from_entity, side: 'prod', flow })
    if (info.has(flow.to_entity) && flow.usage === 'consumption') out.push({ entity: flow.to_entity, side: 'cons', flow })
  }
  return out
}

/**
 * Teinte de chaque entité, par rang parmi celles qui ont des données : d'abord les consommateurs, du plus gros au plus petit (ils se
 * suivent dans la pile, donc prennent des teintes voisines de la palette, faites pour se distinguer), puis les seuls producteurs.
 * Calculée avant les filtres : décocher une machine ne repeint pas les autres. Au-delà de 8 : les 7 plus grosses, le reste = « Autres ».
 */
export function assignSlots(flows: SeriesFlow[], info: ReadonlyMap<string, EntityInfo>): Map<string, number | null> {
  const totals = { cons: new Map<string, number>(), prod: new Map<string, number>() }
  for (const c of contributions(flows, info)) {
    const sum = c.flow.points.reduce((a, p) => a + Math.abs(p.v ?? 0), 0)
    totals[c.side].set(c.entity, (totals[c.side].get(c.entity) ?? 0) + sum)
  }
  const size = (e: string) => Math.max(totals.cons.get(e) ?? 0, totals.prod.get(e) ?? 0)
  const withData = [...new Set([...totals.cons.keys(), ...totals.prod.keys()])].filter((e) => size(e) > 0)
  const bySize = (of: (e: string) => number) => (a: string, b: string) => of(b) - of(a) || a.localeCompare(b)
  const keep = new Set(withData.length <= MAX_SLOTS ? withData : [...withData].sort(bySize(size)).slice(0, MAX_SLOTS - 1))
  const consumers = withData.filter((e) => (totals.cons.get(e) ?? 0) > 0).sort(bySize((e) => totals.cons.get(e)!))
  const producers = withData.filter((e) => !consumers.includes(e)).sort(bySize(size))
  const slots = new Map<string, number | null>()
  let next = 0
  for (const e of [...consumers, ...producers]) slots.set(e, keep.has(e) ? next++ : null)
  return slots
}

export interface BuildOptions {
  mode: Mode
  hiddenEntities: ReadonlySet<string>
  showLosses: boolean
  info: ReadonlyMap<string, EntityInfo>
  palette: string[]
  othersColor: string
  /** Montants en euros : un revenu (injection, revente) compte comme un montant, en valeur absolue, comme une quantité. */
  money?: boolean
  /** Unité affichée à la place de celle des flux (le symbole de la devise en mode montants). */
  unit?: string
  /** Axe complet de la période (barres sans mesure comprises) ; par défaut, les seuls instants présents dans les séries. */
  times?: string[]
  /** « Non mesuré » des relais, aligné sur `times`, dans l'unité affichée (quantités, ou montants estimés en euros). */
  unattributed?: { values: number[]; total: number } | null
  /** Teintes déjà attribuées (`assignSlots`) ; par défaut, calculées sur les séries fournies. */
  slots?: ReadonlyMap<string, number | null>
}

type ShownOptions = Pick<BuildOptions, 'mode' | 'hiddenEntities' | 'showLosses'>

/** La contribution passe-t-elle les réglages (lecture, équipements masqués, pertes) ? */
function isShown(c: Contribution, o: ShownOptions): boolean {
  if (o.hiddenEntities.has(c.entity)) return false
  if (c.flow.is_loss && !o.showLosses) return false
  if (o.mode === 'consumption') return c.side === 'cons'
  if (o.mode === 'production') return c.side === 'prod'
  return true
}

/** Flux qui entrent réellement dans les couches : les seuls dont un prix manquant compte. */
export function shownFlows(flows: SeriesFlow[], o: ShownOptions & Pick<BuildOptions, 'info'>): SeriesFlow[] {
  const codes = new Set(contributions(flows, o.info).filter((c) => isShown(c, o)).map((c) => c.flow.flow_code))
  return flows.filter((f) => codes.has(f.flow_code))
}

export function buildLayers(flows: SeriesFlow[], o: BuildOptions): LayerModel {
  const unit = o.unit ?? flows[0]?.unit ?? ''
  const slots = o.slots ?? assignSlots(flows, o.info)

  const stamps = new Map<number, string>()
  if (o.times) for (const t of o.times) stamps.set(Date.parse(t), t)
  else for (const f of flows) for (const p of f.points) stamps.set(Date.parse(p.t), p.t)
  const order = [...stamps.keys()].sort((a, b) => a - b)
  const times = order.map((k) => stamps.get(k)!)
  const index = new Map(order.map((k, i) => [k, i]))

  const acc = new Map<string, Layer>()
  for (const c of contributions(flows, o.info)) {
    if (!isShown(c, o)) continue

    const slot = slots.get(c.entity) ?? null
    const entityKey = slot === null ? 'others' : c.entity
    const key = `${entityKey}|${c.side}`
    let layer = acc.get(key)
    if (!layer) {
      layer = {
        key, entity: entityKey, side: c.side, isOthers: slot === null,
        name: slot === null ? translate('layers.others') : o.info.get(c.entity)?.name ?? c.entity,
        color: slot === null ? o.othersColor : o.palette[slot % o.palette.length],
        values: new Array<number>(times.length).fill(0), total: 0,
      }
      acc.set(key, layer)
    }
    const sign = o.mode === 'balance' && c.side === 'cons' ? -1 : 1
    for (const p of c.flow.points) {
      const i = index.get(Date.parse(p.t))
      if (i === undefined || p.v === null) continue
      const v = o.money ? Math.abs(p.v) : p.v
      layer.values[i] += sign * v
      layer.total += v
    }
  }

  let layers = [...acc.values()].filter((l) => l.total !== 0 || l.values.some((v) => v !== 0))
  // Une entité présente des deux côtés (ex. le réseau qui fournit puis reçoit l'injection) : on précise le sens.
  const both = new Set<string>()
  for (const l of layers) if (layers.some((m) => m !== l && m.entity === l.entity)) both.add(l.entity)
  layers = layers.map((l) => (both.has(l.entity) ? { ...l, name: translate('layers.sideName', { name: l.name, side: translate(l.side === 'prod' ? 'io.output' : 'io.input') }) } : l))
  const gap = o.unattributed
  if (gap && o.mode !== 'production' && (gap.total > 0 || gap.values.some((v) => v !== 0))) {
    const sign = o.mode === 'balance' ? -1 : 1
    layers.push({
      key: 'unattributed', entity: 'unattributed', side: 'cons', isOthers: false, unattributed: true,
      name: translate('layers.unattributed'), color: o.othersColor, values: gap.values.map((v) => (v === 0 ? 0 : sign * v)), total: gap.total,
    })
  }
  // Couches empilées : la production d'abord (au-dessus de l'axe), les plus grosses au plus près de l'axe, puis « Autres », puis « Non attribué ».
  layers.sort((a, b) => (a.side === b.side
    ? Number(a.unattributed ?? false) - Number(b.unattributed ?? false) || Number(a.isOthers) - Number(b.isOthers) || b.total - a.total
    : a.side === 'prod' ? -1 : 1))

  const totals = { prod: 0, cons: 0 }
  for (const l of layers) totals[l.side] += l.total
  return { times, layers, unit, totals }
}
