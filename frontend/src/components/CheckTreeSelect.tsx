import { DndContext, KeyboardSensor, PointerSensor, closestCenter, useSensor, useSensors, type CollisionDetection, type DragEndEvent } from '@dnd-kit/core'
import { SortableContext, arrayMove, sortableKeyboardCoordinates, useSortable, verticalListSortingStrategy } from '@dnd-kit/sortable'
import { CSS } from '@dnd-kit/utilities'
import type { LucideIcon } from 'lucide-react'
import { ChevronDown, GripVertical, Pencil } from 'lucide-react'
import { createContext, useContext, useEffect, useRef, useState, type CSSProperties, type ReactNode, type Ref } from 'react'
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

/** Ce que le glisser-déposer donne à une ligne : son nœud, son style de déplacement et la poignée. */
interface DragProps { setNodeRef: Ref<HTMLLIElement>; style: CSSProperties; handle: ReactNode }

interface Shared {
  iconOf: IconOf
  hidden: ReadonlySet<string>
  folded: ReadonlySet<string>
  forceOpen: boolean
  onToggleFold: (id: string) => void
  onCheck: (item: TreeItem, v: boolean) => void
  /** Crayon « modifier » sur chaque ligne modifiable (absent = pas de crayon). */
  onEdit?: (item: TreeItem) => void
  /** Lignes qui ont un crayon (défaut : toutes). */
  canEdit?: (item: TreeItem) => boolean
}

/** Glisser-déposer actif : quels parents ont des enfants réordonnables, et l'ordre en attente de confirmation du serveur. */
interface ReorderApi { canReorder: (parent: TreeItem) => boolean; pending: ReadonlyMap<string, string[]> }
const ReorderCtx = createContext<ReorderApi | null>(null)

/** Identifiant d'une liste de frères : le parent et la nature des enfants (les zones et les machines se réordonnent séparément). */
const containerOf = (parent: TreeItem, kind: 'zone' | 'entity') => `${parent.id}|${kind}`
const kindOf = (item: TreeItem): 'zone' | 'entity' => (item.kind === 'entity' ? 'entity' : 'zone')

function ordered(list: TreeItem[], ids: string[] | undefined): TreeItem[] {
  if (!ids) return list
  const byId = new Map(list.map((i) => [i.id, i]))
  const first = ids.filter((id) => byId.has(id)).map((id) => byId.get(id)!)
  return [...first, ...list.filter((i) => !ids.includes(i.id))]
}

function Row({ item, depth, shared, drag }: { item: TreeItem; depth: number; shared: Shared; drag?: DragProps }) {
  const { iconOf, hidden, folded, forceOpen, onToggleFold, onCheck, onEdit, canEdit } = shared
  const t = useT()
  const state = checkState(item, hidden)
  const glyph = iconOf(item)
  const hasKids = item.children.length > 0
  const open = forceOpen || !folded.has(item.id)
  return (
    <li className={`tree-row kind-${item.kind}`} ref={drag?.setNodeRef} style={drag?.style}>
      <div className="tree-line" style={{ paddingLeft: depth * 16 }}>
        {drag?.handle}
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
        {onEdit && (!canEdit || canEdit(item)) && (
          <button className="tree-edit" onClick={() => onEdit(item)} aria-label={t('filter.edit', { name: item.label })} title={t('filter.edit', { name: item.label })}>
            <Icon icon={Pencil} size={13} />
          </button>
        )}
      </div>
      {hasKids && open && (
        <ul>
          <Children parent={item} depth={depth + 1} shared={shared} />
        </ul>
      )}
    </li>
  )
}

/** Lignes enfants d'un élément : réordonnables (poignée) quand le glisser-déposer est actif pour ce parent. */
function Children({ parent, depth, shared }: { parent: TreeItem; depth: number; shared: Shared }) {
  const reorder = useContext(ReorderCtx)
  if (!reorder || !reorder.canReorder(parent)) {
    return <>{parent.children.map((c) => <Row key={c.id} item={c} depth={depth} shared={shared} />)}</>
  }
  return (
    <>
      {(['zone', 'entity'] as const).map((kind) => {
        const id = containerOf(parent, kind)
        const kids = ordered(parent.children.filter((c) => kindOf(c) === kind), reorder.pending.get(id))
        if (kids.length === 0) return null
        return (
          <SortableContext key={kind} id={id} items={kids.map((k) => k.id)} strategy={verticalListSortingStrategy}>
            {kids.map((c) => <SortableRow key={c.id} item={c} depth={depth} shared={shared} />)}
          </SortableContext>
        )
      })}
    </>
  )
}

