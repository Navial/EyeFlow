import { useEffect, useId, useMemo, useRef, useState, type ReactNode } from 'react'
import { useGraph } from '../../api/queries'
import { useCreateSource, useUpdateSource } from '../../api/sources'
import type { FlowSource, SourceKind, SourceMethod } from '../../api/types'
import { Dialog } from '../../components/Dialog'
import { useLang, useT, type TKey } from '../../i18n'
import { displayName } from '../edit/codes'
import { prettyUnit } from '../../lib/format'
import { ServerError } from './ConfirmDialog'
import {
  DEFAULT_DRIFT_TOLERANCE, KINDS, METHODS, buildInput, nameClash, siblingNames, emptyForm, flowChoices, formFromSource, hardwareStatusChoices, isDayEntry, newSourceCode, nextPriority, problemFor,
  stockChoices, validateForm, type FieldKey, type FlowChoice, type Problem, type ProblemCode, type SourceForm, type StockChoice,
} from './model'
import { ScheduleEditor } from './ScheduleEditor'
import { WeightsEditor } from './WeightsEditor'

export const KIND_KEY: Record<SourceKind, TKey> = { sensor: 'sources.kind.sensor', estimate: 'sources.kind.estimate', manual: 'sources.kind.manual' }
export const KIND_TEXT: Record<SourceKind, TKey> = { sensor: 'sources.kind.sensor.text', estimate: 'sources.kind.estimate.text', manual: 'sources.kind.manual.text' }

export const METHOD_KEY: Record<SourceMethod, TKey> = {
  fixed_rate: 'sources.method.fixedRate', flow_ratio: 'sources.method.flowRatio', nominal_power: 'sources.method.nominalPower', hourly_profile: 'sources.method.hourlyProfile',
  stock_balance: 'sources.method.stockBalance',
}
const METHOD_TEXT: Record<SourceMethod, TKey> = {
  fixed_rate: 'sources.method.fixedRate.text', flow_ratio: 'sources.method.flowRatio.text', nominal_power: 'sources.method.nominalPower.text', hourly_profile: 'sources.method.hourlyProfile.text',
  stock_balance: 'sources.method.stockBalance.text',
}
const HARDWARE_KEY: Record<string, TKey> = {
  planned: 'sources.hw.planned', installed: 'sources.hw.installed', faulty: 'sources.hw.faulty', removed: 'sources.hw.removed', simulated: 'sources.hw.simulated',
}
const PROBLEM_KEY: Record<ProblemCode, TKey> = {
  name_required: 'sources.problem.name', name_taken: 'sources.problem.nameTaken', priority_invalid: 'sources.problem.priority', date_invalid: 'sources.problem.date', dates_order: 'sources.problem.datesOrder',
  stale_invalid: 'sources.problem.stale',
  factor_invalid: 'sources.problem.factor', rollover_invalid: 'sources.problem.rollover', tolerance_invalid: 'sources.problem.tolerance', quantity_invalid: 'sources.problem.quantity',
  schedule_days: 'sources.problem.scheduleDays', schedule_hours: 'sources.problem.scheduleHours', flow_required: 'sources.problem.flowRequired',
  flow_same: 'sources.problem.flowSame', flow_unknown: 'sources.problem.flowUnknown', ratio_invalid: 'sources.problem.ratio', offset_invalid: 'sources.problem.offset',
  power_invalid: 'sources.problem.power', threshold_invalid: 'sources.problem.threshold', load_invalid: 'sources.problem.load', idle_invalid: 'sources.problem.idle',
  weights_invalid: 'sources.problem.weightsInvalid', weights_zero: 'sources.problem.weightsZero', total_invalid: 'sources.problem.total', anchor_required: 'sources.problem.anchor',
  stock_required: 'sources.problem.stock', window_invalid: 'sources.problem.window', min_change_invalid: 'sources.problem.minChange',
}

