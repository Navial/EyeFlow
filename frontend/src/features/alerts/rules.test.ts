import { describe, expect, it } from 'vitest'
import type { AlertRuleInfo } from '../../api/alertTypes'
import { setCurrentLang } from '../../i18n'
import { PARAM_KEYS, buildRuleBody, draftFromRule, isAtDefaults, isRuleDirty, paramHint, paramLabel, paramProblem, resetParams, ruleProblems, ruleSummary, sortRules } from './rules'

const rule = (over: Partial<AlertRuleInfo> = {}): AlertRuleInfo => ({
  rule: 'off_hours_consumption', enabled: true, severity: 'warning', params: { ratio: 0.5, min_hours: 3 }, defaults: { ratio: 0.35, min_hours: 2 },
  param_schema: [{ key: 'ratio', type: 'float', min: 0.05, max: 1 }, { key: 'min_hours', type: 'int', min: 1, max: 24, unit: 'h' }], ...over,
})

describe('brouillon d’une règle', () => {
  it('reprend les valeurs actuelles, à défaut les valeurs par défaut', () => {
    expect(draftFromRule(rule())).toEqual({ enabled: true, severity: 'warning', params: { ratio: '0.5', min_hours: '3' } })
    expect(draftFromRule(rule({ params: {} })).params).toEqual({ ratio: '0.35', min_hours: '2' })
    expect(draftFromRule(rule({ params: {}, defaults: {} })).params).toEqual({ ratio: '', min_hours: '' })     // jamais 0 inventé
  })
  it('valeurs par défaut : les réglages reviennent, l’activation et la gravité restent', () => {
    const d = { ...draftFromRule(rule()), enabled: false, severity: 'critical' as const }
    const back = resetParams(rule(), d)
    expect(back).toEqual({ enabled: false, severity: 'critical', params: { ratio: '0.35', min_hours: '2' } })
    expect(isAtDefaults(rule(), back)).toBe(true)
    expect(isAtDefaults(rule(), draftFromRule(rule()))).toBe(false)
  })
  it('modifié ou non : « 0,5 » et « 0.5 » sont la même valeur', () => {
    const r = rule()
    expect(isRuleDirty(r, draftFromRule(r))).toBe(false)
    expect(isRuleDirty(r, { ...draftFromRule(r), params: { ratio: '0,5', min_hours: '3' } })).toBe(false)
    expect(isRuleDirty(r, { ...draftFromRule(r), params: { ratio: '0.6', min_hours: '3' } })).toBe(true)
    expect(isRuleDirty(r, { ...draftFromRule(r), enabled: false })).toBe(true)
    expect(isRuleDirty(r, { ...draftFromRule(r), severity: 'info' })).toBe(true)
  })
})

describe('validation d’après param_schema', () => {
  const int = { key: 'hours', type: 'int', min: 1, max: 48, unit: 'h' }
  it('vide, pas un nombre, pas entier, trop petit, trop grand', () => {
    expect(paramProblem(int, '')).toBe('required')
    expect(paramProblem(int, '   ')).toBe('required')
    expect(paramProblem(int, 'abc')).toBe('number')
    expect(paramProblem(int, '3,5')).toBe('integer')
    expect(paramProblem(int, '0')).toBe('min')
    expect(paramProblem(int, '49')).toBe('max')
    expect(paramProblem(int, '1')).toBeNull()                          // bornes incluses
    expect(paramProblem(int, '48')).toBeNull()
    expect(paramProblem({ key: 'k', type: 'float', min: 1 }, '4,5')).toBeNull()
    expect(paramProblem({ key: 'k', type: 'float' }, '-3')).toBeNull()   // sans borne : tout nombre
  })
  it('problèmes par réglage', () => {
    const r = rule()
    expect(ruleProblems(r, draftFromRule(r))).toEqual({})
    expect(ruleProblems(r, { ...draftFromRule(r), params: { ratio: '2', min_hours: '' } })).toEqual({ ratio: 'max', min_hours: 'required' })
  })
})

describe('corps de PUT /alerts/rules/{rule}', () => {
  it('activation, gravité et tous les réglages en nombres', () => {
    const r = rule()
    expect(buildRuleBody(r, { enabled: false, severity: 'critical', params: { ratio: '0,4', min_hours: '5' } })).toEqual({ enabled: false, severity: 'critical', params: { ratio: 0.4, min_hours: 5 } })
  })
  it('un réglage inconnu de l’interface garde sa valeur ; une saisie illisible ne remplace rien', () => {
    const r = rule({ params: { ratio: 0.5, min_hours: 3, clear_hours: 6 } })
    expect(buildRuleBody(r, { enabled: true, severity: 'warning', params: { ratio: 'x', min_hours: '4' } }).params).toEqual({ ratio: 0.5, min_hours: 4, clear_hours: 6 })
  })
})

describe('libellés et ordre', () => {
  it('réglages connus traduits, inconnus lisibles', () => {
    setCurrentLang('en')
    expect(paramLabel('min_hours')).toBe('Consecutive hours required')
    expect(paramLabel('k')).toContain('Sensitivity')
    expect(paramLabel('new_setting')).toBe('new setting')
    expect(paramHint('ratio')).toContain('0.35')
    expect(paramHint('hours')).toBeNull()
    expect(Object.keys(PARAM_KEYS)).toContain('low_pct')
    setCurrentLang('fr')
    expect(paramLabel('min_hours')).toBe('Heures consécutives requises')
    setCurrentLang('en')
  })
  it('règles du lot 1 dans l’ordre du contrat, puis les autres par code', () => {
    const list = ['zeta', 'stock_low', 'no_data', 'alpha'].map((c) => ({ rule: c }))
    expect(sortRules(list, ['no_data', 'off_hours_consumption', 'stock_low']).map((r) => r.rule)).toEqual(['no_data', 'stock_low', 'alpha', 'zeta'])
  })
})

describe('ruleSummary : la ligne repliée d\'une règle', () => {
  it('donne le premier réglage avec son unité, la valeur par défaut à défaut de valeur', () => {
    const r = { params: { hours: 3 }, defaults: { hours: 2, k: 4 }, param_schema: [{ key: 'hours', type: 'int', unit: 'h' }, { key: 'k', type: 'float' }] } as never
    expect(ruleSummary(r)).toMatch(/3 h$/)
    expect(ruleSummary({ params: {}, defaults: { hours: 2 }, param_schema: [{ key: 'hours', type: 'int', unit: 'h' }] } as never)).toMatch(/2 h$/)
  })
  it('une règle sans réglage n\'a pas de résumé ; un réglage sans valeur donne « — », jamais 0', () => {
    expect(ruleSummary({ params: {}, defaults: {}, param_schema: [] } as never)).toBeNull()
    expect(ruleSummary({ params: {}, defaults: {}, param_schema: [{ key: 'hours', type: 'int', unit: 'h' }] } as never)).toContain('—')
  })
})
