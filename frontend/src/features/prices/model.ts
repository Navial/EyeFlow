/** Logique PURE de l'écran Prix (testée dans prices.test.ts) : grille horaire, validation des formulaires, lecture des lignes de prix. */
import { ApiError, errorKey } from '../../api/client'
import type { PriceLine, PricePeriod, PriceRhythm, PriceStatus, PriceVersion, PriceVersionBody, WritableRhythm } from '../../api/types'
import type { TKey } from '../../i18n/core'

export const WRITABLE_RHYTHMS: WritableRhythm[] = ['fixed', 'schedule', 'market', 'period']
export const MAX_PRICE = 100_000

/** Nombre saisi (« 0,95 », « 1 234.5 ») ; null si vide ou illisible. Zéro autorisé (un prix gratuit existe, ex. eau de pluie). */
export function parseAmount(text: string): number | null {
  const cleaned = text.replace(/[\s  ]/g, '').replace(',', '.')
  if (!/^-?\d+(\.\d+)?$/.test(cleaned)) return null
  const v = Number(cleaned)
  return Number.isFinite(v) ? v : null
}

/** Prix par unité valide : 0 à MAX_PRICE. */
export function parsePriceInput(text: string): number | null {
  const v = parseAmount(text)
  return v !== null && v >= 0 && v <= MAX_PRICE ? v : null
}

// ----------------------------------------------------------------------------- portée d'une ligne de prix
export type ScopeKind = 'site' | 'entity' | 'flow'
export const scopeKind = (l: Pick<PriceLine, 'entity' | 'flow'>): ScopeKind => (l.flow ? 'flow' : l.entity ? 'entity' : 'site')

/** Identité d'une ligne de prix : la même clé = le même endroit où le prix est défini. */
export const lineKey = (l: Pick<PriceLine, 'resource' | 'entity' | 'flow' | 'is_revenue'>): string =>
  [l.resource, l.entity ?? '', l.flow ?? '', l.is_revenue ? 'rev' : 'cost'].join('|')

/** Ordre d'affichage : le prix de l'usine d'abord, puis par équipement, puis par flux ; les coûts avant les revenus. */
export function sortLines<T extends PriceLine>(lines: readonly T[]): T[] {
  const rank = { site: 0, entity: 1, flow: 2 } as const
  return [...lines].sort((a, b) => Number(a.is_revenue) - Number(b.is_revenue) || rank[scopeKind(a)] - rank[scopeKind(b)]
    || (a.entity ?? a.flow ?? '').localeCompare(b.entity ?? b.flow ?? ''))
}

/** Clé de traduction du libellé d'état d'une ressource dans la liste. */
export type ResourceState = 'unpriced' | 'priced' | 'attention'
export function resourceState(lines: readonly PriceLine[]): ResourceState {
  if (lines.length === 0) return 'unpriced'
  return lines.some((l) => !l.derived && l.warnings.some((w) => w === 'no_current_version' || w === 'no_price_now' || w === 'series_stale')) ? 'attention' : 'priced'
}

/** Ligne qui représente la ressource dans la liste : le prix de l'usine, sinon la première ligne de coût. */
export function headlineLine(lines: readonly PriceLine[]): PriceLine | null {
  const costs = lines.filter((l) => !l.is_revenue && !l.derived)
  return costs.find((l) => scopeKind(l) === 'site') ?? costs[0] ?? lines[0] ?? null
}

/** Prix du moment quand aucun ne vaut pour toute l'usine (eau de ville et eau de pluie...) : du moins cher au plus cher. null : un seul prix suffit. */
export function priceRange(lines: readonly PriceLine[]): { min: number; max: number; count: number } | null {
  const costs = lines.filter((l) => !l.is_revenue && !l.derived)
  if (costs.some((l) => scopeKind(l) === 'site')) return null
  const now = costs.flatMap((l) => (l.now ? [l.now.unit_price] : []))
  const min = Math.min(...now), max = Math.max(...now)
  return now.length > 1 && min !== max ? { min, max, count: now.length } : null
}

export const WARNING_KEY: Record<string, TKey> = {
  no_current_version: 'prices.warn.no_current_version',
  no_price_now: 'prices.warn.no_price_now',
  series_stale: 'prices.warn.series_stale',
  estimated: 'prices.warn.estimated',
  ends: 'prices.warn.ends',
}

// ----------------------------------------------------------------------------- grille horaire (7 jours x 24 h)
export const NO_BAND = -1
export type Grid = number[][] // grid[jour 0..6][heure 0..23] = indice de plage, ou NO_BAND

