import { ArrowLeft, CheckCircle2 } from 'lucide-react'
import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import { useEditable, useSaveConfig } from '../../api/queries'
import type { SourceKind } from '../../api/types'
import { ErrorText } from '../../components/ErrorText'
import { Icon } from '../../components/Icon'
import { useLang, useT, type TKey } from '../../i18n'
import { routeHref } from '../../state/route'
import { displayName } from '../edit/codes'
import { useEditor } from '../edit/EditContext'
import { Field, LossCheck, UsageControls } from '../edit/EditDialog'
import { useCanEdit } from '../edit/useCanEdit'
import { ServerError } from '../sources/ConfirmDialog'
import { SourceDialog } from '../sources/SourceDialog'
import { SourceStarter } from '../sources/SourceStarter'
import { StepNav } from './FlowSheet'
import { buildCreateBody, findExisting, newFlowProblems, type NewFlowDraft, type NewFlowProblem } from './model'

const PROBLEM_KEY: Record<NewFlowProblem, TKey> = {
  ends: 'edit.problem.flowEnds', same: 'edit.problem.flowSame', max_invalid: 'edit.problem.max', exists: 'flows.wizard.exists',
}
const WIZARD_STEPS = [
  { id: 'trajet', label: 'flows.step.trajet', sub: 'flows.step.trajet.sub' },
  { id: 'source', label: 'flows.wizard.step.source', sub: 'flows.wizard.step.source.sub' },
] as const

interface Created { code: string; name: string; unit: string }

/**
 * Assistant de création d'un flux : 1. le trajet (ressource, de, vers, usage), puis 2. une proposition immédiate d'ajouter une première source
 * (capteur, estimation, relevé manuel) ou de le faire plus tard. Réservé à la permission `config.edit`.
 */
export function FlowWizard({ onDone }: { onDone: (to: { flow: string; step?: string } | null) => void }) {
  const t = useT()
  const canEdit = useCanEdit()
  const q = useEditable(canEdit)
  const [created, setCreated] = useState<Created | null>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => { heading.current?.focus() }, [created])

  const back = <a className="fx-back" href={routeHref('flux')}><Icon icon={ArrowLeft} size={15} />{t('flows.back')}</a>
  let body
  if (!canEdit) {
    body = <div className="fx-empty"><h3>{t('flows.wizard.denied.title')}</h3><p>{t('flows.wizard.denied.text')}</p></div>
  } else if (q.isLoading) body = <p className="muted">{t('edit.loading')}</p>
  else if (q.isError || !q.data) body = <p className="form-error" role="alert"><ErrorText error={q.error} /></p>
  else if (!q.data.enabled) {
    body = <div className="fx-empty"><p><b>{t('edit.disabled')}</b></p><p className="muted">{t('edit.disabledHint')} <code>flowmon serve --config config\usine_demo.yaml</code></p></div>
  } else if (created) {
    body = <SourceStep created={created} onDone={onDone} />
  } else {
    body = <TrajetFormNew model={q.data} onCreated={setCreated} />
  }

  return (
    <div className="fx">
      {back}
      <header className="fx-sheet-head">
        <div>
          <h2 ref={heading} tabIndex={-1}>{t('edit.title.newFlow')}</h2>
          <p className="muted">{t('flows.wizard.intro')}</p>
        </div>
      </header>
      <StepNav steps={WIZARD_STEPS} current={created ? 'source' : 'trajet'} />
      <div className="fx-card fx-panel">{body}</div>
    </div>
  )
}

