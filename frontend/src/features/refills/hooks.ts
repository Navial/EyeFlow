import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { deleteJson, getJson, postJson } from '../../api/client'
import type { ConsistencyResponse, GaugeRow, Refill, RefillKind, RefillsResponse, StockInfo, StockState } from '../../api/types'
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

/** Prix d'un plein détecté ou d'une livraison saisie (deux routes, selon `kind`). */
export function usePriceRefill() {
  const done = useAfterChange()
  return useMutation({
    mutationFn: ({ id, unitPrice, kind = 'refill', entity }: { id: number; unitPrice: number; kind?: RefillKind; entity?: string }) =>
      kind === 'delivery'
        ? postJson<Refill>(`/storage/${entity}/deliveries/${id}/price`, { unit_price: unitPrice })
        : postJson<Refill>(`/storage/refills/${id}/price`, { unit_price: unitPrice }),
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

/**
 * Recoupement d'un stock. Capteur de niveau : niveau relevé contre sortie mesurée sur les 7 derniers jours (période par défaut de l'API).
 * Stock sans capteur : les relevés de jauge sont rares (un par mois) : `range` demande une période plus large.
 */
export function useConsistency(entity: string | null, resource: string | null, enabled: boolean, range?: { from: string; to: string }) {
  return useQuery({
    queryKey: ['consistency', entity, resource, range?.from ?? null, range?.to ?? null],
    queryFn: ({ signal }) => getJson<ConsistencyResponse>(`/storage/${entity}/consistency`, { ...(resource ? { resource } : {}), ...(range ?? {}) }, signal),
    enabled: enabled && entity !== null,
    placeholderData: keepPreviousData,
    staleTime: 60_000,
  })
}

// ----------------------------------------------------------------------------- stocks : capteur de niveau, livraisons saisies, relevés de jauge
export const STOCKS_KEY = ['storage-stocks'] as const

/** Les stocks de l'usine et la façon dont leur niveau est connu : liste des formulaires de saisie. */
export function useStocks(enabled = true) {
  const localize = useLocalizer()
  return useQuery({
    queryKey: STOCKS_KEY,
    queryFn: ({ signal }) => getJson<{ rows: StockInfo[] }>('/storage/stocks', undefined, signal),
    select: localize,
    enabled,
    staleTime: 60_000,
  })
}

/** Capteur déclaré, dernier relevé de jauge et dernière livraison d'un stock. */
export function useStockState(entity: string | null, resource: string | null, enabled = true) {
  return useQuery({
    queryKey: ['storage-state', entity, resource],
    queryFn: ({ signal }) => getJson<StockState>(`/storage/${entity}/state`, resource ? { resource } : undefined, signal),
    enabled: enabled && entity !== null,
    staleTime: 30_000,
  })
}

/** Derniers relevés de jauge d'un stock (réservé à `finance.read`, comme la liste des livraisons). */
export function useGauges(entity: string | null, resource: string | null, enabled: boolean) {
  return useQuery({
    queryKey: ['storage-gauges', entity, resource],
    queryFn: ({ signal }) => getJson<{ rows: GaugeRow[] }>(`/storage/${entity}/gauges`, { ...(resource ? { resource } : {}), limit: 6 }, signal),
    enabled: enabled && entity !== null,
    staleTime: 30_000,
  })
}

export interface DeliveryInput { entity: string; resource: string; t: string; quantity: number; unitPrice: number | null }
export interface GaugeInput { entity: string; resource: string; t: string; level: number }

/** Saisir une livraison reçue : le niveau déduit, la facture et les prix moyens en dépendent, on relit tout. */
export function useAddDelivery() {
  const done = useAfterChange()
  return useMutation({
    mutationFn: (d: DeliveryInput) =>
      postJson<Refill>(`/storage/${d.entity}/deliveries`, { t: d.t, quantity: d.quantity, resource: d.resource, ...(d.unitPrice === null ? {} : { unit_price: d.unitPrice }) }),
    onSuccess: done,
  })
}

export function useDeleteDelivery() {
  const done = useAfterChange()
  return useMutation({ mutationFn: ({ entity, id }: { entity: string; id: number }) => deleteJson(`/storage/${entity}/deliveries/${id}`), onSuccess: done })
}

/** Saisir un relevé de jauge : il recale le niveau déduit. */
export function useAddGauge() {
  const done = useAfterChange()
  return useMutation({
    mutationFn: (g: GaugeInput) => postJson<GaugeRow>(`/storage/${g.entity}/gauges`, { t: g.t, level: g.level, resource: g.resource }),
    onSuccess: done,
  })
}

export function useDeleteGauge() {
  const done = useAfterChange()
  return useMutation({ mutationFn: ({ entity, id }: { entity: string; id: number }) => deleteJson(`/storage/${entity}/gauges/${id}`), onSuccess: done })
}
