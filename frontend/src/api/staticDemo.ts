/**
 * Démonstration statique : le navigateur joue le rôle de l'API, à partir de `demo-data.json` (réponses réelles de l'API figées par
 * `scripts/export_demo_data.py`). Aucun serveur ni base de données : le site s'héberge sur n'importe quel hébergeur de fichiers.
 * Actif seulement quand `VITE_STATIC_DEMO=true` (`npm run build:demo`). Ne couvre que les routes que l'interface appelle.
 */
import { addDays, localDate, parseDate, zonedParts, zonedToEpoch } from '../lib/time'
import type { Params } from './client'

type Cell = [number | null, number | null, number | null, string | null, number | null] // quantité, qualité, prix, période, coût

interface EdgeMeta {
  code: string; name: string | null; from_entity: string; to_entity: string; resource: string; unit: string; color: string
  is_loss: boolean; mode: string
}

interface DemoData {
  site: unknown
  resources: unknown
  tree: unknown
  graph: {
    timezone: string; currency: string; resources: unknown[]; zones: unknown[]; nodes: Record<string, unknown>[]
    storage: Record<string, { resource: string; capacity: number }[]>; storageOrder: string[]; edges: EdgeMeta[]
  }
  hours: number[]
  labels: string[]
  values: Cell[][]
  levels: number[][][]
  days: string[]
  bills: Record<string, unknown>
  balances: Record<string, unknown>
}

const HOUR = 3_600_000

/** Heure affichée au départ de la démonstration : un vendredi à 10 h, quand l'usine tourne (le dernier relevé est un dimanche, presque à l'arrêt). */
export const DEMO_START_AT = Date.parse('2026-10-23T08:00:00Z')
let pending: Promise<DemoData> | null = null
let loaded: DemoData | null = null

function load(): Promise<DemoData> {
  pending ??= fetch(`${import.meta.env.BASE_URL}demo-data.json`)
    .then((r) => {
      if (!r.ok) throw new Error(`demo-data.json introuvable (${r.status})`)
      return r.json() as Promise<DemoData>
    })
    .then((d) => (loaded = d))
  return pending
}

class StaticError extends Error {
  readonly status: number
  constructor(message: string, status: number) {
    super(message)
    this.status = status
  }
}

/** `AAAA-MM-JJ` = minuit local ; sinon instant ISO (avec Z ou décalage). */
function parseInstant(text: string, tz: string): number {
  if (text.length === 10) return zonedToEpoch(parseDate(text), tz)
  const t = Date.parse(text)
  if (Number.isNaN(t)) throw new StaticError(`date invalide : '${text}'`, 422)
  return t
}

/** `AAAA-MM-JJTHH:MM:SS+HH:MM` à l'heure locale, comme `local_iso` côté API. */
function localIso(epoch: number, tz: string): string {
  const p = zonedParts(epoch, tz)
  const pad = (n: number) => String(n).padStart(2, '0')
  const off = Math.round((Date.UTC(p.y, p.m - 1, p.d, p.h, p.min) - Math.floor(epoch / 60000) * 60000) / 60000)
  const sign = off < 0 ? '-' : '+'
  return `${p.y}-${pad(p.m)}-${pad(p.d)}T${pad(p.h)}:${pad(p.min)}:00${sign}${pad(Math.floor(Math.abs(off) / 60))}:${pad(Math.abs(off) % 60)}`
}

function hourIndex(d: DemoData, epoch: number | null): number {
  if (epoch === null) return d.hours.length - 1
  const i = Math.floor((epoch - d.hours[0]) / HOUR)
  return Math.min(d.hours.length - 1, Math.max(0, i))
}

function graph(d: DemoData, at: string | undefined) {
  const i = hourIndex(d, at ? Date.parse(at) : null)
  const g = d.graph
  const lv = new Map<string, number[]>(g.storageOrder.map((c, k) => [c, d.levels[i][k]]))
  const nodes = g.nodes.map((n) => {
    const info = g.storage[n.code as string]
    const levels = lv.get(n.code as string)
    return { ...n, storage: info ? info.map((s, j) => ({ resource: s.resource, level: levels?.[j] ?? null, capacity: s.capacity })) : null }
  })
  const edges = g.edges.map((e, k) => {
    const [quantity, quality, unit_price, price_period, cost] = d.values[i][k]
    return { ...e, quantity, quality, unit_price, price_period, cost }
  })
  return { at: d.labels[i], timezone: g.timezone, currency: g.currency, level: 'flows', resources: g.resources, zones: g.zones, nodes, edges }
}

