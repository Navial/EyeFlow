/** Logique PURE de la fenêtre « Ajouter / Modifier un capteur » (testée dans form.test.ts). */
import type { SensorInput, SensorRow } from '../../../api/sensors'
import type { GraphResponse, StockInfo } from '../../../api/types'
import { flowChoices, type FlowChoice } from '../../sources/model'

/** Protocoles qu'on choisit à la main (`simulated` n'existe que pour les capteurs de démonstration). */
export const SENSOR_PROTOCOLS = ['other', 'modbus', 'mqtt', 'mbus', 'api', 'pulse', 'manual'] as const
export const SENSOR_CODE_MAX = 60
/** Même règle que le serveur : le code sert dans les adresses (`/sensors/{code}`), donc ni espace ni barre. */
export const SENSOR_CODE_RE = /^[A-Za-z0-9][A-Za-z0-9_.-]*$/
export const DEFAULT_MAX_GAP = 15

export type SensorMode = 'flow' | 'level'
export type SensorStatusChoice = 'installed' | 'faulty'

export interface SensorForm {
  mode: SensorMode
  code: string
  /** Code du flux mesuré (mode `flow`). */
  flow: string
  /** `entité|ressource` du stock (mode `level`). */
  stock: string
  model: string
  protocol: string
  status: SensorStatusChoice
  nature: 'index' | 'rate'
  factor: string
  rollover: string
  maxGap: string
}

export type SensorProblem = 'code' | 'target' | 'factor' | 'rollover' | 'gap'

export const STOCK_SEP = '|'
export const stockKey = (entity: string, resource: string): string => `${entity}${STOCK_SEP}${resource}`
export function splitStock(key: string): { entity: string; resource: string } {
  const at = key.indexOf(STOCK_SEP)
  return at < 0 ? { entity: key, resource: '' } : { entity: key.slice(0, at), resource: key.slice(at + 1) }
}

export function emptySensorForm(mode: SensorMode = 'flow'): SensorForm {
  return { mode, code: '', flow: '', stock: '', model: '', protocol: 'other', status: 'installed', nature: 'index', factor: '1', rollover: '', maxGap: String(DEFAULT_MAX_GAP) }
}

/** Le formulaire d'un capteur existant : ses réglages tels que le serveur les applique (défauts si le serveur n'en donne pas). */
export function formFromSensor(s: SensorRow): SensorForm {
  return {
    mode: s.kind, code: s.code, flow: s.flow_code ?? '', stock: s.level_entity && s.level_resource ? stockKey(s.level_entity, s.level_resource) : '',
    model: s.model ?? '', protocol: s.protocol, status: s.status === 'faulty' ? 'faulty' : 'installed',
    nature: s.nature === 'rate' ? 'rate' : 'index', factor: s.factor == null ? '1' : String(s.factor), rollover: s.rollover == null ? '' : String(s.rollover),
    maxGap: String(s.max_gap_minutes ?? DEFAULT_MAX_GAP),
  }
}

/** Nombre saisi à la française ou à l'anglaise (« 0,5 » ou « 0.5 ») ; null si ce n'est pas un nombre fini. */
export function parseNumber(text: string): number | null {
  const v = text.trim().replace(',', '.')
  if (v === '') return null
  const n = Number(v)
  return Number.isFinite(n) ? n : null
}

/** Minutes saisies : un entier >= 1 ; null sinon. */
export function parseMinutes(text: string): number | null {
  const v = text.trim()
  return /^\d+$/.test(v) && Number(v) >= 1 ? Number(v) : null
}

const hasRollover = (f: SensorForm): boolean => f.mode === 'flow' && f.nature === 'index'

