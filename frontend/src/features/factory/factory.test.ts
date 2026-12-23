import { describe, expect, it } from 'vitest'
import graph from './__fixtures__/graph.json'
import type { GraphResponse } from '../../api/types'
import { pointNear, polylineMid, routeShape } from './geometry'
import { computeLayout } from './layout'
import { SCHEMA_SIZE, aggregateEdges, buildStructure, chipsByNode, groupNodeId, nodeIdFor, hourBill, nodeMoney, schemaLabel, stripPrice, widthScale } from './model'

const g = graph as unknown as GraphResponse
const structure = buildStructure(g.nodes, g.zones)
const none = new Set<string>()

describe('structure', () => {
  it('une zone = un groupe : les zones frontière « Extérieur » sont des zones comme les autres, à côté de l\'usine', () => {
    expect([...structure.groups.keys()].sort()).toEqual(
      ['energie', 'exterieur_in', 'exterieur_out', 'production', 'usine', 'utilites'])
    expect(structure.groups.get('usine')!.children.sort()).toEqual(['energie', 'production', 'utilites'])
    expect(structure.groups.get('exterieur_in')!.entities).toContain('reseau_elec')
    expect(structure.groups.get('exterieur_out')!.entities).toContain('egout')
    expect(structure.roots.sort()).toEqual(['exterieur_in', 'exterieur_out', 'usine'])
  })
  it('toutes les entités sont dans un groupe', () => {
    expect(structure.groups.get('usine')!.all.length + structure.groups.get('exterieur_in')!.all.length +
      structure.groups.get('exterieur_out')!.all.length).toBe(g.nodes.length)
  })
})

describe('agrégation', () => {
  it('sans repli : un flux = un lien', () => {
    expect(aggregateEdges(g.edges, structure, none)).toHaveLength(g.edges.length)
  })
  it('zone repliée : flux internes supprimés, flux externes réunis', () => {
    const collapsed = new Set(['production'])
    const agg = aggregateEdges(g.edges, structure, collapsed)
    expect(agg.every((e) => e.source !== e.target)).toBe(true)
    expect(nodeIdFor(structure, 'formeuse', collapsed)).toBe(groupNodeId('production'))
    expect(agg.find((e) => e.source === 'e:silo_pse')).toBeUndefined()
    const elec = agg.find((e) => e.target === 'g:production' && e.resource === 'elec')!
    expect(elec.count).toBe(2) // tableau>formeuse + tableau>premousseur
    const sum = g.edges.filter((e) => e.resource === 'elec' && ['formeuse', 'premousseur'].includes(e.to_entity) && e.from_entity === 'tableau_elec')
      .reduce((a, e) => a + (e.quantity ?? 0), 0)
    expect(elec.quantity).toBeCloseTo(sum)
  })
  it('le filtre est appliqué avant la somme', () => {
    const only = aggregateEdges(g.edges, structure, new Set(['production']), (e) => e.to_entity !== 'premousseur')
    const elec = only.find((e) => e.target === 'g:production' && e.resource === 'elec')!
    expect(elec.count).toBe(1)
  })
  it("l'épaisseur est relative à la ressource", () => {
    const agg = aggregateEdges(g.edges, structure, none)
    const w = widthScale(agg)
    const vap = agg.filter((e) => e.resource === 'vapeur').sort((a, b) => (b.quantity ?? 0) - (a.quantity ?? 0))
    expect(w(vap[0])).toBeCloseTo(12)
    expect(w(vap[1])).toBeLessThan(12)
  })
})

describe('géométrie', () => {
  it('arrondit les coins et termine par une pointe orientée vers la cible', () => {
    const shape = routeShape([{ x: 0, y: 0 }, { x: 100, y: 0 }, { x: 100, y: 100 }], 10, 10, 6)!
    expect(shape.d).toContain('Q100,0')
    expect(shape.arrow.startsWith('100,100 ')).toBe(true)
    expect(shape.d.endsWith('L100,90')).toBe(true)
  })
  it('rejette un tracé réduit à un point et cherche le milieu en longueur', () => {
    expect(routeShape([{ x: 5, y: 5 }])).toBeNull()
    expect(polylineMid([{ x: 0, y: 0 }, { x: 100, y: 0 }, { x: 100, y: 100 }])).toEqual({ x: 100, y: 0 })
  })
})

