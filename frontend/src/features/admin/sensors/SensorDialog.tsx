import { useEffect, useId, useMemo, useRef, useState, type ReactNode } from 'react'
import { useCreateSensor, useUpdateSensor, type SensorRow } from '../../../api/sensors'
import { useGraph } from '../../../api/queries'
import { Dialog } from '../../../components/Dialog'
import { useT, type TKey } from '../../../i18n'
import { prettyUnit } from '../../../lib/format'
import { useStocks } from '../../refills/hooks'
import { ServerError } from '../../sources/ConfirmDialog'
import '../../sources/sources.css'
import {
  SENSOR_CODE_MAX, SENSOR_PROTOCOLS, buildCreate, buildUpdate, emptySensorForm, formFromSensor, isEmptyUpdate, sensorFlowChoices, sensorProblems, sensorStockChoices,
  type SensorForm, type SensorMode, type SensorProblem,
} from './form'
import { sensorTarget } from './model'

const PROBLEM_KEY: Record<SensorProblem, TKey> = {
  code: 'admin.sensor.problem.code', target: 'admin.sensor.problem.target', factor: 'sources.problem.factor', rollover: 'sources.problem.rollover', gap: 'admin.sensor.problem.gap',
}
const PROTOCOL_KEY: Record<string, TKey> = {
  other: 'admin.sensor.proto_other', modbus: 'admin.sensor.proto_modbus', mqtt: 'admin.sensor.proto_mqtt', mbus: 'admin.sensor.proto_mbus',
  api: 'admin.sensor.proto_api', pulse: 'admin.sensor.proto_pulse', manual: 'admin.sensor.proto_manual', simulated: 'admin.sensor.proto_simulated',
}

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

const aria = (id: string, error: string | null | undefined, hasHint = false) => ({
  id,
  'aria-invalid': error ? (true as const) : undefined,
  'aria-describedby': [error ? `${id}-err` : '', hasHint ? `${id}-hint` : ''].filter(Boolean).join(' ') || undefined,
})

/**
 * Fenêtre d'ajout (`sensor` = null) ou de réglage d'un capteur, d'un flux ou du niveau d'un stock.
 * À la modification, le code et ce que le capteur mesure ne changent pas ; tout le reste se règle à tout moment.
 */
