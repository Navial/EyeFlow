import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import type { SeriesFlow } from '../../api/types'
import { getLang, setCurrentLang, type Lang } from '../../i18n'
import { assignSlots, buildLayers, type EntityInfo } from './buildLayers'

const info = new Map<string, EntityInfo>([
  ['reseau', { name: 'Réseau' }],
  ['tableau', { name: 'Tableau' }],
  ['m1', { name: 'Machine 1' }],
  ['m2', { name: 'Machine 2' }],
  ['pertes', { name: 'Pertes' }],
])

const flow = (from: string, to: string, values: number[], is_loss = false, usage: SeriesFlow['usage'] = 'consumption'): SeriesFlow => ({
  flow_code: `${from}>${to}`, flow_name: null, from_entity: from, to_entity: to, resource: 'elec', unit: 'kWh', color: '#f5a623', is_loss, usage,
  points: values.map((v, i) => ({ t: `2026-10-0${i + 1}`, v, hours: 24 })),
})

const flows = [flow('reseau', 'tableau', [10, 20], false, 'transit'), flow('tableau', 'm1', [6, 12]), flow('tableau', 'm2', [4, 8]), flow('m1', 'pertes', [1, 2], true)]
const base = { hiddenEntities: new Set<string>(), showLosses: true, info, palette: ['#1', '#2', '#3', '#4', '#5', '#6', '#7', '#8'], othersColor: '#999' }

describe('couches', () => {
  let before: Lang
  beforeEach(() => { before = getLang(); setCurrentLang('fr') })
  afterEach(() => setCurrentLang(before))
  it('le tableau de distribution est un relais : jamais une couche', () => {
    const m = buildLayers(flows, { ...base, mode: 'balance' })
    expect(m.layers.some((l) => l.entity === 'tableau')).toBe(false)
  })
  it('bilan : fourni positif, reçu négatif, et les deux totaux se compensent', () => {
    const m = buildLayers(flows.slice(0, 3), { ...base, mode: 'balance' })
    expect(m.totals.prod).toBe(30)
    expect(m.totals.cons).toBe(30)
    const reseau = m.layers.find((l) => l.entity === 'reseau')!
    expect(reseau.values).toEqual([10, 20])
    const m1 = m.layers.find((l) => l.entity === 'm1')!
    expect(m1.values).toEqual([-6, -12])
  })
  it('consommation : valeurs positives, sans couche de production', () => {
    const m = buildLayers(flows, { ...base, mode: 'consumption' })
    expect(m.layers.every((l) => l.side === 'cons')).toBe(true)
    expect(m.layers.flatMap((l) => l.values).every((v) => v >= 0)).toBe(true)
  })
  it('un filtre retire la couche sans repeindre les autres', () => {
    const all = buildLayers(flows, { ...base, mode: 'consumption' })
    const less = buildLayers(flows, { ...base, mode: 'consumption', hiddenEntities: new Set(['m1']) })
    expect(less.layers.some((l) => l.entity === 'm1')).toBe(false)
    const colorOf = (m: typeof all, e: string) => m.layers.find((l) => l.entity === e)!.color
    expect(colorOf(less, 'm2')).toBe(colorOf(all, 'm2'))
  })
  it('masquer les pertes retire le flux de perte', () => {
    const m = buildLayers(flows, { ...base, mode: 'consumption', showLosses: false })
    expect(m.layers.some((l) => l.entity === 'pertes')).toBe(false)
  })
  it('au-delà de 8 entités, les plus petites sont réunies dans « Autres »', () => {
    const many: SeriesFlow[] = []
    const big = new Map(info)
    big.delete('tableau') // ni production ni consommation : seules les 10 machines comptent
    for (let i = 0; i < 10; i++) {
      big.set(`x${i}`, { name: `X${i}` })
      many.push(flow('tableau', `x${i}`, [100 - i * 5, 100 - i * 5]))
    }
    const slots = assignSlots(many, big)
    expect([...slots.values()].filter((v) => v === null)).toHaveLength(3)
    const m = buildLayers(many, { ...base, info: big, mode: 'consumption' })
    const others = m.layers.find((l) => l.isOthers)!
    expect(others.name).toBe('Autres')
    expect(m.layers.filter((l) => !l.isOthers)).toHaveLength(7)
  })
  it("précise le sens quand une entité est des deux côtés", () => {
    const both = [flow('reseau', 'tableau', [10, 10], false, 'transit'), flow('tableau', 'reseau', [2, 2])]
    const m = buildLayers(both, { ...base, mode: 'balance' })
    // « Input » / « Output » sont les mêmes mots dans les trois langues.
    expect(m.layers.map((l) => l.name).sort()).toEqual(['Réseau (Input)', 'Réseau (Output)'])
  })
  it('« Autres » suit la langue', () => {
    const many: SeriesFlow[] = []
    const big = new Map(info)
    big.delete('tableau') // ni production ni consommation : seules les 10 machines comptent
    for (let i = 0; i < 10; i++) {
      big.set(`x${i}`, { name: `X${i}` })
      many.push(flow('tableau', `x${i}`, [100 - i * 5, 100 - i * 5]))
    }
    const others = (lang: Lang) => { setCurrentLang(lang); return buildLayers(many, { ...base, info: big, mode: 'consumption' }).layers.find((l) => l.isOthers)!.name }
    expect([others('en'), others('fr'), others('it')]).toEqual(['Others', 'Autres', 'Altri'])
  })
})
