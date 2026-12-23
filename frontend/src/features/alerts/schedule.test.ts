import { describe, expect, it } from 'vitest'
import type { SiteSchedule } from '../../api/alertTypes'
import {
  WORKDAYS, buildSchedulePayload, closureOverlaps, closureProblems, copyDay, daySummary, draftFromSchedule, emptyWeek, formatTime, hasAnyInterval, intervalProblems,
  isScheduleDirty, isScheduleValid, isValidDate, newClosure, normalizeTime, parseTime, type ClosureDraft, type ScheduleDraft, type Weekday,
} from './schedule'

const week = (over: Partial<Record<Weekday, [string, string][]>> = {}): ScheduleDraft['weekly'] => {
  const w = emptyWeek()
  for (const [d, list] of Object.entries(over)) w[Number(d) as Weekday] = list.map(([start, end]) => ({ start, end }))
  return w
}
const closure = (over: Partial<ClosureDraft> = {}): ClosureDraft => ({ from: '2026-12-24', to: '2027-01-02', label: 'Fermeture annuelle', kind: 'closed', ...over })

describe('lecture des heures saisies', () => {
  it('formes acceptées', () => {
    expect(parseTime('06:00')).toBe(360)
    expect(parseTime('6:30')).toBe(390)
    expect(parseTime('6')).toBe(360)
    expect(parseTime('06h')).toBe(360)
    expect(parseTime('06h30')).toBe(390)
    expect(parseTime('6.30')).toBe(390)
    expect(parseTime(' 22:00 ')).toBe(1320)
    expect(parseTime('0:00')).toBe(0)
    expect(parseTime('24:00')).toBe(1440)                  // minuit de fin de journée : permis comme fin
  })
  it('formes refusées', () => {
    for (const bad of ['', '  ', 'abc', '25:00', '24:30', '12:60', '12:5', '1:2:3', '-1', '12:00:00x', '99']) expect(parseTime(bad), bad).toBeNull()
  })
  it('format et normalisation', () => {
    expect(formatTime(0)).toBe('00:00')
    expect(formatTime(390)).toBe('06:30')
    expect(formatTime(1440)).toBe('24:00')
    expect(normalizeTime('6')).toBe('06:00')
    expect(normalizeTime('06:00:00')).toBe('06:00')       // le serveur peut renvoyer des secondes
    expect(normalizeTime('22:15:00')).toBe('22:15')
    expect(normalizeTime('n’importe quoi')).toBe('n’importe quoi')
  })
})

describe('validation des intervalles : début < fin, pas de chevauchement', () => {
  const probs = (w: ScheduleDraft['weekly']) => intervalProblems(w).map((p) => `${p.day}.${p.index}:${p.code}`)
  it('un horaire normal est valide ; deux intervalles dans un jour aussi', () => {
    expect(probs(week({ 1: [['06:00', '22:00']], 2: [['06:00', '12:00'], ['13:00', '22:00']] }))).toEqual([])
  })
  it('début après fin, début égal à la fin : « order »', () => {
    expect(probs(week({ 1: [['22:00', '06:00']] }))).toEqual(['1.0:order'])
    expect(probs(week({ 3: [['08:00', '08:00']] }))).toEqual(['3.0:order'])
  })
  it('un poste de nuit en un seul intervalle est refusé ; en deux intervalles sur deux jours il passe', () => {
    expect(probs(week({ 1: [['22:00', '02:00']] }))).toEqual(['1.0:order'])
    expect(probs(week({ 1: [['22:00', '24:00']], 2: [['00:00', '06:00']] }))).toEqual([])
  })
  it('heure illisible, ou un seul des deux champs rempli : « time »', () => {
    expect(probs(week({ 1: [['6h', '25:00']] }))).toEqual(['1.0:time'])
    expect(probs(week({ 2: [['06:00', '']] }))).toEqual(['2.0:time'])
    expect(probs(week({ 4: [['', '12:00']] }))).toEqual(['4.0:time'])
  })
  it('chevauchement dans le même jour : signalé sur le second ; seulement le même jour', () => {
    expect(probs(week({ 1: [['06:00', '12:00'], ['11:00', '14:00']] }))).toEqual(['1.1:overlap'])
    expect(probs(week({ 1: [['11:00', '14:00'], ['06:00', '12:00']] }))).toEqual(['1.0:overlap'])              // quel que soit l'ordre de saisie
    expect(probs(week({ 1: [['06:00', '12:00'], ['06:00', '12:00']] }))).toEqual(['1.1:overlap'])            // doublon
    expect(probs(week({ 1: [['06:00', '22:00'], ['08:00', '09:00']] }))).toEqual(['1.1:overlap'])            // inclus dans un autre
    expect(probs(week({ 1: [['06:00', '12:00']], 2: [['06:00', '12:00']] }))).toEqual([])
  })
  it('deux intervalles qui se touchent ne se chevauchent pas (la fin est exclue)', () => {
    expect(probs(week({ 1: [['06:00', '12:00'], ['12:00', '18:00']] }))).toEqual([])
  })
  it('une ligne vide est ignorée ; une ligne en erreur n’est pas comparée aux autres', () => {
    expect(probs(week({ 1: [['', ''], ['06:00', '12:00']] }))).toEqual([])
    expect(probs(week({ 1: [['06:00', '12:00'], ['xx', '13:00'], ['12:00', '14:00']] }))).toEqual(['1.1:time'])
  })
})

