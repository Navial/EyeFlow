import { afterEach, describe, expect, it } from 'vitest'
import type { FlowSource, FlowSourcesResponse, FlowSourcesSeriesResponse, SourceEvent, SourceReading } from '../../api/types'
import { setCurrentLang } from '../../i18n/core'
import {
  DEFAULT_DRIFT_TOLERANCE, buildComparison, buildInput, cellWeights, defaultPeriod, effectiveTolerance, fmtGapAbs, openDrifts, parseTolerance, emptyCells, emptyForm, flowChoices, fmtGap, formFromSource, fromLocalInput, hardwareStatusChoices,
  comparisonStrokes, isLonePoint, isAffectedKey, isLastActive, movableCodes, moveCode, newScheduleRow, newSourceCode, nextPriority, numberText, openFallbacks, parseIntegerIn,
  parseNonNegative, parseNumber, parseWeights, problemFor, readingBody, readingDrops, readingProblems, referenceShare, resetReadingIds,
  shareParts, stateHintKey, stateLabelKey, sortReadings, sortSources, statusFromHardware, toggleDay, toLocalInput, validateForm, weightsToCells, type FormContext, type SourceForm,
  canEditDays, dayBody, dayProblems, isDayEntry, siblingNames, sortDays,
} from './model'

afterEach(() => setCurrentLang('en'))

// ----------------------------------------------------------------------------- données construites
const stats = (over: Partial<FlowSource['stats']> = {}): FlowSource['stats'] => ({ hours: 0, total: 0, reference_hours: 0, gap_pct: null, last_ts: null, ...over })
const source = (over: Partial<FlowSource> & { code: string }): FlowSource => ({
  kind: 'sensor', name: over.code, method: null, params: {}, priority: 1, status: 'active', state: 'ok', valid_from: null, valid_to: null, stale_after_hours: 3,
  drift_tolerance_pct: null, origin: 'app', sensor: null, stats: stats(), ...over,
})
const CTX: FormContext = { flow: 'comp>reseau:air', flowCodes: new Set(['elec_comp', 'eau_x']), anchors: new Set(['rel_index']) }
const named = (f: SourceForm, name = 'Test'): SourceForm => ({ ...f, name })
const profile24 = [0, 0, 0, 0, 0, 0, 1, 3, 4, 4, 4, 4, 3, 4, 4, 4, 3, 1, 0, 0, 0, 0, 0, 0]
const codes = (ps: { code: string }[]) => ps.map((p) => p.code)

// ----------------------------------------------------------------------------- nombres
describe('nombres saisis', () => {
  it('virgule ou point décimal, espaces (y compris insécables) ignorés', () => {
    expect(parseNumber('12,5')).toBe(12.5)
    expect(parseNumber('12.5')).toBe(12.5)
    expect(parseNumber(' 1 234,5 ')).toBe(1234.5)
    expect(parseNumber('1 234')).toBe(1234)
    expect(parseNumber('-3')).toBe(-3)
    expect(parseNumber('.5')).toBe(0.5)
    expect(parseNumber('0')).toBe(0)
  })
  it('vide ou illisible = null, jamais 0', () => {
    for (const bad of ['', '  ', 'abc', '1,2,3', '1e3', '--1', '12 kWh', 'NaN', 'Infinity', '1.2.3', ',']) expect(parseNumber(bad), JSON.stringify(bad)).toBeNull()
  })
  it('parseNonNegative refuse les négatifs, parseIntegerIn borne et refuse les décimales', () => {
    expect(parseNonNegative('0')).toBe(0)
    expect(parseNonNegative('-0,1')).toBeNull()
    expect(parseIntegerIn('3', 0, 720)).toBe(3)
    expect(parseIntegerIn('3,5', 0, 720)).toBeNull()
    expect(parseIntegerIn('721', 0, 720)).toBeNull()
    expect(parseIntegerIn('-1', 0, 720)).toBeNull()
    expect(parseIntegerIn('', 0, 720)).toBeNull()
  })
  it('numberText n’écrit pas de bruit flottant et refuse ce qui n’est pas un nombre', () => {
    expect(numberText(0.1 + 0.2)).toBe('0.3')
    expect(numberText(120)).toBe('120')
    expect(numberText(null)).toBe('')
    expect(numberText('x')).toBe('')
    expect(numberText(NaN)).toBe('')
  })
})

// ----------------------------------------------------------------------------- 24 poids
describe('profil de 24 poids collé', () => {
  it('liste séparée par des espaces, des virgules, des point-virgules, des tabulations ou des retours à la ligne', () => {
    const asList = profile24.join(' ')
    for (const text of [asList, profile24.join(', '), profile24.join(','), profile24.join(';'), profile24.join('\t'), profile24.join('\n'), `[${profile24.join(', ')}]`, `  ${asList}  `]) {
      const r = parseWeights(text)
      expect(r.ok, text).toBe(true)
      if (r.ok) expect(r.values).toEqual(profile24)
    }
  })
  it('virgule décimale quand les nombres sont séparés par des espaces', () => {
    const r = parseWeights('0,5 ' + Array(23).fill('1').join(' '))
    expect(r.ok).toBe(true)
    if (r.ok) expect(r.values[0]).toBe(0.5)
  })
  it('mauvais nombre de valeurs : erreur avec le compte trouvé', () => {
    expect(parseWeights('1 2 3')).toEqual({ ok: false, error: 'count', count: 3 })
    expect(parseWeights('')).toEqual({ ok: false, error: 'count', count: 0 })
    expect(parseWeights(Array(25).fill('1').join(' '))).toEqual({ ok: false, error: 'count', count: 25 })
  })
  it('valeur illisible : elle est citée ; valeur négative refusée', () => {
    expect(parseWeights([...Array(23).fill('1'), 'x'].join(' '))).toMatchObject({ ok: false, error: 'invalid', bad: 'x' })
    expect(parseWeights([...Array(23).fill('1'), '-2'].join(' '))).toMatchObject({ ok: false, error: 'negative' })
  })
  it('cases du tableau : une case vide vaut 0, une case illisible est signalée par son indice', () => {
    const cells = emptyCells()
    cells[3] = '2,5'
    cells[7] = 'x'
    cells[9] = '-1'
    expect(cellWeights(cells).values[3]).toBe(2.5)
    expect(cellWeights(cells).values[0]).toBe(0)
    expect(cellWeights(cells).bad).toEqual([7, 9])
    expect(weightsToCells([0, 1.5, 3])).toEqual(['0', '1.5', '3'])
    expect(emptyCells()).toHaveLength(24)
  })
})

