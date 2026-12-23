import { ArrowUpRight } from 'lucide-react'
import { useT } from '../i18n'
import { routeHref } from '../state/route'
import { Icon } from './Icon'

/** Petit lien « Flux » à côté d'un chiffre : ouvre la fiche du flux qui l'a donné. `path` : « Citerne → Chaudière », pour l'infobulle et les lecteurs d'écran. */
export function FlowLink({ flow, path }: { flow: string; path: string }) {
  const t = useT()
  const label = t('link.flow.open', { path })
  return <a className="flow-link" href={routeHref('flux', { flow })} title={label} aria-label={label}>{t('link.flow')}<Icon icon={ArrowUpRight} size={13} /></a>
}