/** Début du pas (date locale) d'une heure, comme `date_trunc(..., ts AT TIME ZONE tz)::date` côté base. */
function bucketOf(epoch: number, tz: string, granularity: string): string {
  const day = localDate(epoch, tz)
  if (granularity === 'day') return day
  const { y, m, d } = parseDate(day)
  const pad = (n: number) => String(n).padStart(2, '0')
  if (granularity === 'month') return `${y}-${pad(m)}-01`
  if (granularity === 'year') return `${y}-01-01`
  if (granularity === 'week') {
    const dow = (new Date(Date.UTC(y, m - 1, d)).getUTCDay() + 6) % 7 // lundi = 0
    return addDays(day, -dow)
  }
  throw new StaticError(`granularity invalide : '${granularity}'`, 422)
}

function series(d: DemoData, p: Params) {
  const tz = d.graph.timezone
  const granularity = String(p.granularity ?? 'hour')
  const start = parseInstant(String(p.from), tz)
  const end = p.to ? parseInstant(String(p.to), tz) : d.hours[d.hours.length - 1] + HOUR
  if (start >= end) throw new StaticError('`from` doit précéder `to` (`to` est exclu)', 422)
  const wanted = new Set(String(p.resource ?? '').split(',').filter(Boolean))
  const withLosses = p.include_losses !== false && p.include_losses !== 'false'
  const first = Math.max(0, Math.ceil((start - d.hours[0]) / HOUR))
  const last = Math.min(d.hours.length - 1, Math.ceil((end - d.hours[0]) / HOUR) - 1)
  const out = d.graph.edges
    .map((e, k) => ({ e, k }))
    .filter(({ e }) => (wanted.size === 0 || wanted.has(e.resource)) && (withLosses || !e.is_loss))
    .sort((a, b) => (a.e.code < b.e.code ? -1 : 1))
    .map(({ e, k }) => {
      const buckets = new Map<string, { t: string; v: number; hours: number }>()
      for (let i = first; i <= last; i++) {
        const q = d.values[i][k][0]
        if (q === null) continue
        const key = granularity === 'hour' ? d.labels[i] : bucketOf(d.hours[i], tz, granularity)
        const b = buckets.get(key)
        if (b) { b.v += q; b.hours += 1 } else buckets.set(key, { t: key, v: q, hours: 1 })
      }
      return {
        flow_code: e.code, flow_name: e.name, from_entity: e.from_entity, to_entity: e.to_entity, resource: e.resource, unit: e.unit,
        color: e.color, is_loss: e.is_loss, points: [...buckets.values()],
      }
    })
  return { meta: { from: localIso(start, tz), to: localIso(end, tz), granularity, agg: 'sum' }, series: out }
}

function csv(s: ReturnType<typeof series>): string {
  const rows = ['t;flow_code;resource;unit;is_loss;value;hours']
  for (const f of s.series) for (const pt of f.points) rows.push([pt.t, f.flow_code, f.resource, f.unit, f.is_loss, pt.v, pt.hours].join(';'))
  return '﻿' + rows.join('\r\n') + '\r\n'
}

/** Lien de téléchargement CSV (synchrone : les données sont déjà chargées quand le graphique est affiché). */
export function staticCsvHref(p: Params): string {
  if (!loaded) return '#'
  try {
    return `data:text/csv;charset=utf-8,${encodeURIComponent(csv(series(loaded, p)))}`
  } catch {
    return '#'
  }
}

export async function staticGet(path: string, p: Params = {}): Promise<unknown> {
  const d = await load()
  if (path === '/site') return d.site
  if (path === '/resources') return d.resources
  if (path === '/tree') return d.tree
  if (path === '/graph') return graph(d, p.at as string | undefined)
  if (path === '/series') return series(d, p)
  if (path === '/costs/bill') {
    const hit = d.bills[String(p.from).slice(0, 10)]
    if (!hit) return { meta: { from: p.from, to: p.to, currency: d.graph.currency, net_total: 0 }, rows: [] }
    return hit
  }
  const m = /^\/entities\/([^/]+)\/balance$/.exec(path)
  if (m) {
    const day = addDays(String(p.to).slice(0, 10), -1)
    const hit = d.balances[`${m[1]}|${day}`]
    if (!hit) throw new StaticError(`Pas de bilan pour '${m[1]}' à cette date dans la démonstration.`, 404)
    return hit
  }
  throw new StaticError(`Route non disponible dans la démonstration : ${path}`, 404)
}
