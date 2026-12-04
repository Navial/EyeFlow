/**
 * Logique PURE des horaires de l'usine (NOTES_M.md §5.1) : brouillon éditable, lecture des heures saisies, validation (début < fin, pas de
 * chevauchement, fermetures), copie d'un jour sur les jours ouvrés, corps de `PUT /site/schedule`. Heures LOCALES du site, fin exclue,
 * pas de passage minuit : un poste de nuit s'écrit en deux intervalles sur deux jours. Testée dans schedule.test.ts.
 */
import type { ClosureKind, DayIntervals, ScheduleClosure, SiteSchedule, SiteScheduleBody } from '../../api/alertTypes'

/** Jours ISO : 1 = lundi ... 7 = dimanche. */
export const WEEKDAYS = [1, 2, 3, 4, 5, 6, 7] as const
export type Weekday = (typeof WEEKDAYS)[number]
/** Jours ouvrés (cible de « copier sur les jours ouvrés »). */
export const WORKDAYS: readonly Weekday[] = [1, 2, 3, 4, 5]

export interface IntervalDraft { start: string; end: string }
export interface ClosureDraft { from: string; to: string; label: string; kind: ClosureKind }
export interface ScheduleDraft {
  weekly: Record<Weekday, IntervalDraft[]>
  closures: ClosureDraft[]
}

export const emptyWeek = (): Record<Weekday, IntervalDraft[]> => ({ 1: [], 2: [], 3: [], 4: [], 5: [], 6: [], 7: [] })
export const emptyDraft = (): ScheduleDraft => ({ weekly: emptyWeek(), closures: [] })

// ----------------------------------------------------------------------------- lecture des heures
/**
 * Heure saisie -> minutes depuis minuit (0 à 1440) ; null si illisible. Accepte « 6 », « 06:00 », « 6:30 », « 6h », « 06h30 », « 6.30 » ;
 * « 24:00 » (minuit de fin de journée) est permis, « 24:30 » non.
 */
export function parseTime(text: string): number | null {
  const m = /^(\d{1,2})(?:\s*[:h.]\s*(\d{2})?)?$/.exec(text.trim().toLowerCase())
  if (!m) return null
  const h = Number(m[1])
  const min = m[2] === undefined ? 0 : Number(m[2])
  if (min > 59) return null
  const total = h * 60 + min
  return total <= 1440 ? total : null
}

const pad = (n: number): string => String(n).padStart(2, '0')
/** Minutes -> « HH:MM » (1440 -> « 24:00 »). */
export const formatTime = (minutes: number): string => `${pad(Math.floor(minutes / 60))}:${pad(minutes % 60)}`

/** Heure venant du serveur (« 06:00 » ou « 06:00:00 ») -> « 06:00 ». Illisible : renvoyée telle quelle (la validation la signalera). */
export function normalizeTime(text: string): string {
  const m = parseTime(text.trim().replace(/^(\d{1,2}:\d{2}):\d{2}(?:\.\d+)?$/, '$1'))
  return m === null ? text : formatTime(m)
}

// ----------------------------------------------------------------------------- brouillon <-> serveur
export function draftFromSchedule(s: Pick<SiteSchedule, 'weekly' | 'closures'> | null | undefined): ScheduleDraft {
  const weekly = emptyWeek()
  for (const day of WEEKDAYS) {
    weekly[day] = (s?.weekly?.[String(day)] ?? []).map(([a, b]) => ({ start: normalizeTime(String(a)), end: normalizeTime(String(b)) }))
  }
  return { weekly, closures: (s?.closures ?? []).map((c) => ({ from: c.from, to: c.to, label: c.label ?? '', kind: c.kind === 'open' ? 'open' : 'closed' })) }
}

/** Ligne laissée vide (ni début ni fin) : ignorée à l'enregistrement, jamais une erreur. */
const isBlank = (i: IntervalDraft): boolean => i.start.trim() === '' && i.end.trim() === ''

