import { ChevronDown } from 'lucide-react'
import { useEffect, useId, useState, type ReactNode } from 'react'
import { useT } from '../i18n'
import { Icon } from './Icon'
import { useSectionHandle } from './SortableSections'

const KEY = 'flowmon.folded.v1'

/** Rubriques repliées par cette personne (mémorisées dans ce navigateur) ; stockage indisponible : tout est ouvert. */
function readFolded(): Set<string> {
  try {
    const list: unknown = JSON.parse(localStorage.getItem(KEY) ?? '[]')
    return new Set(Array.isArray(list) ? list.filter((x): x is string => typeof x === 'string') : [])
  } catch {
    return new Set()
  }
}

function writeFolded(id: string, folded: boolean): void {
  try {
    const set = readFolded()
    if (folded) set.add(id)
    else set.delete(id)
    localStorage.setItem(KEY, JSON.stringify([...set]))
  } catch {
    /* mémorisation impossible : le choix vaut pour cette session */
  }
}

/**
 * Rubrique que l'on peut réduire à son titre. Repliée, elle montre `summary` à droite du titre : l'essentiel de la rubrique sur une ligne
 * (un chiffre, un nom), à ne donner que s'il est pertinent. `actions` (export...) n'apparaît que rubrique ouverte.
 * `id` : identifiant stable, sert à retenir le choix de la personne. `reveal` : ouvre la rubrique (lien qui y mène), sans changer ce qui est retenu.
 */
export function Collapsible({ id, title, summary, actions, as: Heading = 'h2', className = '', reveal = false, children }: {
  id: string
  title: ReactNode
  summary?: ReactNode
  actions?: ReactNode
  as?: 'h2' | 'h3'
  className?: string
  reveal?: boolean
  children: ReactNode
}) {
  const t = useT()
  const handle = useSectionHandle()
  const bodyId = useId()
  const [open, setOpen] = useState(() => !readFolded().has(id))
  const toggle = () => { writeFolded(id, open); setOpen(!open) }
  useEffect(() => { if (reveal) setOpen(true) }, [reveal])
  return (
    <section className={`fold ${className}${open ? '' : ' is-folded'}`}>
      <div className="fold-head" onClick={(e) => { if (!(e.target as HTMLElement).closest('.fold-toggle, .fold-actions, .fold-grip')) toggle() }}>
        <div className="fold-lead">
          {handle}
          <Heading className="fold-title">
            <button type="button" className="fold-toggle" aria-expanded={open} aria-controls={bodyId} onClick={toggle}
              title={open ? t('fold.collapse') : t('fold.expand')}>
              <Icon icon={ChevronDown} size={17} className="fold-chev" />
              <span>{title}</span>
            </button>
          </Heading>
        </div>
        {!open && summary && <span className="fold-summary">{summary}</span>}
        {open && actions && <div className="fold-actions">{actions}</div>}
      </div>
      <div id={bodyId} className="fold-body" hidden={!open}>{children}</div>
    </section>
  )
}