function SortableRow({ item, depth, shared }: { item: TreeItem; depth: number; shared: Shared }) {
  const t = useT()
  const { attributes, listeners, setNodeRef, setActivatorNodeRef, transform, transition, isDragging } = useSortable({ id: item.id })
  const style: CSSProperties = {
    transform: CSS.Translate.toString(transform ? { ...transform, x: 0, scaleX: 1, scaleY: 1 } : null), transition,
    ...(isDragging ? { position: 'relative', zIndex: 3, opacity: 0.75, background: 'var(--surface, #fff)' } : {}),
  }
  const handle = (
    <button type="button" ref={setActivatorNodeRef} className="tree-grip" {...attributes} {...listeners}
      aria-label={t('filter.drag', { name: item.label })} title={t('filter.drag', { name: item.label })}>
      <Icon icon={GripVertical} size={14} />
    </button>
  )
  return <Row item={item} depth={depth} shared={shared} drag={{ setNodeRef, style, handle }} />
}

function findItem(root: TreeItem, id: string): TreeItem | null {
  if (root.id === id) return root
  for (const c of root.children) {
    const hit = findItem(c, id)
    if (hit) return hit
  }
  return null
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
  /** Appelé par le crayon d'une ligne ; `canEdit` renvoie faux pour les lignes sans crayon (racine, groupes). Absent = aucun crayon. */
  onEdit?: (item: TreeItem) => void
  canEdit?: (item: TreeItem) => boolean
  /** Glisser-déposer : appelé avec le parent, la nature des enfants et leurs identifiants dans le nouvel ordre. Absent = pas de poignée.
   *  Renvoie une promesse : si elle échoue, l'ancien ordre revient à l'écran. */
  onReorder?: (parent: TreeItem, kind: 'zone' | 'entity', ids: string[]) => void | Promise<unknown>
  /** Parents dont les enfants se réordonnent (défaut : tous). */
  canReorder?: (parent: TreeItem) => boolean
}

/** Seuls les frères du même conteneur sont des cibles valides : sinon une ligne enfant, plus proche du centre, « gagne » et la dépose est ignorée. */
export const sameContainer: CollisionDetection = (args) => {
  const cid = (args.active.data.current?.sortable as { containerId?: string } | undefined)?.containerId
  return closestCenter({
    ...args,
    droppableContainers: args.droppableContainers.filter((d) => (d.data.current?.sortable as { containerId?: string } | undefined)?.containerId === cid),
  })
}

export function CheckTreeSelect({ root, hidden, onChange, title, searchLabel, ariaLabel, emptyLabel, buttonIcon, iconOf, onEdit, canEdit, onReorder, canReorder }: CheckTreeSelectProps) {
  const t = useT()
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [folded, setFolded] = useState<ReadonlySet<string>>(new Set())
  const box = useRef<HTMLDivElement>(null)
  const [pending, setPending] = useState<ReadonlyMap<string, string[]>>(new Map())
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  )
  useEffect(() => setPending(new Map()), [root])          // le serveur a répondu : son ordre remplace l'ordre provisoire

  useEffect(() => {
    if (!open) return
    const onDown = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false) }
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('mousedown', onDown, true)
    document.addEventListener('keydown', onKey)
    return () => { document.removeEventListener('mousedown', onDown, true); document.removeEventListener('keydown', onKey) }
  }, [open])

  const total = root.entities.length
  const shownCount = root.entities.filter((c) => !hidden.has(c)).length
  const view = query ? filterItems(root, query) : root

  const onCheck = (item: TreeItem, v: boolean) => onChange(setVisible(hidden, item, v))
  // Pas de glisser-déposer pendant une recherche : la liste affichée n'est qu'une partie des frères.
  const reorder: ReorderApi | null = onReorder && query === '' ? { canReorder: canReorder ?? (() => true), pending } : null
  const onDragEnd = ({ active, over }: DragEndEvent) => {
    const from = active.data.current?.sortable as { containerId: string; index: number; items: string[] } | undefined
    const to = over?.data.current?.sortable as { containerId: string; index: number } | undefined
    if (!onReorder || !from || !to || from.containerId !== to.containerId || from.index === to.index) return
    const ids = arrayMove(pending.get(from.containerId) ?? from.items, from.index, to.index)
    const cut = from.containerId.lastIndexOf('|')
    const parent = findItem(root, from.containerId.slice(0, cut))
    if (!parent) return
    setPending((prev) => new Map(prev).set(from.containerId, ids))
    Promise.resolve(onReorder(parent, from.containerId.slice(cut + 1) as 'zone' | 'entity', ids)).catch(() => setPending(new Map()))
  }
  const onToggleFold = (id: string) => setFolded((prev) => {
    const next = new Set(prev)
    if (next.has(id)) next.delete(id)
    else next.add(id)
    return next
  })
  const shared: Shared = { iconOf, hidden, folded, forceOpen: query !== '', onToggleFold, onCheck, onEdit: onEdit ? (it) => { setOpen(false); onEdit(it) } : undefined, canEdit }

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
              <ReorderCtx.Provider value={reorder}>
                <DndContext sensors={sensors} collisionDetection={sameContainer} onDragEnd={onDragEnd}>
                  <ul className="tree">
                    <Row item={view} depth={0} shared={shared} />
                  </ul>
                </DndContext>
              </ReorderCtx.Provider>
            ) : <p className="muted pad">{emptyLabel}</p>}
          </div>
        </div>
      )}
    </div>
  )
}
