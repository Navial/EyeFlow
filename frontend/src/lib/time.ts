/** Dates et heures dans le fuseau de l'usine (jamais celui du navigateur), écrites dans la langue courante (en-GB, fr-BE, it-IT). */
import { getLocale, translate } from '../i18n/core'

const cache = new Map<string, Intl.DateTimeFormat>()

/** Lecture des composantes numériques d'une heure locale : technique, donc indépendante de la langue de l'interface. */
function partsFormat(tz: string): Intl.DateTimeFormat {
  let f = cache.get(tz)
  if (!f) {
    f = new Intl.DateTimeFormat('en-GB', {
      timeZone: tz, hourCycle: 'h23', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
    })
    cache.set(tz, f)
  }
  return f
}

export interface Parts { y: number; m: number; d: number; h: number; min: number }

export function zonedParts(epoch: number, tz: string): Parts {
  const out: Record<string, number> = {}
  for (const p of partsFormat(tz).formatToParts(new Date(epoch))) {
    if (p.type !== 'literal') out[p.type] = Number(p.value)
  }
  return { y: out.year, m: out.month, d: out.day, h: out.hour, min: out.minute }
}

function offsetAt(epoch: number, tz: string): number {
  const q = zonedParts(epoch, tz)
  return Date.UTC(q.y, q.m - 1, q.d, q.h, q.min) - Math.floor(epoch / 60000) * 60000
}

/** Instant (ms) correspondant à une heure murale dans le fuseau. Heure ambiguë (changement d'heure) : la première. */
export function zonedToEpoch(p: { y: number; m: number; d: number; h?: number; min?: number }, tz: string): number {
  const guess = Date.UTC(p.y, p.m - 1, p.d, p.h ?? 0, p.min ?? 0)
  let t = guess - offsetAt(guess, tz)
  t = guess - offsetAt(t, tz)
  return t
}

const pad = (n: number) => String(n).padStart(2, '0')

/** 'AAAA-MM-JJ' du jour local. */
export function localDate(epoch: number, tz: string): string {
  const p = zonedParts(epoch, tz)
  return `${p.y}-${pad(p.m)}-${pad(p.d)}`
}

export function parseDate(text: string): { y: number; m: number; d: number } {
  const [y, m, d] = text.split('-').map(Number)
  return { y, m, d }
}

export function addDays(date: string, n: number): string {
  const { y, m, d } = parseDate(date)
  const t = new Date(Date.UTC(y, m - 1, d + n))
  return `${t.getUTCFullYear()}-${pad(t.getUTCMonth() + 1)}-${pad(t.getUTCDate())}`
}

export function daysBetween(a: string, b: string): number {
  const pa = parseDate(a), pb = parseDate(b)
  return Math.round((Date.UTC(pb.y, pb.m - 1, pb.d) - Date.UTC(pa.y, pa.m - 1, pa.d)) / 86400000)
}

export function startOfLocalDay(date: string, tz: string): number {
  return zonedToEpoch({ ...parseDate(date) }, tz)
}

/** ISO UTC sans millisecondes, accepté par l'API. */
export function toApiTime(epoch: number): string {
  return new Date(epoch).toISOString().replace('.000Z', 'Z')
}

const HOUR = 3600000
export { HOUR }

/** Heure UTC pleine qui contient l'instant : les mesures sont alignées sur l'heure UTC, pas sur l'heure locale. */
export const floorHour = (epoch: number): number => Math.floor(epoch / HOUR) * HOUR

// Les formateurs de date dépendent de la langue : on les garde par (locale, fuseau, options).
const dateFormats = new Map<string, Intl.DateTimeFormat>()
function dateFormat(timeZone: string, options: Intl.DateTimeFormatOptions): Intl.DateTimeFormat {
  const locale = getLocale()
  const key = `${locale}|${timeZone}|${JSON.stringify(options)}`
  let f = dateFormats.get(key)
  if (!f) {
    f = new Intl.DateTimeFormat(locale, { timeZone, ...options })
    dateFormats.set(key, f)
  }
  return f
}