export function SensorDialog({ sensor, onClose }: { sensor: SensorRow | null; onClose: () => void }) {
  const t = useT()
  const uid = useId()
  const editing = sensor !== null
  const create = useCreateSensor()
  const update = useUpdateSensor()
  const graph = useGraph(null).data
  const stocks = useStocks().data?.rows
  const flows = useMemo(() => sensorFlowChoices(graph), [graph])
  const stockChoices = useMemo(() => sensorStockChoices(stocks), [stocks])
  const initial = useMemo(() => (sensor ? formFromSensor(sensor) : emptySensorForm()), [sensor])
  const [form, setForm] = useState<SensorForm>(initial)
  const [attempts, setAttempts] = useState(0)
  const formRef = useRef<HTMLFormElement>(null)
  const set = <K extends keyof SensorForm>(k: K, v: SensorForm[K]) => setForm((f) => ({ ...f, [k]: v }))

  const problems = useMemo(() => sensorProblems(form, editing), [form, editing])
  const err = (p: SensorProblem): string | null => (attempts > 0 && problems.includes(p) ? t(PROBLEM_KEY[p]) : null)
  useEffect(() => {
    if (attempts > 0) formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus()
  }, [attempts])

  const level = form.mode === 'level'
  const unit = prettyUnit(editing ? (sensor?.unit ?? '') : level ? (stockChoices.find((s) => s.value === form.stock)?.unit ?? '') : (flows.find((f) => f.code === form.flow)?.unit ?? ''))
  const protocols = SENSOR_PROTOCOLS.includes(form.protocol as (typeof SENSOR_PROTOCOLS)[number]) ? SENSOR_PROTOCOLS : [...SENSOR_PROTOCOLS, form.protocol]
  const pending = create.isPending || update.isPending

  function submit(e: React.FormEvent) {
    e.preventDefault()
    setAttempts((n) => n + 1)
    if (problems.length > 0) return
    if (sensor) {
      const body = buildUpdate(form, initial)
      if (isEmptyUpdate(body)) onClose()
      else update.mutate({ code: sensor.code, body }, { onSuccess: onClose })
    } else {
      create.mutate(buildCreate(form), { onSuccess: onClose })
    }
  }

  const mode = (m: SensorMode, label: TKey) => (
    <label className={`src-card${form.mode === m ? ' is-on' : ''}`}>
      <input type="radio" name={`${uid}-mode`} checked={form.mode === m} onChange={() => setForm((f) => ({ ...f, mode: m }))} />
      <strong>{t(label)}</strong>
    </label>
  )

  return (
    <Dialog title={editing ? t('admin.sensor.dialog.edit', { code: sensor.code }) : t('admin.sensor.dialog.add')} onClose={onClose}>
      <form className="src-form" ref={formRef} onSubmit={submit} noValidate>
        {editing ? (
          <p className="src-kindline"><strong>{sensorTarget(sensor)}</strong></p>
        ) : (
          <>
            <Field id={`${uid}-code`} label={t('admin.sensor.code')} hint={t('admin.sensor.codeHint')} error={err('code')} wide>
              <input {...aria(`${uid}-code`, err('code'), true)} value={form.code} maxLength={SENSOR_CODE_MAX} autoComplete="off" spellCheck={false} onChange={(e) => set('code', e.target.value)} />
            </Field>
            <div className="src-cards" role="radiogroup" aria-label={t('admin.sensor.measure')}>
              {mode('flow', 'admin.sensor.measure.flow')}
              {mode('level', 'admin.sensor.measure.level')}
            </div>
            {level ? (
              stockChoices.length === 0 ? (
                <p className="muted src-note">{t('admin.sensor.stock.none')}</p>
              ) : (
                <Field id={`${uid}-stock`} label={t('admin.sensor.stock')} error={err('target')} wide>
                  <select {...aria(`${uid}-stock`, err('target'))} value={form.stock} onChange={(e) => set('stock', e.target.value)}>
                    <option value="">{t('admin.sensor.stock.choose')}</option>
                    {stockChoices.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
                  </select>
                </Field>
              )
            ) : (
              <Field id={`${uid}-flow`} label={t('admin.sensor.flow')} error={err('target')} wide>
                <select {...aria(`${uid}-flow`, err('target'))} value={form.flow} onChange={(e) => set('flow', e.target.value)}>
                  <option value="">{t('admin.sensor.flow.choose')}</option>
                  {flows.map((f) => <option key={f.code} value={f.code}>{f.label}</option>)}
                </select>
              </Field>
            )}
          </>
        )}

        <div className="src-grid">
          <Field id={`${uid}-model`} label={t('admin.sensor.model')}>
            <input id={`${uid}-model`} value={form.model} maxLength={120} autoComplete="off" onChange={(e) => set('model', e.target.value)} />
          </Field>
          <Field id={`${uid}-protocol`} label={t('admin.sensor.protocol')}>
            <select id={`${uid}-protocol`} value={form.protocol} onChange={(e) => set('protocol', e.target.value)}>
              {protocols.map((p) => <option key={p} value={p}>{PROTOCOL_KEY[p] ? t(PROTOCOL_KEY[p]) : p}</option>)}
            </select>
          </Field>
          {!level && (
            <fieldset className="src-radios is-wide">
              <legend>{t('sources.sensor.nature')}</legend>
              <label className="check"><input type="radio" name={`${uid}-nature`} checked={form.nature === 'index'} onChange={() => set('nature', 'index')} />{t('sources.sensor.nature.index')}</label>
              <label className="check"><input type="radio" name={`${uid}-nature`} checked={form.nature === 'rate'} onChange={() => set('nature', 'rate')} />{t('sources.sensor.nature.rate')}</label>
              <div className="field-hint">{t(form.nature === 'index' ? 'sources.sensor.nature.indexHint' : 'sources.sensor.nature.rateHint', { unit })}</div>
            </fieldset>
          )}
          <Field id={`${uid}-factor`} label={t('sources.sensor.factor')} hint={level ? t('admin.sensor.factor.levelHint', { unit }) : t('sources.sensor.factorHint')} error={err('factor')} wide={level}>
            <input {...aria(`${uid}-factor`, err('factor'), true)} inputMode="decimal" autoComplete="off" value={form.factor} onChange={(e) => set('factor', e.target.value)} />
          </Field>
          {!level && form.nature === 'index' && (
            <Field id={`${uid}-rollover`} label={t('sources.sensor.rollover')} hint={t('sources.sensor.rolloverHint')} error={err('rollover')}>
              <input {...aria(`${uid}-rollover`, err('rollover'), true)} inputMode="decimal" autoComplete="off" value={form.rollover} onChange={(e) => set('rollover', e.target.value)} />
            </Field>
          )}
          <Field id={`${uid}-gap`} label={t('admin.sensor.maxGap')} hint={t('admin.sensor.maxGap.hint')} error={err('gap')} wide>
            <input {...aria(`${uid}-gap`, err('gap'), true)} inputMode="numeric" autoComplete="off" value={form.maxGap} onChange={(e) => set('maxGap', e.target.value)} />
          </Field>
          <Field id={`${uid}-status`} label={t('admin.sensor.status')} hint={t('admin.sensor.status.hint')} wide>
            <select id={`${uid}-status`} value={form.status} onChange={(e) => set('status', e.target.value === 'faulty' ? 'faulty' : 'installed')}>
              <option value="installed">{t('admin.sensor.status.installed')}</option>
              <option value="faulty">{t('admin.sensor.status.faulty')}</option>
            </select>
          </Field>
        </div>

        <ServerError error={create.error ?? update.error} />
        <div className="dialog-actions">
          <button type="button" className="btn" disabled={pending} onClick={onClose}>{t('common.cancel')}</button>
          <button type="submit" className="btn btn-solid" disabled={pending}>{editing ? t('admin.sensor.save') : t('admin.sensor.create')}</button>
        </div>
      </form>
    </Dialog>
  )
}
