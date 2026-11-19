import { FlowList } from './FlowList'
import { FlowSheet } from './FlowSheet'
import { FlowWizard } from './FlowWizard'
import { parseStep } from './model'
import type { RouteName } from '../../state/route'

/**
 * Page « Flux » (#/flux) : le tableau de tous les flux ; `?flow=<code>` ouvre la fiche (étapes Trajet / Valeur / Contrôle, `&step=…`) ;
 * `?new=1` ouvre l'assistant de création. L'adresse porte tout l'état : lien partageable, bouton « précédent » du navigateur qui fonctionne.
 */
export function FlowsView({ params, navigate }: { params: URLSearchParams; navigate: (name: RouteName, params?: Record<string, string>) => void }) {
  const flow = params.get('flow')
  if (params.get('new') === '1') {
    return <FlowWizard onDone={(to) => navigate('flux', to ? { flow: to.flow, ...(to.step ? { step: to.step } : {}) } : undefined)} />
  }
  if (flow) return <FlowSheet key={flow} code={flow} step={parseStep(params.get('step'))} />
  return <FlowList />
}

