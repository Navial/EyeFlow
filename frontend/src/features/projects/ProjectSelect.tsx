import { Check, ChevronDown, Factory, Plus, Settings } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { useAuth, useCan } from '../../auth/AuthContext'
import { canReadData } from '../../auth/model'
import { Icon } from '../../components/Icon'
import { useT } from '../../i18n'
import { useProject } from '../../state/project'
import { useEditor } from '../edit/EditContext'
import { codeToStore, isCurrent } from './model'

/** Menu des projets (usines), à gauche de « Zones et machines » : choisir l'usine affichée, ou en créer une. */
export function ProjectSelect() {
  const t = useT()
  const { project, setProject, projects } = useProject()
  const { openProject } = useEditor()
  const canCreate = useCan('config.edit')
  const canSettings = canReadData(useAuth().state)
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const onDown = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false) }
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('mousedown', onDown, true)
    document.addEventListener('keydown', onKey)
    return () => { document.removeEventListener('mousedown', onDown, true); document.removeEventListener('keydown', onKey) }
  }, [open])

  const current = projects.find((p) => isCurrent(project, p))
  // Rien à choisir et rien à créer : pas de menu.
  if (projects.length < 2 && !canCreate) return null

  return (
    <div className="tree-select project-select" ref={box}>
      <button className="btn select-btn" aria-haspopup="menu" aria-expanded={open} aria-label={t('project.label')} title={t('project.label')}
        onClick={() => setOpen((o) => !o)}>
        <Icon icon={Factory} size={16} />
        <span className="project-name">{current?.name ?? t('project.button')}</span>
        <ChevronDown className="chev" size={13} strokeWidth={2.6} aria-hidden="true" />
      </button>
      {open && (
        <div className="popover menu" role="menu" aria-label={t('project.label')}>
          {projects.map((p) => (
            <button key={p.code} role="menuitemradio" aria-checked={isCurrent(project, p)} className={`menu-item project-item${isCurrent(project, p) ? ' is-current' : ''}`}
              onClick={() => { setOpen(false); if (!isCurrent(project, p)) setProject(codeToStore(p)) }}>
              <span><b>{p.name}</b>{p.is_default && <em>{t('project.default')}</em>}</span>
              {isCurrent(project, p) && <Icon icon={Check} size={16} className="project-check" />}
            </button>
          ))}
          {canSettings && (
            <>
              <hr className="menu-sep" />
              <a role="menuitem" className="menu-item" href="#/settings" onClick={() => setOpen(false)}>
                <Icon icon={Settings} size={17} />
                <span><b>{t('settings.link')}</b></span>
              </a>
            </>
          )}
          {canCreate && (
            <>
              {!canSettings && <hr className="menu-sep" />}
              <button role="menuitem" className="menu-item" onClick={() => { setOpen(false); openProject() }}>
                <Icon icon={Plus} size={17} />
                <span><b>{t('project.new')}</b></span>
              </button>
            </>
          )}
        </div>
      )}
    </div>
  )
}