// ----------------------------------------------------------------------------- validation par type et par méthode
describe('validation du formulaire', () => {
  const fieldsOf = (f: SourceForm, ctx = CTX) => validateForm(f, ctx).map((p) => `${p.field}:${p.code}`)

  it('un formulaire vide est refusé champ par champ (nom seulement pour un capteur)', () => {
    expect(fieldsOf(emptyForm('sensor', 1))).toEqual(['name:name_required'])
  })
  it('capteur : le nom suffit (plus de protocole à choisir) ; le délai de bascule est un entier de 0 à 720', () => {
    const f = named(emptyForm('sensor', 1))
    expect(validateForm(f, CTX)).toEqual([])
    expect(fieldsOf({ ...f, staleAfterHours: '2,5' })).toEqual(['stale:stale_invalid'])
    expect(fieldsOf({ ...f, staleAfterHours: '721' })).toEqual(['stale:stale_invalid'])
    expect(fieldsOf({ ...f, staleAfterHours: '0' })).toEqual([])
  })
  it('priorité : entier à partir de 1', () => {
    const f = { ...named(emptyForm('manual', 1)) }
    for (const bad of ['', '0', '-1', '1,5', 'a']) expect(fieldsOf({ ...f, priority: bad }), bad).toEqual(['priority:priority_invalid'])
    expect(fieldsOf({ ...f, priority: '12' })).toEqual([])
  })
  it('dates de validité : facultatives, valides, la fin après le début', () => {
    const f = named(emptyForm('manual', 1))
    expect(fieldsOf({ ...f, validFrom: '2026-01-01' })).toEqual([])
    expect(fieldsOf({ ...f, validFrom: '2026-02-30' })).toEqual(['validFrom:date_invalid'])
    expect(fieldsOf({ ...f, validTo: 'hier' })).toEqual(['validTo:date_invalid'])
    expect(fieldsOf({ ...f, validFrom: '2026-03-01', validTo: '2026-03-01' })).toEqual(['validTo:dates_order'])
    expect(fieldsOf({ ...f, validFrom: '2026-03-02', validTo: '2026-03-01' })).toEqual(['validTo:dates_order'])
    expect(fieldsOf({ ...f, validFrom: '2026-03-01', validTo: '2026-03-02' })).toEqual([])
  })
  it('estimation : le délai de bascule n’est pas demandé', () => {
    const f = { ...named(emptyForm('estimate', 1)), quantityPerHour: '5', staleAfterHours: 'zzz' }
    expect(validateForm(f, CTX)).toEqual([])
  })

  describe('débit fixe', () => {
    const base = { ...named(emptyForm('estimate', 1)), method: 'fixed_rate' as const }
    it('quantité obligatoire, 0 ou plus', () => {
      expect(fieldsOf(base)).toEqual(['quantity:quantity_invalid'])
      expect(fieldsOf({ ...base, quantityPerHour: '-1' })).toEqual(['quantity:quantity_invalid'])
      expect(fieldsOf({ ...base, quantityPerHour: '0' })).toEqual([])
      expect(fieldsOf({ ...base, quantityPerHour: '12,5' })).toEqual([])
    })
    it('plages : au moins un jour, heures entières de 0 à 24 avec le début avant la fin ; l’erreur porte le rang de la plage', () => {
      const f = { ...base, quantityPerHour: '5' }
      expect(validateForm({ ...f, schedule: [newScheduleRow()] }, CTX)).toEqual([])
      const bad = validateForm({ ...f, schedule: [newScheduleRow(), { days: [], from: '8', to: '8' }, { days: [1], from: '6', to: '25' }, { days: [1], from: '6,5', to: '9' }, { days: [6], from: '22', to: '24' }] }, CTX)
      expect(bad).toEqual([
        { field: 'schedule', code: 'schedule_days', index: 1 }, { field: 'schedule', code: 'schedule_hours', index: 1 },
        { field: 'schedule', code: 'schedule_hours', index: 2 }, { field: 'schedule', code: 'schedule_hours', index: 3 },
      ])
      expect(problemFor(bad, 'schedule', 2)?.code).toBe('schedule_hours')
      expect(problemFor(bad, 'schedule', 0)).toBeNull()
    })
  })

  describe('ratio d’un autre flux', () => {
    const base = { ...named(emptyForm('estimate', 1)), method: 'flow_ratio' as const }
    it('flux obligatoire, différent du flux courant et connu ; ratio 0 ou plus ; décalage libre mais numérique', () => {
      expect(fieldsOf(base)).toEqual(['ratioFlow:flow_required', 'ratio:ratio_invalid'])
      expect(fieldsOf({ ...base, ratioFlow: CTX.flow, ratio: '1' })).toEqual(['ratioFlow:flow_same'])
      expect(fieldsOf({ ...base, ratioFlow: 'disparu', ratio: '1' })).toEqual(['ratioFlow:flow_unknown'])
      expect(fieldsOf({ ...base, ratioFlow: 'elec_comp', ratio: '0,8' })).toEqual([])
      expect(fieldsOf({ ...base, ratioFlow: 'elec_comp', ratio: '-1' })).toEqual(['ratio:ratio_invalid'])
      expect(fieldsOf({ ...base, ratioFlow: 'elec_comp', ratio: '1', offsetPerHour: '-2,5' })).toEqual([])
      expect(fieldsOf({ ...base, ratioFlow: 'elec_comp', ratio: '1', offsetPerHour: 'x' })).toEqual(['offset:offset_invalid'])
    })
    it('liste de flux pas encore chargée : l’existence du flux n’est pas vérifiée', () => {
      expect(fieldsOf({ ...base, ratioFlow: 'quelconque', ratio: '1' }, { ...CTX, flowCodes: new Set() })).toEqual([])
    })
  })

  describe('puissance nominale', () => {
    const base = { ...named(emptyForm('estimate', 1)), method: 'nominal_power' as const }
    it('débit et flux « en marche » obligatoires ; seuil, charge et ralenti ont des valeurs par défaut valides', () => {
      expect(fieldsOf(base)).toEqual(['power:power_invalid', 'runningFlow:flow_required'])
      expect(fieldsOf({ ...base, powerPerHour: '120', runningFlow: 'elec_comp' })).toEqual([])
      expect(fieldsOf({ ...base, powerPerHour: '120', runningFlow: CTX.flow })).toEqual(['runningFlow:flow_same'])
    })
    it('charge de 0 à 100 %, seuil et ralenti 0 ou plus ; champs facultatifs laissés vides acceptés', () => {
      const f = { ...base, powerPerHour: '120', runningFlow: 'elec_comp' }
      expect(fieldsOf({ ...f, loadPercent: '101' })).toEqual(['load:load_invalid'])
      expect(fieldsOf({ ...f, loadPercent: '-1' })).toEqual(['load:load_invalid'])
      expect(fieldsOf({ ...f, loadPercent: '0' })).toEqual([])
      expect(fieldsOf({ ...f, loadPercent: '' })).toEqual([])
      expect(fieldsOf({ ...f, runningThreshold: '-1' })).toEqual(['threshold:threshold_invalid'])
      expect(fieldsOf({ ...f, runningThreshold: '' })).toEqual([])
      expect(fieldsOf({ ...f, idlePerHour: 'x' })).toEqual(['idle:idle_invalid'])
    })
  })

  describe('profil horaire', () => {
    const cells = weightsToCells(profile24)
    const base = { ...named(emptyForm('estimate', 1)), method: 'hourly_profile' as const, weekday: cells, weekend: emptyCells(), totalPerDay: '2400' }
    it('valide avec un week-end à zéro (usine fermée) pourvu que la semaine ait du poids', () => {
      expect(validateForm(base, CTX)).toEqual([])
    })
    it('deux profils entièrement à zéro : refusé (rien ne serait jamais produit)', () => {
      expect(fieldsOf({ ...base, weekday: emptyCells() })).toEqual(['weekday:weights_zero'])
    })
    it('une case illisible ou négative est signalée sur le bon profil', () => {
      expect(fieldsOf({ ...base, weekend: [...Array(23).fill('0'), 'x'] })).toEqual(['weekend:weights_invalid'])
      expect(fieldsOf({ ...base, weekday: [...cells.slice(0, 23), '-3'] })).toEqual(['weekday:weights_invalid'])
    })
    it('total par jour : nombre 0 ou plus', () => {
      expect(fieldsOf({ ...base, totalPerDay: '' })).toEqual(['total:total_invalid'])
      expect(fieldsOf({ ...base, totalPerDay: '-5' })).toEqual(['total:total_invalid'])
      expect(fieldsOf({ ...base, totalPerDay: '0' })).toEqual([])
    })
    it('ancrage : doit être une source manuelle du même flux', () => {
      const anchored = { ...base, totalMode: 'anchor' as const, totalPerDay: '' }
      expect(fieldsOf(anchored)).toEqual(['anchor:anchor_required'])
      expect(fieldsOf({ ...anchored, anchor: 'inconnue' })).toEqual(['anchor:anchor_required'])
      expect(fieldsOf({ ...anchored, anchor: 'rel_index' })).toEqual([])
    })
  })

  describe('source manuelle', () => {
    it('répartition à parts égales : rien de plus à fournir', () => {
      expect(validateForm(named(emptyForm('manual', 1)), CTX)).toEqual([])
    })
    it('répartition selon un profil : les 24 poids sont vérifiés', () => {
      const f = { ...named(emptyForm('manual', 1)), distribute: 'profile' as const }
      expect(fieldsOf(f)).toEqual(['weekday:weights_zero'])
      expect(validateForm({ ...f, weekday: weightsToCells(profile24) }, CTX)).toEqual([])
    })
  })
})

