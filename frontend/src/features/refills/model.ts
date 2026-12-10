/** Logique PURE des pleins (remplissages de stocks livrés : citerne, silo...) à chiffrer (testée dans refills.test.ts) : saisie du prix, file d'attente, report. */
import type { Refill, RefillStatus } from '../../api/types'
import type { TKey } from '../../i18n/core'
import { zonedParts } from '../../lib/time'

export const MAX_UNIT_PRICE = 100_000
export const MAX_QUANTITY = 1_000_000_000

/** Les pleins détectés et les livraisons saisies ont chacun leur série d'identifiants : la clé d'une ligne ajoute le genre. */
export function refillKey(r: Pick<Refill, 'kind' | 'id'>): string {
  return `${r.kind}:${r.id}`
}

/**
 * Prix saisi à la main -> nombre. Accepte la virgule ou le point décimal et les espaces (« 0,95 », « 1 234.5 »).
 * Null si vide, illisible, nul, négatif ou absurde (un plein à 0 est une faute de frappe : « Pas une livraison » existe pour cela) : le formulaire affiche alors son message d'erreur.
 */
export function parsePrice(text: string): number | null {
  const cleaned = text.replace(/[\s  ]/g, '').replace(',', '.')
  if (!/^\d+(\.\d+)?$/.test(cleaned)) return null
  const value = Number(cleaned)
  return Number.isFinite(value) && value > 0 && value <= MAX_UNIT_PRICE ? value : null
}

/** Nombre saisi à la main (virgule ou point, espaces) ; null si illisible. Séparé de la règle de signe : voir parseQuantity / parseLevel. */
function parseNumber(text: string): number | null {
  const cleaned = text.replace(/[\s  ]/g, '').replace(',', '.')
  if (!/^\d+(\.\d+)?$/.test(cleaned)) return null
  const value = Number(cleaned)
  return Number.isFinite(value) && value <= MAX_QUANTITY ? value : null
}

/** Quantité livrée : strictement positive (une livraison de 0 n'existe pas). */
export function parseQuantity(text: string): number | null {
  const value = parseNumber(text)
  return value !== null && value > 0 ? value : null
}

/** Niveau lu sur une jauge : 0 est valable (réservoir vide), jamais négatif. */
export function parseLevel(text: string): number | null {
  return parseNumber(text)
}

/** Valeur d'un champ `datetime-local` (« 2026-11-18T08:30 », heure de l'usine) pour l'instant `epoch`. */
export function localInputValue(epoch: number, timezone: string): string {
  const p = zonedParts(epoch, timezone)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${p.y}-${pad(p.m)}-${pad(p.d)}T${pad(p.h)}:${pad(p.min)}`
}

/** Un instant saisi est valable s'il est complet (date ET heure) ; il ne peut pas être dans le futur (comparaison de textes AAAA-MM-JJTHH:MM). */
export function instantError(value: string, nowLocal: string): 'required' | 'future' | null {
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(value)) return 'required'
  return value > nowLocal ? 'future' : null
}

/** Codes d'erreur du serveur pour la saisie d'un stock -> clé du message traduit. */
export const STOCK_ERROR_KEYS: Record<string, TKey> = {
  delivery_exists: 'stock.err.delivery_exists',
  gauge_exists: 'stock.err.gauge_exists',
  refill_exists: 'stock.err.refill_exists',
  has_level_sensor: 'stock.err.has_level_sensor',
  not_a_delivered_stock: 'stock.err.not_a_delivered_stock',
  level_above_capacity: 'stock.err.level_above_capacity',
  future_instant: 'stock.err.future_instant',
  invalid_quantity: 'stock.err.invalid_quantity',
  invalid_level: 'stock.err.invalid_level',
  invalid_price: 'refill.price.invalid',
  unknown_delivery: 'stock.err.unknown',
  unknown_gauge: 'stock.err.unknown',
}

/** Montant total du plein pour un prix par unité, arrondi au centime. */
export function totalPrice(quantity: number, unitPrice: number): number {
  return Math.round(quantity * unitPrice * 100) / 100
}

/** Texte d'un prix pour un champ de saisie : point décimal remplacé par la virgule si la langue l'utilise. */
export function priceInputText(value: number | null | undefined, decimalComma: boolean): string {
  if (value === null || value === undefined) return ''
  const text = String(Math.round(value * 10000) / 10000)
  return decimalComma ? text.replace('.', ',') : text
}

/** Pleins à chiffrer, du plus ancien au plus récent (file d'attente). */
export function pendingRefills(rows: readonly Refill[]): Refill[] {
  return rows.filter((r) => r.status === 'pending').sort((a, b) => Date.parse(a.t) - Date.parse(b.t) || a.id - b.id || a.kind.localeCompare(b.kind))
}

/** Dernier prix connu (plein chiffré le plus récent d'une ressource) : sert d'indication dans le formulaire. */
export function lastKnownPrice(rows: readonly Refill[], resource: string): number | null {
  let best: Refill | null = null
  for (const r of rows) {
    if (r.status !== 'priced' || r.unit_price === null || r.resource !== resource) continue
    if (!best || Date.parse(r.t) > Date.parse(best.t)) best = r
  }
  return best?.unit_price ?? null
}

/** Tri de la liste : à chiffrer d'abord (le plus ancien en tête), puis les autres du plus récent au plus ancien. */
export function sortRefills(rows: readonly Refill[]): Refill[] {
  const pending = pendingRefills(rows)
  const rest = rows.filter((r) => r.status !== 'pending').sort((a, b) => Date.parse(b.t) - Date.parse(a.t) || b.id - a.id)
  return [...pending, ...rest]
}

/** Filtres de la liste : un stock (code de l'équipement) et/ou un statut ; `null` = tous. */
export interface RefillFilter { stock: string | null; status: RefillStatus | null }

export function filterRefills(rows: readonly Refill[], f: RefillFilter): Refill[] {
  return rows.filter((r) => (f.stock === null || r.entity === f.stock) && (f.status === null || r.status === f.status))
}

/** Stocks présents dans la liste (pour le filtre), triés par nom. */
export function refillStocks(rows: readonly Refill[]): { entity: string; name: string }[] {
  const seen = new Map<string, string>()
  for (const r of rows) if (!seen.has(r.entity)) seen.set(r.entity, r.entity_name)
  return [...seen].map(([entity, name]) => ({ entity, name })).sort((a, b) => a.name.localeCompare(b.name))
}

/** Nombre de pleins (et livraisons) à chiffrer, au total ou pour un seul stock. */
export function pendingCount(rows: readonly Refill[], entity?: string): number {
  return rows.filter((r) => r.status === 'pending' && (entity === undefined || r.entity === entity)).length
}
