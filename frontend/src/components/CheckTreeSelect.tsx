import type { LucideIcon } from 'lucide-react'
import { ChevronDown } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { useT } from '../i18n'
import { checkState, filterItems, setVisible, type TreeItem } from '../lib/tree'
import { Icon } from './Icon'

function Checkbox({ state, label, lead, onChange }: { state: 'checked' | 'unchecked' | 'mixed'; label: string; lead?: ReactNode; onChange: (v: boolean) => void }) {
  const ref = useRef<HTMLInputElement>(null)
  useEffect(() => {
    if (ref.current) ref.current.indeterminate = state === 'mixed'
  }, [state])
  return (
    <label className="tree-label">
      <input ref={ref} type="checkbox" checked={state === 'checked'} aria-checked={state === 'mixed' ? 'mixed' : state === 'checked'}
        onChange={(e) => onChange(e.target.checked)} />
      {lead}
      <span>{label}</span>
    </label>
  )
}

type IconOf = (item: TreeItem) => LucideIcon | null

interface RowProps {
  item: TreeItem
  iconOf: IconOf
  depth: number
  hidden: ReadonlySet<string>
  folded: ReadonlySet<string>
  forceOpen: boolean
  onToggleFold: (id: string) => void
  onCheck: (item: TreeItem, v: boolean) => void
}

function Row({ item, iconOf, depth, hidden, folded, forceOpen, onToggleFold, onCheck }: RowProps) {
  const t = useT()
  const state = checkState(item, hidden)
  const glyph = iconOf(item)
  const hasKids = item.children.length > 0
  const open = forceOpen || !folded.has(item.id)
  return (
    <li className={`tree-row kind-${item.kind}`}>
      <div className="tree-line" style={{ paddingLeft: depth * 16 }}>
        {hasKids ? (
          <button className={`tree-fold${open ? ' is-open' : ''}`} onClick={() => onToggleFold(item.id)}
            aria-label={t(open ? 'filter.collapse' : 'filter.expand', { name: item.label })} aria-expanded={open}>
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round"><path d="M9 6l6 6-6 6" /></svg>
          </button>
        ) : <span className="tree-fold-space" />}
        <Checkbox state={state} label={item.label} onChange={(v) => onCheck(item, v)}
          lead={(<>
            {item.color && <span className="tree-swatch" style={{ background: item.color }} />}
            {glyph && <Icon icon={glyph} size={15} className="tree-ico" />}
          </>)} />
        {hasKids && <span className="tree-count">{item.entities.filter((c) => !hidden.has(c)).length}/{item.entities.length}</span>}
      </div>
      {hasKids && open && (
        <ul>
          {item.children.map((c) => (
            <Row key={c.id} item={c} iconOf={iconOf} depth={depth + 1} hidden={hidden} folded={folded} forceOpen={forceOpen} onToggleFold={onToggleFold} onCheck={onCheck} />
          ))}
        </ul>
      )}
    </li>
  )
}

export interface CheckTreeSelectProps {
  /** Arbre complet (la racine est une ligne « tout cocher »). */
  root: TreeItem
  /** Ce qui est MASQUÉ (les feuilles décochées). */
  hidden: ReadonlySet<string>
  onChange: (hidden: ReadonlySet<string>) => void
  /** Texte du bouton, aide de la recherche, nom accessible de la fenêtre, texte quand rien ne correspond. */
  title: string
  searchLabel: string
  ariaLabel: string
  emptyLabel: string
  buttonIcon: LucideIcon
  iconOf: IconOf
}

export function CheckTreeSelect({ root, hidden, onChange, title, searchLabel, ariaLabel, emptyLabel, buttonIcon, iconOf }: CheckTreeSelectProps) {
  const t = useT()
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [folded, setFolded] = useState<ReadonlySet<string>>(new Set())
  const box = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    const onDown = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false) }
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => { document.removeEventListener('mousedown', onDown); document.removeEventListener('keydown', onKey) }
  }, [open])

  const total = root.entities.length
  const shownCount = root.entities.filter((c) => !hidden.has(c)).length
  const view = query ? filterItems(root, query) : root

  const onCheck = (item: TreeItem, v: boolean) => onChange(setVisible(hidden, item, v))
  const onToggleFold = (id: string) => setFolded((prev) => {
    const next = new Set(prev)
    if (next.has(id)) next.delete(id)
    else next.add(id)
    return next
  })

  return (
    <div className="tree-select" ref={box}>
      <button className="btn select-btn" aria-haspopup="dialog" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        <Icon icon={buttonIcon} size={16} />
        {title}
        <span className={`count${shownCount < total ? ' is-filtered' : ''}`}>{shownCount}/{total}</span>
        <ChevronDown className="chev" size={13} strokeWidth={2.6} aria-hidden="true" />
      </button>
      {open && (
        <div className="popover" role="dialog" aria-label={ariaLabel}>
          <input className="search" type="search" placeholder={searchLabel} value={query} onChange={(e) => setQuery(e.target.value)} autoFocus />
          <div className="popover-actions">
            <button className="link-btn" onClick={() => onChange(new Set())}>{t('filter.checkAll')}</button>
            <button className="link-btn" onClick={() => onChange(new Set(root.entities))}>{t('filter.uncheckAll')}</button>
          </div>
          <div className="tree-scroll">
            {view ? (
              <ul className="tree">
                <Row item={view} iconOf={iconOf} depth={0} hidden={hidden} folded={folded} forceOpen={query !== ''} onToggleFold={onToggleFold} onCheck={onCheck} />
              </ul>
            ) : <p className="muted pad">{emptyLabel}</p>}
          </div>
        </div>
      )}
    </div>
  )
}
