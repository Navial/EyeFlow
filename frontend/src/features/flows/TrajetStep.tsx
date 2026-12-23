import { useState, type FormEvent } from 'react'
import { usePatchFlow } from '../../api/flows'
import type { FlowOverview, Resource } from '../../api/types'
import { useT } from '../../i18n'
import { fmtPercent } from '../../lib/format'
import { routeHref } from '../../state/route'
import { DeleteItem } from '../edit/DeleteItem'
import { useEditor } from '../edit/EditContext'
import { Field, LossCheck, UsageControls } from '../edit/EditDialog'
import { useCanEdit } from '../edit/useCanEdit'
import { ServerError } from '../sources/ConfirmDialog'
import { buildPatch, draftFrom, fromName, hasLowPct, isLowPct, lowPctProblems, pathLabel, toName, trajetProblems, usageSummary, type TrajetDraft } from './model'
import { ResourceLabel } from './parts'

/**
 * Étape « Trajet » : la ressource et les deux équipements sont en lecture seule (ils font le code du flux et son historique) ;
 * la nature (perte), l'usage, le maximum et la description se modifient avec la permission `config.edit`.
 */
export function TrajetStep({ flow, resource }: { flow: FlowOverview; resource: Resource | undefined }) {
  const t = useT()
  const canEdit = useCanEdit()
  const { notify } = useEditor()
  // Le brouillon est repris à zéro quand les valeurs du serveur changent (après un enregistrement, ou si quelqu'un d'autre a modifié le flux).
  const signature = JSON.stringify([flow.loss, flow.usage, flow.max, flow.low_pct ?? null, flow.description, flow.descriptions ?? null])
  return (
    <div className="fx-trajet">
      <dl className="fx-kv">
        <div><dt>{t('edit.flowResource')}</dt><dd><ResourceLabel resource={resource} code={flow.resource} /></dd></div>
        <div><dt>{t('edit.flowFromField')}</dt><dd>{fromName(flow)}</dd></div>
        <div><dt>{t('edit.flowToField')}</dt><dd>{toName(flow)}</dd></div>
        <div><dt>{t('flows.trajet.code')}</dt><dd><code>{flow.code}</code></dd></div>
      </dl>
      <p className="muted fx-note">{t('flows.trajet.fixed')}</p>
      {canEdit ? <TrajetForm key={signature} flow={flow} /> : <TrajetReadOnly flow={flow} />}
      {canEdit && (
        <div className="fx-actions fx-delete">
          <DeleteItem kind="flows" code={flow.code} name={pathLabel(flow)} onDeleted={(n) => { window.location.hash = routeHref('flux'); notify(n) }} />
        </div>
      )}
    </div>
  )
}

function TrajetReadOnly({ flow }: { flow: FlowOverview }) {
  const t = useT()
  return (
    <>
      <dl className="fx-kv">
        <div><dt>{t('edit.flowKind')}</dt><dd>{flow.loss ? t('flows.trajet.kind.loss') : t('flows.trajet.kind.useful')}</dd></div>
        <div><dt>{t('edit.flowUsageField')}</dt><dd>{usageSummary(flow)}</dd></div>
        {!flow.loss && flow.usage === 'storage' && (
          <div><dt>{t('flows.lowPct')}</dt><dd>{isLowPct(flow.low_pct) ? fmtPercent(flow.low_pct / 100) : <span className="muted">{t('flows.lowPct.default')}</span>}</dd></div>
        )}
        <div><dt>{t('edit.description')}</dt><dd>{flow.description || <span className="muted">—</span>}</dd></div>
      </dl>
      <p className="muted fx-note">{t('flows.trajet.readonly')}</p>
    </>
  )
}

function TrajetForm({ flow }: { flow: FlowOverview }) {
  const t = useT()
  const { notify } = useEditor()
  const patch = usePatchFlow()
  const [draft, setDraft] = useState<TrajetDraft>(() => draftFrom(flow))
  const [attempted, setAttempted] = useState(false)
  const body = buildPatch(flow, draft)
  const dirty = Object.keys(body).length > 0
  const problems = [...trajetProblems(draft), ...lowPctProblems(draft)]
  const set = (p: Partial<TrajetDraft>) => setDraft((d) => ({ ...d, ...p }))

  const submit = (e: FormEvent) => {
    e.preventDefault()
    setAttempted(true)
    if (problems.length > 0 || !dirty) return
    patch.mutate({ code: flow.code, body }, {
      onSuccess: (r) => notify({ title: t('edit.saved.updated', { what: `${fromName(flow)} → ${toName(flow)}`, file: r.file }), lines: r.warnings }),
    })
  }

  return (
    <form className="fx-form" onSubmit={submit} noValidate>
      <div className="fx-fields">
        <div className="ffield">
          <span className="ffield-label">{t('edit.flowKind')}</span>
          <LossCheck checked={draft.loss} onChange={(loss) => set({ loss })} />
          <span className="ffield-hint">{t('edit.flowLossHint')}</span>
        </div>
        {!draft.loss && (
          <div className="ffield is-wide">
            <span className="ffield-label">{t('edit.flowUsageField')}</span>
            <div className="fx-usage-row">
              <UsageControls usage={draft.usage} max={draft.max} unit={flow.unit} onUsage={(usage) => set({ usage })} onMax={(max) => set({ max })} />
              {hasLowPct(draft) && (
                <label className="fx-low">
                  <span>{t('flows.lowPct')}</span>
                  <input type="text" inputMode="decimal" value={draft.lowPct} placeholder={t('flows.lowPct.default')} aria-invalid={attempted && problems.includes('low_invalid') ? true : undefined}
                    onChange={(e) => set({ lowPct: e.target.value })} />
                  <span className="muted">%</span>
                </label>
              )}
            </div>
            <span className="ffield-hint">{t('edit.flowUsageHint')}</span>
            {hasLowPct(draft) && (
              <span className="ffield-hint">{t('flows.lowPct.hint')} <a href={routeHref('alerts', { tab: 'rules' })}>{t('flows.lowPct.rules')}</a></span>
            )}
            {attempted && problems.includes('max_invalid') && <span className="field-error">{t('edit.problem.max')}</span>}
            {attempted && problems.includes('low_invalid') && <span className="field-error">{t('flows.problem.lowPct')}</span>}
          </div>
        )}
        <Field label={t('edit.description')} wide>
          <input type="text" value={draft.description} onChange={(e) => set({ description: e.target.value })} maxLength={500} />
        </Field>
      </div>
      <ServerError error={patch.error} />
      <div className="fx-actions">
        <button type="submit" className="btn btn-solid" disabled={patch.isPending || !dirty}>{patch.isPending ? t('edit.saving') : t('edit.save')}</button>
        {dirty && <button type="button" className="btn" disabled={patch.isPending} onClick={() => { setDraft(draftFrom(flow)); setAttempted(false); patch.reset() }}>{t('flows.trajet.discard')}</button>}
        {!dirty && <span className="muted">{t('flows.trajet.unchanged')}</span>}
      </div>
    </form>
  )
}
