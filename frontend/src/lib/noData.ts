import type { SiteInfo } from '../api/types'

/** Écrans qui montrent des mesures : le bandeau « aucune mesure » y est affiché (pas sur Documentation, Paramètres ni Administration). */
const DATA_SCREENS = new Set(['usine', 'consommations', 'flux', 'alerts', 'facture', 'prix'])

/** Vrai quand l'usine n'a aucune mesure en base (ou que l'API ne donne pas de bloc `measurements`). Une donnée absente n'est jamais remplacée par une valeur inventée. */
export function hasNoMeasurements(site: Pick<SiteInfo, 'measurements'> | null | undefined): boolean {
  if (!site) return false
  const m = site.measurements
  return !m || !m.rows || m.last === null
}

/** Le bandeau « aucune mesure » s'affiche-t-il : usine sans mesure ET écran de données. */
export function showNoDataBanner(site: Pick<SiteInfo, 'measurements'> | null | undefined, screen: string): boolean {
  return hasNoMeasurements(site) && DATA_SCREENS.has(screen)
}