describe('fermetures et ouvertures exceptionnelles', () => {
  it('dates réelles seulement', () => {
    expect(isValidDate('2026-12-24')).toBe(true)
    expect(isValidDate('2028-02-29')).toBe(true)
    for (const bad of ['', '2026-02-30', '2027-02-29', '24/12/2026', '2026-13-01', '2026-1-1', '2026-12-24T00:00']) expect(isValidDate(bad), bad).toBe(false)
  })
  it('un dernier jour avant le premier est refusé ; le même jour est permis (jours inclus)', () => {
    expect(closureProblems([closure()])).toEqual([])
    expect(closureProblems([closure({ from: '2026-12-24', to: '2026-12-24' })])).toEqual([])
    expect(closureProblems([closure({ from: '2027-01-02', to: '2026-12-24' })])).toEqual([{ index: 0, code: 'range', field: 'to' }])
  })
  it('date manquante ou fausse : le bon champ est désigné ; ligne entièrement vide ignorée ; libellé trop long', () => {
    expect(closureProblems([closure({ from: '' })])).toEqual([{ index: 0, code: 'date', field: 'from' }])
    expect(closureProblems([closure({ to: '2026-02-30' })])).toEqual([{ index: 0, code: 'date', field: 'to' }])
    expect(closureProblems([{ from: '', to: '', label: '', kind: 'closed' }])).toEqual([])
    expect(closureProblems([closure({ label: 'x'.repeat(101) })])).toEqual([{ index: 0, code: 'label' }])
  })
  it('chevauchement de lignes de même nature : signalé sans bloquer ; fermeture et ouverture exceptionnelle peuvent se recouvrir', () => {
    const list = [closure({ from: '2026-12-24', to: '2027-01-02' }), closure({ from: '2026-12-25', to: '2026-12-25', label: 'Noël' }), closure({ kind: 'open', from: '2026-12-28', to: '2026-12-28' })]
    expect(closureOverlaps(list)).toEqual([0, 1])
    expect(closureOverlaps([closure({ to: '2026-12-31' }), closure({ from: '2027-01-01', to: '2027-01-02' })])).toEqual([])
    const draft: ScheduleDraft = { weekly: week({ 1: [['06:00', '22:00']] }), closures: list }
    expect(isScheduleValid(draft)).toBe(true)                    // le chevauchement n'empêche pas d'enregistrer
  })
  it('nouvelle ligne : aujourd’hui, fermeture', () => {
    expect(newClosure('2026-11-20')).toEqual({ from: '2026-11-20', to: '2026-11-20', label: '', kind: 'closed' })
  })
})