/** Un champ étiqueté : libellé, aide, message d'erreur relié au champ (`aria-describedby`). */
function Field({ id, label, hint, error, children, wide }: { id: string; label: string; hint?: ReactNode; error?: string | null; children: ReactNode; wide?: boolean }) {
  return (
    <div className={`src-field${wide ? ' is-wide' : ''}`}>
      <label htmlFor={id}>{label}</label>
      {children}
      {hint && <div className="field-hint" id={`${id}-hint`}>{hint}</div>}
      {error && <div className="field-error" id={`${id}-err`}>{error}</div>}
    </div>
  )
}

/** Attributs d'accessibilité d'un champ : invalide et relié à son message. */
const aria = (id: string, error: string | null | undefined, hasHint = false) => ({
  id,
  'aria-invalid': error ? (true as const) : undefined,
  'aria-describedby': [error ? `${id}-err` : '', hasHint ? `${id}-hint` : ''].filter(Boolean).join(' ') || undefined,
})

/** Fenêtre d'ajout (`source` = null) ou de modification d'une source : un formulaire par type, par méthode pour une estimation. */
export function SourceDialog({ flow, unit, sources, source, initialKind, onClose, onSaved }: {
  flow: string
  /** Unité de la ressource du flux (kWh, m3...). */
  unit: string
  /** Toutes les sources du flux (codes déjà pris, ancrages possibles, priorité proposée). */
  sources: readonly FlowSource[]
  source: FlowSource | null
  /** Type présélectionné à l'ajout (l'assistant de la page Flux l'a déjà fait choisir) ; ignoré à la modification. */
  initialKind?: SourceKind
  onClose: () => void
  /** Appelé après un enregistrement réussi, juste avant `onClose`. */
  onSaved?: () => void
}) {
  const t = useT()
  const uid = useId()
  const editing = source !== null
  const create = useCreateSource(flow)
  const update = useUpdateSource()
  const graph = useGraph(null).data
  const choices = useMemo(() => flowChoices(graph, flow), [graph, flow])
  const stocks = useMemo(() => stockChoices(graph, flow), [graph, flow])
  const [form, setForm] = useState<SourceForm>(() => (source ? formFromSource(source) : emptyForm(initialKind ?? 'sensor', nextPriority(sources))))
  const [attempts, setAttempts] = useState(0)
  const formRef = useRef<HTMLFormElement>(null)
  const set = <K extends keyof SourceForm>(k: K, v: SourceForm[K]) => setForm((f) => ({ ...f, [k]: v }))

  const anchors = useMemo(
    () => new Set(sources.filter((s) => s.kind === 'manual' && !isDayEntry(s) && s.status !== 'retired' && s.code !== source?.code).map((s) => s.code)),   // une ancre est une source à relevés d'index
    [sources, source],
  )
  const ctx = useMemo(() => ({ flow, flowCodes: new Set(choices.map((c) => c.code)), anchors, siblings: siblingNames(sources), own: source?.code ?? null }),
    [flow, choices, anchors, sources, source])
  // Nom déjà porté par une autre source du flux : dit tout de suite, sous le champ (comme les éléments de l'usine).
  const clash = nameClash(form, ctx)
  const { lang } = useLang()
  const clashLabel = clash ? displayName(clash.name, lang, clash.code) : ''
  const problems: Problem[] = useMemo(() => validateForm(form, ctx), [form, ctx])
  // Les messages n'apparaissent qu'après une première tentative d'envoi : on n'accuse pas un formulaire encore vide.
  const shown: Problem[] = attempts > 0 ? problems : []
  const msg = (p: Problem | null): string | null => (p ? t(PROBLEM_KEY[p.code], p.code === 'name_taken' ? { other: clashLabel } : undefined) : null)
  const err = (field: FieldKey): string | null => msg(problemFor(shown, field))
  const nameError = clash ? msg({ field: 'name', code: 'name_taken' }) : err('name')

  // Après un envoi refusé, le focus va au premier champ en erreur.
  useEffect(() => {
    if (attempts > 0) formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus()
  }, [attempts])

  const pending = create.isPending || update.isPending
  const serverError = create.error ?? update.error
  const u = prettyUnit(unit)

  function submit(e: React.FormEvent) {
    e.preventDefault()
    setAttempts((n) => n + 1)
    if (problems.length > 0) return
    if (source) {
      update.mutate({ code: source.code, body: buildInput(form) }, { onSuccess: () => { onSaved?.(); onClose() } })
    } else {
      const taken = new Set(sources.map((s) => s.code))
      create.mutate(buildInput(form, newSourceCode(form.kind, form.name, taken)), { onSuccess: () => { onSaved?.(); onClose() } })
    }
  }

  const k = form.kind
  return (
    <Dialog title={t(editing ? 'sources.dialog.edit' : 'sources.dialog.new')} onClose={onClose}>
      <form className="src-form" ref={formRef} onSubmit={submit} noValidate>
        {!editing ? (
          <div className="src-cards" role="radiogroup" aria-label={t('sources.form.kind')}>
            {KINDS.map((x) => (
              <label key={x} className={`src-card${k === x ? ' is-on' : ''}`}>
                <input type="radio" name={`${uid}-kind`} checked={k === x} onChange={() => set('kind', x)} />
                <strong>{t(KIND_KEY[x])}</strong>
                <span className="muted">{t(KIND_TEXT[x])}</span>
              </label>
            ))}
          </div>
        ) : (
          <p className="src-kindline"><strong>{t(KIND_KEY[k])}</strong><span className="muted"> · {source.code}</span></p>
        )}

        <Field id={`${uid}-name`} label={t('edit.name')} hint={t('sources.form.nameHint')} error={nameError} wide>
          <input {...aria(`${uid}-name`, nameError, true)} value={form.name} onChange={(e) => set('name', e.target.value)} autoComplete="off" maxLength={200} />
        </Field>

        {k === 'sensor' && (
          <div className="src-grid">
            <Field id={`${uid}-model`} label={t('sources.sensor.model')}>
              <input id={`${uid}-model`} value={form.model} onChange={(e) => set('model', e.target.value)} autoComplete="off" />
            </Field>
            <fieldset className="src-radios is-wide">
              <legend>{t('sources.sensor.nature')}</legend>
              <label className="check"><input type="radio" name={`${uid}-nature`} checked={form.nature === 'index'} onChange={() => set('nature', 'index')} />{t('sources.sensor.nature.index')}</label>
              <label className="check"><input type="radio" name={`${uid}-nature`} checked={form.nature === 'rate'} onChange={() => set('nature', 'rate')} />{t('sources.sensor.nature.rate')}</label>
              <div className="field-hint">{t(form.nature === 'index' ? 'sources.sensor.nature.indexHint' : 'sources.sensor.nature.rateHint', { unit: u })}</div>
            </fieldset>
            <Field id={`${uid}-factor`} label={t('sources.sensor.factor')} hint={t('sources.sensor.factorHint')} error={err('factor')}>
              <input {...aria(`${uid}-factor`, err('factor'), true)} inputMode="decimal" autoComplete="off" value={form.factor} onChange={(e) => set('factor', e.target.value)} />
            </Field>
            {form.nature === 'index' && (
              <Field id={`${uid}-rollover`} label={t('sources.sensor.rollover')} hint={t('sources.sensor.rolloverHint')} error={err('rollover')}>
                <input {...aria(`${uid}-rollover`, err('rollover'), true)} inputMode="decimal" autoComplete="off" value={form.rollover} onChange={(e) => set('rollover', e.target.value)} />
              </Field>
            )}
            <Field id={`${uid}-hw`} label={t('sources.sensor.status')} hint={t('sources.sensor.statusHint')} wide>
              <select id={`${uid}-hw`} aria-describedby={`${uid}-hw-hint`} value={form.hardwareStatus} onChange={(e) => set('hardwareStatus', e.target.value)}>
                {hardwareStatusChoices(form.hardwareStatus).map((s) => <option key={s} value={s}>{HARDWARE_KEY[s] ? t(HARDWARE_KEY[s]) : s}</option>)}
              </select>
            </Field>
          </div>
        )}

        {k === 'estimate' && (
          <EstimateFields uid={uid} form={form} set={set} setForm={setForm} unit={u} choices={choices} stocks={stocks} anchors={sources.filter((s) => anchors.has(s.code))}
            problems={shown} err={err} msg={msg} />
        )}

        {k === 'manual' && (
          <div className="src-block">
            {editing ? (
              <p className="muted src-note">{t('sources.day.entryFixed', { mode: t(form.entry === 'day' ? 'sources.day.entryDay' : 'sources.day.entryIndex') })}</p>
            ) : (
              <fieldset className="src-radios">
                <legend>{t('sources.day.entry')}</legend>
                <label className="check"><input type="radio" name={`${uid}-entry`} checked={form.entry === 'index'} onChange={() => set('entry', 'index')} />{t('sources.day.entryIndex')}</label>
                <label className="check"><input type="radio" name={`${uid}-entry`} checked={form.entry === 'day'} onChange={() => set('entry', 'day')} />{t('sources.day.entryDay')}</label>
                <div className="field-hint">{t('sources.day.entryHint')}</div>
              </fieldset>
            )}
            <fieldset className="src-radios">
              <legend>{t(form.entry === 'day' ? 'sources.day.distribute' : 'sources.manual.distribute')}</legend>
              <label className="check"><input type="radio" name={`${uid}-dist`} checked={form.distribute === 'flat'} onChange={() => set('distribute', 'flat')} />{t('sources.manual.flat')}</label>
              <label className="check"><input type="radio" name={`${uid}-dist`} checked={form.distribute === 'profile'} onChange={() => set('distribute', 'profile')} />{t('sources.manual.profile')}</label>
              <div className="field-hint">{t(form.entry === 'day' ? 'sources.day.distributeHint' : 'sources.manual.hint')}</div>
            </fieldset>
            {form.distribute === 'profile' && (
              <>
                <WeightsEditor label={t('sources.profile.weekday')} hint={t('sources.profile.hint')} cells={form.weekday} onChange={(c) => set('weekday', c)} error={err('weekday') ?? undefined} />
                <WeightsEditor label={t('sources.profile.weekend')} cells={form.weekend} onChange={(c) => set('weekend', c)} error={err('weekend') ?? undefined} />
              </>
            )}
            {!editing && <p className="muted src-note">{t(form.entry === 'day' ? 'sources.day.after' : 'sources.manual.after')}</p>}
          </div>
        )}

        <div className="src-grid">
          <Field id={`${uid}-priority`} label={t('sources.form.priority')} hint={t('sources.form.priorityHint')} error={err('priority')}>
            <input {...aria(`${uid}-priority`, err('priority'), true)} inputMode="numeric" value={form.priority} onChange={(e) => set('priority', e.target.value)} />
          </Field>
          {k === 'sensor' ? null : (
            <Field id={`${uid}-status`} label={t('sources.form.status')}>
              <select id={`${uid}-status`} value={form.status} onChange={(e) => set('status', e.target.value === 'planned' ? 'planned' : 'active')}>
                <option value="active">{t('sources.form.status.active')}</option>
                <option value="planned">{t('sources.form.status.planned')}</option>
              </select>
            </Field>
          )}
          <Field id={`${uid}-from`} label={t('sources.form.validFrom')} error={err('validFrom')}>
            <input {...aria(`${uid}-from`, err('validFrom'))} type="date" value={form.validFrom} onChange={(e) => set('validFrom', e.target.value)} />
          </Field>
          <Field id={`${uid}-to`} label={t('sources.form.validTo')} error={err('validTo')}>
            <input {...aria(`${uid}-to`, err('validTo'))} type="date" value={form.validTo} onChange={(e) => set('validTo', e.target.value)} />
          </Field>
          <div className="field-hint is-wide">{t('sources.form.validHint')}</div>
          {k !== 'estimate' && (
            <Field id={`${uid}-stale`} label={t('sources.form.stale')} hint={t('sources.form.staleHint')} error={err('stale')} wide>
              <input {...aria(`${uid}-stale`, err('stale'), true)} inputMode="numeric" value={form.staleAfterHours} onChange={(e) => set('staleAfterHours', e.target.value)} />
            </Field>
          )}
          <Field id={`${uid}-tol`} label={t('sources.form.tolerance')} hint={t('sources.form.toleranceHint', { n: DEFAULT_DRIFT_TOLERANCE })} error={err('tolerance')} wide>
            <span className="src-unit-input">
              <input {...aria(`${uid}-tol`, err('tolerance'), true)} inputMode="decimal" autoComplete="off" placeholder={String(DEFAULT_DRIFT_TOLERANCE)}
                value={form.driftTolerance} onChange={(e) => set('driftTolerance', e.target.value)} />
              <span className="src-unit">%</span>
            </span>
          </Field>
        </div>

        {shown.length > 0 && <p className="form-error" role="alert">{t('sources.form.problems')}</p>}
        <ServerError error={serverError} />
        <div className="dialog-actions">
          <button type="button" className="btn" disabled={pending} onClick={onClose}>{t('common.cancel')}</button>
          <button type="submit" className="btn btn-solid" disabled={pending}>{pending ? t('sources.form.saving') : t('sources.form.save')}</button>
        </div>
      </form>
    </Dialog>
  )
}