// ----------------------------------------------------------------------------- corps de la requête
describe('capteur : nature, facteur, rebouclage, écart maximal', () => {
  const sensorForm = (over: Partial<SourceForm> = {}): SourceForm => ({ ...named(emptyForm('sensor', 1), 'Compteur'), ...over })
  const fields = (f: SourceForm) => validateForm(f, CTX).map((p) => `${p.field}:${p.code}`)
  it('valeurs par défaut : index, facteur 1, pas de rebouclage, 15 minutes ; formulaire valide', () => {
    const f = emptyForm('sensor', 1)
    expect(f).toMatchObject({ nature: 'index', factor: '1', rollover: '', maxGapMinutes: '15' })
    expect(fields(sensorForm())).toEqual([])
  })
  it('facteur : strictement positif, virgule acceptée', () => {
    for (const bad of ['', '0', '-1', 'abc']) expect(fields(sensorForm({ factor: bad }))).toEqual(['factor:factor_invalid'])
    expect(fields(sensorForm({ factor: '0,001' }))).toEqual([])
    expect(buildInput(sensorForm({ factor: '0,5' })).sensor?.factor).toBe(0.5)
  })
  it('rebouclage : vide permis, strictement positif sinon ; ignoré pour une valeur instantanée', () => {
    expect(fields(sensorForm({ rollover: '0' }))).toEqual(['rollover:rollover_invalid'])
    expect(fields(sensorForm({ rollover: 'x' }))).toEqual(['rollover:rollover_invalid'])
    expect(fields(sensorForm({ rollover: '99999.9' }))).toEqual([])
    expect(fields(sensorForm({ nature: 'rate', rollover: '0' }))).toEqual([])
    expect(buildInput(sensorForm({ rollover: '100000' })).sensor?.rollover).toBe(100000)
    expect(buildInput(sensorForm({ nature: 'rate', rollover: '100000' })).sensor).toMatchObject({ nature: 'rate', rollover: null })
  })
  it('écart maximal : plus saisi à l’écran, la valeur reçue est renvoyée telle quelle (défaut 15)', () => {
    expect(fields(sensorForm({ maxGapMinutes: '' }))).toEqual([])                       // pas de champ : jamais d'erreur bloquante invisible
    expect(buildInput(sensorForm({ maxGapMinutes: '30' })).sensor?.max_gap_minutes).toBe(30)
    expect(buildInput(sensorForm({ maxGapMinutes: '' })).sensor?.max_gap_minutes).toBe(15)
  })
  it('ces réglages ne concernent que les capteurs', () => {
    expect(validateForm({ ...named(emptyForm('manual', 1), 'Rel'), factor: '0' }, CTX)).toEqual([])
    expect(buildInput(named(emptyForm('estimate', 1), 'Est')).sensor).toBeUndefined()
  })
  it('rechargement depuis la source ; champs absents = valeurs par défaut du contrat', () => {
    const full = formFromSource(source({ code: 'c', kind: 'sensor', sensor: { code: 'c', model: null, protocol: 'other', status: 'installed', connection: {}, nature: 'rate', factor: 0.25, rollover: null, max_gap_minutes: 30 } }))
    expect(full).toMatchObject({ nature: 'rate', factor: '0.25', rollover: '', maxGapMinutes: '30' })
    const wrap = formFromSource(source({ code: 'c', kind: 'sensor', sensor: { code: 'c', model: null, protocol: 'other', status: 'installed', connection: {}, rollover: 1000000 } }))
    expect(wrap).toMatchObject({ nature: 'index', factor: '1', rollover: '1000000', maxGapMinutes: '15' })
  })
})

describe('construction du corps SourceInput', () => {
  it('capteur : matériel + statut déduit, délai de bascule, dates vides = null, pas de méthode ni de paramètres', () => {
    const f = { ...named(emptyForm('sensor', 2), 'Débitmètre air'), model: ' Modèle X ', hardwareStatus: 'installed', staleAfterHours: '4' }
    expect(buildInput(f, 'cpt_air')).toEqual({
      code: 'cpt_air', kind: 'sensor', name: 'Débitmètre air', names: null, priority: 2, status: 'active', valid_from: null, valid_to: null,
      stale_after_hours: 4, drift_tolerance_pct: null, sensor: { protocol: 'other', model: 'Modèle X', status: 'installed', nature: 'index', factor: 1, rollover: null, max_gap_minutes: 15 },
    })
  })
  it('capteur : le statut de la source suit l’état du matériel', () => {
    expect(statusFromHardware('installed')).toBe('active')
    expect(statusFromHardware('simulated')).toBe('active')
    expect(statusFromHardware('planned')).toBe('planned')
    expect(statusFromHardware('faulty')).toBe('faulty')
    expect(statusFromHardware('removed')).toBe('retired')
    expect(buildInput({ ...named(emptyForm('sensor', 1)), hardwareStatus: 'faulty' }).status).toBe('faulty')
  })
  it('sans code (modification) : le code n’est pas envoyé, le protocole non plus (l’API garde l’ancien) ; modèle vide = null', () => {
    const body = buildInput(named(emptyForm('sensor', 1)))
    expect('code' in body).toBe(false)
    expect(body.sensor).toEqual({ model: null, status: 'installed', nature: 'index', factor: 1, rollover: null, max_gap_minutes: 15 })
    expect(body.sensor && 'protocol' in body.sensor).toBe(false)
  })
  it('nom : un seul champ, envoyé en texte simple (les traductions héritées sont retirées)', () => {
    const body = buildInput({ ...emptyForm('manual', 1), name: ' Relevé ' })
    expect(body.name).toBe('Relevé')
    expect(body.names).toBeNull()
  })
  it('dates saisies envoyées telles quelles', () => {
    const body = buildInput({ ...named(emptyForm('manual', 1)), validFrom: '2026-01-01', validTo: '2026-06-30' })
    expect(body.valid_from).toBe('2026-01-01')
    expect(body.valid_to).toBe('2026-06-30')
  })
  it('estimation débit fixe : sans plage, pas de clé `schedule` ; pas de délai de bascule', () => {
    const f = { ...named(emptyForm('estimate', 1)), method: 'fixed_rate' as const, quantityPerHour: '12,5' }
    const body = buildInput(f, 'est_fixe')
    expect(body).toMatchObject({ kind: 'estimate', method: 'fixed_rate', params: { quantity_per_hour: 12.5 }, status: 'active' })
    expect('stale_after_hours' in body).toBe(false)
    expect('sensor' in body).toBe(false)
    expect(body.params).not.toHaveProperty('schedule')
  })
  it('estimation débit fixe avec plages : jours triés, heures entières', () => {
    const f = { ...named(emptyForm('estimate', 1)), method: 'fixed_rate' as const, quantityPerHour: '5', schedule: [{ days: [5, 1, 3], from: '6', to: '18' }] }
    expect(buildInput(f).params).toEqual({ quantity_per_hour: 5, schedule: [{ days: [1, 3, 5], from: 6, to: 18 }] })
  })
  it('estimation ratio : décalage seulement s’il est saisi', () => {
    const f = { ...named(emptyForm('estimate', 1)), method: 'flow_ratio' as const, ratioFlow: 'elec_comp', ratio: '0,8' }
    expect(buildInput(f).params).toEqual({ flow: 'elec_comp', ratio: 0.8 })
    expect(buildInput({ ...f, offsetPerHour: '-1,5' }).params).toEqual({ flow: 'elec_comp', ratio: 0.8, offset_per_hour: -1.5 })
  })
  it('estimation bilan de stock : validation, corps envoyé, relecture', () => {
    const f = { ...named(emptyForm('estimate', 1)), method: 'stock_balance' as const }
    expect(validateForm({ ...f, windowHours: '0', minChange: '-1' }, CTX).map((p) => p.code)).toEqual(['stock_required', 'window_invalid', 'min_change_invalid'])
    const full = { ...f, stock: 'cuve', windowHours: '24', ignoredFlows: ['a>cuve:eau'], minChange: '0,15' }
    expect(validateForm(full, CTX)).toEqual([])
    const params = { stock: 'cuve', window_hours: 24, ignore: ['a>cuve:eau'], min_change: 0.15 }
    expect(buildInput(full).params).toEqual(params)
    expect(buildInput({ ...full, ignoredFlows: [], minChange: '' }).params).toEqual({ stock: 'cuve', window_hours: 24 })
  })
  it('estimation puissance nominale : la charge en % devient une fraction 0..1', () => {
    const f = { ...named(emptyForm('estimate', 1)), method: 'nominal_power' as const, powerPerHour: '120', runningFlow: 'elec_comp', runningThreshold: '1', loadPercent: '80', idlePerHour: '5' }
    expect(buildInput(f).params).toEqual({ power_per_hour: 120, running_flow: 'elec_comp', running_threshold: 1, load: 0.8, idle_per_hour: 5 })
    expect(buildInput({ ...f, loadPercent: '33,3' }).params).toMatchObject({ load: 0.333 })
    expect(buildInput({ ...f, loadPercent: '100' }).params).toMatchObject({ load: 1 })
  })
  it('estimation puissance nominale : champs facultatifs vides = absents', () => {
    const f = { ...named(emptyForm('estimate', 1)), method: 'nominal_power' as const, powerPerHour: '120', runningFlow: 'elec_comp', runningThreshold: '', loadPercent: '', idlePerHour: '' }
    expect(buildInput(f).params).toEqual({ power_per_hour: 120, running_flow: 'elec_comp' })
  })
  it('estimation profil horaire : 24 poids x2 et total par jour OU ancrage, jamais les deux', () => {
    const f = { ...named(emptyForm('estimate', 1)), method: 'hourly_profile' as const, weekday: weightsToCells(profile24), weekend: emptyCells(), totalPerDay: '2400' }
    const daily = buildInput(f).params as Record<string, unknown>
    expect(daily.weekday).toEqual(profile24)
    expect(daily.weekend).toEqual(Array(24).fill(0))
    expect(daily.total_per_day).toBe(2400)
    expect(daily).not.toHaveProperty('anchor')
    const anchored = buildInput({ ...f, totalMode: 'anchor', anchor: 'rel_index' }).params as Record<string, unknown>
    expect(anchored.anchor).toBe('rel_index')
    expect(anchored).not.toHaveProperty('total_per_day')
  })
  it('source manuelle : parts égales ou profil', () => {
    expect(buildInput(named(emptyForm('manual', 1))).params).toEqual({ distribute: 'flat' })
    const withProfile = buildInput({ ...named(emptyForm('manual', 1)), distribute: 'profile', weekday: weightsToCells(profile24) }).params as Record<string, unknown>
    expect(withProfile.distribute).toBe('profile')
    expect(withProfile.weekday).toEqual(profile24)
    expect(withProfile.weekend).toHaveLength(24)
  })
  it('estimation ou manuel prévu : le statut choisi est envoyé', () => {
    expect(buildInput({ ...named(emptyForm('manual', 1)), status: 'planned' }).status).toBe('planned')
  })
})

