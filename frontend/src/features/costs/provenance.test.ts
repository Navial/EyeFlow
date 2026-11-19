import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, describe, expect, it } from 'vitest'
import type { CostBillRow, CostEntityRow, CoverageResponse } from '../../api/types'
import { setCurrentLang } from '../../i18n'
import { CoverageBand, CoverageChip } from './CoverageBand'
import { billShare, coverageView, machineCosts, netEstimatedShare, stackByResource, totalsByResource } from './model'

afterEach(() => setCurrentLang('en'))

const looks = new Map([['elec', { name: 'Electricity', color: '#f90' }], ['mazout', { name: 'Fuel oil', color: '#a50' }]])
const bill: CostBillRow[] = [
  { t: '2026-10-26', resource: 'elec', quantity: 100, cost: 30, uncosted_hours: 0, estimated_share: 0.5 },
  { t: '2026-10-27', resource: 'elec', quantity: 100, cost: 10, uncosted_hours: 0, estimated_share: 0 },
  { t: '2026-10-26', resource: 'mazout', quantity: 50, cost: 70, uncosted_hours: 0, estimated_share: 1 },
  { t: '2026-10-27', resource: 'mazout', quantity: 10, cost: 20, uncosted_hours: 0 },
]

describe('part estimée de la facture', () => {
  it('par ressource : pondérée par le MONTANT des périodes (pas une moyenne simple)', () => {
    const t = totalsByResource(bill)
    // élec : (30 x 0,5 + 10 x 0) / 40 = 37,5 % ; mazout : (70 x 1 + 20 x 0) / 90
    expect(t.find((r) => r.resource === 'elec')!.estimatedShare).toBeCloseTo(0.375)
    expect(t.find((r) => r.resource === 'mazout')!.estimatedShare).toBeCloseTo(70 / 90)
  })
  it('sans champ de provenance : 0 partout (rien ne change)', () => {
    const plain: CostBillRow[] = bill.map(({ estimated_share: _ignored, ...r }) => r)
    expect(totalsByResource(plain).every((r) => r.estimatedShare === 0)).toBe(true)
    expect(billShare(plain)).toBe(0)
  })
  it('une ressource sans montant (sans tarif) : pondérée par la quantité', () => {
    const rows: CostBillRow[] = [
      { t: 'a', resource: 'vapeur', quantity: 10, cost: null, uncosted_hours: 1, estimated_share: 1 },
      { t: 'b', resource: 'vapeur', quantity: 30, cost: null, uncosted_hours: 1, estimated_share: 0 },
    ]
    expect(totalsByResource(rows)[0].estimatedShare).toBeCloseTo(0.25)
  })
  it('total : la part de l\'API (`meta.estimated_share`) l\'emporte, sinon calcul sur les lignes', () => {
    expect(netEstimatedShare({ estimated_share: 0.18 }, bill)).toBeCloseTo(0.18)
    expect(netEstimatedShare({}, bill)).toBeCloseTo((15 + 70) / 130)
    expect(netEstimatedShare(undefined, [])).toBe(0)
  })
  it('barres empilées : une part par barre, même rang que les valeurs ; le modèle garde ses autres champs', () => {
    const m = stackByResource(bill, looks)
    const elec = m.series.find((x) => x.code === 'elec')!
    expect(elec.values).toEqual([30, 10])
    expect(elec.shares).toEqual([0.5, 0])
    expect(m.series.find((x) => x.code === 'mazout')!.shares).toEqual([1, 0])
    expect(stackByResource([], looks)).toEqual({ times: [], series: [], net: 0 })
  })
})

describe('part estimée par équipement', () => {
  const rows: CostEntityRow[] = [
    { entity: 'a', entity_name: 'A', resource: 'elec', quantity: 1, cost: 30, estimated_share: 1 },
    { entity: 'a', entity_name: 'A', resource: 'mazout', quantity: 1, cost: 10, estimated_share: 0 },
    { entity: 'b', entity_name: 'B', resource: 'elec', quantity: 1, cost: 50 },
  ]
  const m = machineCosts(rows)
  it('pondérée par le coût de chaque ressource ; absente = 0', () => {
    expect(m.map((x) => x.entity)).toEqual(['b', 'a'])
    expect(m[0].estimatedShare).toBe(0)
    expect(m[1].estimatedShare).toBeCloseTo(0.75)
    expect(m[1].byResource.map((r) => [r.resource, r.estimatedShare])).toEqual([['elec', 1], ['mazout', 0]])
  })
})

