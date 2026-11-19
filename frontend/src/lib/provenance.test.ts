import { afterEach, describe, expect, it } from 'vitest'
import { setCurrentLang } from '../i18n'
import { NBSP } from './format'
import {
  coverageShares, coverageText, estimateTitle, flowProvenance, fmtEstMoney, fmtEstQty, fmtShare, hasEstimate, hasProvenanceDetail, isEstimated, isMixed,
  mergeSourceKinds, normShare, provenanceDash, provenanceLabelKey, shareNote, weightedShare, withApprox,
} from './provenance'

/** Les espaces fines / insécables des formats français varient selon le moteur : on les ramène à une espace simple. */
const flat = (s: string | null) => (s ?? '').replace(/[\s  ]/g, ' ')

afterEach(() => setCurrentLang('en'))

describe('part estimée : normalisation et classes', () => {
  it('absente, nulle, illisible ou négative = 0 ; bornée à 1', () => {
    for (const v of [undefined, null, 0, -0.2, Number.NaN, Number.POSITIVE_INFINITY * 0]) expect(normShare(v)).toBe(0)
    expect(normShare(0.3)).toBe(0.3)
    expect(normShare(1)).toBe(1)
    expect(normShare(1.7)).toBe(1)
  })
  it('les restes d\'arrondi des flottants sont ramenés à 0 ou 1', () => {
    expect(normShare(0.0001)).toBe(0)
    expect(normShare(0.99999)).toBe(1)
    expect(normShare(0.0006)).toBeCloseTo(0.0006)
  })
  it('mesurée / mixte / estimée : 0, strictement entre 0 et 1, 1', () => {
    expect([isEstimated(0), isMixed(0), hasEstimate(0)]).toEqual([false, false, false])
    expect([isEstimated(undefined), isMixed(undefined), hasEstimate(undefined)]).toEqual([false, false, false])
    expect([isEstimated(0.18), isMixed(0.18), hasEstimate(0.18)]).toEqual([false, true, true])
    expect([isEstimated(1), isMixed(1), hasEstimate(1)]).toEqual([true, false, true])
  })
})

describe('agrégation des parts', () => {
  it('moyenne pondérée par la quantité (ou le montant)', () => {
    // 30 kWh estimés + 70 kWh mesurés = 30 % estimé ; un flux de 1 kWh estimé ne pèse presque rien face à 99 mesurés
    expect(weightedShare([{ weight: 30, share: 1 }, { weight: 70, share: 0 }])).toBeCloseTo(0.3)
    expect(weightedShare([{ weight: 1, share: 1 }, { weight: 99, share: 0 }])).toBeCloseTo(0.01)
    expect(weightedShare([{ weight: 100, share: 0.5 }, { weight: 100, share: 1 }])).toBeCloseTo(0.75)
  })
  it('un revenu pèse comme une dépense (valeur absolue)', () => {
    expect(weightedShare([{ weight: -10, share: 1 }, { weight: 10, share: 0 }])).toBeCloseTo(0.5)
  })
  it('poids absents ou nuls : un flux sans valeur ne pèse pas ; tous nuls = moyenne simple ; rien = 0', () => {
    expect(weightedShare([{ weight: null, share: 1 }, { weight: 50, share: 0 }])).toBe(0)
    expect(weightedShare([{ weight: 0, share: 1 }, { weight: 0, share: 0 }])).toBeCloseTo(0.5)
    expect(weightedShare([{ weight: undefined, share: undefined }])).toBe(0)
    expect(weightedShare([])).toBe(0)
  })
  it('type de source : le même partout, sinon « mixed » ; sans source = null ; un flux sans source côtoie les autres comme une mesure', () => {
    expect(mergeSourceKinds([null, undefined])).toBeNull()
    expect(mergeSourceKinds([])).toBeNull()
    expect(mergeSourceKinds(['sensor', 'sensor'])).toBe('sensor')
    expect(mergeSourceKinds(['estimate', 'estimate'])).toBe('estimate')
    expect(mergeSourceKinds(['sensor', 'estimate'])).toBe('mixed')
    expect(mergeSourceKinds(['mixed', 'mixed'])).toBe('mixed')
    expect(mergeSourceKinds([null, 'sensor'])).toBe('sensor')
    expect(mergeSourceKinds([null, 'estimate'])).toBe('mixed')
  })
})

