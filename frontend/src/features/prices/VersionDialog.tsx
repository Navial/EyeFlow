import { useId, useMemo, useState } from 'react'
import { Dialog } from '../../components/Dialog'
import { Notice } from '../../components/Form'
import { useLang, useT, type TKey } from '../../i18n'
import { currencySymbol, fmtUnitPrice, prettyUnit, usesDecimalComma } from '../../lib/format'
import type { PriceLine, PriceRhythm, PriceScopeFlow, PriceVersion, PricingResource, WritableRhythm } from '../../api/types'
import { ApiError } from '../../api/client'
import { refillsHref } from '../../state/route'
import { priceInputText } from '../refills/model'
import { useAddVersion, useChangeVersion } from './hooks'
import { PriceGrid } from './PriceGrid'
import { SeriesDialog } from './SeriesManager'
import {
  WRITABLE_RHYTHMS, emptyForm, formBody, formFromVersion, formProblems, parseAmount, parsePriceInput, pricingErrorKey,
  type FormProblem, type VersionForm,
} from './model'

export type DialogMode =
  | { type: 'new'; line: PriceLine | null; from?: PriceVersion }
  | { type: 'edit'; line: PriceLine; version: PriceVersion }

const RHYTHM_TITLE: Record<WritableRhythm, TKey> = {
  fixed: 'prices.rhythm.fixed', schedule: 'prices.rhythm.schedule', market: 'prices.rhythm.market', period: 'prices.rhythm.period',
}
const RHYTHM_TEXT: Record<WritableRhythm, TKey> = {
  fixed: 'prices.rhythm.fixed.text', schedule: 'prices.rhythm.schedule.text', market: 'prices.rhythm.market.text', period: 'prices.rhythm.period.text',
}
const RHYTHM_EXAMPLE: Record<WritableRhythm, TKey> = {
  fixed: 'prices.rhythm.fixed.example', schedule: 'prices.rhythm.schedule.example', market: 'prices.rhythm.market.example', period: 'prices.rhythm.period.example',
}
const PROBLEM_KEY: Record<FormProblem, TKey> = {
  from_required: 'prices.form.problem.from', price_invalid: 'prices.form.problem.price', to_required: 'prices.form.problem.to', to_before: 'prices.form.problem.toBefore',
  series_required: 'prices.form.problem.series', multiplier_invalid: 'prices.form.problem.multiplier', adder_invalid: 'prices.form.problem.adder',
  band_name: 'prices.form.problem.bandName', band_price: 'prices.form.problem.bandPrice', grid_incomplete: 'prices.form.problem.grid',
}

type Step = 'scope' | 'rhythm' | 'form'
type ScopeChoice = 'site' | 'entity' | 'flow'

/** Libellé d'un flux : « Source → Destination » (déjà dans la langue courante : les `from_name`/`to_name` sont localisés par la requête). */
export const flowLabel = (f: Pick<PriceScopeFlow, 'from_name' | 'to_name'>) => `${f.from_name} → ${f.to_name}`

/**
 * Assistant « Ajouter / changer un prix » : où (usine, équipement, flux) -> comment il évolue (4 rythmes) -> le formulaire de ce rythme.
 * Un prix n'écrase jamais le passé : une nouvelle version démarre à la date choisie. La fenêtre sert aussi à corriger une version saisie ici.
 */