describe('formulaire de modification (relecture d’une source)', () => {
  it('aller-retour : formFromSource puis buildInput redonne les mêmes paramètres', () => {
    const nominal = source({
      code: 'est_nom', kind: 'estimate', method: 'nominal_power', priority: 2, name: 'Nominal', names: { fr: 'Nominale', en: 'Nominal' }, valid_from: '2026-01-01',
      params: { power_per_hour: 120, running_flow: 'elec_comp', running_threshold: 1, load: 0.75, idle_per_hour: 3 },
    })
    const f = formFromSource(nominal)
    expect(f.loadPercent).toBe('75')
    expect(f.name).toEqual('Nominale')                                     // prérempli en français
    expect(f.validFrom).toBe('2026-01-01')
    expect(validateForm(f, CTX)).toEqual([])
    expect(buildInput(f).params).toEqual(nominal.params)
  })
  it('profil horaire ancré', () => {
    const s = source({ code: 'est_p', kind: 'estimate', method: 'hourly_profile', params: { weekday: profile24, weekend: Array(24).fill(0), anchor: 'rel_index' } })
    const f = formFromSource(s)
    expect(f.totalMode).toBe('anchor')
    expect(f.anchor).toBe('rel_index')
    expect(validateForm({ ...f, name: 'x' }, CTX)).toEqual([])
    expect(buildInput({ ...f, name: 'x' }).params).toEqual(s.params)
  })
  it('débit fixe avec plages', () => {
    const s = source({ code: 'e', kind: 'estimate', method: 'fixed_rate', params: { quantity_per_hour: 7.5, schedule: [{ days: [1, 2], from: 6, to: 18 }] } })
    const f = formFromSource(s)
    expect(f.quantityPerHour).toBe('7.5')
    expect(f.schedule).toEqual([{ days: [1, 2], from: '6', to: '18' }])
  })
  it('capteur : modèle et état du matériel ; statut prévu repris (le protocole n’est pas un champ du formulaire)', () => {
    const s = source({ code: 'c', kind: 'sensor', status: 'planned', stale_after_hours: 5, sensor: { code: 'c', model: 'DM-1', protocol: 'mbus', status: 'planned', connection: {} } })
    const f = formFromSource(s)
    expect('protocol' in f).toBe(false)
    expect(f).toMatchObject({ model: 'DM-1', hardwareStatus: 'planned', staleAfterHours: '5', status: 'planned' })
  })
  it('manuel selon un profil', () => {
    const f = formFromSource(source({ code: 'm', kind: 'manual', params: { distribute: 'profile', weekday: profile24, weekend: profile24 } }))
    expect(f.distribute).toBe('profile')
    expect(f.weekday[7]).toBe('3')
  })
  it('paramètres inattendus : champs vides, aucune exception', () => {
    const f = formFromSource(source({ code: 'x', kind: 'estimate', method: 'hourly_profile', params: { weekday: 'oups', weekend: [1, 2], schedule: 7, anchor: 3 } }))
    expect(f.weekday).toEqual(emptyCells())
    expect(f.weekend).toEqual(emptyCells())
    expect(f.totalMode).toBe('daily')
    expect(() => formFromSource(source({ code: 'y', kind: 'estimate', method: 'fixed_rate', params: null as unknown as Record<string, unknown> }))).not.toThrow()
  })
  it('nom prérempli : le texte simple, sinon le français, sinon l’anglais', () => {
    expect(formFromSource(source({ code: 'n', name: 'Simple', names: null })).name).toBe('Simple')
    expect(formFromSource(source({ code: 'n', name: 'Meter', names: { en: 'Meter', fr: 'Compteur', it: 'Contatore' } })).name).toBe('Compteur')
    expect(formFromSource(source({ code: 'n', name: 'Meter', names: { en: 'Meter', it: 'Contatore' } })).name).toBe('Meter')
  })
  it('nom unique parmi les sources NON retirées du même flux (sans casse ni espaces, toutes langues) ; son propre nom reste accepté', () => {
    const others = siblingNames([
      source({ code: 'cpt_a', name: 'Meter', names: { en: 'Meter', fr: 'Compteur' } }),
      source({ code: 'old', name: 'Ancien', status: 'retired' }),
    ])
    const ctx = { ...CTX, siblings: others, own: null }
    expect(validateForm(named(emptyForm('manual', 2), '  compteur '), ctx)).toEqual([{ field: 'name', code: 'name_taken' }])
    expect(validateForm(named(emptyForm('manual', 2), 'METER'), ctx)).toEqual([{ field: 'name', code: 'name_taken' }])
    expect(validateForm(named(emptyForm('manual', 2), 'Ancien'), ctx)).toEqual([])                       // source retirée : nom libre
    expect(validateForm(named(emptyForm('manual', 2), 'Compteur'), { ...ctx, own: 'cpt_a' })).toEqual([])   // la source modifiée elle-même
  })
  it('états du matériel : une valeur inconnue déjà enregistrée reste proposée', () => {
    expect(hardwareStatusChoices('installed')).toEqual(['installed', 'faulty', 'removed'])
    expect(hardwareStatusChoices('simulated')).toEqual(['installed', 'faulty', 'removed', 'simulated'])
  })
})

