import { Info } from 'lucide-react'
import { useT } from '../i18n'
import { Icon } from './Icon'

/** Bandeau discret (un seul, posé par l'application) : l'usine n'a aucune mesure en base. Texte vérifié : la saisie d'une heure vide existe (Administration > Données). */
export function NoDataBanner() {
  const t = useT()
  return (
    <p className="nodata-banner" role="status"><Icon icon={Info} size={16} />{t('app.noData.banner')}</p>
  )
}
