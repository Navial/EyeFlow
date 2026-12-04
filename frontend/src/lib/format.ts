import { getLocale } from '../i18n/core'

// Les formateurs suivent la langue courante (en-GB, fr-BE ou it-IT) : on les garde par (locale, réglage) pour ne pas les recréer.
const formatters = new Map<string, Intl.NumberFormat>()

// `useGrouping: 'always'` : séparateur de milliers dès 1 000 dans toutes les langues (l'italien selon le moteur, Node et Chromium diffèrent : « 1404 » ou « 1.404 »).
function nf(digits: number): Intl.NumberFormat {
  const locale = getLocale()
  const key = `${locale}|${digits}`
  let f = formatters.get(key)
  if (!f) {
    f = new Intl.NumberFormat(locale, { minimumFractionDigits: 0, maximumFractionDigits: digits, useGrouping: 'always' })
    formatters.set(key, f)
  }
  return f
}

/** Espace insécable : la valeur et son unité ne sont jamais séparées par un retour à la ligne. */
export const NBSP = ' '

/** Nombre lisible : peu de décimales pour les grandes valeurs, davantage pour les petites. */
export function fmtNumber(v: number): string {
  const a = Math.abs(v)
  const digits = a >= 100 ? 0 : a >= 10 ? 1 : a >= 1 ? 2 : a > 0 ? 3 : 0
  return nf(digits).format(v)
}

/** Nombre tel que saisi (jusqu'à 6 décimales, sans arrondi à l'affichage) : pour relire une valeur entrée à la main. */
export function fmtExact(v: number): string {
  return nf(6).format(v)
}

export function prettyUnit(unit: string): string {
  return unit.replace('m3', 'm³').replace('m2', 'm²')
}

export function fmtQty(v: number | null | undefined, unit: string): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '—'
  return `${fmtNumber(v)}${NBSP}${prettyUnit(unit)}`
}

/** Pourcentage selon la langue (« 12 % » en français, « 12% » en anglais et en italien) ; une décimale sous 10 %. */
export function fmtPercent(ratio: number): string {
  const digits = ratio < 0.1 ? 1 : 0
  const key = `${getLocale()}|pct${digits}`
  let f = formatters.get(key)
  if (!f) {
    f = new Intl.NumberFormat(getLocale(), { style: 'percent', minimumFractionDigits: 0, maximumFractionDigits: digits })
    formatters.set(key, f)
  }
  return f.format(ratio)
}

const moneyFormatters = new Map<string, Intl.NumberFormat>()

/** Montant en devise : centimes sous 100, entier au-delà. Un revenu s'écrit avec un signe moins. */
export function fmtMoney(v: number | null | undefined, currency = 'EUR'): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '—'
  const digits = Math.abs(v) >= 100 ? 0 : 2
  const key = `${getLocale()}|${currency}|${digits}`
  let f = moneyFormatters.get(key)
  if (!f) {
    f = new Intl.NumberFormat(getLocale(), { style: 'currency', currency, minimumFractionDigits: digits, maximumFractionDigits: digits, useGrouping: 'always' })
    moneyFormatters.set(key, f)
  }
  return f.format(Math.abs(v) < 0.005 ? 0 : v)
}

/** Montant gagné (plus-value, revenu) : toujours avec un signe plus, affiché en vert par l'interface. */
export function fmtGain(v: number | null | undefined, currency = 'EUR'): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '—'
  return `+${fmtMoney(Math.abs(v), currency)}`
}

/** Prix à l'unité : « 0,28 €/kWh » (jusqu'à 4 décimales, sans zéros inutiles). */
export function fmtUnitPrice(price: number | null | undefined, currency: string, unit: string): string {
  if (price === null || price === undefined || Number.isNaN(price)) return '—'
  const key = `${getLocale()}|${currency}|unit`
  let f = moneyFormatters.get(key)
  if (!f) {
    f = new Intl.NumberFormat(getLocale(), { style: 'currency', currency, minimumFractionDigits: 2, maximumFractionDigits: 4, useGrouping: 'always' })
    moneyFormatters.set(key, f)
  }
  return `${f.format(price)}/${prettyUnit(unit)}`
}

/** Symbole de la devise dans la langue courante (« € »), pour le suffixe d'un champ de prix. */
export function currencySymbol(currency: string): string {
  try {
    return new Intl.NumberFormat(getLocale(), { style: 'currency', currency }).formatToParts(0).find((p) => p.type === 'currency')?.value ?? currency
  } catch {
    return currency
  }
}

/** Vrai si la langue courante écrit la virgule décimale (« 0,95 ») : sert à pré-remplir un champ de prix comme la personne le tape. */
export function usesDecimalComma(): boolean {
  return new Intl.NumberFormat(getLocale()).format(1.5).includes(',')
}