describe('code d’une nouvelle source', () => {
  it('préfixe du type + nom sans accents, unique parmi les codes pris', () => {
    const name = 'Débitmètre d’air n°1'
    expect(newSourceCode('sensor', name, new Set())).toBe('cpt_debitmetre_d_air_n_1')
    expect(newSourceCode('estimate', 'Nominal', new Set())).toBe('est_nominal')
    expect(newSourceCode('manual', 'Index', new Set())).toBe('rel_index')
    expect(newSourceCode('manual', 'Index', new Set(['rel_index', 'rel_index_2']))).toBe('rel_index_3')
  })
  it('nom sans lettre exploitable : le préfixe seul, jamais un code invalide', () => {
    expect(newSourceCode('sensor', '???', new Set())).toBe('cpt')
    expect(newSourceCode('sensor', '123', new Set())).toMatch(/^cpt_[a-z0-9_]+$/)
  })
})

// ----------------------------------------------------------------------------- tri et réordonnancement
describe('liste ordonnée par priorité', () => {
  const list = [
    source({ code: 'c', priority: 3 }), source({ code: 'r', priority: 1, status: 'retired', state: 'retired' }), source({ code: 'a', priority: 1 }),
    source({ code: 'f', priority: 2, status: 'faulty', state: 'faulty' }), source({ code: 'b', priority: 1 }), source({ code: 'p', priority: 4, status: 'planned', state: 'planned' }),
  ]
  it('par priorité puis code, les sources retirées à la fin', () => {
    expect(codes(sortSources(list))).toEqual(['a', 'b', 'f', 'c', 'p', 'r'])
  })
  it('ne modifie pas la liste d’origine', () => {
    const copy = list.map((s) => s.code)
    sortSources(list)
    expect(list.map((s) => s.code)).toEqual(copy)
  })
  it('seules les sources actives ou prévues sont réordonnables (celles que PUT .../order attend)', () => {
    expect(movableCodes(list)).toEqual(['a', 'b', 'c', 'p'])
  })
  it('monter et descendre échangent deux voisines ; les bords et les inconnues renvoient null', () => {
    const order = ['a', 'b', 'c']
    expect(moveCode(order, 'b', -1)).toEqual(['b', 'a', 'c'])
    expect(moveCode(order, 'b', 1)).toEqual(['a', 'c', 'b'])
    expect(moveCode(order, 'a', -1)).toBeNull()
    expect(moveCode(order, 'c', 1)).toBeNull()
    expect(moveCode(order, 'zzz', 1)).toBeNull()
    expect(order).toEqual(['a', 'b', 'c'])
  })
  it('une source en défaut n’est pas déplaçable : elle n’est pas dans la liste à réordonner', () => {
    expect(moveCode(movableCodes(list), 'f', -1)).toBeNull()
  })
  it('priorité proposée : après la plus basse des sources non retirées', () => {
    expect(nextPriority([])).toBe(1)
    expect(nextPriority(list)).toBe(5)
    expect(nextPriority([source({ code: 'x', priority: 9, status: 'retired' })])).toBe(1)
  })
  it('retirer la dernière source en service ou prévue est signalé', () => {
    expect(isLastActive([source({ code: 'a' })], 'a')).toBe(true)
    expect(isLastActive([source({ code: 'a' }), source({ code: 'b', status: 'planned' })], 'a')).toBe(false)
    expect(isLastActive([source({ code: 'a' }), source({ code: 'b', status: 'retired' }), source({ code: 'c', status: 'faulty' })], 'a')).toBe(true)
  })
})

// ----------------------------------------------------------------------------- chiffres affichés
describe('part des heures de référence', () => {
  it('rapportée au total des heures de référence de la période ; null sans référence', () => {
    const list = [source({ code: 'a', stats: stats({ reference_hours: 30 }) }), source({ code: 'b', stats: stats({ reference_hours: 10 }) }), source({ code: 'c' })]
    expect(referenceShare(list, 'a')).toBe(0.75)
    expect(referenceShare(list, 'b')).toBe(0.25)
    expect(referenceShare(list, 'c')).toBe(0)
    expect(referenceShare([source({ code: 'z' })], 'z')).toBeNull()
  })
  it('répartition par type : ordre capteur, estimation, manuel ; les parts nulles sont omises', () => {
    expect(shareParts({ sensor: 0.7, estimate: 0.3, manual: 0 })).toEqual([{ kind: 'sensor', share: 0.7 }, { kind: 'estimate', share: 0.3 }])
    expect(shareParts({ sensor: 0, estimate: 0, manual: 0 })).toEqual([])
    expect(shareParts({ sensor: 0, estimate: 0.2, manual: 0.8 }).map((p) => p.kind)).toEqual(['estimate', 'manual'])
  })
  it('écart à la référence : signe explicite, une décimale, virgule selon la langue', () => {
    setCurrentLang('en')
    expect(fmtGap(3.24)).toBe('+3.2 %')
    expect(fmtGap(-1.5)).toBe('−1.5 %')
    expect(fmtGap(12)).toBe('+12 %')
    expect(fmtGap(0)).toBe('0 %')
    expect(fmtGap(0.04)).toBe('0 %')
    expect(fmtGap(-0.04)).toBe('0 %')
    setCurrentLang('fr')
    expect(fmtGap(3.24)).toBe('+3,2 %')
    expect(fmtGap(-1.5)).toBe('−1,5 %')
  })
  it('écart absent : null (la référence elle-même, ou rien à comparer)', () => {
    expect(fmtGap(null)).toBeNull()
    expect(fmtGap(undefined)).toBeNull()
    expect(fmtGap(NaN)).toBeNull()
  })
})

// ----------------------------------------------------------------------------- événements
describe('bascules en cours', () => {
  const event = (over: Partial<SourceEvent> & { id: number }): SourceEvent => ({
    flow_code: 'f', flow_name: 'F', source_code: 'cpt', source_name: 'Capteur', kind: 'fallback', started_at: '2026-11-18T10:00:00+01:00', ended_at: null, hours: 4, fallback_to: 'est', ...over,
  })
  const sources = [source({ code: 'cpt', name: 'Débitmètre', kind: 'sensor' }), source({ code: 'est', name: 'Estimation nominale', kind: 'estimate' })]
  it('seuls les événements `fallback` sans fin sont des alertes ; noms et type pris dans la liste des sources', () => {
    const alerts = openFallbacks([event({ id: 1 }), event({ id: 2, ended_at: '2026-11-18T12:00:00+01:00' }), event({ id: 3, kind: 'drift' })], sources)
    expect(alerts).toEqual([{ id: 1, sourceCode: 'cpt', sourceName: 'Débitmètre', sourceKind: 'sensor', since: '2026-11-18T10:00:00+01:00', toCode: 'est', toName: 'Estimation nominale' }])
  })
  it('source inconnue de la liste : on retombe sur le nom de l’événement puis le code ; pas de remplaçante : toName null', () => {
    const [a] = openFallbacks([event({ id: 1, source_code: 'autre', source_name: null, fallback_to: null })], sources)
    expect(a).toMatchObject({ sourceName: 'autre', sourceKind: null, toCode: null, toName: null })
  })
  it('le plus ancien d’abord', () => {
    const alerts = openFallbacks([event({ id: 2, started_at: '2026-11-18T11:00:00+01:00' }), event({ id: 1, started_at: '2026-11-18T09:00:00+01:00' })], sources)
    expect(alerts.map((a) => a.id)).toEqual([1, 2])
  })
  it('aucun événement : aucune alerte', () => {
    expect(openFallbacks([], sources)).toEqual([])
  })
})