export interface Band { name: string; price: string }

export const emptyGrid = (): Grid => Array.from({ length: 7 }, () => Array<number>(24).fill(NO_BAND))

/** Remplit un rectangle jours x heures [h0, h1[ avec une plage (indice) ; renvoie une copie. */
export function paint(grid: Grid, days: readonly number[], h0: number, h1: number, band: number): Grid {
  return grid.map((row, d) => (days.includes(d) ? row.map((v, h) => (h >= h0 && h < h1 ? band : v)) : row))
}

/** Nombre d'heures de la semaine (sur 168) sans plage. */
export function uncoveredHours(grid: Grid): number {
  return grid.reduce((n, row) => n + row.filter((v) => v === NO_BAND).length, 0)
}

/** Heures de la semaine couvertes par chaque plage. */
export function bandHours(grid: Grid, count: number): number[] {
  const out = Array<number>(count).fill(0)
  for (const row of grid) for (const v of row) if (v >= 0 && v < count) out[v]++
  return out
}

/** Grille -> plages de l'API : une plage par suite d'heures, les jours qui ont les mêmes heures sont regroupés. Jours ISO 1..7. */
export function gridToPeriods(grid: Grid, bands: readonly Band[]): PricePeriod[] {
  const out: PricePeriod[] = []
  bands.forEach((band, bi) => {
    const price = parsePriceInput(band.price)
    const byRuns = new Map<string, { days: number[]; hours: [number, number] }>()
    grid.forEach((row, d) => {
      let h = 0
      while (h < 24) {
        if (row[h] !== bi) { h++; continue }
        let e = h
        while (e < 24 && row[e] === bi) e++
        const k = `${h}-${e}`
        const hit = byRuns.get(k)
        if (hit) hit.days.push(d + 1)
        else byRuns.set(k, { days: [d + 1], hours: [h, e] })
        h = e
      }
    })
    for (const r of byRuns.values()) out.push({ name: band.name.trim(), days: r.days, hours: r.hours, unit_price: price ?? 0 })
  })
  return out
}

/** Plages de l'API -> grille et plages nommées (une plage = un nom + un prix). */
export function periodsToGrid(periods: readonly PricePeriod[], formatPrice: (v: number) => string): { grid: Grid; bands: Band[] } {
  const bands: Band[] = []
  const grid = emptyGrid()
  for (const p of periods) {
    const price = formatPrice(p.unit_price)
    let bi = bands.findIndex((b) => b.name === p.name && b.price === price)
    if (bi < 0) { bands.push({ name: p.name, price }); bi = bands.length - 1 }
    for (const d of p.days) for (let h = p.hours[0]; h < p.hours[1]; h++) grid[d - 1][h] = bi
  }
  return { grid, bands }
}

export type GridPreset = 'single' | 'dayNight' | 'weekend'
/** Grilles toutes faites ; le nom des plages vient de l'appelant (traduit). Les jours 0..4 = lundi à vendredi. */
export function presetGrid(preset: GridPreset): { grid: Grid; count: number } {
  const all = [0, 1, 2, 3, 4, 5, 6]
  if (preset === 'single') return { grid: paint(emptyGrid(), all, 0, 24, 0), count: 1 }
  if (preset === 'dayNight') return { grid: paint(paint(emptyGrid(), all, 0, 24, 1), all, 7, 22, 0), count: 2 }
  return { grid: paint(paint(emptyGrid(), all, 0, 24, 1), [0, 1, 2, 3, 4], 0, 24, 0), count: 2 }
}

/** Supprime une plage de la grille (ses heures redeviennent vides) et décale les indices suivants. */
export function removeBand(grid: Grid, bi: number): Grid {
  return grid.map((row) => row.map((v) => (v === bi ? NO_BAND : v > bi ? v - 1 : v)))
}

// ----------------------------------------------------------------------------- formulaire d'une version
export interface VersionForm {
  rhythm: WritableRhythm
  validFrom: string // AAAA-MM-JJ
  validTo: string // AAAA-MM-JJ (période) ou vide
  status: PriceStatus
  label: string
  price: string // fixed, period
  bands: Band[]
  grid: Grid
  series: string
  multiplier: string
  adder: string
}

export type FormProblem =
  | 'from_required' | 'price_invalid' | 'to_required' | 'to_before' | 'series_required' | 'multiplier_invalid' | 'adder_invalid'
  | 'band_name' | 'band_price' | 'grid_incomplete'