export type IntervalProblemCode = 'time' | 'order' | 'overlap'
export interface IntervalProblem {
  day: Weekday
  /** Rang de la ligne dans la liste du jour (lignes vides comprises). */
  index: number
  code: IntervalProblemCode
}

/**
 * Problèmes des intervalles de chaque jour :
 * - `time` : début ou fin illisible (ou un seul des deux rempli) ;
 * - `order` : la fin n'est pas après le début (un intervalle qui passe minuit s'écrit en deux jours) ;
 * - `overlap` : deux intervalles du même jour se chevauchent (deux intervalles qui se touchent, 12:00 puis 12:00, ne se chevauchent pas : la fin est exclue).
 * Un intervalle déjà en erreur n'est pas comparé aux autres.
 */
export function intervalProblems(weekly: Record<Weekday, readonly IntervalDraft[]>): IntervalProblem[] {
  const out: IntervalProblem[] = []
  for (const day of WEEKDAYS) {
    const valid: { index: number; start: number; end: number }[] = []
    weekly[day].forEach((it, index) => {
      if (isBlank(it)) return
      const start = parseTime(it.start), end = parseTime(it.end)
      if (start === null || end === null) return void out.push({ day, index, code: 'time' })
      if (end <= start) return void out.push({ day, index, code: 'order' })
      valid.push({ index, start, end })
    })
    valid.sort((a, b) => a.start - b.start || a.end - b.end)
    let reach = -1
    for (const v of valid) {
      if (v.start < reach) out.push({ day, index: v.index, code: 'overlap' })
      if (v.end > reach) reach = v.end
    }
  }
  return out
}

// ----------------------------------------------------------------------------- fermetures
const DATE_RE = /^(\d{4})-(\d{2})-(\d{2})$/
/** Date « AAAA-MM-JJ » qui existe vraiment (le 30 février est refusé). */
export function isValidDate(text: string): boolean {
  const m = DATE_RE.exec(text.trim())
  if (!m) return false
  const [y, mo, d] = [Number(m[1]), Number(m[2]), Number(m[3])]
  const t = new Date(Date.UTC(y, mo - 1, d))
  return t.getUTCFullYear() === y && t.getUTCMonth() === mo - 1 && t.getUTCDate() === d
}

export const LABEL_MAX = 100
export type ClosureProblemCode = 'date' | 'range' | 'label'
export interface ClosureProblem { index: number; code: ClosureProblemCode; field?: 'from' | 'to' }

/** Fermetures : dates valides, dernier jour pas avant le premier (jours inclus), libellé raisonnable. Une ligne entièrement vide est ignorée. */
export function closureProblems(closures: readonly ClosureDraft[]): ClosureProblem[] {
  const out: ClosureProblem[] = []
  closures.forEach((c, index) => {
    if (isBlankClosure(c)) return
    const fromOk = isValidDate(c.from), toOk = isValidDate(c.to)
    if (!fromOk) out.push({ index, code: 'date', field: 'from' })
    if (!toOk) out.push({ index, code: 'date', field: 'to' })
    if (fromOk && toOk && c.to.trim() < c.from.trim()) out.push({ index, code: 'range', field: 'to' })
    if (c.label.trim().length > LABEL_MAX) out.push({ index, code: 'label' })
  })
  return out
}

const isBlankClosure = (c: ClosureDraft): boolean => c.from.trim() === '' && c.to.trim() === '' && c.label.trim() === ''

/**
 * Lignes de même nature (fermeture / ouverture exceptionnelle) dont les dates se recouvrent : signalé sans bloquer
 * (des fermetures qui se recoupent, par exemple un férié dans une fermeture annuelle, ne sont pas fausses). Renvoie les rangs concernés.
 */
