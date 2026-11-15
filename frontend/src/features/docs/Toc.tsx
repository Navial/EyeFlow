import { useEffect, useState, type RefObject } from 'react'
import { useT } from '../../i18n'
import type { Heading } from './model'

const headingsIn = (box: HTMLElement): HTMLElement[] => [...box.querySelectorAll<HTMLElement>('.ProseMirror h2, .ProseMirror h3')]

/** Rang du titre actuellement lu : le dernier dont le haut est passé sous le bord supérieur de la zone qui défile. */
function useActiveHeading(box: RefObject<HTMLElement | null>, count: number): number {
  const [active, setActive] = useState(0)
  useEffect(() => {
    const el = box.current
    const scroller = el?.closest<HTMLElement>('.docs-content')
    if (!el || !scroller) return
    const update = () => {
      const edge = scroller.getBoundingClientRect().top + 96
      const tops = headingsIn(el).map((h) => h.getBoundingClientRect().top)
      let found = 0
      tops.forEach((top, i) => { if (top <= edge) found = i })
      setActive(found)
    }
    scroller.addEventListener('scroll', update, { passive: true })
    const timer = window.setTimeout(update, 80)             // l'éditeur dessine son texte juste après l'affichage
    return () => { scroller.removeEventListener('scroll', update); window.clearTimeout(timer) }
  }, [box, count])
  return active
}

/** « Sur cette page » : les titres du texte, cliquables ; celui qu'on est en train de lire est marqué. */
export function Toc({ headings, box }: { headings: Heading[]; box: RefObject<HTMLElement | null> }) {
  const t = useT()
  const active = useActiveHeading(box, headings.length)
  if (headings.length < 2) return null
  const go = (index: number) => headingsIn(box.current!)[index]?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  return (
    <nav className="doc-toc" aria-label={t('docs.toc')}>
      <h2>{t('docs.toc')}</h2>
      <ul>
        {headings.map((h) => (
          <li key={h.index} className={`lv${h.level}${h.index === active ? ' is-on' : ''}`}>
            <button type="button" onClick={() => go(h.index)} aria-current={h.index === active ? 'location' : undefined}>{h.text}</button>
          </li>
        ))}
      </ul>
    </nav>
  )
}