describe('formatage', () => {
  it('« ≈ » devant une valeur estimée en tout ou en partie, jamais devant une valeur mesurée ou absente', () => {
    expect(withApprox('120 kWh', 1)).toBe(`≈${NBSP}120 kWh`)
    expect(withApprox('120 kWh', 0.18)).toBe(`≈${NBSP}120 kWh`)
    expect(withApprox('120 kWh', 0)).toBe('120 kWh')
    expect(withApprox('120 kWh', undefined)).toBe('120 kWh')
    expect(withApprox('—', 1)).toBe('—')
  })
  it('quantités et montants suivent lib/format.ts (langue courante)', () => {
    setCurrentLang('en')
    expect(fmtEstQty(120, 'kWh', 1)).toBe(`≈${NBSP}120${NBSP}kWh`)
    expect(fmtEstQty(120, 'kWh', 0)).toBe(`120${NBSP}kWh`)
    expect(fmtEstQty(null, 'kWh', 1)).toBe('—')
    expect(flat(fmtEstMoney(12.4, 'EUR', 0.4))).toContain('≈')
    expect(fmtEstMoney(12.4, 'EUR', 0)).not.toContain('≈')
    setCurrentLang('fr')
    expect(fmtEstQty(1234, 'kWh', 0.5)).toContain('≈')
    expect(flat(fmtEstMoney(12.4, 'EUR', 1))).toBe(`≈ 12,40 €`)
  })
  it('« dont 18 % estimé » en trois langues ; tout estimé : « 100 % estimé » ; mesuré : rien', () => {
    setCurrentLang('fr')
    expect(flat(shareNote(0.18))).toBe('dont 18 % estimé')
    expect(flat(shareNote(1))).toBe('100 % estimé')
    expect(shareNote(0)).toBeNull()
    expect(shareNote(undefined)).toBeNull()
    setCurrentLang('en')
    expect(shareNote(0.18)).toBe('of which 18% estimated')
    setCurrentLang('it')
    expect(shareNote(0.18)).toBe('di cui 18% stimato')
  })
  it('une part mixte ne s\'écrit jamais 0 % ni 100 %', () => {
    setCurrentLang('en')
    expect(fmtShare(0.999)).toBe('99%')
    expect(fmtShare(0.0007)).toBe('0.1%')
    expect(fmtShare(0.0301)).toBe('3%')
    expect(fmtShare(0)).toBe('0%')
    expect(fmtShare(1)).toBe('100%')
  })
  it('infobulle : « Valeur estimée » (tout) ou « 18 % estimé » (mixte), rien si mesurée', () => {
    setCurrentLang('fr')
    expect(estimateTitle(1)).toBe('Valeur estimée')
    expect(flat(estimateTitle(0.18))).toBe('18 % estimé')
    expect(estimateTitle(0)).toBeNull()
  })
})

describe('libellé de la provenance d\'un flux', () => {
  it('source de référence d\'abord', () => {
    expect(flowProvenance({ mode: 'measured', sourceKind: 'sensor' })).toBe('measured')
    expect(flowProvenance({ mode: 'measured', sourceKind: 'estimate', share: 1 })).toBe('estimated')
    expect(flowProvenance({ mode: 'measured', sourceKind: 'manual' })).toBe('manual')
    expect(flowProvenance({ mode: 'measured', sourceKind: 'mixed', share: 0.2 })).toBe('mixed')
  })
  it('sans source : la part estimée, puis le mode du flux', () => {
    expect(flowProvenance({ mode: 'measured', sourceKind: null })).toBe('measured')
    expect(flowProvenance({ mode: 'measured' })).toBe('measured')
    expect(flowProvenance({ mode: 'measured', share: 1 })).toBe('estimated')
    expect(flowProvenance({ mode: 'measured', share: 0.4 })).toBe('mixed')
    expect(flowProvenance({ mode: 'computed' })).toBe('computed')
    expect(flowProvenance({ mode: 'estimated' })).toBe('estimated')
    expect(flowProvenance({ mode: 'mixed' })).toBe('mixed')
    expect(flowProvenance({ mode: 'inconnu' })).toBe('mixed') // comme avant : un mode inconnu s'écrivait « Mixte »
    expect(flowProvenance({ mode: null })).toBe('measured')
    expect(flowProvenance({ mode: 'mixed', sourceKind: 'sensor' })).toBe('mixed') // flux réunis : mesuré + calculé
  })
  it('le libellé ne contredit jamais le « ≈ » : un type mesuré avec une part estimée devient mixte', () => {
    expect(flowProvenance({ sourceKind: 'sensor', share: 0.2 })).toBe('mixed')
    expect(flowProvenance({ mode: 'computed', share: 0.2 })).toBe('mixed')
    expect(flowProvenance({ sourceKind: 'estimate', share: 0.6 })).toBe('mixed')
  })
  it('clés de libellé : Mesurée / Estimée / Mixte / Relevé manuel / Calculée (bilan)', () => {
    expect(provenanceLabelKey({ sourceKind: 'sensor' })).toBe('panel.measure.measured')
    expect(provenanceLabelKey({ sourceKind: 'estimate', share: 1 })).toBe('panel.measure.estimated')
    expect(provenanceLabelKey({ sourceKind: 'mixed' })).toBe('panel.measure.mixed')
    expect(provenanceLabelKey({ sourceKind: 'manual' })).toBe('prov.kind.manual')
    expect(provenanceLabelKey({ mode: 'computed' })).toBe('panel.measure.computed')
  })
})

