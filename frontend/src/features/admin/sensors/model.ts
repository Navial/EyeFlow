/** Logique PURE de l'onglet « Capteurs » de l'Administration (testée dans model.test.ts). */
import type { IngestToken, SensorRow } from '../../../api/sensors'
import { translate } from '../../../i18n'
import { hoursLabel } from '../../flows/model'

/**
 * Ce que la personne doit savoir d'un capteur : `silent` (se tait), `never` (jamais rien reçu), `ok`,
 * `simulated` (valeur de démonstration), `off` (prévu, en défaut, retiré ou relié à rien : il ne reçoit rien).
 */
export type SensorView = 'silent' | 'never' | 'ok' | 'simulated' | 'off'

export function sensorView(s: Pick<SensorRow, 'protocol' | 'ingestable' | 'state'>): SensorView {
  if (s.protocol === 'simulated') return 'simulated'
  if (!s.ingestable) return 'off'
  return s.state ?? 'never'
}

/** Pourquoi un capteur « hors service » ne reçoit rien (clé du texte). */
export type OffReason = 'planned' | 'faulty' | 'removed' | 'unlinked'
export function offReason(s: Pick<SensorRow, 'status'>): OffReason {
  return s.status === 'planned' || s.status === 'faulty' || s.status === 'removed' ? s.status : 'unlinked'
}

/** À traiter d'abord : le capteur muet, puis celui jamais reçu, puis ceux en ordre, puis ceux qui ne reçoivent rien. */
const RANK: Record<SensorView, number> = { silent: 0, never: 1, ok: 2, off: 3, simulated: 4 }

export type SensorFilter = 'never' | 'silent' | 'off'
export const SENSOR_FILTERS: readonly SensorFilter[] = ['silent', 'never', 'off']

export function sensorCounts(rows: readonly SensorRow[]): Record<SensorFilter, number> {
  const out: Record<SensorFilter, number> = { never: 0, silent: 0, off: 0 }
  for (const s of rows) { const v = sensorView(s); if (v === 'never' || v === 'silent' || v === 'off') out[v] += 1 }
  return out
}

export const filterSensors = (rows: readonly SensorRow[], filter: SensorFilter | null): SensorRow[] =>
  filter === null ? [...rows] : rows.filter((s) => sensorView(s) === filter)

// ----------------------------------------------------------------------------- recherche et filtres
export type SensorKind = 'all' | SensorRow['kind']
export interface SensorFilters { text: string; kind: SensorKind; view: SensorFilter | null }
export const NO_SENSOR_FILTERS: SensorFilters = { text: '', kind: 'all', view: null }
export const hasSensorFilters = (f: SensorFilters): boolean => f.text.trim() !== '' || f.kind !== 'all' || f.view !== null

/** Minuscules sans accents : « niveau » trouve « Niveau », « cle » trouve « Clé ». */
const plain = (v: string): string => v.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase()

/** Texte cherché : code, modèle, ce que le capteur mesure et code du flux. */
const haystack = (s: SensorRow): string => plain([s.code, s.model ?? '', sensorTarget(s), s.flow_code ?? ''].join(' '))

/** Capteurs qui passent la recherche (tous les mots, dans n'importe quel ordre), le type et l'état choisis. */
export function applySensorFilters(rows: readonly SensorRow[], f: SensorFilters): SensorRow[] {
  const words = plain(f.text).split(/\s+/).filter(Boolean)
  return rows.filter((s) => {
    if (f.kind !== 'all' && s.kind !== f.kind) return false
    if (f.view !== null && sensorView(s) !== f.view) return false
    if (words.length === 0) return true
    const h = haystack(s)
    return words.every((w) => h.includes(w))
  })
}

// ----------------------------------------------------------------------------- tri
export type SensorSortKey = 'sensor' | 'target' | 'state' | 'last'
export interface SensorSort { key: SensorSortKey; dir: 'asc' | 'desc' }
/** Par défaut : à traiter d'abord (voir `sortSensors`). */
export const DEFAULT_SENSOR_SORT: SensorSort = { key: 'state', dir: 'asc' }

/** Clic sur un en-tête : même colonne = on inverse ; autre colonne = ordre croissant. */
export const nextSensorSort = (current: SensorSort, key: SensorSortKey): SensorSort =>
  current.key === key ? { key, dir: current.dir === 'asc' ? 'desc' : 'asc' } : { key, dir: 'asc' }

const lastMs = (s: SensorRow): number => (s.last_reading ? Date.parse(s.last_reading.ts) : 0)
const cmpText = (a: string, b: string): number => a.localeCompare(b, undefined, { sensitivity: 'base', numeric: true })

