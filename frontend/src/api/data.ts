/**
 * Vue « Données » (Administration) : valeurs horaires brutes d'un flux et corrections avec motif. Contrat : NOTES_N.md §7.4 et §7.8.3.
 * Lecture : `data.read` ; corriger et rétablir : `data.correct` (admin, gestionnaire). Aucun euro dans ces routes.
 * Les heures (`t`) sont en heure LOCALE de l'usine, avec leur décalage (`2026-10-25T02:00:00+01:00`) : on les renvoie telles quelles.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useLocalizer } from '../i18n'
import { getJson, postJson } from './client'
import type { NameMap } from './types'

export type CorrectionStatus = 'active' | 'reverted' | 'superseded'

export interface DataFlowInfo {
  code: string
  /** Peut être null (flux de la démo sans nom) : afficher le code. */
  name: string | null
  names?: NameMap | null
  unit: string
  resource: string
  /** Flux calculé (pertes, livraisons) : valeurs de démonstration, jamais corrigeables. */
  computed: boolean
  correctable: boolean
}

export interface HourCorrection {
  id: number
  original_quantity: number | null
  reason: string
  /** Nom d'affichage de l'auteur ; null = compte supprimé ou serveur sans authentification. */
  by: string | null
  at: string
}

export interface DataHour {
  /** Début de l'heure, heure locale de l'usine avec décalage explicite. */
  t: string
  /** null = trou (aucune valeur). */
  quantity: number | null
  /** 0 correcte, 1 estimée / répartie, 2 suspecte ; null = trou. */
  quality: number | null
  origin: 'sensor' | 'simulated' | 'manual' | 'computed' | null
  source: { code: string; kind: 'sensor' | 'estimate' | 'manual' } | null
  correction: HourCorrection | null
}

export interface DataHoursResponse {
  flow: DataFlowInfo
  from: string
  to: string
  hours: DataHour[]
}

export interface CorrectionRow {
  id: number
  flow: { code: string; name: string | null; names?: NameMap | null; unit: string }
  t: string
  new_quantity: number
  original_quantity: number | null
  original_quality: number | null
  original_origin: string | null
  /** Code de la source dont venait la valeur d'origine ; null = valeur directe ou trou. */
  original_source: string | null
  reason: string
  status: CorrectionStatus
  created_by: { id: number; name: string | null } | null
  created_at: string
  reverted_by: { id: number; name: string | null } | null
  reverted_at: string | null
}

export interface CorrectionBody {
  flow: string
  t: string
  quantity: number
  reason: string
}

/** Première clé de toutes les requêtes de cette vue. */
export const DATA_KEY = 'data'

export function useDataHours(flow: string | null, from: string, to: string, enabled = true) {
  const localize = useLocalizer()
  return useQuery({
    queryKey: [DATA_KEY, 'hours', flow, from, to],
    queryFn: ({ signal }) => getJson<DataHoursResponse>('/data/hours', { flow, from, to }, signal),
    select: localize,
    enabled: enabled && !!flow && from !== '' && to !== '',
    staleTime: 20_000,
  })
}

export function useCorrections(status: CorrectionStatus | '', enabled = true) {
  const localize = useLocalizer()
  return useQuery({
    queryKey: [DATA_KEY, 'corrections', status],
    queryFn: ({ signal }) => getJson<{ corrections: CorrectionRow[] }>('/data/corrections', { status: status || undefined }, signal),
    select: localize,
    enabled,
    staleTime: 20_000,
  })
}

/**
 * Après une correction ou un rétablissement, tout ce qui lit `measurement` doit être relu : cette vue, les séries et le diagramme de l'usine,
 * les stocks, les coûts, la qualité. `predicate` vient de `model.ts` (pur, testé).
 */
export function useCorrectionMutations(isAffected: (key: readonly unknown[]) => boolean) {
  const qc = useQueryClient()
  const done = () => qc.invalidateQueries({ predicate: (q) => isAffected(q.queryKey) })
  const correct = useMutation({
    mutationFn: (body: CorrectionBody) => postJson<{ correction: CorrectionRow }>('/data/corrections', body),
    onSettled: done,
  })
  const restore = useMutation({
    mutationFn: (id: number) => postJson<{ correction: CorrectionRow }>(`/data/corrections/${id}/restore`),
    onSettled: done,
  })
  return { correct, restore }
}
