import { DndContext, KeyboardSensor, PointerSensor, closestCenter, useSensor, useSensors, type DragEndEvent } from '@dnd-kit/core'
import { SortableContext, arrayMove, sortableKeyboardCoordinates, useSortable, verticalListSortingStrategy } from '@dnd-kit/sortable'
import { CSS } from '@dnd-kit/utilities'
import { GripVertical } from 'lucide-react'
import { createContext, useContext, useState, type CSSProperties, type ReactNode } from 'react'
import { useT } from '../i18n'
import { loadOrder, saveOrder } from '../lib/sectionOrder'
import { Icon } from './Icon'

/** Poignée de déplacement d'une rubrique, lue par `Collapsible` pour l'afficher dans son en-tête. */
const HandleContext = createContext<ReactNode>(null)
export const useSectionHandle = () => useContext(HandleContext)

export type SectionDef = { id: string; label: string; node: ReactNode }

/**
 * Rubriques que la personne range comme elle veut (glisser par la poignée, ou clavier : focus sur la poignée, espace, flèches).
 * `storageKey` : où retenir l'ordre. Une rubrique qui ne s'affiche pas (rien à montrer) ne laisse aucun vide.
 */
export function SortableSections({ storageKey, sections }: { storageKey: string; sections: SectionDef[] }) {
  const defaults = sections.map((s) => s.id)
  const [order, setOrder] = useState(() => loadOrder(storageKey, defaults))
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  )
  const byId = new Map(sections.map((s) => [s.id, s]))
  const ids = loadOrderedIds(order, defaults)
  const onDragEnd = (e: DragEndEvent) => {
    if (!e.over || e.active.id === e.over.id) return
    const next = arrayMove(ids, ids.indexOf(String(e.active.id)), ids.indexOf(String(e.over.id)))
    setOrder(next)
    saveOrder(storageKey, next)
  }
  return (
    <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
      <SortableContext items={ids} strategy={verticalListSortingStrategy}>
        {ids.map((id) => {
          const s = byId.get(id)
          return s ? <SortableSection key={id} id={id} label={s.label}>{s.node}</SortableSection> : null
        })}
      </SortableContext>
    </DndContext>
  )
}

/** L'ordre en mémoire, complété par les rubriques que la liste actuelle ajoute. */
function loadOrderedIds(order: string[], defaults: string[]): string[] {
  const known = order.filter((id) => defaults.includes(id))
  return [...known, ...defaults.filter((id) => !known.includes(id))]
}

function SortableSection({ id, label, children }: { id: string; label: string; children: ReactNode }) {
  const t = useT()
  const { attributes, listeners, setNodeRef, setActivatorNodeRef, transform, transition, isDragging } = useSortable({ id })
  const style: CSSProperties = {
    transform: CSS.Translate.toString(transform ? { ...transform, x: 0, scaleX: 1, scaleY: 1 } : null), transition,
    ...(isDragging ? { position: 'relative', zIndex: 3, opacity: 0.85 } : {}),
  }
  const handle = (
    <button type="button" ref={setActivatorNodeRef} className="fold-grip" {...attributes} {...listeners}
      aria-label={t('fold.drag', { name: label })} title={t('fold.drag', { name: label })}>
      <Icon icon={GripVertical} size={16} />
    </button>
  )
  return <div ref={setNodeRef} style={style} className="sortable-section"><HandleContext.Provider value={handle}>{children}</HandleContext.Provider></div>
}
