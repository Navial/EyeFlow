import { readFileSync } from 'node:fs'
import { beforeAll, expect, test, vi } from 'vitest'

// Le test lit demo/demo-data.json (produit par scripts/export_demo_data.py) : aucune API nécessaire.
const json = readFileSync('demo/demo-data.json', 'utf-8')
vi.stubGlobal('fetch', () => Promise.resolve(new Response(json)))
vi.stubEnv('BASE_URL', '/')

type Edge = { code: string; quantity: number | null; cost: number | null; resource: string }
type Graph = { at: string; edges: Edge[]; nodes: { code: string; storage: { level: number }[] | null }[] }
type Series = { series: { flow_code: string; resource: string; points: { t: string; v: number; hours: number }[] }[] }
let get: typeof import('./staticDemo').staticGet

beforeAll(async () => { get = (await import('./staticDemo')).staticGet })

test('le diagramme d\'une heure a 33 flux et le niveau du silo', async () => {
  const g = (await get('/graph', { at: '2026-10-23T08:00:00Z' })) as Graph
  expect(g.edges).toHaveLength(33)
  expect(g.at).toBe('2026-10-23T10:00:00+02:00')
  expect(g.nodes.find((n) => n.code === 'silo_pse')!.storage![0].level).toBeGreaterThan(0)
})

test('sans heure, on obtient la dernière heure ; hors plage, on reste dans les données', async () => {
  const last = (await get('/graph', {})) as Graph
  expect(last.at).toBe('2026-10-25T17:00:00+01:00')
  expect(((await get('/graph', { at: '2030-01-01T00:00:00Z' })) as Graph).at).toBe(last.at)
})

test('la somme des pas journaliers égale celle des pas horaires', async () => {
  const p = { resource: 'elec', from: '2026-10-19', to: '2026-10-26', include_losses: true }
  const sum = (s: Series) => s.series.reduce((a, f) => a + f.points.reduce((b, x) => b + x.v, 0), 0)
  const h = (await get('/series', { ...p, granularity: 'hour' })) as Series
  const d = (await get('/series', { ...p, granularity: 'day' })) as Series
  expect(sum(d)).toBeCloseTo(sum(h), 6)
  expect(d.series[0].points.length).toBeLessThanOrEqual(7)
})

test('routes inconnues ou jours sans bilan : erreur claire', async () => {
  await expect(get('/inconnue', {})).rejects.toThrow(/non disponible/)
  await expect(get('/entities/chaudiere/balance', { from: '2020-01-01', to: '2020-01-08' })).rejects.toThrow(/Pas de bilan/)
})