// ----------------------------------------------------------------------------- période et flux
describe('période et choix de flux', () => {
  it('7 derniers jours locaux, aujourd’hui compris, `to` exclu (demain)', () => {
    const now = Date.parse('2026-11-18T10:00:00Z')
    expect(defaultPeriod(now, 'Europe/Brussels')).toEqual({ from: '2026-11-12', to: '2026-11-19' })
    expect(defaultPeriod(now, 'Europe/Brussels', 1)).toEqual({ from: '2026-11-18', to: '2026-11-19' })
  })
  it('suit le jour local, pas le jour UTC (23 h UTC = déjà demain à Bruxelles)', () => {
    expect(defaultPeriod(Date.parse('2026-11-18T23:30:00Z'), 'Europe/Brussels').to).toBe('2026-11-20')
    expect(defaultPeriod(Date.parse('2026-11-18T23:30:00Z'), 'UTC').to).toBe('2026-11-19')
  })
  it('flux proposés : ressource, origine et destination, sans le flux courant, triés', () => {
    const graph = {
      resources: [{ code: 'elec', name: 'Electricity', unit: 'kWh' }, { code: 'air', name: 'Air', unit: 'Nm3' }],
      nodes: [{ code: 'tab', name: 'Board' }, { code: 'comp', name: 'Compressor' }, { code: 'res', name: 'Network' }],
      edges: [
        { code: 'tab>comp:elec', from_entity: 'tab', to_entity: 'comp', resource: 'elec' },
        { code: 'comp>res:air', from_entity: 'comp', to_entity: 'res', resource: 'air' },
        { code: 'x>y:zzz', from_entity: 'x', to_entity: 'y', resource: 'zzz' },
      ],
    } as unknown as Parameters<typeof flowChoices>[0]
    const choices = flowChoices(graph, 'comp>res:air')
    expect(choices.map((c) => c.code)).toEqual(['tab>comp:elec', 'x>y:zzz'])
    expect(choices[0]).toEqual({ code: 'tab>comp:elec', unit: 'kWh', label: 'Electricity : Board → Compressor' })
    expect(choices[1].label).toBe('zzz : x → y')
    expect(flowChoices(null, 'a')).toEqual([])
  })
})

// ----------------------------------------------------------------------------- relevés d'index
describe('relevés d’index', () => {
  const reading = (id: number, ts: string, index_value: number): SourceReading => ({ id, ts, index_value })
  const list = [
    reading(1, '2026-11-01T08:00:00Z', 1000), reading(2, '2026-11-08T08:00:00Z', 1500), reading(3, '2026-11-15T08:00:00Z', 20), reading(4, '2026-11-17T08:00:00Z', 90),
  ]
  it('tri du plus récent au plus ancien', () => {
    expect(sortReadings(list).map((r) => r.id)).toEqual([4, 3, 2, 1])
  })
  it('un index plus bas que le précédent = remise à zéro, repérée ; le premier relevé n’est jamais une remise à zéro', () => {
    expect([...resetReadingIds(list)]).toEqual([3])
    expect(resetReadingIds([reading(1, '2026-11-01T08:00:00Z', 5)]).size).toBe(0)
    expect(resetReadingIds([]).size).toBe(0)
  })
  it('index égal au précédent : pas une remise à zéro', () => {
    expect(resetReadingIds([reading(1, '2026-11-01T08:00:00Z', 5), reading(2, '2026-11-02T08:00:00Z', 5)]).size).toBe(0)
  })
  it('avertissement avant l’ajout : plus bas que le précédent, ou plus haut que le suivant', () => {
    const ts = (s: string) => Date.parse(s)
    expect(readingDrops(list, ts('2026-11-18T08:00:00Z'), 50)).toBe(true) // 50 < 90
    expect(readingDrops(list, ts('2026-11-18T08:00:00Z'), 95)).toBe(false)
    expect(readingDrops(list, ts('2026-11-04T08:00:00Z'), 1200)).toBe(false) // entre 1000 et 1500
    expect(readingDrops(list, ts('2026-11-04T08:00:00Z'), 1600)).toBe(true) // plus haut que le suivant (1500)
    expect(readingDrops(list, ts('2026-10-01T08:00:00Z'), 2000)).toBe(true) // avant le premier, mais plus haut que lui
    expect(readingDrops([], ts('2026-11-18T08:00:00Z'), 0)).toBe(false)
  })
  it('date et heure locales de l’usine <-> instant (heure d’été comprise)', () => {
    const tz = 'Europe/Brussels'
    expect(fromLocalInput('2026-11-18T14:30', tz)).toBe(Date.parse('2026-11-18T13:30:00Z'))
    expect(fromLocalInput('2026-07-01T14:30', tz)).toBe(Date.parse('2026-07-01T12:30:00Z'))
    expect(toLocalInput(Date.parse('2026-11-18T13:30:00Z'), tz)).toBe('2026-11-18T14:30')
    expect(toLocalInput(Date.parse('2026-07-01T12:30:00Z'), tz)).toBe('2026-07-01T14:30')
    expect(fromLocalInput('', tz)).toBeNull()
    expect(fromLocalInput('2026-13-01T10:00', tz)).toBeNull()
    expect(fromLocalInput('2026-02-30T10:00', tz)).toBeNull()
    expect(fromLocalInput('18/11/2026 14:30', tz)).toBeNull()
  })
  it('validation du formulaire de relevé : date lisible et pas dans le futur, index 0 ou plus', () => {
    const tz = 'Europe/Brussels'
    const now = Date.parse('2026-11-18T12:00:00Z')
    expect(readingProblems({ when: '2026-11-18T12:00', index: '1234,5' }, now, tz)).toEqual({})
    expect(readingProblems({ when: '', index: '5' }, now, tz)).toEqual({ when: 'when_invalid' })
    expect(readingProblems({ when: '2026-11-19T12:00', index: '5' }, now, tz)).toEqual({ when: 'when_future' })
    expect(readingProblems({ when: '2026-11-18T10:00', index: '-5' }, now, tz)).toEqual({ index: 'index_invalid' })
    expect(readingProblems({ when: '2026-11-18T10:00', index: '' }, now, tz)).toEqual({ index: 'index_invalid' })
    expect(readingProblems({ when: 'x', index: 'y' }, now, tz)).toEqual({ when: 'when_invalid', index: 'index_invalid' })
  })
  it('corps de POST : instant UTC sans millisecondes ; null si le formulaire est invalide', () => {
    expect(readingBody({ when: '2026-11-18T14:30', index: '1 234,5' }, 'Europe/Brussels')).toEqual({ ts: '2026-11-18T13:30:00Z', index_value: 1234.5 })
    expect(readingBody({ when: '', index: '5' }, 'Europe/Brussels')).toBeNull()
    expect(readingBody({ when: '2026-11-18T14:30', index: 'abc' }, 'Europe/Brussels')).toBeNull()
  })
})