/** Ce qui empêche d'enregistrer. À l'ajout seulement : le code et ce que le capteur mesure. */
export function sensorProblems(f: SensorForm, editing: boolean): SensorProblem[] {
  const out: SensorProblem[] = []
  if (!editing) {
    const code = f.code.trim()
    if (code === '' || code.length > SENSOR_CODE_MAX || !SENSOR_CODE_RE.test(code)) out.push('code')
    if ((f.mode === 'flow' ? f.flow : f.stock) === '') out.push('target')
  }
  const factor = parseNumber(f.factor)
  if (factor === null || factor <= 0) out.push('factor')
  if (hasRollover(f) && f.rollover.trim() !== '') {
    const r = parseNumber(f.rollover)
    if (r === null || r <= 0) out.push('rollover')
  }
  if (parseMinutes(f.maxGap) === null) out.push('gap')
  return out
}

/** Les réglages de réception communs à l'ajout et à la modification. Un niveau n'a ni nature ni rebouclage. */
function reception(f: SensorForm): Pick<SensorInput, 'nature' | 'factor' | 'rollover' | 'max_gap_minutes'> {
  const out: Pick<SensorInput, 'nature' | 'factor' | 'rollover' | 'max_gap_minutes'> = { factor: parseNumber(f.factor) ?? 1, max_gap_minutes: parseMinutes(f.maxGap) ?? DEFAULT_MAX_GAP }
  if (f.mode === 'flow') {
    out.nature = f.nature
    out.rollover = hasRollover(f) ? parseNumber(f.rollover) : null      // `rate` : pas de rebouclage (null efface l'ancien)
  }
  return out
}

/** Corps de `POST /sensors`. */
export function buildCreate(f: SensorForm): SensorInput {
  const target = f.mode === 'flow' ? { flow: f.flow } : splitStock(f.stock)
  const model = f.model.trim()
  const body: SensorInput = { code: f.code.trim(), ...target, protocol: f.protocol, status: f.status, ...reception(f), ...(model ? { model } : {}) }
  if (body.rollover === null) delete body.rollover                      // à l'ajout, « aucun rebouclage » = ne rien envoyer
  return body
}

/** Corps de `PUT /sensors/{code}` : seulement ce qui a changé (rien d'autre n'est recalculé ni journalisé). Vide : rien à enregistrer. */
export function buildUpdate(f: SensorForm, initial: SensorForm): SensorInput {
  const now = reception(f), before = reception(initial)
  const body: SensorInput = {}
  if (f.model.trim() !== initial.model.trim()) body.model = f.model.trim() || null
  if (f.protocol !== initial.protocol) body.protocol = f.protocol
  if (f.status !== initial.status) body.status = f.status
  if (now.factor !== before.factor) body.factor = now.factor
  if (now.max_gap_minutes !== before.max_gap_minutes) body.max_gap_minutes = now.max_gap_minutes
  if (f.mode === 'flow') {
    if (now.nature !== before.nature) body.nature = now.nature
    if (now.rollover !== before.rollover || now.nature !== before.nature) body.rollover = now.rollover
  }
  return body
}

export const isEmptyUpdate = (body: SensorInput): boolean => Object.keys(body).length === 0

// ----------------------------------------------------------------------------- choix de la cible
/** Flux qu'un capteur peut mesurer : tous, sauf ceux déduits d'un bilan (`mode: computed`). */
export function sensorFlowChoices(graph: Pick<GraphResponse, 'edges' | 'nodes' | 'resources'> | null | undefined): FlowChoice[] {
  if (!graph) return []
  const measurable = new Set(graph.edges.filter((e) => e.mode !== 'computed').map((e) => e.code))
  return flowChoices(graph, '').filter((c) => measurable.has(c.code))
}

export interface StockChoice { value: string; label: string; unit: string }
/** Stocks qui n'ont pas encore de capteur de niveau (un stock n'en a qu'un). */
export function sensorStockChoices(stocks: readonly StockInfo[] | undefined): StockChoice[] {
  return (stocks ?? []).filter((s) => s.sensor === null)
    .map((s) => ({ value: stockKey(s.entity, s.resource), label: `${s.entity_name} (${s.resource})`, unit: s.unit }))
    .sort((a, b) => a.label.localeCompare(b.label))
}
