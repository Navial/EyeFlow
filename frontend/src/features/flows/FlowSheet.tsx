import { ArrowLeft, Check } from 'lucide-react'
import { useEffect, useRef, type ReactNode } from 'react'
import { useFlowsOverview } from '../../api/flows'
import { useResources } from '../../api/queries'
import type { FlowOverview } from '../../api/types'
import { useAuth } from '../../auth/AuthContext'
import { canCorrectData } from '../../auth/model'
import { ErrorText } from '../../components/ErrorText'
import { Icon } from '../../components/Icon'
import { useT, type TKey } from '../../i18n'
import { routeHref } from '../../state/route'
import { SourcesSection } from '../sources/SourcesSection'
import { ControlStep } from './ControlStep'
import { alertCount, fromName, pathLabel, toName, usageSummary, STEPS, type Step } from './model'
import { OriginBadge, ResourceLabel } from './parts'
import { TrajetStep } from './TrajetStep'

const STEP_LABEL: Record<Step, TKey> = { trajet: 'flows.step.trajet', valeur: 'flows.step.valeur', controle: 'flows.step.controle' }
const STEP_SUB: Record<Step, TKey> = { trajet: 'flows.step.trajet.sub', valeur: 'flows.step.valeur.sub', controle: 'flows.step.controle.sub' }

/** Fil des étapes : de vrais liens (adresse `#/flux?flow=…&step=…`), donc au clavier, avec retour arrière du navigateur et lien partageable. */
export function StepNav({ steps, current, hrefOf, status }: {
  steps: readonly { id: string; label: TKey; sub?: TKey }[]
  current: string
  /** Absent : l'étape n'est pas accessible (assistant : étapes pas encore atteintes). */
  hrefOf?: (id: string) => string | null
  status?: (id: string) => ReactNode
}) {
  const t = useT()
  const index = steps.findIndex((s) => s.id === current)
  return (
    <nav aria-label={t('flows.steps.label')}>
      <ol className="fx-steps">
        {steps.map((s, i) => {
          const href = hrefOf?.(s.id) ?? null
          const done = i < index
          const inner = (
            <>
              <span className="fx-step-n" aria-hidden="true">{done ? <Icon icon={Check} size={14} stroke={2.6} /> : i + 1}</span>
              <span className="fx-step-text">
                <b>{t(s.label)}</b>
                {s.sub && <small className="muted">{t(s.sub)}</small>}
                {status?.(s.id)}
              </span>
            </>
          )
          return (
            <li key={s.id} className={`fx-step${s.id === current ? ' is-current' : ''}${done ? ' is-done' : ''}`}>
              {href ? <a href={href} aria-current={s.id === current ? 'step' : undefined}>{inner}</a>
                : <span className="fx-step-static" aria-current={s.id === current ? 'step' : undefined}>{inner}</span>}
            </li>
          )
        })}
      </ol>
    </nav>
  )
}

/** Fiche d'un flux en trois étapes : Trajet (d'où à où, comment il est utilisé), Valeur (les sources), Contrôle (écarts toléré, alertes). */
export function FlowSheet({ code, step }: { code: string; step: Step }) {
  const t = useT()
  const q = useFlowsOverview()
  const resQ = useResources()
  const title = useRef<HTMLHeadingElement>(null)
  const canCorrect = canCorrectData(useAuth().state)
  const flow: FlowOverview | undefined = q.data?.find((f) => f.code === code)
  const resource = resQ.data?.find((r) => r.code === flow?.resource)

  // Le titre prend le focus à l'ouverture de la fiche (lecteurs d'écran : on annonce où l'on est).
  const opened = useRef<string | null>(null)
  useEffect(() => {
    if (flow && opened.current !== code) { opened.current = code; title.current?.focus() }
  }, [flow, code])

  const back = <a className="fx-back" href={routeHref('flux')}><Icon icon={ArrowLeft} size={15} />{t('flows.back')}</a>

  if (q.isLoading) return <div className="fx">{back}<p className="muted">{t('flows.loading')}</p></div>
  if (q.isError && !flow) {
    return (
      <div className="fx">{back}
        <div className="fx-card" role="alert"><p className="form-error"><ErrorText error={q.error} /></p>
          <button type="button" className="btn" onClick={() => { void q.refetch() }}>{t('auth.retry')}</button></div>
      </div>
    )
  }
  if (!flow) {
    return (
      <div className="fx">{back}
        <div className="fx-card fx-empty"><h2>{t('flows.missing.title')}</h2><p>{t('flows.missing.text', { code })}</p></div>
      </div>
    )
  }

  const alerts = alertCount(flow)
  const stepStatus = (id: string): ReactNode => {
    if (id === 'valeur') return <small className={flow.sources_count === 0 ? 'fx-step-flag' : 'muted'}>{flow.sources_count === 0 ? t('sources.summaryNone') : t('sources.count', { n: flow.sources_count })}</small>
    if (id === 'controle' && alerts > 0) return <small className="fx-step-flag">{t('flows.step.alerts', { n: alerts })}</small>
    return null
  }

  return (
    <div className="fx">
      {back}
      <header className="fx-sheet-head">
        <div>
          <h2 ref={title} tabIndex={-1}>{pathLabel(flow)}</h2>
          <p className="fx-sheet-sub">
            <ResourceLabel resource={resource} code={flow.resource} />
            <span className="muted">· {usageSummary(flow)}</span>
          </p>
          <p className="fx-links">
            <a href={routeHref('consommations', { entity: flow.from })}>{t('link.equipment', { name: fromName(flow) })}</a>
            <a href={routeHref('consommations', { entity: flow.to })}>{t('link.equipment', { name: toName(flow) })}</a>
            {canCorrect && <a href={routeHref('admin', { section: 'data', flow: flow.code })}>{t('link.hourly')}</a>}
          </p>
        </div>
        <OriginBadge flow={flow} />
      </header>

      <StepNav steps={STEPS.map((s) => ({ id: s, label: STEP_LABEL[s], sub: STEP_SUB[s] }))} current={step}
        hrefOf={(id) => routeHref('flux', { flow: code, step: id })} status={stepStatus} />

      <div className="fx-card fx-panel" role="region" aria-label={t(STEP_LABEL[step])}>
        {step === 'trajet' && <TrajetStep flow={flow} resource={resource} />}
        {step === 'valeur' && (
          <>
            <p className="muted fx-lead">{t('flows.valeur.intro')}</p>
            {flow.mode === 'computed' ? <p>{t('flows.valeur.computed')}</p> : <SourcesSection flow={flow.code} embedded />}
          </>
        )}
        {step === 'controle' && <ControlStep flow={flow} />}
      </div>
    </div>
  )
}
