/**
 * Fuseau horaire de l'usine réglable (NOTES_O.md §13.2) : les dates, les heures et les bornes de jour suivent le fuseau de l'USINE, jamais celui du
 * navigateur, y compris pour un fuseau très éloigné (Pacific/Auckland, UTC+12 / +13) et pour des décalages de 30 et 45 minutes
 * (Asia/Kolkata UTC+5:30, Asia/Kathmandu UTC+5:45) où les mesures (alignées sur l'heure UTC pleine) commencent à xx:30 / xx:45 locales.
 */
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { setCurrentLang } from '../i18n/core'
import { graphWhen } from '../features/factory/when'
import {
  HOUR, addDays, floorHour, fmtBucket, fmtClock, fmtHourRange, fmtHourStart, isMidnight, localDate, localHourStarts, startOfLocalDay, toApiTime, zonedParts, zonedToEpoch,
} from './time'

const AKL = 'Pacific/Auckland'
const KOL = 'Asia/Kolkata'
const KTM = 'Asia/Kathmandu'
const iso = (epoch: number) => new Date(epoch).toISOString()

beforeEach(() => setCurrentLang('en'))
afterEach(() => setCurrentLang('en'))

describe('bornes de jour : minuit LOCAL, converti en UTC pour l’API', () => {
  it.each([
    [AKL, '2026-10-04T11:00:00.000Z'],           // NZDT, UTC+13 depuis le 27/09/2026
    [KOL, '2026-10-04T18:30:00.000Z'],
    [KTM, '2026-10-04T18:15:00.000Z'],
    ['Europe/Brussels', '2026-10-04T22:00:00.000Z'],
    ['America/Los_Angeles', '2026-10-05T07:00:00.000Z'],
  ])('%s : le 5 octobre commence à %s', (tz, utc) => {
    expect(iso(startOfLocalDay('2026-10-05', tz))).toBe(utc)
    expect(toApiTime(startOfLocalDay('2026-10-05', tz))).toBe(utc.replace('.000Z', 'Z'))
    expect(localDate(startOfLocalDay('2026-10-05', tz), tz)).toBe('2026-10-05')
    expect(localDate(startOfLocalDay('2026-10-05', tz) - 1, tz)).toBe('2026-10-04')       // une milliseconde avant : la veille
  })
  it('instant <-> heure murale : aller-retour exact à 30 et 45 minutes', () => {
    for (const tz of [KOL, KTM, AKL]) {
      const epoch = Date.parse('2026-10-05T06:00:00Z')
      const p = zonedParts(epoch, tz)
      expect(zonedToEpoch({ y: p.y, m: p.m, d: p.d, h: p.h, min: p.min }, tz)).toBe(epoch)
    }
    expect(zonedParts(Date.parse('2026-10-05T06:00:00Z'), KOL)).toMatchObject({ d: 5, h: 11, min: 30 })
    expect(zonedParts(Date.parse('2026-10-05T06:00:00Z'), KTM)).toMatchObject({ d: 5, h: 11, min: 45 })
    expect(zonedParts(Date.parse('2026-10-05T06:00:00Z'), AKL)).toMatchObject({ d: 5, h: 19, min: 0 })
  })
  it('le jour local n’est pas le jour UTC : à Auckland, 23:00Z du 4 est déjà le 5', () => {
    expect(localDate(Date.parse('2026-10-04T23:00:00Z'), AKL)).toBe('2026-10-05')
    expect(localDate(Date.parse('2026-10-04T23:00:00Z'), 'America/Los_Angeles')).toBe('2026-10-04')
    expect(addDays('2026-10-05', 1)).toBe('2026-10-06')
  })
})

