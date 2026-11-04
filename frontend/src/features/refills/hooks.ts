import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { getJson, postJson } from '../../api/client'
import type { ConsistencyResponse, Refill, RefillsResponse } from '../../api/types'
import { useLocalizer } from '../../i18n'

const MINUTE = 60_000
export const REFILLS_KEY = ['refills'] as const

/** Pleins détectés (réservé à `finance.read`) ; relus chaque minute : un nouveau plein apparaît sans recharger la page. */
export function useRefills(enabled: boolean) {
  const localize = useLocalizer()
  return useQuery({
    queryKey: REFILLS_KEY,
    queryFn: ({ signal }) => getJson<RefillsResponse>('/storage/refills', { limit: 200 }, signal),
    select: localize,
    enabled,
    refetchInterval: MINUTE,
    staleTime: 15_000,
  })
}

/** Après un prix, tout ce qui porte des euros change (diagramme, facture, coûts par machine) : on relit tout. */
function useAfterChange() {
  const qc = useQueryClient()
  return () => qc.invalidateQueries()
}

export function usePriceRefill() {
  const done = useAfterChange()
  return useMutation({
    mutationFn: ({ id, unitPrice }: { id: number; unitPrice: number }) =>
      postJson<Refill>(`/storage/refills/${id}/price`, { unit_price: unitPrice }),
    onSuccess: done,
  })
}

export function useDismissRefill() {
  const done = useAfterChange()
  return useMutation({
    mutationFn: (id: number) => postJson<Refill>(`/storage/refills/${id}/dismiss`),
    onSuccess: done,
  })
}

/** Niveau relevé contre sortie mesurée sur les 7 derniers jours (période par défaut de l'API). */
export function useConsistency(entity: string | null, enabled: boolean) {
  return useQuery({
    queryKey: ['consistency', entity],
    queryFn: ({ signal }) => getJson<ConsistencyResponse>(`/storage/${entity}/consistency`, undefined, signal),
    enabled: enabled && entity !== null,
    placeholderData: keepPreviousData,
    staleTime: 60_000,
  })
}
