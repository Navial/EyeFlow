import type { MouseEvent } from 'react'

/**
 * Ligne de tableau cliquable vers `href` (`#/…`) qui se comporte comme un lien : clic = ouvrir ici, clic molette ou Ctrl+clic = nouvel onglet.
 * Les vrais liens et boutons de la ligne gardent leur propre comportement. Partout ailleurs, préférer un `<a href>`.
 */
export function rowLink(href: string) {
  const inner = (e: MouseEvent) => (e.target as HTMLElement).closest('a, button, input, select') !== null
  const newTab = () => window.open(href, '_blank', 'noopener')
  return {
    onClick: (e: MouseEvent) => {
      if (inner(e)) return
      if (e.ctrlKey || e.metaKey) newTab()
      else window.location.hash = href.slice(1)
    },
    onMouseDown: (e: MouseEvent) => { if (e.button === 1 && !inner(e)) e.preventDefault() },   // pas de défilement automatique
    onAuxClick: (e: MouseEvent) => { if (e.button === 1 && !inner(e)) newTab() },
  }
}
