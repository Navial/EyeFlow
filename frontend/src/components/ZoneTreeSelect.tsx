import { Factory, Layers, SlidersHorizontal } from 'lucide-react'
import { useMemo } from 'react'
import type { TreeNodeDto } from '../api/types'
import { useT } from '../i18n'
import { entityIcon } from '../lib/icons'
import { buildItems, zonesFirst, type TreeItem } from '../lib/tree'
import { ApiError } from '../api/client'
import { useReorder } from '../api/queries'
import { useEditor } from '../features/edit/EditContext'
import { useCanEdit } from '../features/edit/useCanEdit'
import { useFilters } from '../state/filters'
import { CheckTreeSelect } from './CheckTreeSelect'

const iconOf = (item: TreeItem) =>
  item.kind === 'entity' ? entityIcon('entity', item.icon) : item.kind === 'site' ? Factory : Layers

/** Menu à cases à cocher usine > zone > machine : cocher une zone coche toutes ses machines. */
export function ZoneTreeSelect({ tree }: { tree: TreeNodeDto }) {
  const { hiddenEntities, setHiddenEntities } = useFilters()
  const t = useT()
  const editor = useEditor()
  const canEdit = useCanEdit()
  const reorder = useReorder()
  // `t` change avec la langue : les noms sont recalculés.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const root = useMemo(() => zonesFirst(buildItems(tree)), [tree, t])
  return (
    <CheckTreeSelect root={root} hidden={hiddenEntities} onChange={setHiddenEntities} title={t('filter.zones.button')}
      searchLabel={t('filter.zones.search')} ariaLabel={t('filter.zones.label')} emptyLabel={t('filter.zones.empty')}
      buttonIcon={SlidersHorizontal} iconOf={iconOf}
      onEdit={canEdit ? (it) => editor.open(it.kind === 'zone' ? { type: 'zone', code: it.id.slice('zone:'.length) } : { type: 'entity', code: it.id }) : undefined}
      canEdit={(it) => it.kind !== 'site'}
      canReorder={(parent) => parent.id !== 'zone:_none'}
      onReorder={canEdit ? (parent, kind, ids) => {
        const zone = parent.kind === 'zone' ? parent.id.slice('zone:'.length) : undefined
        const body = kind === 'zone' ? { kind: 'zones' as const, parent: zone, codes: ids.map((id) => id.slice('zone:'.length)) }
          : { kind: 'entities' as const, parent: zone, codes: ids }
        return reorder.mutateAsync(body).catch((e: unknown) => {
          editor.notify({ title: t('filter.reorderFailed'), lines: e instanceof ApiError && e.detail ? [e.detail] : [] })
          throw e
        })
      } : undefined} />
  )
}
