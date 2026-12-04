import { useEffect, useId, useMemo, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { useSiteSettings, useSaveSiteSettings, useChangeTimezone, useDeleteProject, type SiteSettings } from '../../api/settings'
import { useAuth } from '../../auth/AuthContext'
import { AuthErrorText } from '../../auth/AuthErrorText'
import { canDeleteProject, canEditConfig } from '../../auth/model'
import { Dialog } from '../../components/Dialog'
import { ErrorText } from '../../components/ErrorText'
import { Notice, PasswordField } from '../../components/Form'
import { useT } from '../../i18n'
import { getLocale } from '../../i18n/core'
import { useProject } from '../../state/project'
import { routeHref } from '../../state/route'
import { HoursTab } from '../alerts/HoursTab'
import { RichEditor } from '../docs/RichEditor'
import { ServerError } from '../sources/ConfirmDialog'
import { useDocLink } from './hooks'
import {
  DESCRIPTION_MAX, NAME_MAX, PROBLEM_KEY, SECTIONS, SECTION_DESC, SECTION_TITLE, buildDeleteBody, buildIdentityBody, deleteAction, deleteAsksPassword, deleteEnabled,
  draftFromSettings, fmtPoint, identityProblems, fmtInterval, isIdentityDirty, isNameTaken, isPasswordRefusal, isSimulationRunning, parseSection, sectionId, showDanger, stepAfterBack, stepAfterContinue,
  timeZoneChoices, timezoneProblem,
  type DeleteForm, type DeleteStep, type IdentityDraft, type SettingsSection,
} from './model'

/**
 * Écran « Paramètres de l'usine » (#/settings) pour le projet affiché : identité, région et unités (lecture seule), horaires d'ouverture, mesures (lecture seule),
 * zone sensible. `?section=hours` fait défiler jusqu'à la rubrique. Chaque carte a sa phrase de description et un lien « En savoir plus » vers la documentation.
 * Enregistrement EXPLICITE par carte ; sans la permission `config.edit` tout est en lecture seule (aucun bouton d'enregistrement).
 */
export function SettingsView({ params }: { params: URLSearchParams }) {
  const t = useT()
  const q = useSiteSettings()
  const canManage = canDeleteProject(useAuth().state)
  const heading = useRef<HTMLHeadingElement>(null)
  const section = parseSection(params.get('section'))
  const data = q.data
  const danger = showDanger(data, canManage)
  const sections = SECTIONS.filter((s) => s !== 'danger' || danger)

  useEffect(() => { if (!section) heading.current?.focus() }, [section])
  // Défile jusqu'à la rubrique demandée, une fois la page affichée (les cartes n'existent qu'après le chargement).
  const ready = !!data
  useEffect(() => {
    if (!section || !ready) return
    const el = document.getElementById(sectionId(section))
    if (!el) return
    const calm = typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches
    el.scrollIntoView({ behavior: calm ? 'auto' : 'smooth', block: 'start' })
    el.focus({ preventScroll: true })
  }, [section, ready])

  return (
    <div className="fx st" aria-labelledby="st-title">
      <header className="fx-head">
        <div>
          <h2 id="st-title" tabIndex={-1} ref={heading}>{t('settings.title')}</h2>
          <p className="muted">{data ? t('settings.subtitle', { name: data.name }) : t('settings.subtitle.plain')}</p>
        </div>
      </header>
      {q.isError && !data && (
        <div className="fx-card" role="alert">
          <p className="form-error"><ErrorText error={q.error} /></p>
          <button type="button" className="btn" onClick={() => { void q.refetch() }}>{t('auth.retry')}</button>
        </div>
      )}
      {q.isLoading && <p className="muted">{t('settings.loading')}</p>}
      {data && (
        <>
          <nav aria-label={t('settings.nav')}>
            <ul className="al-tabs st-nav">
              {sections.map((s) => (
                <li key={s}><a href={routeHref('settings', { section: s })} aria-current={s === section ? 'location' : undefined}>{t(SECTION_TITLE[s])}</a></li>
              ))}
            </ul>
          </nav>
          <IdentityCard settings={data} />
          <RegionCard settings={data} />
          <HoursCard />
          <MeasuresCard settings={data} />
          {danger && <DangerCard settings={data} />}
        </>
      )}
    </div>
  )
}

/** Cadre commun d'une rubrique : titre, phrase de description (visible, pas dans une bulle) et lien « En savoir plus ». */
function Card({ section, tone, children }: { section: SettingsSection; tone?: 'danger'; children: ReactNode }) {
  const t = useT()
  const doc = useDocLink()
  return (
    <section id={sectionId(section)} tabIndex={-1} className={`fx-card st-card${tone ? ` is-${tone}` : ''}`} aria-labelledby={`${sectionId(section)}-title`}>
      <header className="st-card-head">
        <h3 id={`${sectionId(section)}-title`}>{t(SECTION_TITLE[section])}</h3>
        <p className="muted st-desc">
          {t(SECTION_DESC[section])} <a className="st-more" href={doc}>{t('settings.learnMore')}</a>
        </p>
      </header>
      {children}
    </section>
  )
}

// ----------------------------------------------------------------------------- 1. identité
function IdentityCard({ settings }: { settings: SiteSettings }) {
  const t = useT()
  const mayEdit = canEditConfig(useAuth().state)
  const canEdit = mayEdit && settings.editable
  const readOnlyNoFile = mayEdit && !settings.editable
  const save = useSaveSiteSettings()
  const id = useId()
  const [draft, setDraft] = useState<IdentityDraft>(() => draftFromSettings(settings))
  const [attempted, setAttempted] = useState(false)
  // Clé de l'éditeur de description : il ne lit son texte qu'à l'ouverture, on le recrée quand le brouillon repart de la version du serveur.
  const [editorKey, setEditorKey] = useState(0)
  // Le serveur a changé le nom ou la description (enregistrement, ou autre personne) : le brouillon repart de ce qu'il a. Fait pendant l'affichage
  // (et non par une clé) pour que le « Enregistré » de la sauvegarde qui vient d'aboutir reste visible.
  const signature = JSON.stringify([settings.name, settings.description])
  const [seen, setSeen] = useState(signature)
  if (signature !== seen) { setSeen(signature); setDraft(draftFromSettings(settings)); setAttempted(false); setEditorKey((k) => k + 1) }

  const problems = identityProblems(draft)
  const dirty = isIdentityDirty(settings, draft)
  const count = draft.description.length
  const taken = isNameTaken(save.error)                      // 409 `name_taken` : affiché sous le champ du nom, pas dans l'encadré d'erreur
  const submit = (e: FormEvent) => {
    e.preventDefault()
    setAttempted(true)
    if (problems.length > 0 || !dirty) return
    save.mutate(buildIdentityBody(settings, draft))
  }
  const discard = () => { setDraft(draftFromSettings(settings)); setAttempted(false); setEditorKey((k) => k + 1); save.reset() }
  const nameProblem = problems.find((p) => p === 'nameRequired' || p === 'nameLength')
  const nameError = taken ? t('project.nameTaken') : attempted && nameProblem ? t(PROBLEM_KEY[nameProblem], { max: NAME_MAX }) : null
  const nameId = `${id}-name`

  return (
    <Card section="identity">
      <form className="st-form fx-form" onSubmit={submit} noValidate>
        {readOnlyNoFile && <Notice tone="info">{t('settings.identity.noFile')}</Notice>}
        {!canEdit && !readOnlyNoFile && <p className="muted fx-note">{t('settings.readonly')}</p>}
        <dl className="st-facts">
          <div><dt>{t('settings.identity.code')}</dt><dd><code>{settings.code}</code></dd></div>
          {settings.is_default && <div><dt>{t('settings.identity.kind')}</dt><dd><span className="tag st-tag">{t('settings.identity.default')}</span></dd></div>}
        </dl>
        <div className="ffield st-name-field">
          <label className="ffield-label" htmlFor={nameId}>{t('settings.identity.name')}</label>
          <input id={nameId} type="text" value={draft.name} maxLength={NAME_MAX + 40} disabled={!canEdit} autoComplete="off"
            aria-invalid={nameError ? true : undefined} aria-describedby={[canEdit ? `${nameId}-hint` : '', nameError ? `${nameId}-err` : ''].filter(Boolean).join(' ') || undefined}
            onChange={(e) => { setDraft((d) => ({ ...d, name: e.target.value })); if (taken) save.reset() }} />
          {canEdit && <span className="ffield-hint" id={`${nameId}-hint`}>{t('settings.identity.nameHint', { max: NAME_MAX })}</span>}
          {nameError && <span className="field-error" id={`${nameId}-err`} role="alert">{nameError}</span>}
        </div>
        <div className="ffield st-desc-field">
          <span className="ffield-label" id={`${id}-desc`}>{t('settings.identity.description')}</span>
          {settings.description === null && !canEdit
            ? <p className="muted">{t('settings.identity.noDescription')}</p>
            : (
              <div className="st-rich" role="group" aria-labelledby={`${id}-desc`}>
                <RichEditor key={editorKey} value={draft.description} editable={canEdit} placeholder={t('settings.identity.descriptionPlaceholder')}
                  onChange={(md) => setDraft((d) => ({ ...d, description: md }))} />
              </div>
            )}
          {canEdit && (
            <span className={`ffield-hint st-count${count > DESCRIPTION_MAX ? ' is-over' : ''}`} aria-live="polite">
              {t('settings.identity.count', { n: count, max: DESCRIPTION_MAX })}
            </span>
          )}
        </div>
        {canEdit && (
          <>
            {attempted && problems.length > 0 && (
              <div className="form-error" role="alert"><ul>{problems.map((p) => <li key={p}>{t(PROBLEM_KEY[p], { max: p === 'descriptionLength' ? DESCRIPTION_MAX : NAME_MAX })}</li>)}</ul></div>
            )}
            {!taken && <ServerError error={save.error} />}
            <div className="fx-actions">
              <button type="submit" className="btn btn-solid" disabled={save.isPending || !dirty}>{save.isPending ? t('edit.saving') : t('edit.save')}</button>
              <button type="button" className="btn btn-quiet" disabled={save.isPending || !dirty} onClick={discard}>{t('edit.cancel')}</button>
              {!dirty && save.isSuccess && <span className="fx-saved" role="status">{t('settings.identity.saved')}</span>}
              {!dirty && !save.isSuccess && <span className="muted">{t('alerts.rule.unchanged')}</span>}
            </div>
          </>
        )}
      </form>
    </Card>
  )
}

// ----------------------------------------------------------------------------- 2. région et unités (lecture seule)
/** Nom de la devise dans la langue courante (« euro »), ou null si le navigateur ne la connaît pas. */
function currencyName(code: string): string | null {
  try {
    const n = new Intl.DisplayNames(getLocale(), { type: 'currency' }).of(code)
    return n && n !== code ? n : null
  } catch {
    return null
  }
}

function RegionCard({ settings }: { settings: SiteSettings }) {
  const t = useT()
  const canEdit = canEditConfig(useAuth().state) && settings.editable
  const cname = currencyName(settings.currency)
  return (
    <Card section="region">
      <dl className="st-facts">
        {!canEdit && <div><dt>{t('settings.region.timezone')}</dt><dd>{settings.timezone}</dd></div>}
        <div><dt>{t('settings.region.currency')}</dt><dd>{settings.currency}{cname ? ` · ${cname}` : ''}</dd></div>
      </dl>
      {canEdit && <TimezoneField settings={settings} />}
      <p className="al-tz" role="note">{t('settings.region.fixed')}</p>
    </Card>
  )
}

/** Fuseau horaire modifiable : champ avec liste, puis un dialogue qui dit ce que le changement fait avant de l'appliquer. */
function TimezoneField({ settings }: { settings: SiteSettings }) {
  const t = useT()
  const id = useId()
  const change = useChangeTimezone()
  const zones = useMemo(() => timeZoneChoices([settings.timezone]), [settings.timezone])
  const [edit, setEdit] = useState<string | null>(null)
  const [open, setOpen] = useState(false)
  const draft = edit ?? settings.timezone
  const problem = timezoneProblem(settings.timezone, draft, zones)
  const shownProblem = problem === 'invalid' && draft.trim() !== '' ? t('settings.timezone.invalid') : null
  return (
    <div className="ffield st-tz-field">
      <label className="ffield-label" htmlFor={`${id}-tz`}>{t('settings.region.timezone')}</label>
      <div className="st-tz-row">
        <input id={`${id}-tz`} type="text" list={`${id}-zones`} value={draft} autoComplete="off" autoCapitalize="none" spellCheck={false}
          aria-invalid={shownProblem ? true : undefined} aria-describedby={`${id}-tz-hint${shownProblem ? ` ${id}-tz-err` : ''}`}
          onChange={(e) => { setEdit(e.target.value); if (change.isSuccess || change.isError) change.reset() }} />
        <datalist id={`${id}-zones`}>{zones.map((z) => <option key={z} value={z} />)}</datalist>
        <button type="button" className="btn btn-solid" disabled={problem !== null || change.isPending} onClick={() => setOpen(true)}>{t('settings.timezone.change')}</button>
        {edit !== null && edit !== settings.timezone && <button type="button" className="btn btn-quiet" onClick={() => { setEdit(null); change.reset() }}>{t('edit.cancel')}</button>}
      </div>
      <span className="ffield-hint" id={`${id}-tz-hint`}>{t('settings.timezone.hint')}</span>
      {shownProblem && <span className="field-error" id={`${id}-tz-err`} role="alert">{shownProblem}</span>}
      {change.isSuccess && edit === null && <span className="fx-saved" role="status">{t('settings.timezone.saved')}</span>}
      {open && (
        <TimezoneDialog settings={settings} to={draft.trim()} pending={change.isPending} error={change.error}
          onClose={() => { if (!change.isPending) { setOpen(false); change.reset() } }}
          onConfirm={() => change.mutate(draft.trim(), { onSuccess: () => { setOpen(false); setEdit(null) } })} />
      )}
    </div>
  )
}

/** Avertissement avant de changer de fuseau : tout ce qui est redécoupé ou recalculé, et ce qui ne bouge pas. */
function TimezoneDialog({ settings, to, pending, error, onClose, onConfirm }: {
  settings: SiteSettings; to: string; pending: boolean; error: unknown; onClose: () => void; onConfirm: () => void
}) {
  const t = useT()
  const submit = (e: FormEvent) => { e.preventDefault(); if (!pending) onConfirm() }
  return (
    <Dialog title={t('settings.timezone.dialog.title')} onClose={onClose} dismissOnBackdrop={false}>
      <form className="dialog-body st-tz-dialog" onSubmit={submit} noValidate>
        <p>{t('settings.timezone.dialog.intro', { from: settings.timezone, to })}</p>
        <ul>
          <li>{t('settings.timezone.dialog.days')}</li>
          <li>{t('settings.timezone.dialog.hours')}</li>
          <li>{t('settings.timezone.dialog.estimates')}</li>
          <li>{t('settings.timezone.dialog.dates')}</li>
          <li>{t('settings.timezone.dialog.unchanged')}</li>
          {settings.simulated && <li>{t('settings.timezone.dialog.simulated')}</li>}
        </ul>
        <p>{t('settings.timezone.dialog.undo')}</p>
        {isSimulationRunning(error) ? <Notice tone="error">{t('settings.timezone.err.simulation_running')}</Notice> : <ServerError error={error} />}
        <div className="dialog-actions">
          <button type="button" className="btn" disabled={pending} onClick={onClose}>{t('common.cancel')}</button>
          <button type="submit" className="btn btn-primary" disabled={pending} data-autofocus>{pending ? t('settings.timezone.dialog.changing') : t('settings.timezone.dialog.confirm')}</button>
        </div>
      </form>
    </Dialog>
  )
}

// ----------------------------------------------------------------------------- 3. horaires d'ouverture
function HoursCard() {
  return (
    <Card section="hours">
      <HoursTab />
    </Card>
  )
}

// ----------------------------------------------------------------------------- 4. mesures (lecture seule)
function MeasuresCard({ settings }: { settings: SiteSettings }) {
  const t = useT()
  const every = fmtInterval(settings.sampling_interval_minutes)
  const from = fmtPoint(settings.data_start, settings.timezone)
  const to = fmtPoint(settings.data_end, settings.timezone)
  return (
    <Card section="measures">
      <dl className="st-facts">
        <div><dt>{t('settings.measures.interval')}</dt><dd>{every ?? t('settings.measures.unknown')}</dd></div>
        <div>
          <dt>{t('settings.measures.period')}</dt>
          <dd>{from && to ? t('settings.measures.range', { from, to }) : t('settings.measures.none')}</dd>
        </div>
        <div><dt>{t('settings.measures.zone')}</dt><dd>{settings.timezone}</dd></div>
      </dl>
      {settings.simulated && <p className="st-sim"><span className="sim-pill" title={t('app.simulatedHint')}>{t('app.simulated')}</span></p>}
    </Card>
  )
}

// ----------------------------------------------------------------------------- 5. zone sensible
function DangerCard({ settings }: { settings: SiteSettings }) {
  const t = useT()
  const [open, setOpen] = useState(false)
  return (
    <Card section="danger" tone="danger">
      <div className="fx-actions">
        <button type="button" className="btn btn-danger" onClick={() => setOpen(true)}>{t('settings.danger.button')}</button>
      </div>
      {open && <DeleteDialog settings={settings} onClose={() => setOpen(false)} />}
    </Card>
  )
}

/**
 * Suppression en DEUX ÉTAPES dans le même dialogue (NOTES_O.md §9.3) : 1 = récapitulatif + code de l'usine, « Continuer » ; 2 = « Dernière confirmation » avec
 * le mot de passe du compte (vérifié par le serveur), « Retour » / « Supprimer définitivement ». Sans authentification (`--no-auth`) l'étape 2 n'existe pas.
 * La logique (étapes, boutons actifs, corps envoyé) est pure : `model.ts`.
 */
function DeleteDialog({ settings, onClose }: { settings: SiteSettings; onClose: () => void }) {
  const t = useT()
  const { setProject } = useProject()
  const del = useDeleteProject()
  const asksPassword = deleteAsksPassword(useAuth().state)
  const [step, setStep] = useState<DeleteStep>('code')
  const [typed, setTyped] = useState('')
  const [password, setPassword] = useState('')
  const codeInput = useRef<HTMLInputElement>(null)
  const passwordInput = useRef<HTMLInputElement>(null)
  const id = useId()
  const code = settings.project
  const form: DeleteForm = { step, code, typed, password, asksPassword, pending: del.isPending }
  const action = deleteAction(step, asksPassword)
  const from = fmtPoint(settings.data_start, settings.timezone)
  const to = fmtPoint(settings.data_end, settings.timezone)

  // Le focus suit l'étape (Dialog ne le place qu'à l'ouverture) : champ du mot de passe à l'étape 2, code à l'étape 1 au retour.
  const first = useRef(true)
  useEffect(() => {
    if (first.current) { first.current = false; return }
    ;(step === 'password' ? passwordInput : codeInput).current?.focus()
  }, [step])

  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (!deleteEnabled(form)) return
    if (action === 'continue') { setStep(stepAfterContinue(form)); return }
    del.mutate({ code, body: buildDeleteBody(form) }, {
      onSuccess: () => {
        // Retour à l'usine par défaut : le changement de projet remonte tout l'écran et relit les données du projet par défaut.
        window.location.hash = routeHref('usine').slice(1)
        setProject(null)
      },
      onError: () => { setPassword(''); passwordInput.current?.focus() },   // mot de passe refusé (ou autre échec) : on reste à l'étape 2, champ vidé
    })
  }
  const back = () => { del.reset(); setPassword(''); setStep(stepAfterBack()) }
  const title = step === 'password' ? t('settings.danger.dialog.final.title') : t('settings.danger.dialog.title', { name: settings.name })
  return (
    <Dialog title={title} onClose={() => { if (!del.isPending) onClose() }} dismissOnBackdrop={false}>
      <form className="dialog-body st-delete" onSubmit={submit} noValidate>
        {step === 'code' ? (
          <>
            <p>{t('settings.danger.dialog.intro')}</p>
            <ul>
              <li>{t('settings.danger.dialog.measures')}</li>
              <li>{t('settings.danger.dialog.config')}</li>
              <li>{t('settings.danger.dialog.file')}</li>
            </ul>
            {from && to && <p>{t('settings.danger.dialog.period', { from, to })}</p>}
            <p><b>{t('settings.danger.dialog.irreversible')}</b></p>
            <div className="form-field">
              <label htmlFor={`${id}-code`}>{t('settings.danger.dialog.type', { code })}</label>
              <input id={`${id}-code`} ref={codeInput} type="text" value={typed} autoComplete="off" autoCapitalize="none" autoCorrect="off" spellCheck={false} data-autofocus
                onChange={(e) => setTyped(e.target.value)} />
            </div>
          </>
        ) : (
          <>
            <p>{t('settings.danger.dialog.final.text', { name: settings.name })}</p>
            <PasswordField label={t('settings.danger.dialog.password')} value={password} onChange={setPassword} autoComplete="current-password"
              inputRef={passwordInput} data-autofocus required />
          </>
        )}
        {step === 'password' && isPasswordRefusal(del.error)
          ? <Notice tone="error"><AuthErrorText error={del.error} context="password" /></Notice>
          : <ServerError error={del.error} />}
        <div className="dialog-actions">
          {step === 'password'
            ? <button type="button" className="btn" disabled={del.isPending} onClick={back}>{t('common.back')}</button>
            : <button type="button" className="btn" disabled={del.isPending} onClick={onClose}>{t('common.cancel')}</button>}
          <button type="submit" className={action === 'continue' ? 'btn btn-primary' : 'btn btn-danger'} disabled={!deleteEnabled(form)}>
            {action === 'continue' ? t('settings.danger.dialog.continue') : del.isPending ? t('settings.danger.dialog.deleting') : t('settings.danger.dialog.confirm')}
          </button>
        </div>
      </form>
    </Dialog>
  )
}