// ----------------------------------------------------------------------------- comparaison des séries
describe('comparaison des séries', () => {
  const pt = (t: string, v: number | null) => ({ t, v, hours: v === null ? 0 : 1 })
  const cptAt0 = { ...pt('2026-11-17T00:00:00+01:00', 10), source: 'cpt' }
  const data: FlowSourcesSeriesResponse = {
    flow: { code: 'f', unit: 'Nm3' }, period: { from: '2026-11-17', to: '2026-11-18' }, granularity: 'hour',
    reference: [cptAt0, pt('2026-11-17T01:00:00+01:00', 12)],
    sources: [
      { code: 'cpt', points: [pt('2026-11-17T00:00:00+01:00', 10)] },
      { code: 'est', points: [pt('2026-11-17T00:00:00+01:00', 11), pt('2026-11-17T01:00:00+01:00', 13), pt('2026-11-17T02:00:00+01:00', 14)] },
      { code: 'vide', points: [pt('2026-11-17T00:00:00+01:00', null)] },
    ],
  }
  const names: Record<string, string> = { cpt: 'Capteur', est: 'Estimation' }
  it('union des instants dans l’ordre ; un instant manquant est un trou (null), jamais 0', () => {
    const c = buildComparison(data, (code) => names[code] ?? code, 'Directe')
    expect(c.times).toHaveLength(3)
    expect(c.series.map((s) => s.name)).toEqual(['Capteur', 'Estimation', 'Directe'])
    expect(c.series[0].values).toEqual([10, null, null])
    expect(c.series[1].values).toEqual([11, 13, 14])
    expect(c.series[2]).toMatchObject({ code: '', values: [null, 12, null], used: [false, true, false] })       // corrigée à la main
  })
  it('la source utilisée est marquée heure par heure, sans courbe de référence en double ; silence d’un capteur en pointillés qui touchent les traits pleins', () => {
    const at = (h: number) => `2026-11-17T0${h}:00:00+01:00`
    const c = buildComparison({
      ...data,
      reference: [0, 1, 2, 3].map((h) => ({ ...pt(at(h), 5), source: h < 3 ? 'cpt' : 'est' })),
      sources: [
        { code: 'cpt', points: [{ ...pt(at(0), 5), estimated: 0 }, { ...pt(at(1), 5), estimated: 1 }, { ...pt(at(2), 5), estimated: 0 }] },
        { code: 'est', points: [0, 1, 2, 3].map((h) => ({ ...pt(at(h), 7), estimated: 1 })) },
      ],
    }, (code) => code, 'Directe', (code) => code === 'cpt')
    expect(c.series.map((s) => s.code)).toEqual(['cpt', 'est'])
    expect(c.series[0]).toMatchObject({ used: [true, true, true, false], gap: [false, true, false, false] })
    expect(c.series[1]).toMatchObject({ used: [false, false, false, true], gap: [false, false, false, false] })   // une estimation n'est jamais « un silence »
    expect(comparisonStrokes(c.series[0])).toEqual([
      { bold: true, dashed: false, values: [5, null, 5, null] }, { bold: true, dashed: true, values: [5, 5, 5, null] },
    ])
    expect(comparisonStrokes(c.series[1]).map((x) => [x.bold, x.dashed])).toEqual([[false, false], [true, false]])
    expect(isLonePoint([null, 3, null], 1)).toBe(true)
    expect(isLonePoint([3, 3], 0)).toBe(false)
  })
  it('une source sans aucune valeur n’est pas dessinée', () => {
    const c = buildComparison(data, (code) => code, 'Référence')
    expect(c.series.some((s) => s.code === 'vide')).toBe(false)
  })
  it('instants fournis dans des fuseaux ou formats différents : alignés sur l’instant réel', () => {
    const c = buildComparison({ ...data, reference: [pt('2026-11-17T00:00:00+01:00', 1)], sources: [{ code: 'cpt', points: [pt('2026-11-16T23:00:00Z', 2)] }] }, (code) => code, 'R')
    expect(c.times).toHaveLength(1)
    expect(c.series[0].values).toEqual([2])
  })
})

// ----------------------------------------------------------------------------- divers
describe('divers', () => {
  it('jours de la plage : cocher / décocher, toujours trié et sans doublon', () => {
    expect(toggleDay([1, 3], 2)).toEqual([1, 2, 3])
    expect(toggleDay([1, 2, 3], 2)).toEqual([1, 3])
    expect(toggleDay([], 7)).toEqual([7])
  })
  it('les écritures de sources relisent graphe, séries, coûts, couverture et qualité, pas le reste', () => {
    for (const head of ['sources', 'flows', 'graph', 'series', 'entity-series', 'entity-flows', 'balance', 'bill', 'costs', 'coverage', 'quality']) expect(isAffectedKey([head, 'x']), head).toBe(true)
    for (const head of ['site', 'tree', 'resources', 'projects', 'editable', 'pricing']) expect(isAffectedKey([head]), head).toBe(false)
    expect(isAffectedKey([])).toBe(false)
    expect(isAffectedKey([42])).toBe(false)
  })
  it('FlowSourcesResponse de test bien formée (garde de typage)', () => {
    const r: FlowSourcesResponse = {
      flow: { code: 'f', name: 'F', resource: 'air', unit: 'Nm3', from_entity: 'a', to_entity: 'b' }, period: { from: '', to: '' }, current_reference: null,
      reference_shares: { sensor: 0, estimate: 0, manual: 0 }, sources: [], events: [],
    }
    expect(shareParts(r.reference_shares)).toEqual([])
  })
})

// ----------------------------------------------------------------------------- écart toléré et dérive (NOTES_H.md §11)
describe('écart toléré', () => {
  it('vide = valeur par défaut (null), 0 = pas de contrôle, 1 à 100 accepté, le reste est refusé', () => {
    expect(parseTolerance('')).toBeNull()
    expect(parseTolerance('   ')).toBeNull()
    expect(parseTolerance('0')).toBe(0)
    expect(parseTolerance('1')).toBe(1)
    expect(parseTolerance('12,5')).toBe(12.5)
    expect(parseTolerance('100')).toBe(100)
    for (const bad of ['0,5', '101', '-3', 'abc', '10 %']) expect(parseTolerance(bad), bad).toBeUndefined()
  })
  it('le formulaire signale un écart illisible, au bon champ, pour tous les types de source', () => {
    for (const kind of ['sensor', 'estimate', 'manual'] as const) {
      const f = { ...named(emptyForm(kind, 1)), quantityPerHour: '5', driftTolerance: '250' }
      expect(problemFor(validateForm(f, CTX), 'tolerance')?.code, kind).toBe('tolerance_invalid')
      expect(problemFor(validateForm({ ...f, driftTolerance: '' }, CTX), 'tolerance'), kind).toBeNull()
      expect(problemFor(validateForm({ ...f, driftTolerance: '0' }, CTX), 'tolerance'), kind).toBeNull()
    }
  })
  it('le corps envoie toujours drift_tolerance_pct : null (défaut) quand le champ est vide, pour pouvoir effacer une ancienne valeur', () => {
    const base = { ...named(emptyForm('estimate', 1)), method: 'fixed_rate' as const, quantityPerHour: '5' }
    expect(buildInput(base).drift_tolerance_pct).toBeNull()
    expect(buildInput({ ...base, driftTolerance: '20' }).drift_tolerance_pct).toBe(20)
    expect(buildInput({ ...base, driftTolerance: '0' }).drift_tolerance_pct).toBe(0)
  })
  it('la modification relit l’écart de la source (null = champ vide)', () => {
    expect(formFromSource(source({ code: 'a', drift_tolerance_pct: 25 })).driftTolerance).toBe('25')
    expect(formFromSource(source({ code: 'a', drift_tolerance_pct: 0 })).driftTolerance).toBe('0')
    expect(formFromSource(source({ code: 'a', drift_tolerance_pct: null })).driftTolerance).toBe('')
  })
  it('écart effectif : propre, par défaut ou désactivé', () => {
    expect(effectiveTolerance({ drift_tolerance_pct: null })).toEqual({ pct: DEFAULT_DRIFT_TOLERANCE, custom: false, off: false })
    expect(effectiveTolerance({ drift_tolerance_pct: 30 })).toEqual({ pct: 30, custom: true, off: false })
    expect(effectiveTolerance({ drift_tolerance_pct: 0 })).toEqual({ pct: 0, custom: true, off: true })
  })
})

describe('dérives en cours', () => {
  const ev = (over: Partial<SourceEvent> & { id: number }): SourceEvent => ({
    flow_code: 'f', flow_name: null, source_code: 'est', source_name: null, kind: 'drift', started_at: '2026-11-18T10:00:00+01:00', ended_at: null, hours: 3,
    fallback_to: null, against: 'cpt', gap_pct: -22.44, tolerance_pct: 15, ...over,
  })
  const sources = [source({ code: 'est', name: 'Puissance nominale', kind: 'estimate' }), source({ code: 'cpt', name: 'Débitmètre' })]
  it('seules les dérives sans fin sont retenues, les plus anciennes d’abord, avec les noms des deux sources', () => {
    const list = openDrifts([
      ev({ id: 2, started_at: '2026-11-18T12:00:00+01:00' }), ev({ id: 1 }), ev({ id: 3, ended_at: '2026-11-18T11:00:00+01:00' }),
      ev({ id: 4, kind: 'fallback', against: null, gap_pct: null, tolerance_pct: null, fallback_to: 'cpt' }),
    ], sources)
    expect(list.map((d) => d.id)).toEqual([1, 2])
    expect(list[0]).toMatchObject({ sourceName: 'Puissance nominale', againstName: 'Débitmètre', gapPct: -22.44, tolerancePct: 15 })
  })
  it('un serveur sans les nouveaux champs ne casse rien : écart et tolérance absents', () => {
    const old = ev({ id: 1 }) as Partial<SourceEvent>
    delete old.against; delete old.gap_pct; delete old.tolerance_pct
    expect(openDrifts([old as SourceEvent], sources)[0]).toMatchObject({ againstCode: null, gapPct: null, tolerancePct: null })
  })
  it('l’écart d’une phrase neutre n’a pas de signe', () => {
    expect(fmtGapAbs(-22.44)).toBe('22.4 %')
    expect(fmtGapAbs(3)).toBe('3 %')
    expect(fmtGapAbs(null)).toBeNull()
    expect(fmtGapAbs(undefined)).toBeNull()
  })
})

