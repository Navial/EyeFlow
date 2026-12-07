import { describe, expect, it } from 'vitest'
import type { TreeNodeDto } from '../../api/types'
import { selectableGroups } from './entityOptions'

const tree: TreeNodeDto = {
  type: 'site', code: 'usine', name: 'Plant', children: [
    { type: 'zone', code: 'energie', name: 'Energy', children: [
      { type: 'entity', code: 'reseau', name: 'Grid' },
      { type: 'entity', code: 'tableau', name: 'Board' },
    ] },
    { type: 'zone', code: 'exterieur', name: 'Outside', children: [{ type: 'entity', code: 'pertes', name: 'Heat losses' }] },
    { type: 'zone', code: 'production', name: 'Production', children: [
      { type: 'entity', code: 'formeuse', name: 'Moulder' },
      { type: 'zone', code: 'stock', name: 'Stock', children: [{ type: 'entity', code: 'silo', name: 'Silo' }] },
    ] },
  ],
}

describe('liste des machines', () => {
  it('groupée par zone, zones vides retirées, zones imbriquées aplaties', () => {
    const groups = selectableGroups(tree)
    expect(groups.map((g) => [g.label, g.entities.map((e) => e.code)])).toEqual([
      ['Energy', ['reseau', 'tableau']], ['Outside', ['pertes']], ['Production', ['formeuse']], ['Production › Stock', ['silo']],
    ])
  })
})
