import { X } from 'lucide-react'
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { useT } from '../../i18n'
import { EditDialog } from './EditDialog'

/** Ce que l'on édite : `code` nul = création. */
export interface EditTarget { type: 'resource' | 'zone' | 'entity'; code: string | null }

/** Message affiché après un enregistrement (déjà traduit). */
export interface Notice { title: string; lines: string[] }

interface EditApi {
  open: (target: EditTarget) => void
}

const Ctx = createContext<EditApi | null>(null)

/** Fenêtre d'ajout / de modification, ouverte depuis le menu « Ajouter » ou le crayon du panneau de détail. */
export function EditProvider({ children }: { children: ReactNode }) {
  const t = useT()
  const [target, setTarget] = useState<EditTarget | null>(null)
  const [notice, setNotice] = useState<Notice | null>(null)
  const open = useCallback((next: EditTarget) => { setNotice(null); setTarget(next) }, [])
  const api = useMemo(() => ({ open }), [open])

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
