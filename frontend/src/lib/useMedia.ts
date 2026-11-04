import { useSyncExternalStore } from 'react'

/**
 * Mode téléphone : écran étroit, ou téléphone tenu en travers (peu de hauteur et pointeur tactile, ce qui laisse les
 * ordinateurs aux fenêtres basses en mode normal). Même requête que les règles @media de styles.css.
 */
export const COMPACT_QUERY = '(max-width: 760px), (max-height: 520px) and (pointer: coarse)'
export const PORTRAIT_QUERY = '(orientation: portrait)'

/** Vrai tant que la fenêtre correspond à la requête CSS ; se met à jour à la rotation ou au redimensionnement. */
export function useMediaQuery(query: string): boolean {
  return useSyncExternalStore(
    (notify) => {
      const m = window.matchMedia(query)
      m.addEventListener('change', notify)
      return () => m.removeEventListener('change', notify)
    },
    () => window.matchMedia(query).matches,
    () => false,
  )
}

export const useIsCompact = (): boolean => useMediaQuery(COMPACT_QUERY)
export const useIsPortrait = (): boolean => useMediaQuery(PORTRAIT_QUERY)
