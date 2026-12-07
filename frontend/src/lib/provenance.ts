/**
 * Provenance des valeurs (NOTES_H.md §7) : une valeur peut être MESURÉE (capteur, relevé direct) ou ESTIMÉE (calcul).
 * Fonctions pures, testées sans navigateur. Règles d'affichage :
 *   - part estimée (`estimated_share`, 0..1) = 0 ou absente : aucun changement visuel ;
 *   - strictement entre 0 et 1 : « mixte » ; égale à 1 : « estimée » ;
 *   - toute valeur qui a une part estimée s'écrit avec « ≈ » devant (la couleur ne porte jamais le sens seule).
 * Les parts se combinent par moyenne PONDÉRÉE (par la quantité, ou par le montant en euros) : `weightedShare`.
 */
import type { SourceKind } from '../api/types'
import { translate, type TKey } from '../i18n/core'
import { NBSP, fmtMoney, fmtPercent, fmtQty } from './format'

/** Type de la source de référence d'un flux : un seul type, « mixed » si plusieurs, null = flux sans source déclarée. */
export type ValueSourceKind = SourceKind | 'mixed' | null | undefined

/** Signe placé devant une valeur estimée. */
export const APPROX = '≈'
/** Sous 0,05 % (résolution d'affichage) une part est considérée comme nulle ; au-dessus de 99,95 %, comme totale. */
export const SHARE_EPS = 0.0005
/** Une part « mixte » ne s'écrit jamais 0 % ni 100 % : bornes d'affichage. */
const MIXED_MIN = 0.001
const MIXED_MAX = 0.99

/** Part estimée propre : absente, illisible ou négative = 0 ; bornée à 1 ; les restes d'arrondi (flottants) sont ramenés à 0 ou 1. */
export function normShare(share: number | null | undefined): number {
  if (share === null || share === undefined || !Number.isFinite(share)) return 0
  if (share <= SHARE_EPS) return 0
  if (share >= 1 - SHARE_EPS) return 1
  return share
}

/** Entièrement estimée (part = 1). */
export const isEstimated = (share: number | null | undefined): boolean => normShare(share) >= 1
/** En partie estimée : strictement entre 0 et 1 (« mixte »). */
export const isMixed = (share: number | null | undefined): boolean => {
  const s = normShare(share)
  return s > 0 && s < 1
}
/** Estimée en tout ou en partie : la valeur s'écrit avec « ≈ ». */
export const hasEstimate = (share: number | null | undefined): boolean => normShare(share) > 0

// ----------------------------------------------------------------------------- agrégation

export interface Weighted {
  /** Quantité ou montant du flux (valeur absolue : un revenu pèse comme une dépense) ; null / absent = pèse 0. */
  weight: number | null | undefined
  share?: number | null
}

/**
 * Part estimée de plusieurs flux réunis : moyenne des parts pondérée par la quantité (ou le montant). Quand tous les poids sont nuls
 * (heure sans production), moyenne simple des parts. Aucun flux : 0.
 */
export function weightedShare(items: readonly Weighted[]): number {
  if (items.length === 0) return 0
  let total = 0
  let sum = 0
  for (const it of items) {
    const w = it.weight === null || it.weight === undefined || !Number.isFinite(it.weight) ? 0 : Math.abs(it.weight)
    total += w
    sum += w * normShare(it.share)
  }
  if (total > 0) return Math.min(1, Math.max(0, sum / total))
  return items.reduce((a, it) => a + normShare(it.share), 0) / items.length
}

/**
 * Type de source de plusieurs flux réunis : le même partout = ce type ; sinon « mixed ». Un flux sans source déclarée (null) est une
 * mesure directe : il compte comme un capteur dès qu'il côtoie un flux avec source. Tous null / absents = null.
 */
export function mergeSourceKinds(kinds: readonly ValueSourceKind[]): SourceKind | 'mixed' | null {
  const declared = kinds.filter((k): k is SourceKind | 'mixed' => k !== null && k !== undefined)
  if (declared.length === 0) return null
  const set = new Set<SourceKind | 'mixed'>(declared)
  if (declared.length < kinds.length) set.add('sensor')
  if (set.size === 1) return [...set][0]
  return 'mixed'
}

// ----------------------------------------------------------------------------- formatage

/** Part pour l'affichage (« 18 % ») : une part mixte reste entre 0,1 % et 99 %. */
export function fmtShare(share: number | null | undefined): string {
  const s = normShare(share)
  return fmtPercent(s > 0 && s < 1 ? Math.min(MIXED_MAX, Math.max(MIXED_MIN, s)) : s)
}

/** « ≈ » devant un texte déjà formaté, si la valeur est estimée (en tout ou en partie) ; une valeur absente (« — ») n'est jamais estimée. */
export function withApprox(text: string, share: number | null | undefined): string {
  return hasEstimate(share) && text !== '—' ? `${APPROX}${NBSP}${text}` : text
}

/** « ≈ 120 kWh » (ou « 120 kWh » si la valeur est mesurée). */
export function fmtEstQty(v: number | null | undefined, unit: string, share: number | null | undefined): string {
  return withApprox(fmtQty(v, unit), share)
}

/** « ≈ 12,40 € » (ou « 12,40 € » si le montant est mesuré). */
export function fmtEstMoney(v: number | null | undefined, currency: string, share: number | null | undefined): string {
  return withApprox(fmtMoney(v, currency), share)
}

/** « dont 18 % estimé » pour une part mixte ; « 100 % estimé » si tout est estimé ; null si rien n'est estimé. */
export function shareNote(share: number | null | undefined): string | null {
  const s = normShare(share)
  if (s <= 0) return null
  return s >= 1 ? translate('prov.estimatedPct', { pct: fmtShare(s) }) : translate('prov.share', { pct: fmtShare(s) })
}

