import { useState, type FormEvent } from 'react'
import { ApiError } from '../../api/client'
import { useCreateProject } from '../../api/queries'
import type { Project } from '../../api/types'
import { Dialog } from '../../components/Dialog'
import { TextField } from '../../components/Form'
import { useT, type TKey } from '../../i18n'
import { useProject } from '../../state/project'
import { createBody } from './model'

/** Message traduit d'un refus du serveur, d'après son `code` (le détail du serveur s'affiche à part, tel quel). */
const ERROR_KEYS: Record<string, TKey> = {
  config_invalid: 'edit.error.configInvalid',
  edit_conflict: 'edit.error.conflict',
  not_found: 'edit.error.notFound',
  edit_disabled: 'edit.error.disabled',
  edit_invalid: 'edit.error.invalid',
  validation_error: 'edit.error.invalid',
}

/** Création d'un projet (une autre usine) : vide, ou avec toutes les ressources et / ou toutes les machines d'un projet existant. */
export function ProjectDialog({ onClose, onCreated }: { onClose: () => void; onCreated: (p: Project) => void }) {
  const t = useT()
  const { projects } = useProject()
  const create = useCreateProject()
  const [name, setName] = useState('')
  const [from, setFrom] = useState('')           // '' = rien : projet vide
  const [resources, setResources] = useState(true)
  const [machines, setMachines] = useState(true)
  const [problem, setProblem] = useState<string | null>(null)

  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    if (!name.trim()) { setProblem(t('project.nameRequired')); return }
    setProblem(null)
    create.mutate(createBody(name, from, resources, machines), { onSuccess: onCreated })
  }

  const err = create.error as ApiError | null
  const key = err ? ERROR_KEYS[err.code] : undefined
  const message = problem ?? (err ? (key ? t(key) : err.message) : null)
  const errors = err ? (err.errors.length ? err.errors : err.detail && key !== 'edit.error.configInvalid' ? [err.detail] : []) : []

  return (
    <Dialog title={t('project.dialog.title')} onClose={onClose} dismissOnBackdrop={false}>
      <form className="modal-form project-form" onSubmit={onSubmit}>
        <div className="modal-body">
          <TextField label={t('project.name')} value={name} onChange={setName} maxLength={80} autoComplete="off" hint={t('project.nameHint')} />
          <div className="form-field">
            <label htmlFor="project-from">{t('project.copyFrom')}</label>
            <select id="project-from" value={from} onChange={(e) => setFrom(e.target.value)}>
              <option value="">{t('project.copyNone')}</option>
              {projects.map((p) => <option key={p.code} value={p.code}>{p.name}</option>)}
            </select>
          </div>
          {from !== '' && (
            <fieldset className="project-copy">
              <legend>{t('project.copyWhat')}</legend>
              <label className="check"><input type="checkbox" checked={resources} onChange={(e) => setResources(e.target.checked)} />{t('project.copyResources')}</label>
              <label className="check"><input type="checkbox" checked={machines} onChange={(e) => setMachines(e.target.checked)} />{t('project.copyEquipment')}</label>
              <p className="muted">{t('project.copyNote')}</p>
            </fieldset>
          )}
        </div>
        <footer className="modal-foot">
          {message && (
            <div className="form-error" role="alert">
              <b>{message}</b>
              {errors.length > 0 && <ul>{errors.map((x) => <li key={x}>{x}</li>)}</ul>}
            </div>
          )}
          <div className="modal-actions">
            <span className="muted modal-note">{t('project.note')}</span>
            <button type="button" className="btn" onClick={onClose}>{t('edit.cancel')}</button>
            <button type="submit" className="btn btn-solid" disabled={create.isPending}>{create.isPending ? t('project.creating') : t('project.create')}</button>
          </div>
        </footer>
      </form>
    </Dialog>
  )
}
