import { afterEach, describe, expect, it } from 'vitest'
import { apiUrl, getCurrentProject, setCurrentProject } from '../../api/client'
import type { Project } from '../../api/types'
import { KEY, loadScoped, parseStored, saveScoped, type KeyValue } from '../../state/storage'
import { codeToStore, createBody, isCurrent, isKnownProject } from './model'

const main: Project = { code: 'usine_demo', name: 'Demo', is_default: true }
const nord: Project = { code: 'usine_nord', name: 'Nord', is_default: false }

describe('apiUrl : projet', () => {
  afterEach(() => setCurrentProject(null))

  it('projet par défaut : aucun paramètre', () => {
    expect(getCurrentProject()).toBeNull()
    expect(apiUrl('/site')).toMatch(/\/api\/v1\/site$/)
    expect(apiUrl('/graph', { at: 'x' })).not.toContain('project=')
  })
  it('un autre projet : ?project= sur les routes de données, y compris les exports', () => {
    setCurrentProject('usine_nord')
    expect(apiUrl('/site')).toMatch(/\/site\?project=usine_nord$/)
    expect(apiUrl('/series', { from: '2026-10-01' })).toContain('project=usine_nord')
    expect(apiUrl('/series', { from: '2026-10-01' })).toContain('from=2026-10-01')
    expect(apiUrl('/costs/bill')).toContain('project=usine_nord')
    expect(apiUrl('/config/editable')).toContain('project=usine_nord')
    expect(apiUrl('/order')).toContain('project=usine_nord')
  })
  it('comptes, santé et liste des projets sont communs : jamais de paramètre', () => {
    setCurrentProject('usine_nord')
    for (const path of ['/health', '/auth/me', '/auth/login', '/projects', '/admin/users', '/admin/users/3/approve', '/admin/roles']) {
      expect(apiUrl(path), path).not.toContain('project=')
    }
  })
})

describe('corps de création d\'un projet', () => {
  it('vide : le nom seul, rogné', () => {
    expect(createBody('  Usine Sud ', '', true, true)).toEqual({ name: 'Usine Sud' })
  })
  it('avec un projet source : ce qui est coché', () => {
    expect(createBody('Sud', 'usine_demo', true, false)).toEqual({ name: 'Sud', copy_from: 'usine_demo', copy_resources: true, copy_machines: false })
    expect(createBody('Sud', 'usine_demo', true, true)).toEqual({ name: 'Sud', copy_from: 'usine_demo', copy_resources: true, copy_machines: true })
  })
  it('un projet source sans aucune case cochée = projet vide', () => {
    expect(createBody('Sud', 'usine_demo', false, false)).toEqual({ name: 'Sud' })
  })
  it('fuseau et devise : envoyés quand ils sont donnés (devise en majuscules), absents sinon', () => {
    expect(createBody('Sud', '', true, true, { timezone: ' Europe/Rome ', currency: 'chf' })).toEqual({ name: 'Sud', timezone: 'Europe/Rome', currency: 'CHF' })
    expect(createBody('Sud', 'usine_demo', true, false, { timezone: 'UTC', currency: 'EUR' }))
      .toEqual({ name: 'Sud', timezone: 'UTC', currency: 'EUR', copy_from: 'usine_demo', copy_resources: true, copy_machines: false })
    expect(createBody('Sud', '', true, true, { timezone: '', currency: ' ' })).toEqual({ name: 'Sud' })
  })
})

describe('projet affiché', () => {
  it('isCurrent : « aucun » désigne le projet par défaut', () => {
    expect(isCurrent(null, main)).toBe(true)
    expect(isCurrent(null, nord)).toBe(false)
    expect(isCurrent('usine_nord', nord)).toBe(true)
    expect(isCurrent('usine_nord', main)).toBe(false)
  })
  it('le projet par défaut se mémorise comme « aucun »', () => {
    expect(codeToStore(main)).toBeNull()
    expect(codeToStore(nord)).toBe('usine_nord')
  })
  it('un projet mémorisé qui a disparu est abandonné', () => {
    expect(isKnownProject(null, [main])).toBe(true)
    expect(isKnownProject('usine_nord', [main, nord])).toBe(true)
    expect(isKnownProject('supprime', [main, nord])).toBe(false)
  })
})

describe('filtres mémorisés par projet', () => {
  const memory = (): KeyValue & { data: Map<string, string> } => {
    const data = new Map<string, string>()
    return { data, getItem: (k) => data.get(k) ?? null, setItem: (k, v) => { data.set(k, v) } }
  }

  it('projet par défaut : comme avant les projets (une seule clé)', () => {
    const kv = memory()
    saveScoped(kv, null, { ...parseStored(null, null), hiddenEntities: ['chaudiere'], animate: false })
    expect([...kv.data.keys()]).toEqual([KEY])
    expect(loadScoped(kv, null).hiddenEntities).toEqual(['chaudiere'])
  })
  it('un autre projet a ses propres éléments masqués, le projet par défaut garde les siens', () => {
    const kv = memory()
    saveScoped(kv, null, { ...parseStored(null, null), hiddenEntities: ['chaudiere'], hiddenResources: ['air'] })
    saveScoped(kv, 'usine_nord', { ...parseStored(null, null), hiddenEntities: ['four'], hiddenResources: [] })
    expect(loadScoped(kv, 'usine_nord').hiddenEntities).toEqual(['four'])
    expect(loadScoped(kv, 'usine_nord').hiddenResources).toEqual([])
    expect(loadScoped(kv, null).hiddenEntities).toEqual(['chaudiere'])
    expect(loadScoped(kv, null).hiddenResources).toEqual(['air'])
  })
  it('un projet neuf n\'hérite pas des éléments masqués d\'un autre, mais partage les préférences d\'affichage', () => {
    const kv = memory()
    saveScoped(kv, null, { ...parseStored(null, null), hiddenEntities: ['chaudiere'], animate: false, euro: true })
    const fresh = loadScoped(kv, 'usine_sud')
    expect(fresh.hiddenEntities).toEqual([])
    expect(fresh.animate).toBe(false)
    expect(fresh.euro).toBe(true)
  })
  it('une préférence changée dans un autre projet vaut aussi pour le projet par défaut', () => {
    const kv = memory()
    saveScoped(kv, null, { ...parseStored(null, null), hiddenEntities: ['chaudiere'] })
    saveScoped(kv, 'usine_nord', { ...loadScoped(kv, 'usine_nord'), animate: false })
    expect(loadScoped(kv, null).animate).toBe(false)
    expect(loadScoped(kv, null).hiddenEntities).toEqual(['chaudiere'])
  })
})
