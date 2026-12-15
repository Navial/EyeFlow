import { describe, expect, it } from 'vitest'
import type { SensorRow } from '../../../api/sensors'
import type { StockInfo } from '../../../api/types'
import {
  buildCreate, buildUpdate, emptySensorForm, formFromSensor, isEmptyUpdate, parseMinutes, parseNumber, sensorProblems, sensorStockChoices, splitStock, stockKey,
  type SensorForm,
} from './form'

const flowSensor = (over: Partial<SensorRow> = {}): SensorRow => ({
  code: 'cpt', model: null, protocol: 'other', status: 'installed', kind: 'flow', flow_code: 'a>b:elec', from_name: 'A', to_name: 'B', level_entity: null,
  level_entity_name: null, level_resource: null, nature: 'index', factor: 1, rollover: null, max_gap_minutes: 15, ingestable: true, state: 'ok', last_reading: null, reading_count: 0, ...over,
})
const levelSensor = (over: Partial<SensorRow> = {}): SensorRow => flowSensor({
  code: 'citerne_mazout', kind: 'level', flow_code: null, level_entity: 'citerne', level_entity_name: 'Citerne', level_resource: 'mazout', nature: null, factor: 250, max_gap_minutes: 30, ...over,
})
const form = (over: Partial<SensorForm> = {}): SensorForm => ({ ...emptySensorForm(), code: 'x', flow: 'a>b:elec', ...over })

describe('saisie des nombres', () => {
  it('virgule ou point ; rien, texte ou infini refusés', () => {
    expect([parseNumber('0,5'), parseNumber(' 2.5 '), parseNumber(''), parseNumber('abc'), parseNumber('Infinity')]).toEqual([0.5, 2.5, null, null, null])
  })
  it('minutes : entier >= 1 seulement', () => {
    expect(['90', ' 1 ', '0', '1.5', '-3', ''].map(parseMinutes)).toEqual([90, 1, null, null, null, null])
  })
})

describe('contrôles avant enregistrement', () => {
  it('ajout : code et cible obligatoires, code sans espace ni barre', () => {
    expect(sensorProblems(emptySensorForm(), false)).toEqual(['code', 'target'])
    expect(sensorProblems(form({ code: 'a b' }), false)).toEqual(['code'])
    expect(sensorProblems(form({ code: 'a/b' }), false)).toEqual(['code'])
    expect(sensorProblems(form({ code: 'x'.repeat(61) }), false)).toEqual(['code'])
    expect(sensorProblems(form(), false)).toEqual([])
    expect(sensorProblems(form({ mode: 'level', flow: '', stock: '' }), false)).toEqual(['target'])
  })
  it('modification : le code et la cible ne sont pas revérifiés', () => {
    expect(sensorProblems(emptySensorForm(), true)).toEqual([])
  })
  it('facteur > 0, rebouclage > 0 (index seulement), écart maximal entier >= 1', () => {
    expect(sensorProblems(form({ factor: '0' }), false)).toEqual(['factor'])
    expect(sensorProblems(form({ factor: 'x' }), false)).toEqual(['factor'])
    expect(sensorProblems(form({ rollover: '-1' }), false)).toEqual(['rollover'])
    expect(sensorProblems(form({ nature: 'rate', rollover: '-1' }), false)).toEqual([])      // sans objet pour un débit
    expect(sensorProblems(form({ mode: 'level', stock: 'c|m', rollover: '-1' }), false)).toEqual([])
    expect(sensorProblems(form({ maxGap: '0' }), false)).toEqual(['gap'])
  })
})

describe('corps envoyés au serveur', () => {
  it('ajout d’un capteur de flux', () => {
    expect(buildCreate(form({ code: ' cpt ', factor: '0,5', model: ' Acme ', rollover: '99999' }))).toEqual({
      code: 'cpt', flow: 'a>b:elec', protocol: 'other', status: 'installed', factor: 0.5, max_gap_minutes: 15, nature: 'index', rollover: 99999, model: 'Acme',
    })
    const rate = buildCreate(form({ nature: 'rate', rollover: '5' }))
    expect(rate.nature).toBe('rate')
    expect('rollover' in rate).toBe(false)
  })
  it('ajout du niveau d’un stock : entité et ressource, ni nature ni rebouclage', () => {
    const body = buildCreate(form({ mode: 'level', flow: '', stock: stockKey('citerne', 'mazout'), factor: '250', maxGap: '30' }))
    expect(body).toEqual({ code: 'x', entity: 'citerne', resource: 'mazout', protocol: 'other', status: 'installed', factor: 250, max_gap_minutes: 30 })
  })
  it('modification : seulement ce qui change ; rien de changé = rien à envoyer', () => {
    const init = formFromSensor(levelSensor({ model: 'Radar' }))
    expect(isEmptyUpdate(buildUpdate(init, init))).toBe(true)
    expect(buildUpdate({ ...init, maxGap: '90' }, init)).toEqual({ max_gap_minutes: 90 })
    expect(buildUpdate({ ...init, factor: '300', status: 'faulty', model: '' }, init)).toEqual({ factor: 300, status: 'faulty', model: null })
  })
  it('modification d’un flux : passer d’un index à un débit efface le rebouclage', () => {
    const init = formFromSensor(flowSensor({ rollover: 1000 }))
    expect(buildUpdate({ ...init, nature: 'rate' }, init)).toEqual({ nature: 'rate', rollover: null })
  })
})

describe('formulaire d’un capteur existant', () => {
  it('reprend ses réglages ; défauts si le serveur n’en donne pas', () => {
    expect(formFromSensor(levelSensor())).toMatchObject({ mode: 'level', stock: 'citerne|mazout', factor: '250', maxGap: '30', status: 'installed' })
    expect(formFromSensor(flowSensor({ factor: null, max_gap_minutes: null, nature: null }))).toMatchObject({ factor: '1', maxGap: '15', nature: 'index' })
    expect(formFromSensor(flowSensor({ status: 'faulty' })).status).toBe('faulty')
    expect(formFromSensor(flowSensor({ status: 'planned' })).status).toBe('installed')   // statut hérité : proposé comme « installé »
  })
})

describe('stocks proposés', () => {
  const stock = (entity: string, sensor: string | null): StockInfo => ({ entity, entity_name: entity.toUpperCase(), resource: 'mazout', unit: 'L', sensor } as unknown as StockInfo)
  it('seulement ceux sans capteur de niveau, par ordre alphabétique', () => {
    const rows = sensorStockChoices([stock('silo', null), stock('citerne', 'citerne_mazout'), stock('bac', null)])
    expect(rows.map((r) => r.value)).toEqual(['bac|mazout', 'silo|mazout'])
    expect(sensorStockChoices(undefined)).toEqual([])
  })
  it('clé du stock : aller-retour', () => {
    expect(splitStock(stockKey('citerne', 'mazout'))).toEqual({ entity: 'citerne', resource: 'mazout' })
  })
})