export const emptyForm = (rhythm: WritableRhythm, today: string): VersionForm => ({
  rhythm, validFrom: today, validTo: '', status: 'confirmed', label: '', price: '', bands: [], grid: emptyGrid(), series: '', multiplier: '1', adder: '0',
})

/** Problèmes du formulaire, dans l'ordre où la personne les remplit ; liste vide = on peut enregistrer. */
export function formProblems(f: VersionForm): FormProblem[] {
  const out: FormProblem[] = []
  if (!/^\d{4}-\d{2}-\d{2}$/.test(f.validFrom)) out.push('from_required')
  if (f.rhythm === 'fixed' || f.rhythm === 'period') {
    if (parsePriceInput(f.price) === null) out.push('price_invalid')
  }
  if (f.rhythm === 'period') {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(f.validTo)) out.push('to_required')
    else if (f.validTo <= f.validFrom) out.push('to_before')
  }
  if (f.rhythm === 'schedule') {
    if (f.bands.some((b) => b.name.trim() === '')) out.push('band_name')
    if (f.bands.some((b) => parsePriceInput(b.price) === null)) out.push('band_price')
    if (f.bands.length === 0 || uncoveredHours(f.grid) > 0) out.push('grid_incomplete')
  }
  if (f.rhythm === 'market') {
    if (f.series === '') out.push('series_required')
    const m = parseAmount(f.multiplier)
    if (m === null || m < 0) out.push('multiplier_invalid')
    if (parseAmount(f.adder) === null) out.push('adder_invalid')
  }
  return out
}

/** Corps de l'API pour un formulaire valide (appeler `formProblems` d'abord). */
export function formBody(f: VersionForm): PriceVersionBody {
  const body: PriceVersionBody = {
    rhythm: f.rhythm, valid_from: f.validFrom, status: f.status, label: f.label.trim() || null,
    valid_to: f.rhythm === 'period' ? f.validTo : null,
  }
  if (f.rhythm === 'fixed' || f.rhythm === 'period') body.unit_price = parsePriceInput(f.price) ?? 0
  if (f.rhythm === 'schedule') body.periods = gridToPeriods(f.grid, f.bands)
  if (f.rhythm === 'market') {
    body.series = f.series
    body.multiplier = parseAmount(f.multiplier) ?? 1
    body.adder = parseAmount(f.adder) ?? 0
  }
  return body
}

/** Formulaire pré-rempli depuis une version existante (correction d'une version de l'application, ou nouvelle version « à partir du contenu actuel »). */
export function formFromVersion(v: PriceVersion, today: string, formatPrice: (n: number) => string, keepDates: boolean): VersionForm {
  const rhythm: WritableRhythm = v.rhythm === 'delivery' ? 'fixed' : v.rhythm
  const f = emptyForm(rhythm, keepDates ? v.valid_from.slice(0, 10) : today)
  f.status = v.status
  if (keepDates) { f.label = v.label ?? ''; f.validTo = v.valid_to ? v.valid_to.slice(0, 10) : '' }
  if (rhythm === 'fixed' || rhythm === 'period') f.price = v.unit_price !== null ? formatPrice(v.unit_price) : ''
  if (rhythm === 'schedule') Object.assign(f, periodsToGrid(v.periods, formatPrice))
  if (rhythm === 'market') {
    f.series = v.series?.code ?? ''
    f.multiplier = formatPrice(v.multiplier ?? 1)
    f.adder = formatPrice(v.adder ?? 0)
  }
  return f
}

// ----------------------------------------------------------------------------- erreurs de l'API
const ERROR_KEYS: Record<string, TKey> = {
  unknown_resource: 'prices.error.unknown_resource',
  unknown_entity: 'prices.error.unknown_entity',
  unknown_flow: 'prices.error.unknown_flow',
  unknown_series: 'prices.error.unknown_series',
  unknown_version: 'prices.error.unknown_version',
  invalid_scope: 'prices.error.invalid_scope',
  invalid_rhythm: 'prices.error.invalid_rhythm',
  invalid_status: 'prices.error.invalid_status',
  invalid_date: 'prices.error.invalid_date',
  invalid_dates: 'prices.error.invalid_dates',
  invalid_price: 'prices.error.invalid_price',
  invalid_periods: 'prices.error.invalid_periods',
  periods_overlap: 'prices.error.periods_overlap',
  periods_incomplete: 'prices.error.periods_incomplete',
  period_needs_end: 'prices.error.period_needs_end',
  series_resource_mismatch: 'prices.error.series_resource_mismatch',
  version_not_editable: 'prices.error.version_not_editable',
  series_not_editable: 'prices.error.series_not_editable',
  series_in_use: 'prices.error.series_in_use',
  invalid_name: 'prices.error.invalid_name',
  invalid_granularity: 'prices.error.invalid_values',
  invalid_values: 'prices.error.invalid_values',
}

