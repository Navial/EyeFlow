import { useId, useMemo, useState, type FormEvent } from 'react'
import { ApiError } from '../../api/client'
import { useCreateProject } from '../../api/queries'
import type { Project } from '../../api/types'
import { Dialog } from '../../components/Dialog'
import { TextField } from '../../components/Form'
import { useT, type TKey } from '../../i18n'
import { useProject } from '../../state/project'
import { CURRENCIES, browserTimeZone, isCurrencyCode, isKnownTimeZone, isListedCurrency, isNameTaken, normalizeCurrency, timeZoneChoices } from '../settings/model'
import { useSiteSettings } from '../../api/settings'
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
  const regionId = useId()

  // Région : par défaut celle du projet source, sinon celle du projet affiché ; la personne peut la changer (elle ne se change plus après la création).
  const here = useSiteSettings()
  const source = useSiteSettings(from || null, from !== '')
  const base = (from !== '' ? source.data : undefined) ?? here.data
  const [tzEdit, setTzEdit] = useState<string | null>(null)       // null : pas touché, on suit le défaut
  const [curEdit, setCurEdit] = useState<string | null>(null)
  const [curOther, setCurOther] = useState(false)                 // « Autre… » choisi dans la liste des devises
  const timezone = tzEdit ?? base?.timezone ?? browserTimeZone()
  const currency = curEdit ?? base?.currency ?? 'EUR'
  const zones = useMemo(() => timeZoneChoices([base?.timezone ?? '']), [base?.timezone])
  const otherCurrency = curOther || !isListedCurrency(currency)
  const zoneOk = isKnownTimeZone(timezone, zones)
  const currencyOk = isCurrencyCode(currency)
  const [attempted, setAttempted] = useState(false)

  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    setAttempted(true)
    if (!name.trim()) { setProblem(t('project.nameRequired')); return }
    if (!zoneOk || !currencyOk) { setProblem(null); return }
    setProblem(null)
    create.mutate(createBody(name, from, resources, machines, { timezone: timezone.trim(), currency }), { onSuccess: onCreated })
  }

  const taken = isNameTaken(create.error)           // 409 `name_taken` : affiché sous le champ du nom (NOTES_N.md §6), pas dans le pied du dialogue
  const err = taken ? null : (create.error as ApiError | null)
  const key = err ? ERROR_KEYS[err.code] : undefined
  const message = problem ?? (err ? (key ? t(key) : err.message) : null)
  const errors = err ? (err.errors.length ? err.errors : err.detail && key !== 'edit.error.configInvalid' ? [err.detail] : []) : []

  return (
    <Dialog title={t('project.dialog.title')} onClose={onClose} dismissOnBackdrop={false}>
      <form className="modal-form project-form" onSubmit={onSubmit}>
        <div className="modal-body">
          <TextField label={t('project.name')} value={name} onChange={(v) => { setName(v); if (taken) create.reset() }} maxLength={80} autoComplete="off" hint={t('project.nameHint')}
            error={taken ? t('project.nameTaken') : undefined} />
          <div className="form-field">
            <label htmlFor="project-from">{t('project.copyFrom')}</label>
            <select id="project-from" value={from} onChange={(e) => setFrom(e.target.value)}>
              <option value="">{t('project.copyNone')}</option>
              {projects.map((p) => <option key={p.code} value={p.code}>{p.name}</option>)}
            </select>
          </div>
          <div className="form-field">
            <label htmlFor={`${regionId}-tz`}>{t('project.timezone')}</label>
            <input id={`${regionId}-tz`} type="text" list={`${regionId}-zones`} value={timezone} autoComplete="off" autoCapitalize="none" spellCheck={false}
              aria-invalid={attempted && !zoneOk ? true : undefined} aria-describedby={`${regionId}-tz-hint`} onChange={(e) => setTzEdit(e.target.value)} />
            <datalist id={`${regionId}-zones`}>{zones.map((z) => <option key={z} value={z} />)}</datalist>
            <div className="field-hint" id={`${regionId}-tz-hint`}>{t('project.timezoneHint')}</div>
            {attempted && !zoneOk && <div className="field-error">{t('project.timezoneInvalid')}</div>}
          </div>
          <div className="form-field">
            <label htmlFor={`${regionId}-cur`}>{t('project.currency')}</label>
            <div className="project-currency">
              <select id={`${regionId}-cur`} value={otherCurrency ? '' : currency} aria-describedby={`${regionId}-cur-hint`}
                onChange={(e) => {
                  if (e.target.value === '') { setCurOther(true); if (isListedCurrency(currency)) setCurEdit('') }
                  else { setCurOther(false); setCurEdit(e.target.value) }
                }}>
                {CURRENCIES.map((c) => <option key={c} value={c}>{c}</option>)}
                <option value="">{t('project.currencyOther')}</option>
              </select>
              {otherCurrency && (
                <input type="text" value={currency} maxLength={3} placeholder="XXX" autoComplete="off" autoCapitalize="characters" spellCheck={false}
                  aria-label={t('project.currencyCode')} aria-invalid={attempted && !currencyOk ? true : undefined} onChange={(e) => setCurEdit(normalizeCurrency(e.target.value))} />
              )}
            </div>
            <div className="field-hint" id={`${regionId}-cur-hint`}>{t('project.currencyHint')}</div>
            {attempted && !currencyOk && <div className="field-error">{t('project.currencyInvalid')}</div>}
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