/** « dim. 25 oct. » / « Sun 25 Oct » / « dom 25 ott » */
export function fmtDay(epoch: number, tz: string): string {
  return dateFormat(tz, { weekday: 'short', day: 'numeric', month: 'short' }).format(new Date(epoch))
}

export function fmtDayLong(date: string): string {
  const { y, m, d } = parseDate(date)
  return dateFormat('UTC', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' }).format(new Date(Date.UTC(y, m - 1, d)))
}

/** Heure ronde dans la langue : « 17 h » (fr), « 17:00 » (en, it). */
export function fmtHour(h: number): string {
  return translate('fmt.hour', { h, hh: pad(h) })
}

/**
 * Heure d'horloge d'un début de mesure : « 17 h » / « 17:00 » quand elle tombe pile (la plupart des fuseaux), « 17:30 » / « 17:45 » sinon.
 * Les mesures commencent à l'heure UTC pleine : dans un fuseau décalé de 30 ou 45 minutes (Asia/Kolkata, Asia/Kathmandu) elles commencent à xx:30 ou xx:45
 * locales, et écrire seulement « 17 h » ferait lire l'heure suivante ou précédente.
 */
export function fmtClock(h: number, min = 0): string {
  return min === 0 ? fmtHour(h) : `${pad(h)}:${pad(min)}`
}

/** Minuit local pile (heure ET minute) : sépare deux jours. Une mesure qui commence à 00:30 (fuseau à demi-heure) n'est PAS minuit. */
export const isMidnight = (p: Pick<Parts, 'h' | 'min'>): boolean => p.h === 0 && p.min === 0

/** Début de l'heure : « dim. 25 oct., 17 h » (« dim. 25 oct., 17:30 » dans un fuseau décalé de 30 minutes) */
export function fmtHourStart(epoch: number, tz: string): string {
  const start = floorHour(epoch)                       // l'heure de mesure qui contient l'instant (alignée sur l'heure UTC)
  const p = zonedParts(start, tz)
  return `${fmtDay(start, tz)}, ${fmtClock(p.h, p.min)}`
}

/** « dim. 25 oct., 17 h – 18 h » */
export function fmtHourRange(epoch: number, tz: string): string {
  const start = floorHour(epoch)
  const a = zonedParts(start, tz), b = zonedParts(start + HOUR, tz)
  return `${fmtDay(start, tz)}, ${fmtClock(a.h, a.min)} – ${fmtClock(b.h, b.min)}`
}

/**
 * Débuts de mesure (heures UTC pleines) du jour local `date`, dans l'ordre : 24 en général, 23 ou 25 les jours de changement d'heure. Chacun
 * appartient au jour où il COMMENCE (même règle que l'agrégat journalier du serveur). Dans un fuseau décalé de 30 ou 45 minutes ils tombent à xx:30 / xx:45.
 */
export function localHourStarts(date: string, tz: string): number[] {
  const from = startOfLocalDay(date, tz)
  const to = startOfLocalDay(addDays(date, 1), tz)
  const out: number[] = []
  for (let t = Math.ceil(from / HOUR) * HOUR; t < to; t += HOUR) out.push(t)
  return out
}

/** Étiquette d'un point de série selon la granularité ('t' vient de l'API : ISO complet ou 'AAAA-MM-JJ'). */
export function fmtBucket(t: string, granularity: string, tz: string): string {
  if (granularity === 'hour') {
    const e = floorHour(Date.parse(t))
    const p = zonedParts(e, tz)
    return `${fmtDay(e, tz)} ${fmtClock(p.h, p.min)}`
  }
  const { y, m, d } = parseDate(t.slice(0, 10))
  const date = new Date(Date.UTC(y, m - 1, d))
  const f = (o: Intl.DateTimeFormatOptions) => dateFormat('UTC', o).format(date)
  if (granularity === 'day') return f({ weekday: 'short', day: 'numeric', month: 'short' })
  if (granularity === 'week') return translate('time.weekOf', { date: f({ day: 'numeric', month: 'short' }) })
  if (granularity === 'month') return f({ month: 'long', year: 'numeric' })
  return f({ year: 'numeric' })
}