// ----------------------------------------------------------------------------- estimation : champs de chaque méthode
function EstimateFields({ uid, form, set, setForm, unit, choices, stocks, anchors, problems, err, msg }: {
  uid: string
  form: SourceForm
  set: <K extends keyof SourceForm>(k: K, v: SourceForm[K]) => void
  setForm: (f: (prev: SourceForm) => SourceForm) => void
  unit: string
  choices: readonly FlowChoice[]
  stocks: readonly StockChoice[]
  anchors: readonly FlowSource[]
  problems: readonly Problem[]
  err: (field: FieldKey) => string | null
  msg: (p: Problem | null) => string | null
}) {
  const t = useT()
  const m = form.method
  const others = stocks.find((s) => s.code === form.stock)?.others ?? []
  const thresholdUnit = choices.find((c) => c.code === form.runningFlow)?.unit
  // Un flux déjà enregistré mais absent de la liste (retiré de l'usine) reste visible pour pouvoir être remplacé.
  const flowSelect = (field: 'ratioFlow' | 'runningFlow', problemField: FieldKey, label: string, hint?: string) => {
    const id = `${uid}-${field}`
    const value = form[field]
    const e = err(problemField)
    return (
      <Field id={id} label={label} hint={hint} error={e} wide>
        <select {...aria(id, e, !!hint)} value={value} onChange={(ev) => set(field, ev.target.value)}>
          <option value="">{t('sources.pickFlow')}</option>
          {value && !choices.some((c) => c.code === value) && <option value={value}>{value}</option>}
          {choices.map((c) => <option key={c.code} value={c.code}>{c.label}</option>)}
        </select>
      </Field>
    )
  }
  const perHour = (id: string, field: 'quantityPerHour' | 'powerPerHour' | 'idlePerHour' | 'offsetPerHour', problemField: FieldKey, unitText: string, signed = false) => {
    const e = err(problemField)
    return (
      <span className="src-unit-input">
        <input {...aria(id, e, true)} inputMode={signed ? 'text' : 'decimal'} autoComplete="off" value={form[field]} onChange={(ev) => set(field, ev.target.value)} />
        <span className="src-unit">{unitText}/h</span>
      </span>
    )
  }

  return (
    <div className="src-block">
      <Field id={`${uid}-method`} label={t('sources.form.method')} hint={t(METHOD_TEXT[m])} wide>
        <select id={`${uid}-method`} aria-describedby={`${uid}-method-hint`} value={m} onChange={(e) => set('method', e.target.value as SourceMethod)}>
          {METHODS.map((x) => <option key={x} value={x}>{t(METHOD_KEY[x])}</option>)}
        </select>
      </Field>

      {m === 'fixed_rate' && (
        <>
          <Field id={`${uid}-qty`} label={t('sources.fixed.quantity')} error={err('quantity')} hint={t('sources.fixed.quantityHint')} wide>
            {perHour(`${uid}-qty`, 'quantityPerHour', 'quantity', unit)}
          </Field>
          <ScheduleEditor rows={form.schedule} onChange={(rows) => set('schedule', rows)} problems={problems} message={(p) => msg(p) ?? ''} />
        </>
      )}

      {m === 'flow_ratio' && (
        <>
          {flowSelect('ratioFlow', 'ratioFlow', t('sources.ratio.flow'))}
          <div className="src-grid">
            <Field id={`${uid}-ratio`} label={t('sources.ratio.ratio')} error={err('ratio')} hint={t('sources.ratio.hint')}>
              <input {...aria(`${uid}-ratio`, err('ratio'), true)} inputMode="decimal" autoComplete="off" value={form.ratio} onChange={(e) => set('ratio', e.target.value)} />
            </Field>
            <Field id={`${uid}-offset`} label={t('sources.ratio.offset')} error={err('offset')} hint={t('sources.optional')}>
              {perHour(`${uid}-offset`, 'offsetPerHour', 'offset', unit, true)}
            </Field>
          </div>
        </>
      )}

      {m === 'nominal_power' && (
        <>
          <Field id={`${uid}-power`} label={t('sources.nominal.power')} error={err('power')} hint={t('sources.nominal.powerHint')} wide>
            {perHour(`${uid}-power`, 'powerPerHour', 'power', unit)}
          </Field>
          {flowSelect('runningFlow', 'runningFlow', t('sources.nominal.running'), t('sources.nominal.runningHint'))}
          <div className="src-grid">
            <Field id={`${uid}-thr`} label={t('sources.nominal.threshold')} error={err('threshold')} hint={t('sources.nominal.thresholdHint')}>
              <span className="src-unit-input">
                <input {...aria(`${uid}-thr`, err('threshold'), true)} inputMode="decimal" autoComplete="off" value={form.runningThreshold} onChange={(e) => set('runningThreshold', e.target.value)} />
                {thresholdUnit ? <span className="src-unit">{prettyUnit(thresholdUnit)}</span> : null}
              </span>
            </Field>
            <Field id={`${uid}-load`} label={t('sources.nominal.load')} error={err('load')} hint={t('sources.nominal.loadHint')}>
              <span className="src-unit-input">
                <input {...aria(`${uid}-load`, err('load'), true)} inputMode="decimal" autoComplete="off" value={form.loadPercent} onChange={(e) => set('loadPercent', e.target.value)} />
                <span className="src-unit">%</span>
              </span>
            </Field>
            <Field id={`${uid}-idle`} label={t('sources.nominal.idle')} error={err('idle')} hint={t('sources.nominal.idleHint')} wide>
              {perHour(`${uid}-idle`, 'idlePerHour', 'idle', unit)}
            </Field>
          </div>
        </>
      )}

      {m === 'hourly_profile' && (
        <>
          <WeightsEditor label={t('sources.profile.weekday')} hint={t('sources.profile.hint')} cells={form.weekday} onChange={(c) => set('weekday', c)} error={err('weekday') ?? undefined} />
          <WeightsEditor label={t('sources.profile.weekend')} cells={form.weekend} onChange={(c) => set('weekend', c)} error={err('weekend') ?? undefined} />
          <fieldset className="src-radios">
            <legend>{t('sources.profile.total')}</legend>
            <label className="check">
              <input type="radio" name={`${uid}-total`} checked={form.totalMode === 'daily'} onChange={() => setForm((f) => ({ ...f, totalMode: 'daily' }))} />
              {t('sources.profile.totalDaily')}
            </label>
            <label className="check">
              <input type="radio" name={`${uid}-total`} checked={form.totalMode === 'anchor'} onChange={() => setForm((f) => ({ ...f, totalMode: 'anchor' }))} />
              {t('sources.profile.totalAnchor')}
            </label>
          </fieldset>
          {form.totalMode === 'daily' ? (
            <Field id={`${uid}-total`} label={t('sources.profile.perDay')} error={err('total')} wide>
              <span className="src-unit-input">
                <input {...aria(`${uid}-total`, err('total'))} inputMode="decimal" autoComplete="off" value={form.totalPerDay} onChange={(e) => set('totalPerDay', e.target.value)} />
                <span className="src-unit">{unit}/{t('sources.profile.day')}</span>
              </span>
            </Field>
          ) : (
            <Field id={`${uid}-anchor`} label={t('sources.profile.anchor')} error={err('anchor')} hint={t('sources.profile.anchorHint')} wide>
              <select {...aria(`${uid}-anchor`, err('anchor'), true)} value={form.anchor} onChange={(e) => set('anchor', e.target.value)} disabled={anchors.length === 0}>
                <option value="">{anchors.length === 0 ? t('sources.profile.anchorNone') : t('sources.profile.anchorPick')}</option>
                {anchors.map((a) => <option key={a.code} value={a.code}>{a.name || a.code}</option>)}
              </select>
            </Field>
          )}
        </>
      )}

      {m === 'stock_balance' && (
        <>
          <Field id={`${uid}-stock`} label={t('sources.balance.stock')} error={err('stock')} hint={t('sources.balance.stockHint')} wide>
            <select {...aria(`${uid}-stock`, err('stock'), true)} value={form.stock} onChange={(e) => setForm((f) => ({ ...f, stock: e.target.value, ignoredFlows: [] }))}
              disabled={stocks.length === 0 && !form.stock}>
              <option value="">{t(stocks.length === 0 ? 'sources.balance.stockNone' : 'sources.balance.stockPick')}</option>
              {form.stock && !stocks.some((s) => s.code === form.stock) && <option value={form.stock}>{form.stock}</option>}
              {stocks.map((s) => <option key={s.code} value={s.code}>{s.name}</option>)}
            </select>
          </Field>
          <div className="src-grid">
            <Field id={`${uid}-window`} label={t('sources.balance.window')} error={err('window')} hint={t('sources.balance.windowHint')}>
              <input {...aria(`${uid}-window`, err('window'), true)} inputMode="numeric" autoComplete="off" value={form.windowHours} onChange={(e) => set('windowHours', e.target.value)} />
            </Field>
            <Field id={`${uid}-minchange`} label={t('sources.balance.minChange')} error={err('minChange')} hint={t('sources.balance.minChangeHint')}>
              <span className="src-unit-input">
                <input {...aria(`${uid}-minchange`, err('minChange'), true)} inputMode="decimal" autoComplete="off" value={form.minChange} onChange={(e) => set('minChange', e.target.value)} />
                <span className="src-unit">{unit}</span>
              </span>
            </Field>
          </div>
          {others.length > 0 && (
            <fieldset className="src-radios">
              <legend>{t('sources.balance.ignore')}</legend>
              {others.map((c) => (
                <label className="check" key={c.code}>
                  <input type="checkbox" checked={form.ignoredFlows.includes(c.code)}
                    onChange={(e) => set('ignoredFlows', e.target.checked ? [...form.ignoredFlows, c.code] : form.ignoredFlows.filter((x) => x !== c.code))} />
                  {c.label}
                </label>
              ))}
              <div className="field-hint">{t('sources.balance.ignoreHint')}</div>
            </fieldset>
          )}
        </>
      )}
    </div>
  )
}
