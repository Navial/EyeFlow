import { useId, useMemo, useState } from 'react'
import { ApiError } from '../../api/client'
import type { PriceSeries, PricingResource } from '../../api/types'
import { Dialog } from '../../components/Dialog'
import { Notice } from '../../components/Form'
import { useT } from '../../i18n'
import { currencySymbol, fmtUnitPrice, prettyUnit } from '../../lib/format'
import { fmtDay } from '../../lib/time'
import { useChangeSeries, useCreateSeries, useDeleteSeries, useSeriesValues, useWriteSeriesValues } from './hooks'
import { daysRange, parseAmount, parseSeriesText, pricingErrorKey } from './model'

function Failure({ error }: { error: unknown }) {
  const t = useT()
  if (!error) return null
  return (
    <Notice tone="error">
      {t(pricingErrorKey(error), error instanceof ApiError ? { status: error.status } : undefined)}
      {error instanceof ApiError && error.detail && <small className="err-detail">{error.detail}</small>}
    </Notice>
  )
}

/** Créer une série de prix (marché, indice...) pour une ressource, ou renommer celle qu'on a créée. Les valeurs se saisissent ensuite. */
export function SeriesDialog({ resource, series, onClose, onSaved }: {
  resource: { code: string; name: string }
  series?: PriceSeries
  onClose: () => void
  onSaved?: (code: string) => void
}) {
  const t = useT()
  const id = useId()
  const create = useCreateSeries()
  const change = useChangeSeries()
  const [name, setName] = useState(series?.name ?? '')
  const [description, setDescription] = useState(series?.description ?? '')
  const [touched, setTouched] = useState(false)
  const busy = create.isPending || change.isPending

  function submit(e: React.FormEvent) {
    e.preventDefault()
    if (name.trim() === '') { setTouched(true); return }
    if (series) change.mutate({ code: series.code, name: name.trim(), description: description.trim() || null }, { onSuccess: () => { onSaved?.(series.code); onClose() } })
    else create.mutate({ name: name.trim(), resource: resource.code, description: description.trim() || null }, { onSuccess: (r) => { onSaved?.(r.code); onClose() } })
  }

  return (
    <Dialog title={series ? t('prices.series.rename') : t('prices.series.newFor', { name: resource.name })} onClose={onClose}>
      <form className="pd-body" onSubmit={submit} noValidate>
        {!series && <p className="muted">{t('prices.series.intro')}</p>}
        <div className="form-field">
          <label htmlFor={`${id}-n`}>{t('prices.series.name')}</label>
          <input id={`${id}-n`} value={name} maxLength={120} placeholder={t('prices.series.namePlaceholder')} onChange={(e) => setName(e.target.value)} data-autofocus aria-invalid={touched && name.trim() === ''} />
          {touched && name.trim() === '' && <div className="field-error">{t('prices.series.nameRequired')}</div>}
        </div>
        <div className="form-field">
          <label htmlFor={`${id}-d`}>{t('prices.series.description')}</label>
          <input id={`${id}-d`} value={description} maxLength={300} onChange={(e) => setDescription(e.target.value)} />
        </div>
        <Failure error={create.error ?? change.error} />
        <div className="refill-actions">
          <button type="submit" className="btn btn-solid" disabled={busy}>{series ? t('prices.form.saveEdit') : t('prices.series.create')}</button>
          <button type="button" className="btn" disabled={busy} onClick={onClose}>{t('common.cancel')}</button>
        </div>
      </form>
    </Dialog>
  )
}

