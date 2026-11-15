import { useCallback, useEffect, useState } from 'react'

/** Routage minimal par ancre : #/usine, #/couches?resource=elec, #/couts, #/prix?resource=elec, #/docs?page=3&lang=fr, #/admin. Pas de bibliothèque pour six écrans. */
export type RouteName = 'usine' | 'couches' | 'couts' | 'prix' | 'docs' | 'admin'

export interface Route {
  name: RouteName
  params: URLSearchParams
}

/** Écran demandé par une ancre (`#/admin`, `#/couches?resource=elec`...) ; toute ancre inconnue ou absente donne l'écran Usine. */
export function parseRoute(hash: string): Route {
  const raw = hash.replace(/^#\/?/, '')
  const [path, query = ''] = raw.split('?')
  const name: RouteName = path === 'couches' ? 'couches' : path === 'couts' ? 'couts' : path === 'prix' ? 'prix' : path === 'docs' ? 'docs' : path === 'admin' ? 'admin' : 'usine'
  return { name, params: new URLSearchParams(query) }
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
    const qs = params ? `?${new URLSearchParams(params).toString()}` : ''
    window.location.hash = `/${name}${qs}`
  }, [])
  return [route, navigate]
}
