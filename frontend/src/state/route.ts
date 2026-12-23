import { useCallback, useEffect, useState } from 'react'

/**
 * Routage minimal par ancre : #/usine, #/consommations?resource=elec, #/flux?flow=<code>&step=valeur (ou ?new=1 : assistant de création),
 * #/alerts?tab=rules (onglets alerts|rules) ou ?status=open, #/facture, #/prix?resource=elec (?section=pleins : remplissages), #/docs?page=3&lang=fr, #/admin?section=accounts|audit|data (administration ; sans section : la première autorisée),
 * #/settings?section=hours (paramètres de l'usine : identity|region|hours|measures|danger). Pas de bibliothèque pour neuf écrans.
 * Anciennes adresses (`legacyRedirect`) : #/couches est devenu #/consommations, #/couts est devenu #/facture (mêmes paramètres) ;
 * #/alerts?tab=hours renvoie aux horaires, dans les paramètres de l'usine.
 */
export type RouteName = 'usine' | 'consommations' | 'flux' | 'alerts' | 'facture' | 'prix' | 'docs' | 'admin' | 'settings'

export interface Route {
  name: RouteName
  params: URLSearchParams
}

/** Ancienne ancre qui a changé d'adresse (`#/couches`, `#/couts`, `#/alerts?tab=hours`) : la nouvelle. Autre ancre : null. */
export function legacyRedirect(hash: string): string | null {
  const raw = hash.replace(/^#\/?/, '')
  const [path, query = ''] = raw.split('?')
  // L'écran « Couches » s'appelle « Consommations » : les liens et favoris existants gardent leurs paramètres.
  if (path === 'couches') return `#/consommations${query ? `?${query}` : ''}`
  // L'écran « Coûts » s'appelle « Facture » (décision du 07/12/2026) : même règle.
  if (path === 'couts') return `#/facture${query ? `?${query}` : ''}`
  return path === 'alerts' && new URLSearchParams(query).get('tab') === 'hours' ? '#/settings?section=hours' : null
}

/** Écran demandé par une ancre (`#/admin`, `#/consommations?resource=elec`...) ; toute ancre inconnue ou absente donne l'écran Usine. */
export function parseRoute(hash: string): Route {
  const target = legacyRedirect(hash)
  if (target) return parseRoute(target)
  const raw = hash.replace(/^#\/?/, '')
  const [path, query = ''] = raw.split('?')
  const name: RouteName = path === 'consommations' ? 'consommations' : path === 'flux' ? 'flux' : path === 'alerts' ? 'alerts' : path === 'facture' ? 'facture' : path === 'prix' ? 'prix' : path === 'docs' ? 'docs' : path === 'admin' ? 'admin' : path === 'settings' ? 'settings' : 'usine'
  return { name, params: new URLSearchParams(query) }
}

/** Ancre d'un écran (`#/flux?flow=a%3Eb`) : pour un lien `<a href>` ou une affectation de `window.location.hash`. */
export function routeHref(name: RouteName, params?: Record<string, string>): string {
  const qs = params && Object.keys(params).length > 0 ? `?${new URLSearchParams(params).toString()}` : ''
  return `#/${name}${qs}`
}

/** Section « Pleins et livraisons » de l'écran Prix (pleins et livraisons à chiffrer) : `#/prix?section=pleins`, avec ou sans ressource choisie. */
export const REFILLS_SECTION = 'pleins'
export function refillsHref(resource?: string): string {
  return routeHref('prix', resource ? { resource, section: REFILLS_SECTION } : { section: REFILLS_SECTION })
}

/** Route de l'ancre courante ; une ancienne adresse est réécrite sur place (sans entrée d'historique : le retour arrière ne reboucle pas). */
const parse = (): Route => {
  const target = legacyRedirect(window.location.hash)
  if (target) window.history.replaceState(null, '', target)
  return parseRoute(window.location.hash)
}

/** Aligne l'adresse sur un réglage qu'on vient de changer à la main (sinon un rechargement reviendrait à celui du lien d'origine), sans changer d'écran. */
export function replaceHash(name: RouteName, params?: Record<string, string>): void {
  window.history.replaceState(window.history.state, '', routeHref(name, params))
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