export function VersionDialog({ data, mode, onClose }: { data: PricingResource; mode: DialogMode; onClose: () => void }) {
  const t = useT()
  const { lang } = useLang()
  const today = data.meta.now.slice(0, 10)
  const res = data.resource
  const unit = prettyUnit(res.unit)
  const currency = data.meta.currency
  const fmtIn = (v: number) => priceInputText(v, usesDecimalComma())
  const add = useAddVersion()
  const change = useChangeVersion()
  const editing = mode.type === 'edit'

  const fixedLine = mode.type === 'edit' ? mode.line : mode.line
  const [step, setStep] = useState<Step>(editing ? 'form' : fixedLine ? 'rhythm' : 'scope')
  const [scope, setScope] = useState<ScopeChoice>(fixedLine ? (fixedLine.flow ? 'flow' : fixedLine.entity ? 'entity' : 'site') : 'site')
  const [entity, setEntity] = useState(fixedLine?.entity ?? data.scope.entities[0]?.code ?? '')
  const [flow, setFlow] = useState(fixedLine?.flow ?? data.scope.flows[0]?.code ?? '')
  const [revenue, setRevenue] = useState(fixedLine?.is_revenue ?? false)
  const [form, setForm] = useState<VersionForm>(() => {
    if (mode.type === 'edit') return formFromVersion(mode.version, today, fmtIn, true)
    if (mode.from) return formFromVersion(mode.from, today, fmtIn, false)
    return emptyForm('fixed', today)
  })
  const [touched, setTouched] = useState(false)
  const [creatingSeries, setCreatingSeries] = useState(false)
  const set = <K extends keyof VersionForm>(k: K, v: VersionForm[K]) => setForm((f) => ({ ...f, [k]: v }))

  const problems = formProblems(form)
  const error = add.error ?? change.error
  const busy = add.isPending || change.isPending
  const ids = { from: useId(), to: useId(), price: useId(), series: useId(), mult: useId(), adder: useId(), label: useId() }
  const series = data.series
  const chosenSeries = series.find((s) => s.code === form.series)
  const lockedScope = fixedLine !== null || editing
  const canFlow = data.scope.flows.length > 0
  const canEntity = data.scope.entities.length > 0

  const scopeSummary = useMemo(() => {
    const where = scope === 'site' ? t('prices.scope.site')
      : scope === 'entity' ? t('prices.scope.entityOf', { name: data.scope.entities.find((e) => e.code === entity)?.name ?? entity })
      : (() => { const f = data.scope.flows.find((x) => x.code === flow); return t('prices.scope.flowOf', { name: f ? flowLabel(f) : flow }) })()
    return revenue ? `${where} · ${t('prices.scope.revenueTag')}` : where
  }, [scope, entity, flow, revenue, data.scope, t, lang])

  function submit(e: React.FormEvent) {
    e.preventDefault()
    if (problems.length > 0) { setTouched(true); return }
    const body = formBody(form)
    if (mode.type === 'edit') change.mutate({ id: mode.version.id, body }, { onSuccess: onClose })
    else add.mutate({ ...body, resource: res.code, entity: scope === 'site' ? null : scope === 'entity' ? entity : null, flow: scope === 'flow' ? flow : null, is_revenue: revenue }, { onSuccess: onClose })
  }

  const err = (p: FormProblem) => (touched && problems.includes(p) ? <div className="field-error">{t(PROBLEM_KEY[p])}</div> : null)
  const title = editing ? t('prices.dialog.edit') : t('prices.dialog.new', { name: res.name })

  // ---- étape 1 : où s'applique ce prix
  if (step === 'scope') {
    const options: { key: ScopeChoice; ok: boolean; title: TKey; text: TKey }[] = [
      { key: 'site', ok: true, title: 'prices.scope.site', text: 'prices.scope.site.text' },
      { key: 'entity', ok: canEntity, title: 'prices.scope.entity', text: 'prices.scope.entity.text' },
      { key: 'flow', ok: canFlow, title: 'prices.scope.flow', text: 'prices.scope.flow.text' },
    ]
    return (
      <Dialog title={title} onClose={onClose}>
        <div className="pd-body">
          <p className="pd-step">{t('prices.step', { n: 1, total: 3 })}</p>
          <h3 className="pd-q">{t('prices.scope.question')}</h3>
          <div className="pd-cards" role="radiogroup" aria-label={t('prices.scope.question')}>
            {options.map((o) => (
              <label key={o.key} className={`pd-card${scope === o.key ? ' is-on' : ''}${o.ok ? '' : ' is-off'}`}>
                <input type="radio" name="scope" checked={scope === o.key} disabled={!o.ok} onChange={() => setScope(o.key)} />
                <strong>{t(o.title)}</strong>
                <span className="muted">{o.ok ? t(o.text) : t('prices.scope.unavailable')}</span>
              </label>
            ))}
          </div>
          {scope === 'entity' && (
            <div className="form-field">
              <label htmlFor="pd-entity">{t('prices.scope.pickEntity')}</label>
              <select id="pd-entity" value={entity} onChange={(e) => setEntity(e.target.value)}>
                {data.scope.entities.map((e) => <option key={e.code} value={e.code}>{e.name}</option>)}
              </select>
            </div>
          )}
          {scope === 'flow' && (
            <div className="form-field">
              <label htmlFor="pd-flow">{t('prices.scope.pickFlow')}</label>
              <select id="pd-flow" value={flow} onChange={(e) => setFlow(e.target.value)}>
                {data.scope.flows.map((f) => <option key={f.code} value={f.code}>{flowLabel(f)}</option>)}
              </select>
            </div>
          )}
          <label className="check pd-revenue">
            <input type="checkbox" checked={revenue} onChange={(e) => setRevenue(e.target.checked)} />
            {t('prices.scope.revenue')}
          </label>
          <p className="muted pd-hint">{t('prices.scope.priority')}</p>
          <div className="refill-actions">
            <button type="button" className="btn btn-solid" onClick={() => setStep('rhythm')}>{t('common.next')}</button>
            <button type="button" className="btn" onClick={onClose}>{t('common.cancel')}</button>
          </div>
        </div>
      </Dialog>
    )
  }

  // ---- étape 2 : comment ce prix évolue
  if (step === 'rhythm') {
    const hasDelivery = data.deliverable.length > 0
    return (
      <Dialog title={title} onClose={onClose}>
        <div className="pd-body">
          <p className="pd-step">{t('prices.step', { n: 2, total: 3 })}</p>
          <p className="pd-where"><span className="muted">{t('prices.where')}</span> <strong>{scopeSummary}</strong>
            {!lockedScope && <button type="button" className="link-btn" onClick={() => setStep('scope')}>{t('prices.change')}</button>}
          </p>
          <h3 className="pd-q">{t('prices.rhythm.question')}</h3>
          <div className="pd-cards" role="radiogroup" aria-label={t('prices.rhythm.question')}>
            {WRITABLE_RHYTHMS.map((r) => (
              <label key={r} className={`pd-card${form.rhythm === r ? ' is-on' : ''}`}>
                <input type="radio" name="rhythm" checked={form.rhythm === r} onChange={() => set('rhythm', r)} />
                <strong>{t(RHYTHM_TITLE[r])}</strong>
                <span>{t(RHYTHM_TEXT[r])}</span>
                <span className="muted pd-eg">{t(RHYTHM_EXAMPLE[r])}</span>
              </label>
            ))}
            <div className={`pd-card is-info${hasDelivery ? '' : ' is-off'}`}>
              <strong>{t('prices.rhythm.delivery')}</strong>
              <span>{t('prices.rhythm.delivery.text')}</span>
              <span className="muted pd-eg">{hasDelivery ? t('prices.rhythm.delivery.where') : t('prices.rhythm.delivery.none')}</span>
              {hasDelivery && <a className="link-btn" href={refillsHref(data.resource.code)} onClick={onClose}>{t('prices.rhythm.delivery.open')}</a>}
            </div>
          </div>
          <div className="refill-actions">
            <button type="button" className="btn btn-solid" onClick={() => setStep('form')}>{t('common.next')}</button>
            {!lockedScope && <button type="button" className="btn" onClick={() => setStep('scope')}>{t('common.back')}</button>}
            <button type="button" className="btn" onClick={onClose}>{t('common.cancel')}</button>
          </div>
        </div>
      </Dialog>
    )
  }

  // ---- création d'une série depuis le formulaire (l'assistant garde son état : on y revient ensuite)
  if (creatingSeries) {
    return <SeriesDialog resource={res} onClose={() => setCreatingSeries(false)} onSaved={(code) => { set('series', code); setCreatingSeries(false) }} />
  }

  // ---- étape 3 : le formulaire du rythme choisi
  const unitLabel = `${currencySymbol(currency)}/${unit}`
  const priceInput = (id: string, value: string, onChange: (v: string) => void) => (
    <span className="refill-input">
      <input id={id} inputMode="decimal" autoComplete="off" value={value} aria-invalid={touched && parsePriceInput(value) === null}
        onChange={(e) => onChange(e.target.value)} data-autofocus />
      <span className="refill-unit">{unitLabel}</span>
    </span>
  )
  const resulting = form.rhythm === 'market' && chosenSeries?.last_price != null
    ? chosenSeries.last_price * (parseAmount(form.multiplier) ?? 1) + (parseAmount(form.adder) ?? 0) : null

  return (
    <Dialog title={title} onClose={onClose}>
      <form className="pd-body" onSubmit={submit} noValidate>
        {!editing && <p className="pd-step">{t('prices.step', { n: 3, total: 3 })}</p>}
        <p className="pd-where">
          <span className="muted">{t('prices.where')}</span> <strong>{scopeSummary}</strong>
          <span className="muted"> · </span><strong>{t(RHYTHM_TITLE[form.rhythm])}</strong>
          {!editing && <button type="button" className="link-btn" onClick={() => setStep('rhythm')}>{t('prices.change')}</button>}
        </p>

        <div className="form-field">
          <label htmlFor={ids.from}>{form.rhythm === 'period' || editing ? t('prices.form.from') : t('prices.form.fromNew')}</label>
          <input id={ids.from} type="date" value={form.validFrom} onChange={(e) => set('validFrom', e.target.value)} />
          {!editing && form.rhythm !== 'period' && <div className="field-hint">{t('prices.form.fromHint')}</div>}
          {err('from_required')}
        </div>

        {form.rhythm === 'period' && (
          <div className="form-field">
            <label htmlFor={ids.to}>{t('prices.form.to')}</label>
            <input id={ids.to} type="date" value={form.validTo} min={form.validFrom} onChange={(e) => set('validTo', e.target.value)} />
            <div className="field-hint">{t('prices.form.toHint')}</div>
            {err('to_required')}{err('to_before')}
          </div>
        )}

        {(form.rhythm === 'fixed' || form.rhythm === 'period') && (
          <div className="form-field">
            <label htmlFor={ids.price}>{t('prices.form.price', { unit })}</label>
            {priceInput(ids.price, form.price, (v) => set('price', v))}
            {err('price_invalid')}
          </div>
        )}

        {form.rhythm === 'schedule' && (
          <div className="form-field">
            <span className="pd-label">{t('prices.form.schedule')}</span>
            <PriceGrid bands={form.bands} grid={form.grid} unit={unit} currencySymbol={currencySymbol(currency)}
              onChange={({ bands, grid }) => setForm((f) => ({ ...f, bands, grid }))} />
            {err('band_name')}{err('band_price')}{err('grid_incomplete')}
          </div>
        )}

        {form.rhythm === 'market' && (
          <>
            <div className="form-field">
              <label htmlFor={ids.series}>{t('prices.form.series')}</label>
              {series.length > 0 ? (
                <div className="pd-inline">
                  <select id={ids.series} value={form.series} onChange={(e) => set('series', e.target.value)} data-autofocus>
                    <option value="">{t('prices.form.seriesPick')}</option>
                    {series.map((s) => <option key={s.code} value={s.code}>{s.name}</option>)}
                  </select>
                  <button type="button" className="btn btn-small" onClick={() => setCreatingSeries(true)}>{t('prices.series.new')}</button>
                </div>
              ) : (
                <div className="pd-empty">
                  <p className="muted">{t('prices.form.seriesNone', { name: res.name })}</p>
                  <button type="button" className="btn" onClick={() => setCreatingSeries(true)}>{t('prices.series.new')}</button>
                </div>
              )}
              <div className="field-hint">{t('prices.form.seriesHint')}</div>
              {err('series_required')}
            </div>
            <div className="pd-two">
              <div className="form-field">
                <label htmlFor={ids.mult}>{t('prices.form.multiplier')}</label>
                <input id={ids.mult} inputMode="decimal" value={form.multiplier} onChange={(e) => set('multiplier', e.target.value)} />
                {err('multiplier_invalid')}
              </div>
              <div className="form-field">
                <label htmlFor={ids.adder}>{t('prices.form.adder', { unit: unitLabel })}</label>
                <input id={ids.adder} inputMode="decimal" value={form.adder} onChange={(e) => set('adder', e.target.value)} />
                {err('adder_invalid')}
              </div>
            </div>
            <p className="muted pd-formula">{t('prices.form.formula')}</p>
            {resulting !== null && <p className="pd-preview">{t('prices.form.preview', { price: fmtUnitPrice(resulting, currency, res.unit) })}</p>}
            {chosenSeries && chosenSeries.points === 0 && <Notice tone="info">{t('prices.form.seriesEmpty')}</Notice>}
          </>
        )}

        <fieldset className="pd-status">
          <legend>{t('prices.form.status')}</legend>
          <label className="check"><input type="radio" name="status" checked={form.status === 'confirmed'} onChange={() => set('status', 'confirmed')} />{t('prices.status.confirmed')}</label>
          <label className="check"><input type="radio" name="status" checked={form.status === 'estimated'} onChange={() => set('status', 'estimated')} />{t('prices.status.estimated')}</label>
          <div className="field-hint">{t('prices.form.statusHint')}</div>
        </fieldset>

        <div className="form-field">
          <label htmlFor={ids.label}>{t('prices.form.label')}</label>
          <input id={ids.label} value={form.label} maxLength={120} placeholder={t('prices.form.labelPlaceholder')} onChange={(e) => set('label', e.target.value)} />
        </div>

        {error && (
          <Notice tone="error">
            {t(pricingErrorKey(error), error instanceof ApiError ? { status: error.status } : undefined)}
            {error instanceof ApiError && error.detail && <small className="err-detail">{error.detail}</small>}
          </Notice>
        )}

        <div className="refill-actions">
          <button type="submit" className="btn btn-solid" disabled={busy}>{editing ? t('prices.form.saveEdit') : t('prices.form.save')}</button>
          <button type="button" className="btn" disabled={busy} onClick={onClose}>{t('common.cancel')}</button>
        </div>
      </form>
    </Dialog>
  )
}

export const RHYTHM_ORDER: PriceRhythm[] = ['fixed', 'schedule', 'market', 'period', 'delivery']
