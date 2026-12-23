import { useCallback, useEffect, useState, type Dispatch, type SetStateAction } from 'react'
import { getCurrentProject } from '../api/client'

/**
 * Réglages d'écran (recherche, filtres, période, zoom, défilement) gardés quand on change d'écran ou qu'on recharge la page.
 * Portée : cet onglet du navigateur et ce projet (sessionStorage). Une recherche oubliée ne revient donc pas trois jours plus tard, et deux
 * onglets ne se gênent pas. Les préférences d'affichage durables (vue schématique, euros…) restent dans `storage.ts`.
 */
const PREFIX = 'flowmon.view:'
const fullKey = (key: string): string => `${PREFIX}${getCurrentProject() ?? ''}:${key}`
const isRecord = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v)

export function readView<T>(key: string, fallback: T): T {
  try {
    const raw = sessionStorage.getItem(fullKey(key))
    if (raw === null) return fallback
    const value = JSON.parse(raw) as T
    // Un réglage ajouté par une version plus récente garde sa valeur par défaut.
    return isRecord(value) && isRecord(fallback) ? { ...fallback, ...value } : value
  } catch {
    return fallback   // stockage indisponible ou illisible
  }
}

export function writeView(key: string, value: unknown): void {
  try {
    sessionStorage.setItem(fullKey(key), JSON.stringify(value))
  } catch {
    /* stockage indisponible : le réglage vaut tant que l'écran est ouvert */
  }
}

/** À la déconnexion : la personne suivante ne retrouve pas les recherches de la précédente. */
export function forgetViews(): void {
  try {
    for (const k of Object.keys(sessionStorage)) if (k.startsWith(PREFIX)) sessionStorage.removeItem(k)
  } catch {
    /* rien à oublier */
  }
}

/** `useState` mémorisé (valeur JSON). `override` : valeur demandée par l'adresse, elle l'emporte sur la mémoire à l'ouverture. */
export function useRemembered<T>(key: string, fallback: T, override?: T | null): [T, Dispatch<SetStateAction<T>>] {
  const [value, setValue] = useState<T>(() => override ?? readView(key, fallback))
  useEffect(() => writeView(key, value), [key, value])
  return [value, useCallback((v) => setValue(v), [])]
}
