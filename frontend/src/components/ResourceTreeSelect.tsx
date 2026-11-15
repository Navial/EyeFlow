import { Boxes, Layers } from 'lucide-react'
import { useMemo } from 'react'
import type { Resource } from '../api/types'
import { useT } from '../i18n'
import { resourceIcon } from '../lib/icons'
import { buildResourceItems, type TreeItem } from '../lib/tree'
import { ApiError } from '../api/client'
import { useReorder } from '../api/queries'
import { useEditor } from '../features/edit/EditContext'
import { useCanEdit } from '../features/edit/useCanEdit'
import { useFilters } from '../state/filters'
import { CheckTreeSelect } from './CheckTreeSelect'

const iconOf = (item: TreeItem) =>
  item.kind === 'entity' ? resourceIcon({ icon: item.icon, category: item.category ?? 'utility' }) : item.kind === 'site' ? Boxes : Layers

/** Menu à cases à cocher groupe > ressource (énergie, eau, fluides, matières) : cocher un groupe coche toutes ses ressources. */
export function ResourceTreeSelect({ resources }: { resources: Resource[] }) {
  const { hiddenResources, setHiddenResources } = useFilters()
  const t = useT()
  const editor = useEditor()
  const canEdit = useCanEdit()
  const reorder = useReorder()
  // `t` change avec la langue : libellés des groupes et de la racine recalculés.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const root = useMemo(() => buildResourceItems(resources), [resources, t])
  return (
    <CheckTreeSelect root={root} hidden={hiddenResources} onChange={setHiddenResources} title={t('filter.resources.button')}
      searchLabel={t('filter.resources.search')} ariaLabel={t('filter.resources.label')} emptyLabel={t('filter.resources.empty')}
      buttonIcon={Boxes} iconOf={iconOf}
      onEdit={canEdit ? (it) => editor.open({ type: 'resource', code: it.id }) : undefined}
      canEdit={(it) => it.kind === 'entity'}
      onReorder={canEdit ? (parent, _kind, ids) => {
        const body = parent.kind === 'site' ? { kind: 'groups' as const, codes: ids.map((id) => id.slice('group:'.length)) }
          : { kind: 'resources' as const, parent: parent.id.slice('group:'.length), codes: ids }
        return reorder.mutateAsync(body).catch((e: unknown) => {
          editor.notify({ title: t('filter.reorderFailed'), lines: e instanceof ApiError && e.detail ? [e.detail] : [] })
          throw e
        })
      } : undefined} />
  )
}
