import { createContext } from 'react'
import type { Resource } from '../../api/types'

/** Niveau de détail selon le zoom : 0 = noms seuls, 1 = pastilles de ressources, 2 = valeurs et unités partout. */
export type Lod = 0 | 1 | 2

export interface FactoryCtx {
  lod: Lod
  animate: boolean
  /** Vue schématique : symboles techniques reliés par des conduites, sans valeurs. */
  schematic: boolean
  /** Sens du schéma : décide où s'écrit le nom d'un symbole (dessous, ou à droite quand les flux descendent). */
  direction: 'RIGHT' | 'DOWN'
  /** Afficher en euros les ressources valorisées. */
  euro: boolean
  /** Les valeurs sont le cumul d'une journée (et non celles d'une heure). */
  byDay: boolean
  currency: string
  resources: ReadonlyMap<string, Resource>
  onToggleGroup: (groupId: string) => void
  onFocusGroup: (groupId: string) => void
}

export const FactoryContext = createContext<FactoryCtx>({
  lod: 1, animate: true, schematic: false, direction: 'RIGHT', euro: false, byDay: false, currency: 'EUR', resources: new Map(), onToggleGroup: () => {}, onFocusGroup: () => {},
})