describe('brouillon et corps de PUT /site/schedule', () => {
  const server: SiteSchedule = {
    timezone: 'Europe/Brussels', declared: true,
    weekly: { 1: [['06:00:00', '22:00:00']], 2: [['06:00', '22:00']], 3: [], 4: [], 5: [['06:00', '14:00'], ['15:00', '22:00']], 6: [], 7: [] } as unknown as SiteSchedule['weekly'],
    closures: [{ id: 3, from: '2026-12-24', to: '2027-01-02', label: 'Fermeture annuelle', kind: 'closed' }],
  }
  it('le brouillon reprend le serveur (secondes retirées, 7 jours présents)', () => {
    const d = draftFromSchedule(server)
    expect(d.weekly[1]).toEqual([{ start: '06:00', end: '22:00' }])
    expect(d.weekly[3]).toEqual([])
    expect(d.weekly[7]).toEqual([])
    expect(d.closures).toEqual([closure()])
    expect(draftFromSchedule(null).weekly[1]).toEqual([])
    expect(draftFromSchedule({ weekly: {}, closures: [] }).closures).toEqual([])
  })
  it('corps : clés "1" à "7", paires HH:MM triées, lignes vides retirées, fermetures triées, sans id', () => {
    const d: ScheduleDraft = {
      weekly: week({ 1: [['14:00', '22:00'], ['6', '12:00'], ['', '']], 6: [['08:00', '12:00']] }),
      closures: [closure({ from: '2027-03-01', to: '2027-03-01', label: ' Pont ' }), { from: '', to: '', label: '', kind: 'closed' }, closure()],
    }
    expect(buildSchedulePayload(d)).toEqual({
      weekly: { 1: [['06:00', '12:00'], ['14:00', '22:00']], 2: [], 3: [], 4: [], 5: [], 6: [['08:00', '12:00']], 7: [] },
      closures: [closure(), closure({ from: '2027-03-01', to: '2027-03-01', label: 'Pont' })],
    })
    expect(Object.keys(buildSchedulePayload(d).weekly)).toEqual(['1', '2', '3', '4', '5', '6', '7'])
  })
  it('modifié ou non : « 6:00 » et « 06:00 » sont la même chose', () => {
    expect(isScheduleDirty(server, draftFromSchedule(server))).toBe(false)
    const same = draftFromSchedule(server)
    same.weekly[2] = [{ start: '6:00', end: '22' }]
    expect(isScheduleDirty(server, same)).toBe(false)
    const changed = draftFromSchedule(server)
    changed.weekly[2] = [{ start: '07:00', end: '22:00' }]
    expect(isScheduleDirty(server, changed)).toBe(true)
    const removed = draftFromSchedule(server)
    removed.closures = []
    expect(isScheduleDirty(server, removed)).toBe(true)
  })
  it('« au moins un intervalle » : sans aucun, les horaires comptent comme non déclarés', () => {
    expect(hasAnyInterval({ weekly: emptyWeek(), closures: [] })).toBe(false)
    expect(hasAnyInterval({ weekly: week({ 7: [['', '']] }), closures: [] })).toBe(false)
    expect(hasAnyInterval({ weekly: week({ 7: [['08:00', '12:00']] }), closures: [] })).toBe(true)
  })
})

describe('copier sur les jours ouvrés', () => {
  it('le jour copié remplace lundi à vendredi ; samedi et dimanche ne changent pas ; copies indépendantes', () => {
    const d: ScheduleDraft = { weekly: week({ 1: [['06:00', '22:00']], 3: [['09:00', '10:00']], 6: [['08:00', '12:00']] }), closures: [] }
    const out = copyDay(d, 1)
    for (const day of WORKDAYS) expect(out.weekly[day], String(day)).toEqual([{ start: '06:00', end: '22:00' }])
    expect(out.weekly[6]).toEqual([{ start: '08:00', end: '12:00' }])
    expect(out.weekly[7]).toEqual([])
    out.weekly[2][0].start = '07:00'
    expect(out.weekly[3][0].start).toBe('06:00')
    expect(d.weekly[3]).toEqual([{ start: '09:00', end: '10:00' }])            // le brouillon d'origine n'est pas modifié
  })
  it('copier depuis un autre jour ouvré, ou vers des jours choisis', () => {
    const d: ScheduleDraft = { weekly: week({ 4: [['05:00', '13:00']] }), closures: [] }
    expect(copyDay(d, 4).weekly[1]).toEqual([{ start: '05:00', end: '13:00' }])
    expect(copyDay(d, 4, [6, 7]).weekly[6]).toEqual([{ start: '05:00', end: '13:00' }])
    expect(copyDay(d, 4, [6, 7]).weekly[1]).toEqual([])
  })
  it('résumé d’un jour pour la lecture seule', () => {
    expect(daySummary([{ start: '06:00', end: '12:00' }, { start: '13:00', end: '22:00' }])).toBe('06:00–12:00 · 13:00–22:00')
    expect(daySummary([])).toBe('')
    expect(daySummary([{ start: '', end: '' }])).toBe('')
  })
})
