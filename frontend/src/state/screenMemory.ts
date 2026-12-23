import { useEffect, useLayoutEffect, useRef, type RefObject } from 'react'
import { readView, writeView } from './remember'
import { routeHref, type Route, type RouteName } from './route'

/**
 * Ce qui, dans l'adresse, dit OÙ l'on est dans un écran (la fiche ouverte, l'onglet). Le reste (ressource choisie sur Consommations, statuts des alertes…)
 * est un réglage, mémorisé par l'écran lui-même ; `new=1` (assistant de création) n'est pas repris : sa saisie est perdue de toute façon.
 */
const PLACE: Record<RouteName, readonly string[]> = {
  usine: [], consommations: ['entity'], flux: ['flow', 'step'], alerts: ['tab'], facture: [], prix: ['resource'], docs: ['page', 'lang'], admin: ['section'], settings: [],
}

/** Adresse à retrouver en revenant sur l'écran. */
export function placeOf(route: Route): string {
  const kept: Record<string, string> = {}
  for (const k of PLACE[route.name]) {
    const v = route.params.get(k)
    if (v) kept[k] = v
  }
  return routeHref(route.name, kept)
}

/** Fiche ou page ouverte, sans l'étape ni l'onglet : tant qu'elle ne change pas, on ne touche pas au défilement. */
const DETAIL = ['entity', 'flow', 'page', 'resource']
export const detailOf = (route: Route): string => DETAIL.filter((k) => PLACE[route.name].includes(k)).map((k) => route.params.get(k) ?? '').join('')

/** Lien d'un onglet : là où l'on était dans cet écran ; un second clic, une fois dessus, ramène à son début. */
export const tabHref = (name: RouteName, current: RouteName): string => (name === current ? routeHref(name) : readView(`place.${name}`, routeHref(name)))

const SCROLLERS = ['', '.docs-side', '.docs-content']   // '' = la zone principale elle-même

/** Retient l'adresse et le défilement de chaque écran, et les rend au retour. `ready` : la zone principale est affichée (données de base reçues). */
export function useScreenMemory(route: Route, main: RefObject<HTMLElement | null>, ready: boolean): void {
  const place = placeOf(route)
  const current = useRef({ place, restoring: false })
  const last = useRef<Route | null>(null)
  useEffect(() => writeView(`place.${route.name}`, place), [route.name, place])

  useEffect(() => {
    const el = main.current
    if (!el) return
    const on = (e: Event) => {
      const i = SCROLLERS.findIndex((s) => (s === '' ? e.target === el : (e.target as Element).matches?.(s)))
      if (i < 0 || current.current.restoring) return
      const tops = readView<number[]>(`scroll.${current.current.place}`, [])
      writeView(`scroll.${current.current.place}`, SCROLLERS.map((_, k) => (k === i ? (e.target as Element).scrollTop : tops[k] ?? 0)))
    }
    el.addEventListener('scroll', on, true)
    return () => el.removeEventListener('scroll', on, true)
  })

  useLayoutEffect(() => {
    const el = main.current
    if (!el) return
    const before = last.current
    last.current = route
    current.current = { place, restoring: false }
    // Entrée d'historique déjà visitée : retour arrière ou rechargement. Un lien vers une fiche, lui, l'ouvre en haut.
    const back = (window.history.state as { seen?: boolean } | null)?.seen === true
    window.history.replaceState({ ...(window.history.state as object | null), seen: true }, '')
    if (route.params.has('section')) return                      // l'écran va lui-même à la rubrique demandée
    const same = before !== null && before.name === route.name
    if (same && !back && detailOf(before) === detailOf(route)) return
    const saved = back || detailOf(route) === '' ? readView<number[]>(`scroll.${place}`, []) : []
    const goal = SCROLLERS.map((s, i) => ({ s, top: saved[i] ?? 0 })).filter(({ s, top }) => top > 0 || (s !== '.docs-side' && before !== null))
    current.current.restoring = true
    // Le contenu arrive parfois après (requête, images) : on réessaie un court moment, et on s'arrête dès que la personne défile elle-même.
    let left = 20
    const step = () => {
      const missing = goal.filter(({ s, top }) => {
        const box = s === '' ? el : el.querySelector(s)
        if (box) box.scrollTop = top
        return top > 0 && (!box || Math.abs(box.scrollTop - top) > 2)
      })
      if (missing.length === 0 || --left <= 0) stop()
    }
    const stop = () => {
      window.clearInterval(timer)
      for (const ev of ['wheel', 'touchstart', 'keydown', 'pointerdown']) window.removeEventListener(ev, stop, true)
      window.setTimeout(() => { if (current.current.place === place) current.current.restoring = false }, 50)
    }
    const timer = window.setInterval(step, 100)
    for (const ev of ['wheel', 'touchstart', 'keydown', 'pointerdown']) window.addEventListener(ev, stop, true)
    step()
    return stop
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [route, ready])
}