/** Clé du message d'une erreur de l'API des prix : par code métier si on le connaît, sinon par statut HTTP. */
export function pricingErrorKey(error: unknown): TKey {
  if (!(error instanceof ApiError)) return 'error.generic'
  return ERROR_KEYS[error.code] ?? errorKey(error.status)
}

// ----------------------------------------------------------------------------- courbe
/** Lignes de la courbe : les jours sans aucune heure chiffrée sont des trous (null), jamais zéro. */
export function curvePoints(rows: readonly { day: string; avg: number | null; min: number | null; max: number | null; priced_hours: number }[]) {
  return rows.map((r) => (r.priced_hours > 0 && r.avg !== null ? { day: r.day, avg: r.avg, min: r.min, max: r.max } : { day: r.day, avg: null, min: null, max: null }))
}

/** Libellé court d'un rythme pour les listes (le prix lui-même est formaté par l'appelant). */
export const RHYTHM_KEY: Record<PriceRhythm, TKey> = {
  fixed: 'prices.rhythm.fixed', schedule: 'prices.rhythm.schedule', market: 'prices.rhythm.market', period: 'prices.rhythm.period', delivery: 'prices.rhythm.delivery',
}

// ----------------------------------------------------------------------------- saisie de valeurs d'une série
export interface ParsedValues { values: { t: string; price: number }[]; errors: number[] }

/**
 * Texte collé (une valeur par ligne : « 2026-11-03;0,082 », « 2026-11-03 0.082 » ou copié depuis un tableur) -> valeurs.
 * Jour : AAAA-MM-JJ ; heure : AAAA-MM-JJ HH:MM (ou T). `errors` : numéros (à partir de 1) des lignes illisibles ; les lignes vides sont ignorées.
 */
export function parseSeriesText(text: string, granularity: 'day' | 'hour'): ParsedValues {
  const values: { t: string; price: number }[] = []
  const errors: number[] = []
  text.split(/\r?\n/).forEach((raw, i) => {
    const line = raw.trim()
    if (line === '') return
    let when: string, rawPrice: string
    if (line.includes('\t') || line.includes(';')) {
      const parts = line.split(/[\t;]/)
      if (parts.length !== 2) { errors.push(i + 1); return }
      when = parts[0].trim(); rawPrice = parts[1].trim()
    } else {
      const m = /^(\d{4}-\d{2}-\d{2}(?:[ T]\d{2}(?::\d{2})?)?)\s+(\S+)$/.exec(line)
      if (!m) { errors.push(i + 1); return }
      when = m[1]; rawPrice = m[2]
    }
    when = when.replace(' ', 'T')
    const price = parseAmount(rawPrice)
    const okWhen = granularity === 'day' ? /^\d{4}-\d{2}-\d{2}$/.test(when) : /^\d{4}-\d{2}-\d{2}T\d{2}(:\d{2})?$/.test(when)
    if (!okWhen || price === null || price < 0 || price > MAX_PRICE) errors.push(i + 1)
    else values.push({ t: when, price })
  })
  return { values, errors }
}

/** Jours (AAAA-MM-JJ) de `from` à `to` inclus, au plus `max` : « le même prix du … au … ». */
export function daysRange(from: string, to: string, max = 400): string[] {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(from) || !/^\d{4}-\d{2}-\d{2}$/.test(to) || to < from) return []
  const out: string[] = []
  const d = new Date(`${from}T00:00:00Z`)
  while (out.length < max) {
    const s = d.toISOString().slice(0, 10)
    if (s > to) break
    out.push(s)
    d.setUTCDate(d.getUTCDate() + 1)
  }
  return out
}

/** Vrai si le prix affiché n'est pas celui de l'heure en cours : une série de marché garde sa dernière valeur connue (plus d'une heure d'écart). */
export function isLastKnown(priceAt: string, now: string): boolean {
  const a = Date.parse(priceAt), b = Date.parse(now)
  return Number.isFinite(a) && Number.isFinite(b) && b - a > 3_600_000
}

/** Vrai quand aucune heure de la période n'a de prix (la courbe n'aurait rien à montrer). */
export const curveIsEmpty = (rows: readonly { priced_hours: number }[]): boolean => rows.every((r) => r.priced_hours === 0)
