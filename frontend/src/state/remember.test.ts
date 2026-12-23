import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { setCurrentProject } from '../api/client'
import { forgetViews, readView, writeView } from './remember'
import { parseRoute } from './route'
import { detailOf, placeOf, tabHref } from './screenMemory'

/** sessionStorage minimal : ses clés sont énumérables, comme dans un navigateur. */
beforeEach(() => {
  const store: Record<string, unknown> = {}
  const hidden = (value: unknown) => ({ value, enumerable: false })
  Object.defineProperties(store, {
    getItem: hidden((k: string) => (k in store ? store[k] : null)),
    setItem: hidden((k: string, v: string) => { store[k] = v }),
    removeItem: hidden((k: string) => { delete store[k] }),
  })
  vi.stubGlobal('sessionStorage', store)
})
afterEach(() => { vi.unstubAllGlobals(); setCurrentProject(null) })

describe('réglages d’écran mémorisés', () => {
  it('rend ce qui a été écrit, et la valeur par défaut des champs que l’ancien réglage ne connaissait pas', () => {
    writeView('flux.filters', { text: 'mazout' })
    expect(readView('flux.filters', { text: '', resource: '' })).toEqual({ text: 'mazout', resource: '' })
    expect(readView('inconnu', 3)).toBe(3)
  })
  it('une valeur illisible ne bloque pas l’écran', () => {
    sessionStorage.setItem('flowmon.view::x', '{abc')
    expect(readView('x', 'défaut')).toBe('défaut')
  })
  it('chaque projet a ses réglages ; la déconnexion les oublie tous, et eux seuls', () => {
    writeView('q', 'a')
    setCurrentProject('autre')
    expect(readView('q', '')).toBe('')
    writeView('q', 'b')
    sessionStorage.setItem('ailleurs', '1')
    forgetViews()
    expect(readView('q', '')).toBe('')
    setCurrentProject(null)
    expect(readView('q', '')).toBe('')
    expect(sessionStorage.getItem('ailleurs')).toBe('1')
  })
})

describe('retour sur un écran', () => {
  it('garde la fiche et l’étape, pas les réglages ni l’assistant de création', () => {
    expect(placeOf(parseRoute('#/flux?flow=a%3Eb&step=valeur'))).toBe('#/flux?flow=a%3Eb&step=valeur')
    expect(placeOf(parseRoute('#/flux?new=1'))).toBe('#/flux')
    expect(placeOf(parseRoute('#/consommations?resource=elec'))).toBe('#/consommations')
    expect(placeOf(parseRoute('#/alerts?status=open'))).toBe('#/alerts')
    expect(placeOf(parseRoute('#/admin?section=data&flow=x'))).toBe('#/admin?section=data')
  })
  it('l’onglet ramène où l’on était ; déjà sur l’écran, il ramène à son début', () => {
    writeView('place.flux', '#/flux?flow=x')
    expect(tabHref('flux', 'usine')).toBe('#/flux?flow=x')
    expect(tabHref('flux', 'flux')).toBe('#/flux')
    expect(tabHref('docs', 'usine')).toBe('#/docs')
  })
  it('changer d’étape n’est pas changer de fiche', () => {
    expect(detailOf(parseRoute('#/flux?flow=x&step=valeur'))).toBe(detailOf(parseRoute('#/flux?flow=x')))
    expect(detailOf(parseRoute('#/flux?flow=x'))).not.toBe(detailOf(parseRoute('#/flux')))
  })
})
