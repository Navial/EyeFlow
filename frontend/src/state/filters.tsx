import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import type { Direction } from '../features/factory/layout'
import { useIsCompact, useIsPortrait } from '../lib/useMedia'
import { loadScoped, parseStored, resolveDirection, resolveSchematic, saveScoped, type LayersViewMode, type Stored } from './storage'

/** Filtres partagés par toutes les vues (le format mémorisé et ses valeurs par défaut sont dans `storage.ts`). */
function load(scope: string | null): Stored {
  try {
    return loadScoped(localStorage, scope)
  } catch {
    /* stockage indisponible : valeurs par défaut */
    return parseStored(null, null)
  }
}

export interface FiltersApi {
  hiddenEntities: ReadonlySet<string>
  hiddenResources: ReadonlySet<string>
  showLosses: boolean
  animate: boolean
  /** Vue schématique effective (choix de la personne, sinon selon l'appareil). */
  schematic: boolean
  /** Sens des flux effectif (choix de la personne, sinon selon l'appareil). */
  direction: Direction
  euro: boolean
  /** Écran Couches : par ressource (empilement) ou par machine (Sankey). */
  layersView: LayersViewMode
  /** Machine choisie dans la vue « par machine » ; null = pas encore choisie (la première machine de l'usine). */
  layersEntity: string | null
  /** Instant affiché (ms) ; null = suivre la dernière heure complète. */
  at: number | null
  /** Écran Usine : les valeurs de l'heure affichée (`hour`) ou le cumul de la journée qui la contient (`day`). */
  span: 'hour' | 'day'
  setHiddenEntities: (s: ReadonlySet<string>) => void
  setHiddenResources: (s: ReadonlySet<string>) => void
  toggleResource: (code: string) => void
  setShowLosses: (v: boolean) => void
  setAnimate: (v: boolean) => void
  setSchematic: (v: boolean) => void
  setDirection: (v: Direction) => void
  setEuro: (v: boolean) => void
  setLayersView: (v: LayersViewMode) => void
  setLayersEntity: (v: string) => void
  setAt: (v: number | null) => void
  setSpan: (v: 'hour' | 'day') => void
}

const Ctx = createContext<FiltersApi | null>(null)

/** `scope` : code du projet affiché (null = projet par défaut) ; ses éléments masqués sont mémorisés à part. */
export function FiltersProvider({ children, scope = null }: { children: ReactNode; scope?: string | null }) {
  const [stored, setStored] = useState<Stored>(() => load(scope))
  const [at, setAt] = useState<number | null>(null)
  const [span, setSpan] = useState<'hour' | 'day'>('hour')
  const compact = useIsCompact()
  // Un schéma vertical n'a de sens que sur un écran haut : téléphone tenu en travers = flux de gauche à droite.
  const portrait = useIsPortrait()
  const upright = compact && portrait

  useEffect(() => {
    try {
      saveScoped(localStorage, scope, stored)
    } catch {
      /* ignoré */
    }
  }, [stored, scope])

  const hiddenEntities = useMemo(() => new Set(stored.hiddenEntities), [stored.hiddenEntities])
  const hiddenResources = useMemo(() => new Set(stored.hiddenResources), [stored.hiddenResources])

  const setHiddenEntities = useCallback((s: ReadonlySet<string>) => setStored((p) => ({ ...p, hiddenEntities: [...s] })), [])
  const setHiddenResources = useCallback((s: ReadonlySet<string>) => setStored((p) => ({ ...p, hiddenResources: [...s] })), [])
  const toggleResource = useCallback(
    (code: string) =>
      setStored((p) => {
        const s = new Set(p.hiddenResources)
        if (s.has(code)) s.delete(code)
        else s.add(code)
        return { ...p, hiddenResources: [...s] }
      }),
    [],
  )
  const setShowLosses = useCallback((v: boolean) => setStored((p) => ({ ...p, showLosses: v })), [])
  const setAnimate = useCallback((v: boolean) => setStored((p) => ({ ...p, animate: v })), [])
  const setSchematic = useCallback((v: boolean) => setStored((p) => ({ ...p, schematic: v })), [])
  const setDirection = useCallback((v: Direction) => setStored((p) => ({ ...p, direction: v })), [])
  const setEuro = useCallback((v: boolean) => setStored((p) => ({ ...p, euro: v })), [])
  const setLayersView = useCallback((v: LayersViewMode) => setStored((p) => ({ ...p, layersView: v })), [])
  const setLayersEntity = useCallback((v: string) => setStored((p) => ({ ...p, layersEntity: v })), [])

  const value = useMemo<FiltersApi>(
    () => ({
      hiddenEntities, hiddenResources, showLosses: stored.showLosses, animate: stored.animate,
      schematic: resolveSchematic(stored.schematic, compact), direction: resolveDirection(stored.direction, upright), euro: stored.euro,
      layersView: stored.layersView, layersEntity: stored.layersEntity, at, span,
      setHiddenEntities, setHiddenResources, toggleResource, setShowLosses, setAnimate, setSchematic, setDirection, setEuro,
      setLayersView, setLayersEntity, setAt, setSpan,
    }),
    [hiddenEntities, hiddenResources, stored.showLosses, stored.animate, stored.schematic, stored.direction, compact, upright, stored.euro,
      stored.layersView, stored.layersEntity, at, span,
      setHiddenEntities, setHiddenResources, toggleResource, setShowLosses, setAnimate, setSchematic, setDirection, setEuro,
      setLayersView, setLayersEntity],
  )
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export function useFilters(): FiltersApi {
  const v = useContext(Ctx)
  if (!v) throw new Error('useFilters hors de FiltersProvider')
  return v
}