// ----------------------------------------------------------------------------- étape 1 : le trajet
function TrajetFormNew({ model, onCreated }: { model: NonNullable<ReturnType<typeof useEditable>['data']>; onCreated: (c: Created) => void }) {
  const t = useT()
  const { lang } = useLang()
  const save = useSaveConfig()
  const [draft, setDraft] = useState<NewFlowDraft>({
    resource: model.resources[0]?.code ?? '', from: '', to: '', loss: false, usage: 'consumption', max: '', lowPct: '', description: '',
  })
  const [attempted, setAttempted] = useState(false)
  const entities = useMemo(() => model.entities.map((e) => ({ code: e.code, name: displayName(e.name, lang, e.code) }))
    .sort((a, b) => a.name.localeCompare(b.name, lang)), [model, lang])
  const resourceName = (code: string) => displayName(model.resources.find((r) => r.code === code)?.name ?? code, lang, code)
  const unit = model.resources.find((r) => r.code === draft.resource)?.unit ?? ''
  const problems = newFlowProblems(draft, model.flows)
  const existing = findExisting(model.flows, draft)
  const set = (p: Partial<NewFlowDraft>) => setDraft((d) => ({ ...d, ...p }))

  if (model.resources.length === 0 || model.entities.length < 2) {
    return <div className="fx-empty"><p>{t(model.resources.length === 0 ? 'flows.wizard.noResources' : 'flows.wizard.noEntities')}</p></div>
  }

  const submit = (e: FormEvent) => {
    e.preventDefault()
    setAttempted(true)
    if (problems.length > 0) return
    const name = (c: string) => entities.find((x) => x.code === c)?.name ?? c
    save.mutate({ kind: 'flows', code: null, body: buildCreateBody(draft) }, {
      onSuccess: (r) => onCreated({ code: r.code, unit, name: `${resourceName(draft.resource)} : ${name(draft.from)} → ${name(draft.to)}` }),
    })
  }

  const picker = (value: string, onChange: (v: string) => void, label: TKey) => (
    <Field label={t(label)}>
      <select value={value} onChange={(e) => onChange(e.target.value)} aria-invalid={attempted && !value ? true : undefined}>
        <option value="">{t('edit.flowChoose')}</option>
        {entities.map((x) => <option key={x.code} value={x.code}>{x.name}</option>)}
      </select>
    </Field>
  )

  return (
    <form className="fx-form" onSubmit={submit} noValidate>
      <div className="fx-fields">
        <Field label={t('edit.flowResource')}>
          <select value={draft.resource} onChange={(e) => set({ resource: e.target.value })}>
            {model.resources.map((r) => <option key={r.code} value={r.code}>{resourceName(r.code)}</option>)}
          </select>
        </Field>
        <div className="ffield">
          <span className="ffield-label">{t('edit.flowKind')}</span>
          <LossCheck checked={draft.loss} onChange={(loss) => set({ loss })} />
          {draft.loss && <span className="ffield-hint">{t('edit.flowLossHint')}</span>}
        </div>
        {picker(draft.from, (from) => set({ from }), 'edit.flowFromField')}
        {picker(draft.to, (to) => set({ to }), 'edit.flowToField')}
        {!draft.loss && (
          <div className="ffield is-wide">
            <span className="ffield-label">{t('edit.flowUsageField')}</span>
            <UsageControls usage={draft.usage} max={draft.max} unit={unit} onUsage={(usage) => set({ usage })} onMax={(max) => set({ max })} />
            <span className="ffield-hint">{t('edit.flowUsageHint')}</span>
          </div>
        )}
        <Field label={t('edit.description')} wide>
          <input type="text" value={draft.description} onChange={(e) => set({ description: e.target.value })} maxLength={500} />
        </Field>
      </div>

      {existing && (
        <p className="fx-warn" role="status">
          {t('flows.wizard.exists')} <a href={routeHref('flux', { flow: existing })}>{t('flows.wizard.existsOpen')}</a>
        </p>
      )}
      {attempted && problems.filter((p) => p !== 'exists').length > 0 && (
        <div className="form-error" role="alert">
          <b>{t('edit.problems')}</b>
          <ul>{problems.filter((p) => p !== 'exists').map((p) => <li key={p}>{t(PROBLEM_KEY[p])}</li>)}</ul>
        </div>
      )}
      <ServerError error={save.error} />
      <div className="fx-actions">
        <button type="submit" className="btn btn-solid" disabled={save.isPending || existing !== null}>{save.isPending ? t('flows.wizard.creating') : t('flows.wizard.create')}</button>
        <a className="btn" href={routeHref('flux')}>{t('edit.cancel')}</a>
        <span className="muted">{t('flows.wizard.next')}</span>
      </div>
    </form>
  )
}

// ----------------------------------------------------------------------------- étape 2 : la première source
function SourceStep({ created, onDone }: { created: Created; onDone: (to: { flow: string; step?: string } | null) => void }) {
  const t = useT()
  const { notify } = useEditor()
  const [kind, setKind] = useState<SourceKind | null>(null)
  const announced = useRef(false)
  useEffect(() => {
    if (announced.current) return
    announced.current = true
    notify({ title: t('flows.wizard.created', { name: created.name }), lines: [] })
  }, [created.name, notify, t])
  return (
    <div className="fx-source-step">
      <p className="fx-done"><Icon icon={CheckCircle2} size={18} />{t('flows.wizard.created', { name: created.name })}</p>
      <h3>{t('flows.wizard.sourceTitle')}</h3>
      <p className="muted">{t('flows.wizard.sourceText')}</p>
      <SourceStarter onPick={setKind} onLater={() => onDone(null)} />
      <p className="muted fx-note">{t('flows.wizard.laterHint')}</p>
      {kind && (
        <SourceDialog flow={created.code} unit={created.unit} sources={[]} source={null} initialKind={kind} onClose={() => setKind(null)}
          onSaved={() => onDone({ flow: created.code, step: 'valeur' })} />
      )}
    </div>
  )
}
