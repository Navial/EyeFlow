/** Logique PURE des pleins de citerne à chiffrer (testée dans refills.test.ts) : saisie du prix, file d'attente, report. */
import type { Refill } from '../../api/types'

export const MAX_UNIT_PRICE = 100_000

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
  return rows.filter((r) => r.status === 'pending').sort((a, b) => Date.parse(a.t) - Date.parse(b.t) || a.id - b.id)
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

// ----------------------------------------------------------------------------- « plus tard » (mémorisé pour la session du navigateur)
const SNOOZE_KEY = 'flowmon.refills.later'

/** Pleins que la personne a choisi de repousser. sessionStorage : la question revient à la prochaine ouverture de l'application. */
export function loadSnoozed(storage: Pick<Storage, 'getItem'> | null = safeStorage()): Set<number> {
  try {
    const raw = storage?.getItem(SNOOZE_KEY)
    const list: unknown = raw ? JSON.parse(raw) : []
    return new Set(Array.isArray(list) ? list.filter((n): n is number => Number.isInteger(n)) : [])
  } catch {
    return new Set()
  }
}

export function saveSnoozed(ids: ReadonlySet<number>, storage: Pick<Storage, 'setItem'> | null = safeStorage()): void {
  try {
    storage?.setItem(SNOOZE_KEY, JSON.stringify([...ids]))
  } catch {
    /* navigation privée, stockage plein : le report ne survivra pas à un rechargement, sans gravité */
  }
}

function safeStorage(): Storage | null {
  try {
    return typeof sessionStorage === 'undefined' ? null : sessionStorage
  } catch {
    return null
  }
}

/** Le plein à proposer dans la fenêtre : le plus ancien à chiffrer qui n'est pas reporté ; `others` = les autres encore en attente. */
export function nextPrompt(rows: readonly Refill[], snoozed: ReadonlySet<number>): { refill: Refill; others: number } | null {
  const queue = pendingRefills(rows).filter((r) => !snoozed.has(r.id))
  return queue.length === 0 ? null : { refill: queue[0], others: queue.length - 1 }
}