describe('placement ELK', () => {
  it('place tous les nœuds sans chevauchement et dans leur zone', async () => {
    const edges = aggregateEdges(g.edges, structure, none)
    const chips = chipsByNode(edges)
    const res = await computeLayout(structure, none, edges, chips)
    const entities = res.nodes.filter((n) => n.kind === 'entity')
    expect(entities).toHaveLength(g.nodes.length)
    const rects = entities.map((n) => res.rects.get(n.id)!)
    for (let i = 0; i < rects.length; i++) {
      for (let j = i + 1; j < rects.length; j++) {
        const a = rects[i], b = rects[j]
        const overlap = a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h
        expect(overlap, `${entities[i].id} / ${entities[j].id}`).toBe(false)
      }
    }
    for (const n of res.nodes.filter((x) => x.parent)) {
      const r = res.rects.get(n.id)!, p = res.rects.get(n.parent!)!
      expect(r.x).toBeGreaterThanOrEqual(p.x)
      expect(r.x + r.w).toBeLessThanOrEqual(p.x + p.w + 0.5)
    }
    // chaque lien a un tracé qui part et arrive sur les bords des bons nœuds
    for (const e of edges) {
      const r = res.routes.get(e.id)
      expect(r, e.id).toBeDefined()
      const a = res.rects.get(e.source)!, b = res.rects.get(e.target)!
      const near = (p: { x: number; y: number }, q: { x: number; y: number; w: number; h: number }) =>
        p.x >= q.x - 2 && p.x <= q.x + q.w + 2 && p.y >= q.y - 2 && p.y <= q.y + q.h + 2
      expect(near(r![0], a), `départ ${e.id}`).toBe(true)
      expect(near(r![r!.length - 1], b), `arrivée ${e.id}`).toBe(true)
    }
    // sens général : la source est à gauche de la machine qui la consomme
    expect(res.rects.get('e:reseau_elec')!.x).toBeLessThan(res.rects.get('e:tableau_elec')!.x)
    expect(res.rects.get('e:formeuse')!.x).toBeLessThan(res.rects.get('e:expedition')!.x)
  })
  it('replie une zone en un seul nœud', async () => {
    const collapsed = new Set(['utilites'])
    const edges = aggregateEdges(g.edges, structure, collapsed)
    const res = await computeLayout(structure, collapsed, edges, chipsByNode(edges))
    expect(res.nodes.find((n) => n.id === 'g:utilites')!.kind).toBe('collapsed')
    expect(res.nodes.find((n) => n.id === 'e:chaudiere')).toBeUndefined()
  })
})

describe('euros', () => {
  const valued = new Set(g.resources.filter((r) => r.valuation === 'tariff').map((r) => r.code))
  it("les ressources valorisées portent un coût ; les autres non", () => {
    const agg = aggregateEdges(g.edges, structure, none, () => true, valued)
    expect(agg.filter((e) => e.resource === 'elec').every((e) => e.valued && e.cost !== null)).toBe(true)
    expect(agg.filter((e) => !valued.has(e.resource)).every((e) => !e.valued && e.cost === null)).toBe(true)
  })
  it('zone repliée : les coûts des flux réunis s\'additionnent', () => {
    const agg = aggregateEdges(g.edges, structure, new Set(['production']), () => true, valued)
    const elec = agg.find((e) => e.target === 'g:production' && e.resource === 'elec')!
    const sum = g.edges.filter((e) => e.resource === 'elec' && ['formeuse', 'premousseur'].includes(e.to_entity) && e.from_entity === 'tableau_elec')
      .reduce((a, e) => a + (e.cost ?? 0), 0)
    expect(elec.cost).toBeCloseTo(sum)
    expect(elec.cost).toBeGreaterThan(0)
  })
  it('les pastilles d\'un nœud additionnent aussi les coûts', () => {
    const agg = aggregateEdges(g.edges, structure, none, () => true, valued)
    const chips = chipsByNode(agg).get('e:tableau_elec')!
    const out = chips.find((c) => c.dir === 'out' && c.resource === 'elec')!
    const expected = g.edges.filter((e) => e.from_entity === 'tableau_elec' && e.resource === 'elec').reduce((a, e) => a + (e.cost ?? 0), 0)
    expect(out.valued).toBe(true)
    expect(out.cost).toBeCloseTo(expected)
  })
})

