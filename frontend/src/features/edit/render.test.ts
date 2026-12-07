/**
 * Rendu côté serveur (sans navigateur) du formulaire d'une zone, avec le contenu modifiable semé dans le cache :
 * UN seul champ « Nom » (plus de champ par langue), prérempli avec le nom français d'un élément traduit.
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { EditableModel } from '../../api/types'
import { setCurrentLang } from '../../i18n/core'

vi.mock('../../auth/AuthContext', () => ({ useAuth: () => ({ state: { kind: 'off' }, user: null }), useCan: () => true }))

import { EditDialog } from './EditDialog'

const MODEL: EditableModel = {
  enabled: true, file: 'usine.yaml',
  resources: [],
  zones: [
    { code: 'atelier', name: { en: 'Workshop', fr: 'Atelier', it: 'Officina' } },
    { code: 'stock', name: 'Stockage' },
  ],
  entities: [], flows: [],
}

const html = (code: string | null): string => {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  qc.setQueryData(['editable'], MODEL)
  const el = createElement(EditDialog, { target: { type: 'zone', code }, onClose: () => {}, onSaved: () => {} })
  return renderToStaticMarkup(createElement(QueryClientProvider, { client: qc }, el)).replace(/[  ]/g, ' ')
}

beforeEach(() => setCurrentLang('fr'))
afterEach(() => setCurrentLang('en'))

describe('formulaire d’édition : un seul nom', () => {
  it('élément traduit : un seul champ, prérempli avec le nom français', () => {
    const out = html('atelier')
    expect(out).not.toContain('name-lang')
    expect(out).not.toContain('value="Workshop"')
    expect(out.match(/value="Atelier"/g)).toHaveLength(1)
    expect(out).toContain('Un seul nom, identique dans toutes les langues')
    expect(out).not.toContain('déjà pris')
  })
  it('nom simple : prérempli tel quel ; nouvel élément : champ vide', () => {
    expect(html('stock')).toContain('value="Stockage"')
    expect(html(null)).toContain('Nouvelle zone')
  })
})
