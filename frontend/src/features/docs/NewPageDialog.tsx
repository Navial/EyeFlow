import { useState, type FormEvent } from 'react'
import { ApiError } from '../../api/client'
import type { DocLang, DocPage, DocRow } from '../../api/types'
import { Dialog } from '../../components/Dialog'
import { ErrorText } from '../../components/ErrorText'
import { TextField } from '../../components/Form'
import { LANGS, LANG_NAMES } from '../../i18n/core'
import { useLang, useT } from '../../i18n'
import { useCreateDoc } from './hooks'
import { ParentSelect } from './ParentSelect'

/** Nouvelle page : un titre, la page sous laquelle la ranger et la langue dans laquelle on écrit (langue source ; les autres langues en seront des traductions). */
export function NewPageDialog({ rows, parentId, onClose, onCreated }: { rows: readonly DocRow[]; parentId: number | null; onClose: () => void; onCreated: (page: DocPage) => void }) {
  const t = useT()
  const { lang: ui } = useLang()
  const create = useCreateDoc()
  const [title, setTitle] = useState('')
  const [lang, setLang] = useState<DocLang>(ui)
  const [parent, setParent] = useState<number | null>(parentId)
  const [problem, setProblem] = useState<string | null>(null)

  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    if (!title.trim()) { setProblem(t('docs.new.titleRequired')); return }
    setProblem(null)
    create.mutate({ source_lang: lang, title: title.trim(), body: '', parent_id: parent }, { onSuccess: onCreated })
  }
  const err = create.error
  return (
    <Dialog title={t('docs.new.title')} onClose={onClose} dismissOnBackdrop={false}>
      <form className="modal-form" onSubmit={onSubmit}>
        <div className="modal-body">
          <TextField label={t('docs.new.name')} value={title} onChange={setTitle} maxLength={200} autoComplete="off" />
          <ParentSelect id="doc-new-parent" label={t('docs.new.parent')} rows={rows} value={parent} onChange={setParent} />
          <div className="form-field">
            <label htmlFor="doc-new-lang">{t('docs.new.lang')}</label>
            <select id="doc-new-lang" value={lang} onChange={(e) => setLang(e.target.value as DocLang)}>
              {LANGS.map((l) => <option key={l} value={l}>{LANG_NAMES[l]}</option>)}
            </select>
            <div className="field-hint">{t('docs.new.langHint')}</div>
          </div>
        </div>
        <footer className="modal-foot">
          {(problem || err) && (
            <div className="form-error" role="alert">
              <b>{problem ?? (err instanceof ApiError && err.code === 'wiki_invalid' ? t('docs.error.invalid') : <ErrorText error={err} />)}</b>
            </div>
          )}
          <div className="modal-actions">
            <button type="button" className="btn" onClick={onClose}>{t('docs.cancel')}</button>
            <button type="submit" className="btn btn-solid" disabled={create.isPending}>{create.isPending ? t('docs.new.creating') : t('docs.new.create')}</button>
          </div>
        </footer>
      </form>
    </Dialog>
  )
}