describe('vue schématique', () => {
  const edges = aggregateEdges(g.edges, structure, none)
  const size = (l: Awaited<ReturnType<typeof computeLayout>>) => ({
    w: Math.max(...[...l.rects.values()].map((r) => r.x + r.w)), h: Math.max(...[...l.rects.values()].map((r) => r.y + r.h)),
  })
  for (const direction of ['RIGHT', 'DOWN'] as const) {
    it(`place des symboles et leurs noms sans chevauchement (${direction})`, async () => {
      const detailed = size(await computeLayout(structure, none, edges, chipsByNode(edges), direction, false))
      const schema = await computeLayout(structure, none, edges, chipsByNode(edges), direction, true)
      const leaves = schema.nodes.filter((n) => n.kind === 'entity')
      expect(leaves).toHaveLength(g.nodes.length)
      expect(leaves.every((n) => n.w === SCHEMA_SIZE && n.h === SCHEMA_SIZE)).toBe(true)
      expect(schema.routes.size).toBe(edges.length)
      // nettement plus compacte que la vue détaillée
      expect(size(schema).w * size(schema).h).toBeLessThan(0.75 * detailed.w * detailed.h)
      const boxes = leaves.flatMap((n) => {
        const r = schema.rects.get(n.id)!, l = schemaLabel(structure.nodes.get(n.ref)!.name)
        const name = direction === 'RIGHT' ? { x: r.x + (r.w - l.width) / 2, y: r.y + r.h + 3, w: l.width, h: l.height } : { x: r.x + r.w + 4, y: r.y + (r.h - l.height) / 2, w: l.width, h: l.height }
        return [{ id: n.id, ...r }, { id: n.id, ...name }]
      })
      for (const a of boxes) {
        for (const b of boxes) {
          if (a.id === b.id) continue
          expect(a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h, `${a.id} / ${b.id}`).toBe(false)
        }
      }
    })
  }
  it('une ressource sort par un seul point : ses flux partagent la même conduite', async () => {
    const schema = await computeLayout(structure, none, edges, chipsByNode(edges), 'RIGHT', true)
    const starts = edges.filter((e) => e.source === 'e:tableau_elec' && e.resource === 'elec' && !e.isLoss).map((e) => schema.routes.get(e.id)![0])
    expect(starts.length).toBeGreaterThan(2)
    expect(new Set(starts.map((p) => `${p.x},${p.y}`)).size).toBe(1)
  })
  it('place aussi une zone repliée', async () => {
    const collapsed = new Set(['utilites'])
    const agg = aggregateEdges(g.edges, structure, collapsed)
    const schema = await computeLayout(structure, collapsed, agg, chipsByNode(agg), 'RIGHT', true)
    expect(schema.nodes.find((n) => n.id === 'g:utilites')).toMatchObject({ kind: 'collapsed', w: SCHEMA_SIZE })
  })
  it("pose l'étiquette d'un flux du côté propre à ce flux", () => {
    const route = [{ x: 0, y: 0 }, { x: 100, y: 0 }, { x: 100, y: 100 }]
    expect(pointNear(route, 'end', 40)).toEqual({ x: 100, y: 60 })
    expect(pointNear(route, 'start', 40)).toEqual({ x: 40, y: 0 })
    expect(pointNear(route, 'start', 500)).toEqual({ x: 100, y: 0 })
  })
})

