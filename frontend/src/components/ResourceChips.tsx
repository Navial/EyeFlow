import { useMemo } from 'react'
import type { Resource } from '../api/types'
import { useT } from '../i18n'
import { groupLabel, resourceIcon, GROUP_ORDER } from '../lib/icons'
import { useFilters } from '../state/filters'
import { useIconColor } from '../state/theme'
import { Icon } from './Icon'

/** Légende cliquable : les ressources par groupe (énergie, eau...) ; cliquer sur le nom d'un groupe l'affiche ou le masque en entier. */
export function ResourceChips({ resources }: { resources: Resource[] }) {
  const { hiddenResources, toggleResource, setHiddenResources } = useFilters()
  const t = useT()
  const tint = useIconColor()
  const groups = useMemo(() => {
    const m = new Map<string, Resource[]>()
    for (const r of resources) m.set(r.category, [...(m.get(r.category) ?? []), r])
    const rank = (c: string) => (GROUP_ORDER.includes(c) ? GROUP_ORDER.indexOf(c) : GROUP_ORDER.length)
    return [...m.entries()].sort(([a], [b]) => rank(a) - rank(b) || a.localeCompare(b))
  }, [resources])

  const toggleGroup = (list: Resource[]) => {
    const allShown = list.every((r) => !hiddenResources.has(r.code))
    const next = new Set(hiddenResources)
    for (const r of list) {
      if (allShown) next.add(r.code)
      else next.delete(r.code)
    }
    setHiddenResources(next)
  }

  return (
    <div className="res-chips" role="group" aria-label={t('chips.label')}>
      {groups.map(([category, list]) => {
        const shown = list.filter((r) => !hiddenResources.has(r.code)).length
        return (
          <div className="res-group" key={category} role="group" aria-label={groupLabel(category)}>
            <button className={`res-group-title${shown === 0 ? ' is-off' : ''}`} onClick={() => toggleGroup(list)}
              title={t(shown === list.length ? 'chips.hideGroup' : 'chips.showGroup', { group: groupLabel(category) })}>
              {groupLabel(category)}
              {shown > 0 && shown < list.length && <span className="res-group-count">{shown}/{list.length}</span>}
            </button>
            {list.map((r) => {
              const on = !hiddenResources.has(r.code)
              return (
                <button key={r.code} className={`res-chip${on ? ' is-on' : ''}`} aria-pressed={on} onClick={() => toggleResource(r.code)} title={`${r.name} (${r.unit})`}>
                  <span className="res-ico" style={{ color: tint(r.color) }}><Icon icon={resourceIcon(r)} size={14} stroke={2.1} /></span>
                  {r.name}
                </button>
              )
            })}
          </div>
        )
      })}
      <span className="res-actions">
        <button className="link-btn" onClick={() => setHiddenResources(new Set())}>{t('chips.all')}</button>
        <button className="link-btn" onClick={() => setHiddenResources(new Set(resources.map((r) => r.code)))}>{t('chips.none')}</button>
      </span>
    </div>
  )
}
