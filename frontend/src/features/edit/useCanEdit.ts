import { useAuth } from '../../auth/AuthContext'
import { canEditConfig } from '../../auth/model'
import { useSite } from '../../api/queries'

/** Ajout / modification des zones, ressources et équipements : permission `config.edit` et API qui connaît le fichier d'usine. */
export function useCanEdit(): boolean {
  const site = useSite()
  return canEditConfig(useAuth().state) && site.data?.editing?.enabled === true
}