/** Saisir les prix d'une série à la main : un prix pour une période de jours, ou plusieurs valeurs collées (« date ; prix »). */
function ValuesDialog({ series, unit, currency, now, onClose }: {
  series: PriceSeries; unit: string; currency: string; now: string; onClose: () => void
}) {
  const t = useT()
  const id = useId()
  const write = useWriteSeriesValues()
  const today = now.slice(0, 10)
  const [tab, setTab] = useState<'range' | 'paste'>('range')
  const [from, setFrom] = useState(today)
  const [to, setTo] = useState(today)
  const [price, setPrice] = useState('')
  const [text, setText] = useState('')
  const [granularity, setGranularity] = useState<'day' | 'hour'>('day')
  const [touched, setTouched] = useState(false)
  const history = useSeriesValues(series.code, `${addDaysIso(today, -13)}`, addDaysIso(today, 1))

  const days = daysRange(from, to)
  const amount = parseAmount(price)
  const parsed = useMemo(() => parseSeriesText(text, granularity), [text, granularity])
  const rangeOk = days.length > 0 && amount !== null && amount >= 0
  const pasteOk = parsed.values.length > 0 && parsed.errors.length === 0

  function submit(e: React.FormEvent) {
    e.preventDefault()
    if (tab === 'range') {
      if (!rangeOk) { setTouched(true); return }
      write.mutate({ code: series.code, granularity: 'day', values: days.map((d) => ({ t: d, price: amount ?? 0 })) }, { onSuccess: onClose })
    } else {
      if (!pasteOk) { setTouched(true); return }
      write.mutate({ code: series.code, granularity, values: parsed.values }, { onSuccess: onClose })
    }
  }

  return (
    <Dialog title={t('prices.values.title', { name: series.name })} onClose={onClose}>
      <form className="pd-body" onSubmit={submit} noValidate>
        <div className="seg" role="group" aria-label={t('prices.values.mode')}>
          <button type="button" className={tab === 'range' ? 'is-on' : ''} aria-pressed={tab === 'range'} onClick={() => setTab('range')}>{t('prices.values.range')}</button>
          <button type="button" className={tab === 'paste' ? 'is-on' : ''} aria-pressed={tab === 'paste'} onClick={() => setTab('paste')}>{t('prices.values.paste')}</button>
        </div>
        {tab === 'range' ? (
          <>
            <p className="muted">{t('prices.values.rangeHint')}</p>
            <div className="pd-two">
              <div className="form-field"><label htmlFor={`${id}-f`}>{t('prices.values.from')}</label><input id={`${id}-f`} type="date" value={from} onChange={(e) => { setFrom(e.target.value); if (to < e.target.value) setTo(e.target.value) }} /></div>
              <div className="form-field"><label htmlFor={`${id}-t`}>{t('prices.values.to')}</label><input id={`${id}-t`} type="date" value={to} min={from} onChange={(e) => setTo(e.target.value)} /></div>
            </div>
            <div className="form-field">
              <label htmlFor={`${id}-p`}>{t('prices.values.price', { unit })}</label>
              <span className="refill-input">
                <input id={`${id}-p`} inputMode="decimal" value={price} onChange={(e) => setPrice(e.target.value)} aria-invalid={touched && amount === null} />
                <span className="refill-unit">{currencySymbol(currency)}/{unit}</span>
              </span>
              {touched && !rangeOk && <div className="field-error">{t('prices.values.invalid')}</div>}
              {days.length > 1 && <div className="field-hint">{t('prices.values.days', { n: days.length })}</div>}
            </div>
          </>
        ) : (
          <>
            <p className="muted">{t(granularity === 'day' ? 'prices.values.pasteHintDay' : 'prices.values.pasteHintHour')}</p>
            <div className="seg" role="group" aria-label={t('prices.values.granularity')}>
              <button type="button" className={granularity === 'day' ? 'is-on' : ''} aria-pressed={granularity === 'day'} onClick={() => setGranularity('day')}>{t('prices.values.perDay')}</button>
              <button type="button" className={granularity === 'hour' ? 'is-on' : ''} aria-pressed={granularity === 'hour'} onClick={() => setGranularity('hour')}>{t('prices.values.perHour')}</button>
            </div>
            <textarea className="pd-paste" rows={7} value={text} spellCheck={false} aria-label={t('prices.values.paste')} onChange={(e) => setText(e.target.value)}
              placeholder={granularity === 'day' ? '2026-11-03;0,082\n2026-11-04;0,091' : '2026-11-03 14:00;0,082\n2026-11-03 15:00;0,079'} />
            {text.trim() !== '' && (
              <p className={parsed.errors.length ? 'field-error' : 'muted'} role="status">
                {parsed.errors.length ? t('prices.values.badLines', { lines: parsed.errors.slice(0, 5).join(', ') }) : t('prices.values.ok', { n: parsed.values.length })}
              </p>
            )}
            {touched && !pasteOk && text.trim() === '' && <div className="field-error">{t('prices.values.empty')}</div>}
          </>
        )}
        <Failure error={write.error} />
        <div className="refill-actions">
          <button type="submit" className="btn btn-solid" disabled={write.isPending}>{t('prices.values.save')}</button>
          <button type="button" className="btn" disabled={write.isPending} onClick={onClose}>{t('common.cancel')}</button>
        </div>
        {history.data && history.data.rows.length > 0 && (
          <details className="pd-recent">
            <summary>{t('prices.values.recent')}</summary>
            <table>
              <tbody>
                {[...history.data.rows].reverse().slice(0, 14).map((r) => (
                  <tr key={r.day}>
                    <td>{fmtDay(Date.parse(`${r.day}T12:00:00Z`), 'UTC')}</td>
                    <td className="num">{r.min === r.max ? fmtUnitPrice(r.avg, currency, unit) : `${fmtUnitPrice(r.min, currency, unit)} – ${fmtUnitPrice(r.max, currency, unit)}`}</td>
                    <td className="muted">{r.manual ? t('prices.values.manual') : ''}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </details>
        )}
      </form>
    </Dialog>
  )
}

function addDaysIso(date: string, n: number): string {
  const d = new Date(`${date}T00:00:00Z`)
  d.setUTCDate(d.getUTCDate() + n)
  return d.toISOString().slice(0, 10)
}

/** Séries de prix d'une ressource (prix du marché, indices) : où elles sont définies, jusqu'à quand elles ont des valeurs, qui les utilise. */
export function SeriesPanel({ data, canEdit, timezone }: { data: PricingResource; canEdit: boolean; timezone: string }) {
  const t = useT()
  const del = useDeleteSeries()
  const [dialog, setDialog] = useState<{ kind: 'new' } | { kind: 'rename' | 'values'; series: PriceSeries } | null>(null)
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null)
  const unit = prettyUnit(data.resource.unit)
  const currency = data.meta.currency
  if (data.series.length === 0 && !canEdit) return null

  return (
    <section className="pr-card pr-series">
      <div className="pr-card-head">
        <h3>{t('prices.series.title')}</h3>
        {canEdit && <button type="button" className="btn btn-small" onClick={() => setDialog({ kind: 'new' })}>{t('prices.series.new')}</button>}
      </div>
      <p className="muted">{t('prices.series.about')}</p>
      {data.series.length === 0 ? <p className="muted">{t('prices.series.none')}</p> : (
        <ul className="pr-series-list">
          {data.series.map((s) => (
            <li key={s.code}>
              <div className="pr-series-main">
                <strong>{s.name}</strong>
                <span className="pr-badge">{s.origin === 'app' ? t('prices.origin.app') : t('prices.origin.file')}</span>
                {s.stale && <span className="pr-badge is-warn">{t('prices.series.stale')}</span>}
                <div className="muted">
                  {s.points === 0 ? t('prices.series.noValues')
                    : t('prices.series.last', { price: fmtUnitPrice(s.last_price, currency, data.resource.unit), when: s.last_at ? fmtDay(Date.parse(s.last_at), timezone) : '—' })}
                  {' · '}{t('prices.series.usedBy', { n: s.used_by })}
                </div>
              </div>
              {canEdit && (
                <div className="pr-actions">
                  <button type="button" className="btn btn-small" onClick={() => setDialog({ kind: 'values', series: s })}>{t('prices.series.enter')}</button>
                  {s.origin === 'app' && <button type="button" className="link-btn" onClick={() => setDialog({ kind: 'rename', series: s })}>{t('prices.series.rename')}</button>}
                  {s.origin === 'app' && s.used_by === 0 && (confirmDelete === s.code
                    ? <>
                        <button type="button" className="link-btn is-danger" disabled={del.isPending} onClick={() => del.mutate(s.code, { onSuccess: () => setConfirmDelete(null) })}>{t('prices.confirmDelete')}</button>
                        <button type="button" className="link-btn" onClick={() => setConfirmDelete(null)}>{t('common.cancel')}</button>
                      </>
                    : <button type="button" className="link-btn" onClick={() => setConfirmDelete(s.code)}>{t('prices.delete')}</button>)}
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
      <Failure error={del.error} />
      {dialog?.kind === 'new' && <SeriesDialog resource={data.resource} onClose={() => setDialog(null)} />}
      {dialog?.kind === 'rename' && <SeriesDialog resource={data.resource} series={dialog.series} onClose={() => setDialog(null)} />}
      {dialog?.kind === 'values' && <ValuesDialog series={dialog.series} unit={unit} currency={currency} now={data.meta.now} onClose={() => setDialog(null)} />}
    </section>
  )
}