describe('pastille ou texte simple dans le panneau', () => {
  it('flux d\'avant les sources ou ancien serveur : texte simple, comme avant', () => {
    for (const mode of ['measured', 'computed', 'estimated', 'mixed']) expect(hasProvenanceDetail({ mode })).toBe(false)
    expect(hasProvenanceDetail({ mode: 'measured', sourceKind: 'sensor', share: 0 })).toBe(false)
    expect(hasProvenanceDetail({ mode: 'measured', sourceKind: null })).toBe(false)
  })
  it('part estimée ou source estimée / manuelle / mixte : pastille', () => {
    expect(hasProvenanceDetail({ share: 0.2 })).toBe(true)
    expect(hasProvenanceDetail({ sourceKind: 'estimate' })).toBe(true)
    expect(hasProvenanceDetail({ sourceKind: 'manual' })).toBe(true)
    expect(hasProvenanceDetail({ sourceKind: 'mixed' })).toBe(true)
  })
})

describe('pointillés du diagramme', () => {
  it('mesuré : trait plein (rien ne change) ; flux à zéro : ses tirets habituels', () => {
    expect(provenanceDash(0, 6)).toBeUndefined()
    expect(provenanceDash(undefined, 6)).toBeUndefined()
    expect(provenanceDash(0, 6, true)).toBe('5 5')
    expect(provenanceDash(1, 6, true)).toBe('5 5')
  })
  it('estimé : tirets nets ; mixte : plus courts et plus espacés ; les deux grandissent avec l\'épaisseur', () => {
    const dash = (s: string | undefined) => s!.split(' ').map(Number)
    for (const w of [1.6, 6, 12]) {
      const [ed, eg] = dash(provenanceDash(1, w))
      const [md, mg] = dash(provenanceDash(0.3, w))
      expect(md).toBeLessThan(ed)
      expect(mg).toBeGreaterThan(eg)
      expect(ed).toBeGreaterThan(0)
    }
    expect(dash(provenanceDash(1, 12))[0]).toBeGreaterThan(dash(provenanceDash(1, 3))[0])
  })
})

describe('couverture mesurée', () => {
  it('les deux pourcentages se complètent : la part mesurée est le complément de la part estimée', () => {
    setCurrentLang('fr')
    expect(coverageShares({ measured_share: 0.8199, estimated_share: 0.1801 }).measured).toBeCloseTo(0.8199)
    expect(flat(coverageText({ measured_share: 0.82, estimated_share: 0.18 }))).toBe('82 % mesuré · 18 % estimé')
    expect(flat(coverageText({ measured_share: 0.824, estimated_share: 0.176 }))).toBe('82 % mesuré · 18 % estimé')
  })
  it('des parts qui ne se complètent pas (données manquantes) restent telles quelles', () => {
    expect(coverageShares({ measured_share: 0.5, estimated_share: 0.1 })).toEqual({ measured: 0.5, estimated: 0.1 })
  })
  it('en anglais et en italien', () => {
    setCurrentLang('en')
    expect(coverageText({ measured_share: 0.82, estimated_share: 0.18 })).toBe('82% measured · 18% estimated')
    setCurrentLang('it')
    expect(coverageText({ measured_share: 0.82, estimated_share: 0.18 })).toBe('82% misurato · 18% stimato')
  })
})
