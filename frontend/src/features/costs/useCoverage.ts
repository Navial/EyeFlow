import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { getJson } from '../../api/client'
import type { CoverageResponse } from '../../api/types'
import { useLocalizer } from '../../i18n'

const MINUTE = 60_000

/**
 * Taux de couverture mesurée d'une période (GET /coverage) : parts mesurée / estimée de la quantité de référence (NOTES_H.md §6).
 * L'absence de la route (ancien serveur) ou toute erreur ne se voit jamais : `data` reste vide et le bandeau n'apparaît pas.
 * `period` : dates locales (`to` exclu) comme les autres routes ; null = pas de requête.
 */
export function useCoverage(period: { from: string; to: string } | null | undefined, opts: { live?: boolean } = {}) {
  const localize = useLocalizer()
  return useQuery({
    queryKey: ['coverage', period?.from ?? '', period?.to ?? ''],
    queryFn: ({ signal }) => getJson<CoverageResponse>('/coverage', { from: period!.from, to: period!.to }, signal),
    select: localize,
    enabled: !!period && period.from !== '',
    // Une route absente (404) ou en erreur ne change pas en réessayant : pas de nouvel essai, et plus de rafraîchissement automatique.
    retry: false,
    placeholderData: keepPreviousData,
    refetchInterval: (query) => (opts.live && query.state.status !== 'error' ? MINUTE : false),
    staleTime: 30_000,
  })
}
