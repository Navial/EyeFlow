import { Factory, Layers, SlidersHorizontal } from 'lucide-react'
import { useMemo } from 'react'
import type { TreeNodeDto } from '../api/types'
import { useT } from '../i18n'
import { entityIcon } from '../lib/icons'
import { buildItems, sortItems, type TreeItem } from '../lib/tree'
import { useFilters } from '../state/filters'
import { CheckTreeSelect } from './CheckTreeSelect'
import type { EntityKind } from '../api/types'

const iconOf = (item: TreeItem) =>
  item.kind === 'entity' ? entityIcon((item.entityKind ?? 'machine') as EntityKind, item.icon) : item.kind === 'site' ? Factory : Layers

/** Menu à cases à cocher usine > zone > machine : cocher une zone coche toutes ses machines. */
export function ZoneTreeSelect({ tree }: { tree: TreeNodeDto }) {
  const { hiddenEntities, setHiddenEntities } = useFilters()
  const t = useT()
  // `t` change avec la langue : l'ordre alphabétique des noms est recalculé.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const root = useMemo(() => sortItems(buildItems(tree)), [tree, t])
  return (
    <CheckTreeSelect root={root} hidden={hiddenEntities} onChange={setHiddenEntities} title={t('filter.zones.button')}
      searchLabel={t('filter.zones.search')} ariaLabel={t('filter.zones.label')} emptyLabel={t('filter.zones.empty')}
      buttonIcon={SlidersHorizontal} iconOf={iconOf} />
  )
}
