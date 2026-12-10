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

/** Heures écoulées depuis la dernière lecture (arrondies vers le bas) ; null si rien n'a été reçu. */
export function hoursSinceReading(s: Pick<SensorRow, 'last_reading'>, now: number): number | null {
  if (!s.last_reading) return null
  const ms = Date.parse(s.last_reading.ts)
  return Number.isNaN(ms) ? null : Math.max(0, Math.floor((now - ms) / 3_600_000))
}

/** Capteurs à traiter d'abord, les muets depuis le plus longtemps en tête ; à égalité, par code. */
export function sortSensors(rows: readonly SensorRow[]): SensorRow[] {
  const age = (s: SensorRow): number => (s.last_reading ? Date.parse(s.last_reading.ts) : 0)
  return [...rows].sort((a, b) => RANK[sensorView(a)] - RANK[sensorView(b)] || age(a) - age(b) || a.code.localeCompare(b.code))
}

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
