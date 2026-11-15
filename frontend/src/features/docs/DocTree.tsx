import { DndContext, KeyboardSensor, PointerSensor, useSensor, useSensors, type DragEndEvent } from '@dnd-kit/core'
import { SortableContext, arrayMove, sortableKeyboardCoordinates, useSortable, verticalListSortingStrategy } from '@dnd-kit/sortable'
import { CSS } from '@dnd-kit/utilities'
import { ChevronRight, GripVertical } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import type { DocRow } from '../../api/types'
import { sameContainer } from '../../components/CheckTreeSelect'
import { Icon } from '../../components/Icon'
import { useT } from '../../i18n'
import { ancestorIds, buildTree, docsHref, type DocNode } from './model'

const STORE = 'flowmon.docs.open.v1'

function loadOpen(): Set<number> {
  try {
    const raw: unknown = JSON.parse(window.localStorage.getItem(STORE) ?? '[]')
    return new Set(Array.isArray(raw) ? raw.filter((x): x is number => Number.isInteger(x)) : [])
  } catch { return new Set() }
}

/**
 * Arbre des pages. Le déplacement par glisser-déposer réordonne les pages d'un même niveau (comme les menus de l'écran Usine) ;
 * pour changer de parent, le bouton « Déplacer » de la page. Les niveaux dépliés sont retenus sur cet appareil.
 */
export function DocTree({ rows, activeId, ui, canWrite, onReorder }: {
  rows: readonly DocRow[]
  activeId: number | null
  ui: string
  canWrite: boolean
  /** `beforeId` : la page sœur qui suit désormais celle-ci (null = la dernière). Une promesse refusée rétablit l'ancien ordre. */
  onReorder: (id: number, parentId: number | null, beforeId: number | null) => void | Promise<unknown>
}) {
  const [open, setOpen] = useState<Set<number>>(loadOpen)
  const [pending, setPending] = useState<ReadonlyMap<string, number[]>>(new Map())
  const tree = useMemo(() => buildTree(rows), [rows])
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  )
  useEffect(() => setPending(new Map()), [rows])        // le serveur a répondu : son ordre remplace l'ordre provisoire
  useEffect(() => { try { window.localStorage.setItem(STORE, JSON.stringify([...open])) } catch { /* stockage refusé : tant pis */ } }, [open])
  // La page affichée est toujours visible : ses parents s'ouvrent quand on y arrive (on peut ensuite les replier).
  useEffect(() => {
    if (activeId === null) return
    const parents = ancestorIds(rows, activeId)
    setOpen((prev) => (parents.every((p) => prev.has(p)) ? prev : new Set([...prev, ...parents])))
    // eslint-disable-next-line react-hooks/exhaustive-deps -- seulement quand la page change (ou que la liste arrive)
  }, [activeId, rows.length])

  const toggle = (id: number) => setOpen((prev) => {
    const next = new Set(prev)
    if (next.has(id)) next.delete(id)
    else next.add(id)
    return next
  })

  const onDragEnd = ({ active, over }: DragEndEvent) => {
    const from = active.data.current?.sortable as { containerId: string; index: number; items: number[] } | undefined
    const to = over?.data.current?.sortable as { containerId: string; index: number } | undefined
    if (!from || !to || from.containerId !== to.containerId || from.index === to.index) return
    const ids = arrayMove(pending.get(from.containerId) ?? from.items, from.index, to.index)
    const at = ids.indexOf(Number(active.id))
    const parent = from.containerId === 'root' ? null : Number(from.containerId)
    setPending((prev) => new Map(prev).set(from.containerId, ids))
    Promise.resolve(onReorder(Number(active.id), parent, ids[at + 1] ?? null)).catch(() => setPending(new Map()))
  }

  return (
    <DndContext sensors={sensors} collisionDetection={sameContainer} onDragEnd={onDragEnd}>
      <ul className="dt" role="tree">
        <Level nodes={tree} container="root" shared={{ open, toggle, activeId, ui, canWrite, pending }} depth={0} />
      </ul>
    </DndContext>
  )
}

interface Shared {
  open: ReadonlySet<number>
  toggle: (id: number) => void
  activeId: number | null
  ui: string
  canWrite: boolean
  pending: ReadonlyMap<string, number[]>
}

function Level({ nodes, container, shared, depth }: { nodes: DocNode[]; container: string; shared: Shared; depth: number }) {
  const order = shared.pending.get(container)
  const sorted = order ? [...nodes].sort((a, b) => order.indexOf(a.row.id) - order.indexOf(b.row.id)) : nodes
  return (
    <SortableContext id={container} items={sorted.map((n) => n.row.id)} strategy={verticalListSortingStrategy}>
      {sorted.map((n) => <Item key={n.row.id} node={n} shared={shared} depth={depth} />)}
    </SortableContext>
  )
}

function Item({ node, shared, depth }: { node: DocNode; shared: Shared; depth: number }) {
  const t = useT()
  const { row } = node
  const sortable = useSortable({ id: row.id, disabled: !shared.canWrite })
  const hasKids = node.children.length > 0
  const isOpen = hasKids && shared.open.has(row.id)
  const on = row.id === shared.activeId
  const style = { transform: CSS.Transform.toString(sortable.transform), transition: sortable.transition, opacity: sortable.isDragging ? 0.6 : undefined }
  return (
    <li ref={sortable.setNodeRef} style={style} role="treeitem" aria-expanded={hasKids ? isOpen : undefined} aria-selected={on}>
      <div className={`dt-line${on ? ' is-on' : ''}`} style={{ paddingLeft: 4 + depth * 14 }}>
        {shared.canWrite && (
          <button type="button" className="dt-grip" aria-label={t('docs.tree.grip', { title: row.title })} {...sortable.attributes} {...sortable.listeners}>
            <Icon icon={GripVertical} size={14} />
          </button>
        )}
        {hasKids
          ? <button type="button" className={`dt-fold${isOpen ? ' is-open' : ''}`} onClick={() => shared.toggle(row.id)} aria-label={isOpen ? t('docs.tree.close', { title: row.title }) : t('docs.tree.open', { title: row.title })}><Icon icon={ChevronRight} size={15} /></button>
          : <span className="dt-fold-space" />}
        <a className="dt-title" href={docsHref(row.id)} aria-current={on ? 'page' : undefined} title={row.title}>{row.title}</a>
        {row.lang !== shared.ui && <b className="dt-other" title={t('docs.tree.elsewhere', { lang: row.lang.toUpperCase() })}>{row.lang.toUpperCase()}</b>}
      </div>
      {isOpen && <ul role="group" className="dt-kids"><Level nodes={node.children} container={String(row.id)} shared={shared} depth={depth + 1} /></ul>}
    </li>
  )
}
