import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { deleteJson, getJson, postJson, putJson } from '../../api/client'
import type {
  PriceCurveResponse, PriceSeries, PriceVersionBody, PriceVersionCreate, PricingOverview, PricingResource, SeriesValuesResponse,
} from '../../api/types'
import { useLocalizer } from '../../i18n'

const MINUTE = 60_000

export function usePricingOverview(enabled: boolean) {
  const localize = useLocalizer()
  return useQuery({
    queryKey: ['pricing', 'overview'],
    queryFn: ({ signal }) => getJson<PricingOverview>('/pricing/overview', undefined, signal),
    select: localize,
    enabled,
    staleTime: 30_000,
    refetchInterval: MINUTE,
  })
}

export function usePricingResource(code: string | null) {
  const localize = useLocalizer()
  return useQuery({
    queryKey: ['pricing', 'resource', code],
    queryFn: ({ signal }) => getJson<PricingResource>(`/pricing/resources/${encodeURIComponent(code ?? '')}`, undefined, signal),
    select: localize,
    enabled: code !== null,
    placeholderData: keepPreviousData,
    staleTime: 15_000,
  })
}

export interface CurveScope { resource: string; entity: string | null; flow: string | null; isRevenue: boolean }

export function usePriceCurve(scope: CurveScope | null, from: string, to: string) {
  return useQuery({
    queryKey: ['pricing', 'curve', scope, from, to],
    queryFn: ({ signal }) => getJson<PriceCurveResponse>('/pricing/curve', {
      resource: scope?.resource, entity: scope?.entity, flow: scope?.flow, is_revenue: scope?.isRevenue ? 'true' : 'false', from, to,
    }, signal),
    enabled: scope !== null,
    placeholderData: keepPreviousData,
    staleTime: 30_000,
  })
}

export function useSeriesValues(code: string | null, from: string, to: string) {
  return useQuery({
    queryKey: ['pricing', 'series-values', code, from, to],
    queryFn: ({ signal }) => getJson<SeriesValuesResponse>(`/pricing/series/${encodeURIComponent(code ?? '')}/values`, { from, to }, signal),
    enabled: code !== null,
    placeholderData: keepPreviousData,
  })
}

/** Un prix qui change déplace les coûts de tout l'écran Usine et Facture : on relit tout, comme pour le prix d'un plein. */
function useAfterChange() {
  const qc = useQueryClient()
  return () => qc.invalidateQueries()
}

export function useAddVersion() {
  const done = useAfterChange()
  return useMutation({ mutationFn: (body: PriceVersionCreate) => postJson<{ id: number }>('/pricing/versions', body), onSuccess: done })
}

export function useChangeVersion() {
  const done = useAfterChange()
  return useMutation({ mutationFn: ({ id, body }: { id: number; body: PriceVersionBody }) => putJson<{ id: number }>(`/pricing/versions/${id}`, body), onSuccess: done })
}

export function useDeleteVersion() {
  const done = useAfterChange()
  return useMutation({ mutationFn: (id: number) => deleteJson(`/pricing/versions/${id}`), onSuccess: done })
}

export function useCreateSeries() {
  const done = useAfterChange()
  return useMutation({
    mutationFn: (body: { name: string; resource: string; description?: string | null }) => postJson<{ code: string }>('/pricing/series', body),
    onSuccess: done,
  })
}

export function useChangeSeries() {
  const done = useAfterChange()
  return useMutation({
    mutationFn: ({ code, name, description }: { code: string; name?: string; description?: string | null }) =>
      putJson<{ code: string }>(`/pricing/series/${encodeURIComponent(code)}`, { name, description }),
    onSuccess: done,
  })
}

export function useDeleteSeries() {
  const done = useAfterChange()
  return useMutation({ mutationFn: (code: string) => deleteJson(`/pricing/series/${encodeURIComponent(code)}`), onSuccess: done })
}

export function useWriteSeriesValues() {
  const done = useAfterChange()
  return useMutation({
    mutationFn: ({ code, granularity, values }: { code: string; granularity: 'day' | 'hour'; values: { t: string; price: number }[] }) =>
      putJson<{ written: number }>(`/pricing/series/${encodeURIComponent(code)}/values`, { granularity, values }),
    onSuccess: done,
  })
}

export type { PriceSeries }