export function closureOverlaps(closures: readonly ClosureDraft[]): number[] {
  const ok = closures.map((c, index) => ({ c, index })).filter(({ c }) => isValidDate(c.from) && isValidDate(c.to) && c.to >= c.from)
  const hit = new Set<number>()
  for (let i = 0; i < ok.length; i++) {
    for (let j = i + 1; j < ok.length; j++) {
      const a = ok[i], b = ok[j]
      if (a.c.kind === b.c.kind && a.c.from <= b.c.to && b.c.from <= a.c.to) { hit.add(a.index); hit.add(b.index) }
    }
  }
  return [...hit].sort((x, y) => x - y)
}

// ----------------------------------------------------------------------------- ensemble
export interface ScheduleProblems { intervals: IntervalProblem[]; closures: ClosureProblem[] }
export const scheduleProblems = (d: ScheduleDraft): ScheduleProblems => ({ intervals: intervalProblems(d.weekly), closures: closureProblems(d.closures) })
export const isScheduleValid = (d: ScheduleDraft): boolean => {
  const p = scheduleProblems(d)
  return p.intervals.length === 0 && p.closures.length === 0
}

/** Au moins un intervalle rempli : sinon, une fois enregistré, les horaires comptent comme « non déclarés » (la règle hors ouverture reste inactive). */
export const hasAnyInterval = (d: ScheduleDraft): boolean => WEEKDAYS.some((day) => d.weekly[day].some((i) => !isBlank(i)))

/** Copie les intervalles d'un jour sur d'autres jours (par défaut les jours ouvrés) ; le jour source n'est pas touché. */
export function copyDay(d: ScheduleDraft, from: Weekday, to: readonly Weekday[] = WORKDAYS): ScheduleDraft {
  const weekly = { ...d.weekly }
  for (const day of to) if (day !== from) weekly[day] = d.weekly[from].map((i) => ({ ...i }))
  return { ...d, weekly }
}

export const newInterval = (): IntervalDraft => ({ start: '', end: '' })
export const newClosure = (today: string): ClosureDraft => ({ from: today, to: today, label: '', kind: 'closed' })

/**
 * Corps de `PUT /site/schedule` : intervalles lus, triés et normalisés en « HH:MM » (les lignes vides sont retirées), fermetures triées par date.
 * À n'appeler que sur un brouillon valide (`isScheduleValid`) : un intervalle illisible est écarté.
 */
export function buildSchedulePayload(d: ScheduleDraft): SiteScheduleBody {
  const weekly: Record<string, DayIntervals> = {}
  for (const day of WEEKDAYS) {
    weekly[String(day)] = d.weekly[day]
      .map((i) => ({ start: parseTime(i.start), end: parseTime(i.end) }))
      .filter((i): i is { start: number; end: number } => i.start !== null && i.end !== null)
      .sort((a, b) => a.start - b.start || a.end - b.end)
      .map((i): [string, string] => [formatTime(i.start), formatTime(i.end)])
  }
  const closures = d.closures
    .filter((c) => !isBlankClosure(c))
    .map((c): Omit<ScheduleClosure, 'id'> => ({ from: c.from.trim(), to: c.to.trim(), label: c.label.trim(), kind: c.kind }))
    .sort((a, b) => a.from.localeCompare(b.from) || a.to.localeCompare(b.to))
  return { weekly, closures }
}

/** Le brouillon diffère-t-il de ce que le serveur a ? (comparé après normalisation : « 6:00 » et « 06:00 » sont la même chose). */
export function isScheduleDirty(server: Pick<SiteSchedule, 'weekly' | 'closures'>, draft: ScheduleDraft): boolean {
  return JSON.stringify(buildSchedulePayload(draftFromSchedule(server))) !== JSON.stringify(buildSchedulePayload(draft))
}

/** « 06:00–12:00 · 13:00–22:00 » pour la lecture seule ; chaîne vide = fermé toute la journée. */
export function daySummary(intervals: readonly IntervalDraft[]): string {
  return intervals.filter((i) => !isBlank(i)).map((i) => `${i.start}–${i.end}`).join(' · ')
}