// ----------------------------------------------------------------------------- valeur estimée du jour (NOTES_O.md §13.1)
describe('valeur estimée du jour', () => {
  const dayForm = (over: Partial<SourceForm> = {}): SourceForm => ({ ...named(emptyForm('manual', 1)), entry: 'day', ...over })
  it('création : `entry: day` n’est envoyé que pour la saisie par jour ; l’index garde exactement le corps d’avant', () => {
    expect(buildInput(dayForm()).params).toEqual({ entry: 'day', distribute: 'flat' })
    expect(buildInput(named(emptyForm('manual', 1))).params).toEqual({ distribute: 'flat' })
    const withProfile = buildInput(dayForm({ distribute: 'profile', weekday: weightsToCells(profile24), weekend: weightsToCells(profile24) }))
    expect(withProfile.params).toMatchObject({ entry: 'day', distribute: 'profile' })
  })
  it('modification : le mode de saisie est relu depuis la source (absent = index)', () => {
    expect(formFromSource(source({ code: 'm', kind: 'manual', params: { entry: 'day', distribute: 'flat' } })).entry).toBe('day')
    expect(formFromSource(source({ code: 'm', kind: 'manual', params: { distribute: 'flat' } })).entry).toBe('index')
    expect(formFromSource(source({ code: 'm', kind: 'manual', params: {} })).entry).toBe('index')
    expect(buildInput(formFromSource(source({ code: 'm', kind: 'manual', params: { entry: 'day', distribute: 'flat' }, name: 'M' })), 'm').params).toEqual({ entry: 'day', distribute: 'flat' })
  })
  it('isDayEntry : seulement une source manuelle `entry: day`', () => {
    expect(isDayEntry(source({ code: 'a', kind: 'manual', params: { entry: 'day' } }))).toBe(true)
    expect(isDayEntry(source({ code: 'a', kind: 'manual', params: { entry: 'index' } }))).toBe(false)
    expect(isDayEntry(source({ code: 'a', kind: 'manual', params: {} }))).toBe(false)
    expect(isDayEntry(source({ code: 'a', kind: 'estimate', method: 'fixed_rate', params: { entry: 'day' } }))).toBe(false)
  })
  it('droit de saisie : data.correct (admin, gestionnaire) ; sans authentification tout est ouvert', () => {
    const ready = (permissions: string[]) => ({ kind: 'ready', user: { permissions } }) as unknown as Parameters<typeof canEditDays>[0]
    expect(canEditDays({ kind: 'off' })).toBe(true)
    expect(canEditDays(ready(['data.read', 'data.correct']))).toBe(true)
    expect(canEditDays(ready(['data.read', 'config.edit']))).toBe(false)
    expect(canEditDays({ kind: 'anonymous' })).toBe(false)
  })
  it('jours du plus récent au plus ancien', () => {
    expect(sortDays([{ day: '2026-11-02', quantity: 1 }, { day: '2026-11-10', quantity: 2 }, { day: '2026-10-30', quantity: 3 }]).map((d) => d.day))
      .toEqual(['2026-11-10', '2026-11-02', '2026-10-30'])
  })
  it('validation : jour lisible, pas futur (jour LOCAL de l’usine), quantité 0 ou plus', () => {
    const now = Date.parse('2026-11-18T23:30:00Z')                       // Bruxelles : déjà le 19 à 00 h 30
    expect(dayProblems({ day: '2026-11-19', quantity: '12,5' }, now, 'Europe/Brussels')).toEqual({})
    expect(dayProblems({ day: '2026-11-19', quantity: '12,5' }, now, 'America/New_York')).toEqual({ day: 'day_future' })   // New York : encore le 18
    expect(dayProblems({ day: '2026-11-20', quantity: '1' }, now, 'Europe/Brussels')).toEqual({ day: 'day_future' })
    expect(dayProblems({ day: '', quantity: '1' }, now, 'Europe/Brussels')).toEqual({ day: 'day_invalid' })
    expect(dayProblems({ day: '2026-02-30', quantity: '1' }, now, 'Europe/Brussels')).toEqual({ day: 'day_invalid' })
    expect(dayProblems({ day: '2026-11-10', quantity: '-1' }, now, 'Europe/Brussels')).toEqual({ quantity: 'quantity_invalid' })
    expect(dayProblems({ day: '2026-11-10', quantity: '' }, now, 'Europe/Brussels')).toEqual({ quantity: 'quantity_invalid' })
    expect(dayProblems({ day: '2026-11-10', quantity: '0' }, now, 'Europe/Brussels')).toEqual({})                 // zéro saisi = une vraie valeur
  })
  it('validation avec un fuseau éloigné ou à demi-heure', () => {
    const now = Date.parse('2026-06-10T13:00:00Z')                        // Auckland : 11 juin, 01 h ; Kolkata : 10 juin, 18 h 30 ; Katmandou : 10 juin, 18 h 45
    expect(dayProblems({ day: '2026-06-11', quantity: '1' }, now, 'Pacific/Auckland')).toEqual({})
    expect(dayProblems({ day: '2026-06-11', quantity: '1' }, now, 'Asia/Kolkata')).toEqual({ day: 'day_future' })
    expect(dayProblems({ day: '2026-06-10', quantity: '1' }, now, 'Asia/Kathmandu')).toEqual({})
  })
  it('corps de PUT : la quantité seule ; null si le formulaire est invalide', () => {
    expect(dayBody({ day: '2026-11-10', quantity: '1 234,5' })).toEqual({ quantity: 1234.5 })
    expect(dayBody({ day: '2026-11-10', quantity: '0' })).toEqual({ quantity: 0 })
    expect(dayBody({ day: '', quantity: '5' })).toBeNull()
    expect(dayBody({ day: '2026-11-10', quantity: 'abc' })).toBeNull()
  })
})

describe('« Jamais reçu » ne vaut que pour un capteur', () => {
  const src = (kind: FlowSource['kind'], method: FlowSource['method'] = null, relayed = true) => ({ state: 'never' as const, kind, method, relayed })
  it('une estimation ou des relevés manuels sans valeur disent « Aucune valeur » et pourquoi', () => {
    expect(stateLabelKey(src('sensor'))).toBe('sources.state.never')
    expect(stateLabelKey(src('estimate', 'flow_ratio'))).toBe('sources.state.never.value')
    expect(stateLabelKey(src('manual'))).toBe('sources.state.never.value')
    expect(stateHintKey(src('estimate', 'flow_ratio'))).toBe('sources.state.never.estimateDep.hint')
    expect(stateHintKey(src('estimate', 'nominal_power'))).toBe('sources.state.never.estimateDep.hint')
    expect(stateHintKey(src('estimate', 'fixed_rate'))).toBe('sources.state.never.estimate.hint')
    expect(stateHintKey(src('manual'))).toBe('sources.state.never.manual.hint')
  })
  it('le capteur garde ses textes (relais ou non) et les autres états ne changent pas', () => {
    expect(stateHintKey(src('sensor'))).toBe('sources.state.never.hint')
    expect(stateHintKey(src('sensor', null, false))).toBe('sources.state.never.noRelay.hint')
    expect(stateLabelKey({ state: 'silent', kind: 'estimate' })).toBe('sources.state.silent')
  })
})
