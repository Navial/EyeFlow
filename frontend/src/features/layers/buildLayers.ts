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
 * Teinte de chaque entité, indépendante des filtres : décocher une machine ne repeint pas les autres.
 * ≤ 8 entités : ordre alphabétique des codes. Au-delà : les 7 plus grosses gardent une teinte, le reste = « Autres ».
 */
export function assignSlots(flows: SeriesFlow[], info: ReadonlyMap<string, EntityInfo>): Map<string, number | null> {
  const totals = new Map<string, number>()
  for (const c of contributions(flows, info)) {
    const sum = c.flow.points.reduce((a, p) => a + Math.abs(p.v ?? 0), 0)
    totals.set(c.entity, (totals.get(c.entity) ?? 0) + sum)
  }
  const codes = [...totals.keys()].sort()
  const slots = new Map<string, number | null>()
  if (codes.length <= MAX_SLOTS) {
    codes.forEach((c, i) => slots.set(c, i))
  } else {
    const ranked = [...codes].sort((a, b) => totals.get(b)! - totals.get(a)! || a.localeCompare(b)).slice(0, MAX_SLOTS - 1)
    const keep = new Set(ranked)
    let i = 0
    for (const c of codes) slots.set(c, keep.has(c) ? i++ : null)
  }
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
}

export function buildLayers(flows: SeriesFlow[], o: BuildOptions): LayerModel {
  const unit = o.unit ?? flows[0]?.unit ?? ''
  const slots = assignSlots(flows, o.info)

  const stamps = new Map<number, string>()
  for (const f of flows) for (const p of f.points) stamps.set(Date.parse(p.t), p.t)
  const order = [...stamps.keys()].sort((a, b) => a - b)
  const times = order.map((k) => stamps.get(k)!)
  const index = new Map(order.map((k, i) => [k, i]))

  const acc = new Map<string, Layer>()
  for (const c of contributions(flows, o.info)) {
    if (o.hiddenEntities.has(c.entity)) continue
    if (c.flow.is_loss && !o.showLosses) continue
    if (o.mode === 'consumption' && c.side !== 'cons') continue
    if (o.mode === 'production' && c.side !== 'prod') continue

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
  // Couches empilées : la production d'abord (au-dessus de l'axe), les plus grosses au plus près de l'axe, « Autres » en dernier.
  layers.sort((a, b) => (a.side === b.side ? Number(a.isOthers) - Number(b.isOthers) || b.total - a.total : a.side === 'prod' ? -1 : 1))

  const totals = { prod: 0, cons: 0 }
  for (const l of layers) totals[l.side] += l.total
  return { times, layers, unit, totals }
}