describe('argent gagné (en vert)', () => {
  // Heure ensoleillée : 30 kWh autoconsommés (achat évité 8,40 €) et 10 kWh injectés (rachetés 0,60 €).
  const base = { name: null, unit: 'kWh', color: '#F5A623', is_loss: false, mode: 'measured', quality: 0, resource: 'elec' }
  const edges = [
    { ...base, code: 'auto', from_entity: 'pv', to_entity: 'tableau', quantity: 30, cost: 0, gain: 8.4 },
    { ...base, code: 'inj', from_entity: 'pv', to_entity: 'reseau', quantity: 10, cost: -0.6, gain: 0.6 },
    { ...base, code: 'achat', from_entity: 'reseau', to_entity: 'tableau', quantity: 50, cost: 14, gain: 0 },
  ]
  const nodes = [
    { code: 'pv', name: 'PV', zone: null, storage: null },
    { code: 'reseau', name: 'Réseau', zone: null, storage: null },
    { code: 'tableau', name: 'Tableau', zone: null, storage: null },
  ]
  const s = buildStructure(nodes, [])
  const chips = chipsByNode(aggregateEdges(edges, s, new Set(), () => true, new Set(['elec'])))

  it('la source solaire gagne l\'achat évité plus le revenu de l\'injection', () => {
    expect(nodeMoney(chips.get('e:pv')!, true).gain).toBeCloseTo(9)
  })
  it('le réseau affiche le surplus racheté, sans plus-value propre', () => {
    const m = nodeMoney(chips.get('e:reseau')!, true)
    expect(m.revenue).toBeCloseTo(0.6)
    expect(m.gain).toBeNull()
  })
  it('rien à montrer pour une machine', () => {
    expect(nodeMoney(chips.get('e:tableau')!, false)).toEqual({ gain: null, revenue: null })
  })
})

describe('bandeau « argent » : mazout livré de temps en temps', () => {
  // Zone « in » : réseau et fournisseur ; la citerne est un stock.
  const roles = { isIn: (c: string) => c === 'reseau' || c === 'fournisseur', isStock: (c: string) => c === 'citerne' }
  const e = (from: string, to: string, resource: string, quantity: number | null, cost: number | null, unit_price: number | null) =>
    ({ resource, from_entity: from, to_entity: to, quantity, cost, unit_price, price_period: null })

  it('sans livraison cette heure-là : 0 € d\'achat (et non « — »), et le prix est celui du stock', () => {
    const edges = [e('fournisseur', 'citerne', 'mazout', 0, null, null), e('citerne', 'chaudiere', 'mazout', 30, 27, 0.9)]
    expect(hourBill(edges, roles)).toBe(0)
    expect(stripPrice(edges, roles).price).toBe(0.9)
  })
  it('à l\'heure du plein : l\'achat compte, au prix payé', () => {
    const edges = [e('fournisseur', 'citerne', 'mazout', 4000, 3880, 0.97), e('citerne', 'chaudiere', 'mazout', 30, 28, 0.94)]
    expect(hourBill(edges, roles)).toBe(3880)
    expect(stripPrice(edges, roles).price).toBe(0.97)
  })
  it('plein pas encore chiffré : le coût de l\'achat reste inconnu (« — »)', () => {
    const edges = [e('fournisseur', 'citerne', 'mazout', 4000, null, null), e('citerne', 'chaudiere', 'mazout', 30, 27, 0.9)]
    expect(hourBill(edges, roles)).toBeNull()
  })
  it('l\'électricité ne change pas : achat au réseau moins injection solaire (flux qui touchent le réseau), prix du plus gros achat', () => {
    const edges = [e('reseau', 'tableau', 'elec', 50, 14, 0.28), e('solaire', 'reseau', 'elec', 10, -0.6, 0.06)]
    expect(hourBill(edges, roles)).toBeCloseTo(13.4)
    expect(stripPrice(edges, roles).price).toBe(0.28)
    expect(hourBill([], roles)).toBeNull()
  })
})
