import { useCallback, useEffect, useState } from 'react'

/**
 * Routage minimal par ancre : #/usine, #/couches?resource=elec, #/flux?flow=<code>&step=valeur (ou ?new=1 : assistant de création),
 * #/alerts?tab=rules (onglets alerts|rules) ou ?status=open, #/couts, #/prix?resource=elec, #/docs?page=3&lang=fr, #/admin?section=accounts|audit|data (administration ; sans section : la première autorisée),
 * #/settings?section=hours (paramètres de l'usine : identity|region|hours|measures|danger). Pas de bibliothèque pour neuf écrans.
 * Ancienne adresse #/alerts?tab=hours : les horaires sont dans les paramètres de l'usine (`legacyRedirect`).
 */
export type RouteName = 'usine' | 'couches' | 'flux' | 'alerts' | 'couts' | 'prix' | 'docs' | 'admin' | 'settings'

export interface Route {
  name: RouteName
  params: URLSearchParams
}

/** Ancienne ancre qui a changé d'adresse : `#/alerts?tab=hours` (l'onglet « Horaires » a rejoint les paramètres de l'usine). Autre ancre : null. */
export function legacyRedirect(hash: string): string | null {
  const raw = hash.replace(/^#\/?/, '')
  const [path, query = ''] = raw.split('?')
  return path === 'alerts' && new URLSearchParams(query).get('tab') === 'hours' ? '#/settings?section=hours' : null
}

/** Écran demandé par une ancre (`#/admin`, `#/couches?resource=elec`...) ; toute ancre inconnue ou absente donne l'écran Usine. */
export function parseRoute(hash: string): Route {
  const target = legacyRedirect(hash)
  if (target) return parseRoute(target)
  const raw = hash.replace(/^#\/?/, '')
  const [path, query = ''] = raw.split('?')
  const name: RouteName = path === 'couches' ? 'couches' : path === 'flux' ? 'flux' : path === 'alerts' ? 'alerts' : path === 'couts' ? 'couts' : path === 'prix' ? 'prix' : path === 'docs' ? 'docs' : path === 'admin' ? 'admin' : path === 'settings' ? 'settings' : 'usine'
  return { name, params: new URLSearchParams(query) }
}

/** Ancre d'un écran (`#/flux?flow=a%3Eb`) : pour un lien `<a href>` ou une affectation de `window.location.hash`. */
export function routeHref(name: RouteName, params?: Record<string, string>): string {
  const qs = params && Object.keys(params).length > 0 ? `?${new URLSearchParams(params).toString()}` : ''
  return `#/${name}${qs}`
}

/** Route de l'ancre courante ; une ancienne adresse est réécrite sur place (sans entrée d'historique : le retour arrière ne reboucle pas). */
const parse = (): Route => {
  const target = legacyRedirect(window.location.hash)
  if (target) window.history.replaceState(null, '', target)
  return parseRoute(window.location.hash)
}

export function useRoute(): [Route, (name: RouteName, params?: Record<string, string>) => void] {
  const [route, setRoute] = useState<Route>(parse)
  useEffect(() => {
    const on = () => setRoute(parse())
    window.addEventListener('hashchange', on)
    return () => window.removeEventListener('hashchange', on)
  }, [])
  const navigate = useCallback((name: RouteName, params?: Record<string, string>) => {
    window.location.hash = routeHref(name, params).slice(1)
  }, [])
  return [route, navigate]
}