/** Copie triée selon la colonne. « Dernière lecture » croissante : aucune lecture d'abord, puis la plus ancienne. Égalités : par code. */
export function sortSensorsBy(rows: readonly SensorRow[], sort: SensorSort): SensorRow[] {
  const dir = sort.dir === 'asc' ? 1 : -1
  const primary = (a: SensorRow, b: SensorRow): number => {
    switch (sort.key) {
      case 'sensor': return cmpText(a.code, b.code)
      case 'target': return cmpText(sensorTarget(a), sensorTarget(b))
      case 'last': return lastMs(a) - lastMs(b)
      default: return RANK[sensorView(a)] - RANK[sensorView(b)] || lastMs(a) - lastMs(b)
    }
  }
  return [...rows].sort((a, b) => dir * primary(a, b) || cmpText(a.code, b.code))
}

/** Où régler ce capteur : l'onglet « Valeur » de son flux, ou la fiche du stock qu'il mesure. Rien si on ne sait pas où il est relié. */
export interface SensorLink { route: 'flux' | 'consommations'; params: Record<string, string>; label: 'admin.sensors.act.flow' | 'admin.sensors.act.level' }
export function sensorLink(s: Pick<SensorRow, 'kind' | 'flow_code' | 'level_entity'>): SensorLink | null {
  if (s.kind === 'flow') return s.flow_code ? { route: 'flux', params: { flow: s.flow_code, step: 'valeur' }, label: 'admin.sensors.act.flow' } : null
  return s.level_entity ? { route: 'consommations', params: { entity: s.level_entity }, label: 'admin.sensors.act.level' } : null
}

/** Phrase qui explique un état qui ne s'explique pas de lui-même : « hors service » (selon la cause) et « simulé ». Rien pour les autres. */
export function viewHint(view: SensorView, s: Pick<SensorRow, 'status'>): string | null {
  if (view === 'off') return translate(`admin.sensors.hint.off.${offReason(s)}`)
  return view === 'simulated' ? translate('admin.sensors.hint.simulated') : null
}

/** Heures écoulées depuis la dernière lecture (arrondies vers le bas) ; null si rien n'a été reçu. */
export function hoursSinceReading(s: Pick<SensorRow, 'last_reading'>, now: number): number | null {
  if (!s.last_reading) return null
  const ms = Date.parse(s.last_reading.ts)
  return Number.isNaN(ms) ? null : Math.max(0, Math.floor((now - ms) / 3_600_000))
}

/** Capteurs à traiter d'abord, les muets depuis le plus longtemps en tête ; à égalité, par code. */
export const sortSensors = (rows: readonly SensorRow[]): SensorRow[] => sortSensorsBy(rows, DEFAULT_SENSOR_SORT)

/** À quoi sert le capteur : « Compresseur → Prémousseur » (flux) ou « Niveau : Citerne » (stock) ; le code à défaut de nom. */
export function sensorTarget(s: Pick<SensorRow, 'kind' | 'from_name' | 'to_name' | 'flow_code' | 'level_entity' | 'level_entity_name'>): string {
  if (s.kind === 'flow') return s.from_name && s.to_name ? `${s.from_name} → ${s.to_name}` : s.flow_code ?? ''
  return translate('admin.sensors.level', { name: s.level_entity_name || s.level_entity || '' })
}

/** Texte d'état, avec la durée pour un capteur muet. */
export function viewText(view: SensorView, s: Pick<SensorRow, 'status' | 'last_reading'>, now: number): string {
  if (view === 'silent') {
    const h = hoursSinceReading(s, now)
    return h ? translate('admin.sensors.state.silentFor', { d: hoursLabel(h) }) : translate('admin.sensors.state.silent')
  }
  if (view === 'off') return translate(`admin.sensors.off.${offReason(s)}`)
  return translate(`admin.sensors.state.${view}`)
}

/** Jetons actifs d'abord (le plus récent en tête), puis les jetons révoqués. */
export function sortTokens(tokens: readonly IngestToken[]): IngestToken[] {
  return [...tokens].sort((a, b) => Number(!!a.revoked_at) - Number(!!b.revoked_at) || b.id - a.id)
}

/** Adresse de flowmon à saisir dans le collecteur : l'adresse où l'on ouvre l'application, sans chemin. */
export const collectorUrl = (origin: string): string => origin.replace(/\/+$/, '')

export const TOKEN_NAME_MAX = 80
/** Nom de jeton prêt à envoyer (espaces retirés) ; null s'il est vide ou trop long. */
export function tokenName(raw: string): string | null {
  const v = raw.trim()
  return v === '' || v.length > TOKEN_NAME_MAX ? null : v
}
