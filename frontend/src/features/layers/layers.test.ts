import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import type { SeriesFlow } from '../../api/types'
import { getLang, setCurrentLang, type Lang } from '../../i18n'
import { assignSlots, buildLayers, type EntityInfo } from './buildLayers'
import { buildMachineDaily, resourcesOf } from './buildMachineDaily'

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
  it('teintes par rang de consommation, entités sans donnée exclues, producteurs ensuite', () => {
    const known = new Map<string, EntityInfo>(['reseau', 'tableau', 'm1', 'm2', 'm3'].map((c) => [c, { name: c }]))
    const slots = assignSlots(
      [flow('reseau', 'tableau', [50], false, 'transit'), flow('tableau', 'm1', [3]), flow('tableau', 'm2', [9]), flow('tableau', 'm3', [])], known)
    expect([...slots]).toEqual([['m2', 0], ['m1', 1], ['reseau', 2]])
  })
  it('des teintes fournies s’imposent : passer en euros ne repeint pas', () => {
    const slots = new Map([['m1', 4], ['m2', 1]])
    const m = buildLayers(flows, { ...base, mode: 'consumption', slots, money: true })
    expect(m.layers.find((l) => l.entity === 'm1')!.color).toBe('#5')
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

describe('couches en euros', () => {
  const cost = (from: string, to: string, values: number[], extra: Partial<SeriesFlow> = {}): SeriesFlow => ({ ...flow(from, to, values), ...extra })
  it('un montant négatif (revenu) compte en valeur absolue, et l\'unité devient la devise', () => {
    const fl = [cost('reseau', 'm1', [-3, 5], { usage: 'consumption' })]
    const m = buildLayers(fl, { ...base, mode: 'consumption', money: true, unit: '€' })
    expect(m.unit).toBe('€')
    expect(m.layers[0].values).toEqual([3, 5])
    expect(m.totals.cons).toBe(8)
  })
})

describe('jour par jour d\'une machine', () => {
  let before: Lang
  beforeEach(() => { before = getLang(); setCurrentLang('fr') })
  afterEach(() => setCurrentLang(before))
  const opts = { center: 'm1', hiddenEntities: new Set<string>(), showLosses: true, info, palette: ['#1', '#2', '#3', '#4', '#5', '#6', '#7', '#8'], othersColor: '#999' }
  const fl = [flow('tableau', 'm1', [6, 12]), flow('m1', 'pertes', [1, 2], true), flow('m1', 'm2', [3, 4]), flow('m2', 'm1', [9, 9]), flow('tableau', 'm2', [50, 50])]

  it('Output au-dessus de l\'axe, Input en dessous, flux étrangers à la machine ignorés', () => {
    const m = buildMachineDaily(fl, opts)
    expect(m.layers.find((l) => l.entity === 'tableau')!.values).toEqual([-6, -12])
    expect(m.layers.find((l) => l.entity === 'm2' && l.side === 'prod')!.values).toEqual([3, 4])
    expect(m.layers.find((l) => l.entity === 'm2' && l.side === 'cons')!.values).toEqual([-9, -9])
    expect(m.totals).toEqual({ prod: 10, cons: 36 })
  })
  it('la perte a sa propre couche, retirée avec le filtre des pertes', () => {
    const m = buildMachineDaily(fl, opts)
    expect(m.layers.some((l) => l.name.includes('Perte'))).toBe(true)
    expect(buildMachineDaily(fl, { ...opts, showLosses: false }).layers.some((l) => l.name.includes('Perte'))).toBe(false)
  })
  it('un équipement masqué disparaît sans repeindre les autres', () => {
    const all = buildMachineDaily(fl, opts)
    const less = buildMachineDaily(fl, { ...opts, hiddenEntities: new Set(['tableau']) })
    expect(less.layers.some((l) => l.entity === 'tableau')).toBe(false)
    expect(less.layers.find((l) => l.entity === 'm2')!.color).toBe(all.layers.find((l) => l.entity === 'm2')!.color)
  })
  it('en euros : valeurs absolues, devise comme unité', () => {
    const m = buildMachineDaily([flow('tableau', 'm1', [-2, 3])], { ...opts, money: true, unit: '€' })
    expect(m.layers[0].values).toEqual([-2, -3])
    expect(m.layers[0].total).toBe(5)
    expect(m.unit).toBe('€')
  })
  it('liste les ressources présentes', () => {
    expect(resourcesOf([flow('a', 'm1', [1]), { ...flow('b', 'm1', [1]), resource: 'eau' }])).toEqual(['elec', 'eau'])
  })
})
