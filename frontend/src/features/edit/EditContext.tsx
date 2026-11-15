import { X } from 'lucide-react'
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { useT } from '../../i18n'
import { useProject } from '../../state/project'
import { AddPrice } from '../prices/AddPrice'
import { ProjectDialog } from '../projects/ProjectDialog'
import { EditDialog } from './EditDialog'

/** Ce que l'on édite : `code` nul = création. */
export interface EditTarget { type: 'resource' | 'zone' | 'entity' | 'flow'; code: string | null }

/** Message affiché après un enregistrement (déjà traduit). */
export interface Notice { title: string; lines: string[] }

interface EditApi {
  open: (target: EditTarget) => void
  /** Ouvre la fenêtre de création d'un projet (une autre usine). */
  openProject: () => void
  /** Ouvre l'assistant « Ajouter un prix » pour cette ressource. */
  openPrice: (resource: string) => void
  /** Affiche un message (confirmation ou erreur) dans le bandeau du bas. */
  notify: (notice: Notice) => void
}

const Ctx = createContext<EditApi | null>(null)

/** Fenêtre d'ajout / de modification, ouverte depuis le menu « Ajouter » ou le crayon du panneau de détail. */
export function EditProvider({ children }: { children: ReactNode }) {
  const t = useT()
  const [target, setTarget] = useState<EditTarget | null>(null)
  const [notice, setNotice] = useState<Notice | null>(null)
  const [projectDialog, setProjectDialog] = useState(false)
  const [priceFor, setPriceFor] = useState<string | null>(null)
  const { setProject } = useProject()
  const open = useCallback((next: EditTarget) => { setNotice(null); setTarget(next) }, [])
  const openProject = useCallback(() => { setNotice(null); setProjectDialog(true) }, [])
  const openPrice = useCallback((resource: string) => setPriceFor(resource), [])
  const api = useMemo(() => ({ open, openProject, openPrice, notify: setNotice }), [open, openProject, openPrice])

  useEffect(() => {
    if (!notice || notice.lines.length > 0) return            // un avertissement reste affiché jusqu'à ce qu'on le ferme
    const timer = window.setTimeout(() => setNotice(null), 6000)
    return () => window.clearTimeout(timer)
  }, [notice])

  return (
    <Ctx.Provider value={api}>
      {children}
      {target && (
        <EditDialog key={`${target.type}:${target.code ?? '+'}`} target={target} onClose={() => setTarget(null)}
          onSaved={(n) => { setTarget(null); setNotice(n) }} />
      )}
      {priceFor !== null && <AddPrice key={priceFor} resource={priceFor} onClose={() => setPriceFor(null)} />}
      {projectDialog && (
        <ProjectDialog onClose={() => setProjectDialog(false)} onCreated={(p) => { setProjectDialog(false); setProject(p.code) }} />
      )}
      {notice && (
        <div className="toast" role="status">
          <div>
            <b>{notice.title}</b>
            {notice.lines.length > 0 && <ul>{notice.lines.map((l) => <li key={l}>{l}</li>)}</ul>}
          </div>
          <button className="icon-btn" onClick={() => setNotice(null)} aria-label={t('edit.dismiss')}><X size={15} aria-hidden="true" /></button>
        </div>
      )}
    </Ctx.Provider>
  )
}

export function useEditor(): EditApi {
  const v = useContext(Ctx)
  if (!v) throw new Error('useEditor hors de EditProvider')
  return v
}