/** Infobulle d'une valeur estimée : « Valeur estimée » (tout) ou « 18 % estimé » (mixte) ; null si mesurée. */
export function estimateTitle(share: number | null | undefined): string | null {
  const s = normShare(share)
  if (s <= 0) return null
  return s >= 1 ? translate('prov.approx') : translate('prov.estimatedPct', { pct: fmtShare(s) })
}

// ----------------------------------------------------------------------------- libellé de la provenance d'un flux

export type Provenance = 'measured' | 'estimated' | 'mixed' | 'manual' | 'computed'

export interface ProvenanceInput {
  /** `mode` du flux dans le fichier d'usine : measured | computed | estimated | mixed (mélange de flux réunis). */
  mode?: string | null
  sourceKind?: ValueSourceKind
  share?: number | null
  /** La valeur a été générée par la simulation (démo). Seul un flux « calculé » simulé s'affiche « Valeur de démo » ; sinon « Sans capteur ». */
  simulated?: boolean
}

/**
 * Provenance d'un flux : d'abord le type de sa source de référence (`source_kind`), puis la part estimée, puis son `mode`.
 * Un type « mesuré » avec une part estimée devient « mixte » (ou « estimée » si tout l'est) : le libellé ne contredit jamais le « ≈ ».
 */
export function flowProvenance({ mode, sourceKind, share }: ProvenanceInput): Provenance {
  const s = normShare(share)
  let kind: Provenance
  switch (sourceKind) {
    case 'mixed': kind = 'mixed'; break
    case 'estimate': kind = s > 0 && s < 1 ? 'mixed' : 'estimated'; break
    case 'manual': kind = 'manual'; break
    // Flux réunis de modes différents (mesuré + calculé) : le mode « mixed » l'emporte sur un type de source « capteur ».
    case 'sensor': kind = mode === 'mixed' ? 'mixed' : 'measured'; break
    default:
      // Un mode inconnu s'est toujours écrit « Mixte » dans le panneau : on le garde ; sans mode, c'est une mesure.
      kind = !mode || mode === 'measured' ? 'measured' : mode === 'computed' ? 'computed' : mode === 'estimated' ? 'estimated' : 'mixed'
  }
  if (kind === 'measured' || kind === 'computed') {
    if (s >= 1) return 'estimated'
    if (s > 0) return 'mixed'
  }
  return kind
}

/**
 * Faut-il une pastille (et non le texte simple d'avant) ? Oui dès qu'il y a une part estimée ou une source déclarée estimée / manuelle / mixte.
 * Un flux sans source ni part estimée (ancien serveur, flux d'avant les sources) garde exactement son libellé d'aujourd'hui.
 */
export function hasProvenanceDetail({ sourceKind, share }: ProvenanceInput): boolean {
  return hasEstimate(share) || sourceKind === 'estimate' || sourceKind === 'manual' || sourceKind === 'mixed'
}

const LABEL_KEY: Record<Provenance, TKey> = {
  measured: 'panel.measure.measured',
  estimated: 'panel.measure.estimated',
  mixed: 'panel.measure.mixed',
  manual: 'prov.kind.manual',
  computed: 'panel.measure.computed',
}

/**
 * Clé du libellé « Mesurée / Estimée / Mixte / Relevé manuel / Sans capteur » d'un flux ; « Valeur de démo (non mesurée) » seulement pour un flux
 * sans capteur dont la valeur est réellement simulée (`simulated`).
 */
export function provenanceLabelKey(input: ProvenanceInput): TKey {
  const kind = flowProvenance(input)
  if (kind === 'computed' && input.simulated) return 'panel.measure.simulated'
  return LABEL_KEY[kind]
}

// ----------------------------------------------------------------------------- tracé d'un flux estimé (diagramme d'usine)

/**
 * Pointillés (`stroke-dasharray`) d'un flux. Le pointillé des flux estimés est retiré pour l'instant : trait plein (undefined), sauf un flux à
 * zéro qui garde ses tirets « 5 5 » habituels (il n'y a rien à estimer).
 */
export function provenanceDash(share: number | null | undefined, width: number, zero = false): string | undefined {
  if (zero) return '5 5'
  // L'effet pointillé des flux estimés est retiré pour l'instant (décision du 23/11/2026) : l'estimation reste signalée par « ≈ » et le libellé.
  // Pour le rétablir : s = normShare(share) ; s <= 0 -> undefined ; s >= 1 -> `${Math.round(width * 1.4 + 5)} ${Math.round(width * 0.8 + 4)}` ; sinon `${Math.round(width * 0.6 + 2)} ${Math.round(width * 1.1 + 6)}`.
  void share
  void width
  return undefined
}

// ----------------------------------------------------------------------------- couverture (GET /coverage)

/**
 * Parts affichées du bandeau « 82 % mesuré · 18 % estimé » : la part estimée est celle de l'API, la part mesurée en est le complément
 * quand les deux se complètent (sinon on garde la part mesurée de l'API) : les deux pourcentages arrondis se complètent aussi.
 */
export function coverageShares(c: { measured_share: number; estimated_share: number }): { measured: number; estimated: number } {
  const estimated = normShare(c.estimated_share)
  const measured = normShare(c.measured_share)
  return Math.abs(measured + estimated - 1) <= 0.01 ? { measured: 1 - estimated, estimated } : { measured, estimated }
}

/** Texte « 82 % mesuré · 18 % estimé ». */
export function coverageText(c: { measured_share: number; estimated_share: number }): string {
  const { measured, estimated } = coverageShares(c)
  return `${translate('prov.measuredPct', { pct: fmtShare(measured) })} · ${translate('prov.estimatedPct', { pct: fmtShare(estimated) })}`
}