const coverage = (over: Partial<CoverageResponse> = {}): CoverageResponse => ({
  period: { from: '2026-11-01', to: '2026-11-18' }, measured_share: 0.82, estimated_share: 0.18,
  by_resource: [
    { resource: 'elec', name: 'Electricity', measured_share: 1, estimated_share: 0 },
    { resource: 'vapeur', name: 'Steam', measured_share: 0.6, estimated_share: 0.4 },
    { resource: 'air', name: 'Air', measured_share: 0.9, estimated_share: 0.1 },
  ],
  ...over,
})

describe('bandeau de couverture : ce qui s\'affiche', () => {
  it('pas de réponse, réponse illisible ou tout mesuré : rien à montrer', () => {
    expect(coverageView(undefined)).toBeNull()
    expect(coverageView(null)).toBeNull()
    expect(coverageView({} as CoverageResponse)).toBeNull()
    expect(coverageView(coverage({ measured_share: 1, estimated_share: 0 }))).toBeNull()
  })
  it('parts et détail : seules les ressources en partie estimées, la plus estimée d\'abord', () => {
    const v = coverageView(coverage())!
    expect(v.estimated).toBeCloseTo(0.18)
    expect(v.measured).toBeCloseTo(0.82)
    expect(v.resources.map((r) => r.resource)).toEqual(['vapeur', 'air'])
  })
  it('sans liste par ressource (champ absent) : pas de détail', () => {
    expect(coverageView(coverage({ by_resource: undefined as never }))!.resources).toEqual([])
  })
})

/** Rendu serveur avec une réponse déjà en cache (aucune requête n'est lancée). */
function render(node: (p: { from: string; to: string }) => ReturnType<typeof createElement>, data?: CoverageResponse): string {
  const qc = new QueryClient()
  const period = { from: '2026-11-01', to: '2026-11-18' }
  if (data) qc.setQueryData(['coverage', period.from, period.to], data)
  return renderToStaticMarkup(createElement(QueryClientProvider, { client: qc }, node(period)))
}

describe('bandeau de couverture : rendu', () => {
  it('« 82 % mesuré · 18 % estimé » avec le détail par ressource', () => {
    setCurrentLang('en')
    const html = render((p) => createElement(CoverageBand, { period: p }), coverage())
    expect(html).toContain('Measured coverage')
    expect(html).toContain('82% measured · 18% estimated')
    expect(html).toContain('<details')
    expect(html).toContain('Steam')
    expect(html).toContain('60% measured · 40% estimated')
    expect(html).not.toContain('Electricity') // 100 % mesurée : pas listée
  })
  it('les noms de ressources viennent de la fonction fournie (langue courante)', () => {
    setCurrentLang('fr')
    const html = render((p) => createElement(CoverageBand, { period: p, resourceName: (c: string, f: string) => (c === 'vapeur' ? 'Vapeur' : f) }), coverage())
    expect(html).toContain('Vapeur')
    expect(html).toContain('Couverture mesurée')
  })
  it('route absente ou erreur (pas de données) : rien ne s\'affiche, jamais d\'erreur', () => {
    expect(render((p) => createElement(CoverageBand, { period: p }))).toBe('')
    expect(render((p) => createElement(CoverageChip, { period: p }))).toBe('')
  })
  it('tout mesuré : rien ne s\'affiche (aucun changement visuel)', () => {
    expect(render((p) => createElement(CoverageBand, { period: p }), coverage({ measured_share: 1, estimated_share: 0 }))).toBe('')
  })
  it('sans période : rien', () => {
    const qc = new QueryClient()
    expect(renderToStaticMarkup(createElement(QueryClientProvider, { client: qc }, createElement(CoverageBand, { period: null })))).toBe('')
  })
  it('version compacte de la bande de la vue Usine : texte complet, et texte court pour le téléphone', () => {
    setCurrentLang('en')
    const html = render((p) => createElement(CoverageChip, { period: p }), coverage())
    expect(html).toContain('82% measured · 18% estimated')
    expect(html).toContain('cost-short')
    expect(html).toContain('18% estimated</b>')
  })
})
