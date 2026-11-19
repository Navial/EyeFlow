/**
 * Requêtes et écritures des sources de valeur d'un flux (NOTES_H.md §6). Lecture : `data.read` ; écriture : `config.edit`.
 * Une écriture recalcule les valeurs de référence côté serveur : on relit donc tout ce qui en dépend (voir `isAffectedKey`).
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useLocalizer } from '../i18n'
import { isAffectedKey } from '../features/sources/model'
import { deleteJson, getJson, postJson, putJson } from './client'
import type { FlowSource, FlowSourcesResponse, FlowSourcesSeriesResponse, SourceEvent, SourceInput, SourceReading } from './types'

const MINUTE = 60_000
const enc = encodeURIComponent

export interface SourcesPeriod { from: string; to: string }

/** Sources d'un flux avec leur état, leurs chiffres sur la période et les événements ; relues chaque minute (une bascule apparaît sans recharger). */
export function useFlowSources(flow: string, period: SourcesPeriod, enabled = true) {
  const localize = useLocalizer()
  return useQuery({
    queryKey: ['sources', 'flow', flow, period.from, period.to],
    queryFn: ({ signal }) => getJson<FlowSourcesResponse>(`/flows/${enc(flow)}/sources`, { from: period.from, to: period.to }, signal),
    select: localize,
    enabled: enabled && flow !== '' && period.from !== '',
    // Pas de `placeholderData` : en passant d'un flux à un autre, les sources de l'ancien ne doivent jamais rester affichées (et modifiables).
    refetchInterval: MINUTE,
    staleTime: 30_000,
  })
}

/** Référence et sources du flux côte à côte (graphique de comparaison). */
export function useFlowSourcesSeries(flow: string, period: SourcesPeriod, granularity: 'hour' | 'day', enabled = true) {
  return useQuery({
    queryKey: ['sources', 'series', flow, period.from, period.to, granularity],
    queryFn: ({ signal }) => getJson<FlowSourcesSeriesResponse>(`/flows/${enc(flow)}/sources/series`, { from: period.from, to: period.to, granularity }, signal),
    enabled: enabled && flow !== '' && period.from !== '',
    staleTime: 30_000,
  })
}

/** Événements de bascule de toute l'usine ; `open` = seulement ceux qui sont en cours. */
export function useSourceEvents(open: boolean, period?: SourcesPeriod, enabled = true) {
  const localize = useLocalizer()
  return useQuery({
    queryKey: ['sources', 'events', open, period?.from ?? '', period?.to ?? ''],
    queryFn: ({ signal }) => getJson<SourceEvent[]>('/sources/events', { open: open ? true : undefined, from: period?.from, to: period?.to }, signal),
    select: localize,
    enabled,
    refetchInterval: MINUTE,
    staleTime: 30_000,
  })
}

/** Relevés d'index d'une source manuelle. */
export function useSourceReadings(code: string, enabled = true) {
  return useQuery({
    queryKey: ['sources', 'readings', code],
    queryFn: ({ signal }) => getJson<SourceReading[]>(`/sources/${enc(code)}/readings`, undefined, signal),
    enabled: enabled && code !== '',
    staleTime: 15_000,
  })
}

/** Relit ce que change une écriture : sources, graphe, séries, coûts, couverture, qualité. */
function useAfterWrite() {
  const qc = useQueryClient()
  return () => qc.invalidateQueries({ predicate: (q) => isAffectedKey(q.queryKey) })
}

export function useCreateSource(flow: string) {
  const done = useAfterWrite()
  return useMutation({ mutationFn: (body: SourceInput) => postJson<FlowSource>(`/flows/${enc(flow)}/sources`, body), onSuccess: done })
}

export function useUpdateSource() {
  const done = useAfterWrite()
  return useMutation({ mutationFn: ({ code, body }: { code: string; body: SourceInput }) => putJson<FlowSource>(`/sources/${enc(code)}`, body), onSuccess: done })
}

/** « Retirer » : la source passe en `retired`, ses valeurs restent. */
export function useRetireSource() {
  const done = useAfterWrite()
  return useMutation({ mutationFn: (code: string) => deleteJson(`/sources/${enc(code)}`), onSuccess: done })
}

/** Nouvel ordre de priorité : toutes les sources actives ou prévues du flux, dans l'ordre voulu. */
export function useReorderSources(flow: string) {
  const done = useAfterWrite()
  return useMutation({ mutationFn: (codes: string[]) => putJson<unknown>(`/flows/${enc(flow)}/sources/order`, { codes }), onSuccess: done })
}

export function useAddReading(code: string) {
  const done = useAfterWrite()
  return useMutation({ mutationFn: (body: { ts: string; index_value: number }) => postJson<SourceReading>(`/sources/${enc(code)}/readings`, body), onSuccess: done })
}

export function useDeleteReading(code: string) {
  const done = useAfterWrite()
  return useMutation({ mutationFn: (id: number) => deleteJson(`/sources/${enc(code)}/readings/${id}`), onSuccess: done })
}
