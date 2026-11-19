import { useCallback, useEffect, useState } from 'react'

/**
 * Routage minimal par ancre : #/usine, #/couches?resource=elec, #/flux?flow=<code>&step=valeur (ou ?new=1 : assistant de création),
 * #/couts, #/prix?resource=elec, #/docs?page=3&lang=fr, #/admin. Pas de bibliothèque pour sept écrans.
 */
export type RouteName = 'usine' | 'couches' | 'flux' | 'couts' | 'prix' | 'docs' | 'admin'

export interface Route {
  name: RouteName
  params: URLSearchParams
}

/** Écran demandé par une ancre (`#/admin`, `#/couches?resource=elec`...) ; toute ancre inconnue ou absente donne l'écran Usine. */
export function parseRoute(hash: string): Route {
  const raw = hash.replace(/^#\/?/, '')
  const [path, query = ''] = raw.split('?')
  const name: RouteName = path === 'couches' ? 'couches' : path === 'flux' ? 'flux' : path === 'couts' ? 'couts' : path === 'prix' ? 'prix' : path === 'docs' ? 'docs' : path === 'admin' ? 'admin' : 'usine'
  return { name, params: new URLSearchParams(query) }
}

/** Ancre d'un écran (`#/flux?flow=a%3Eb`) : pour un lien `<a href>` ou une affectation de `window.location.hash`. */
export function routeHref(name: RouteName, params?: Record<string, string>): string {
  const qs = params && Object.keys(params).length > 0 ? `?${new URLSearchParams(params).toString()}` : ''
  return `#/${name}${qs}`
}

const parse = (): Route => parseRoute(window.location.hash)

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