describe('heures de mesure d’un jour local', () => {
  it('24 heures, qui tombent à xx:30 (Kolkata) ou xx:45 (Kathmandu) ; chacune appartient au jour où elle COMMENCE', () => {
    for (const [tz, minute] of [[KOL, 30], [KTM, 45]] as const) {
      const hours = localHourStarts('2026-10-05', tz)
      expect(hours).toHaveLength(24)
      expect(hours.every((e) => e % HOUR === 0)).toBe(true)                               // heures UTC pleines
      expect(hours.every((e) => zonedParts(e, tz).min === minute && localDate(e, tz) === '2026-10-05')).toBe(true)
      expect(zonedParts(hours[0], tz)).toMatchObject({ h: 0, min: minute })
      expect(zonedParts(hours[23], tz)).toMatchObject({ h: 23, min: minute })
    }
  })
  it('jours de changement d’heure à Auckland : 23 heures au printemps (27/09/2026), 25 à l’automne (04/04/2027)', () => {
    expect(localHourStarts('2026-09-27', AKL)).toHaveLength(23)
    expect(localHourStarts('2027-04-04', AKL)).toHaveLength(25)
    expect(localHourStarts('2026-10-05', AKL)).toHaveLength(24)
  })
  it('floorHour ramène à l’heure UTC pleine', () => {
    expect(iso(floorHour(Date.parse('2026-10-05T06:47:10Z')))).toBe('2026-10-05T06:00:00.000Z')
  })
})

describe('étiquettes : la minute n’est jamais perdue', () => {
  it('fmtClock : heure ronde sans minutes, sinon HH:MM', () => {
    expect(fmtClock(17)).toBe('17:00')                 // anglais
    expect(fmtClock(17, 0)).toBe('17:00')
    expect(fmtClock(17, 30)).toBe('17:30')
    expect(fmtClock(5, 45)).toBe('05:45')
    setCurrentLang('fr')
    expect(fmtClock(17)).toBe('17 h')
    expect(fmtClock(17, 30)).toBe('17:30')
  })
  it('plage d’une mesure : « 05:30 – 06:30 » à Kolkata, « 05:45 – 06:45 » à Kathmandu, « 13:00 – 14:00 » à Auckland', () => {
    const epoch = Date.parse('2026-10-05T00:00:00Z')
    expect(fmtHourRange(epoch, KOL)).toBe('Mon 5 Oct, 05:30 – 06:30')
    expect(fmtHourRange(epoch, KTM)).toBe('Mon 5 Oct, 05:45 – 06:45')
    expect(fmtHourRange(epoch, AKL)).toBe('Mon 5 Oct, 13:00 – 14:00')
    expect(fmtHourStart(epoch, KOL)).toBe('Mon 5 Oct, 05:30')
    expect(fmtBucket('2026-10-05T00:00:00+00:00', 'hour', KTM)).toBe('Mon 5 Oct 05:45')
    expect(fmtBucket('2026-10-05T05:30:00+05:30', 'hour', KOL)).toBe('Mon 5 Oct 05:30')
  })
  it('une heure qui franchit minuit : le jour affiché est celui du début', () => {
    expect(fmtHourRange(Date.parse('2026-10-05T18:00:00Z'), KOL)).toBe('Mon 5 Oct, 23:30 – 00:30')
  })
  it('minuit local = heure ET minute à zéro', () => {
    expect(isMidnight(zonedParts(startOfLocalDay('2026-10-05', KOL), KOL))).toBe(true)
    expect(isMidnight(zonedParts(startOfLocalDay('2026-10-05', KOL) + HOUR / 2, KOL))).toBe(false)         // 00:30 n’est pas minuit
    expect(isMidnight({ h: 0, min: 30 })).toBe(false)
  })
})

describe('« Journée en cours » : jamais confondue avec une journée finie', () => {
  const day = (to: string) => ({ at: '2026-10-05T00:00:00+05:30', span: 'day' as const, to })
  it('Kolkata : la journée se termine à minuit local pile ; sinon elle est en cours jusqu’à la dernière mesure', () => {
    expect(graphWhen(day('2026-10-05T18:30:00+00:00'), KOL)).toBe('Mon 5 Oct')                        // = 00:00 le 6 : complète
    expect(graphWhen(day('2026-10-05T12:00:00+00:00'), KOL)).toBe('Day in progress: Mon 5 Oct, midnight to 17:30')
    expect(graphWhen({ at: '2026-10-05T05:30:00+05:30', span: 'hour', to: '' }, KOL)).toBe('Mon 5 Oct, 05:30 – 06:30')
  })
  it('Kathmandu : même règle à 45 minutes', () => {
    expect(graphWhen({ at: '2026-10-05T00:00:00+05:45', span: 'day', to: '2026-10-05T18:15:00+00:00' }, KTM)).toBe('Mon 5 Oct')
    expect(graphWhen({ at: '2026-10-05T00:00:00+05:45', span: 'day', to: '2026-10-05T12:00:00+00:00' }, KTM)).toBe('Day in progress: Mon 5 Oct, midnight to 17:45')
  })
})
