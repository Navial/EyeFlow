/**
 * Page « Flux » (NOTES_H.md §11.2) : vue d'ensemble de tous les flux actifs et modification d'un flux existant.
 * Lecture : `data.read` ; écriture : `config.edit` (le serveur réécrit le fichier d'usine puis recharge la base, comme pour une machine).
 * La création d'un flux passe par `useSaveConfig` (`POST /flows`), les sources par `api/sources.ts`.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useLocalizer } from '../i18n'
import { getJson, patchJson } from './client'
import type { FlowOverview, FlowUsage, SaveResult } from './types'

const MINUTE = 60_000

/**
 * Corps de `PATCH /flows/{code}` : champs absents = inchangés ; `max: null` enlève le plafond, `description: null` l'efface. Réponse : `SaveResult`.
 * `low_pct` : seuil de stock bas en % de la capacité (entrée d'usage `storage`), `null` = seuil par défaut de la règle.
 */
export interface FlowPatchBody {
  usage?: FlowUsage
  max?: number | null
  low_pct?: number | null
  loss?: boolean
  description?: string | null
}

/** Clé commune des requêtes de la page : `isAffectedKey` (features/sources/model.ts) la relit après toute écriture de sources. */
export const FLOWS_KEY = 'flows'

/** Tous les flux actifs avec leurs sources, leur provenance et leurs alertes en cours ; relu chaque minute (une alerte apparaît sans recharger). */
export function useFlowsOverview(enabled = true) {
  const localize = useLocalizer()
  return useQuery({
    queryKey: [FLOWS_KEY, 'overview'],
    queryFn: ({ signal }) => getJson<FlowOverview[]>('/flows/overview', undefined, signal),
    select: localize,
    enabled,
    refetchInterval: MINUTE,
    staleTime: 30_000,
  })
}

/** Modifie usage, maximum, perte ou description d'un flux (le trajet ne change pas). Tout est relu ensuite : le fichier d'usine a été rechargé. */
export function usePatchFlow() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ code, body }: { code: string; body: FlowPatchBody }) => patchJson<SaveResult>(`/flows/${encodeURIComponent(code)}`, body),
    onSuccess: () => qc.invalidateQueries(),
  })
}
