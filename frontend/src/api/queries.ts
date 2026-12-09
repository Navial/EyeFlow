import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useMemo } from 'react'
import { externalEntities, type EntityRef, type ZoneRef } from '../features/layers/unattributed'
import { useLocalizer } from '../i18n'
import { getJson, patchJson, postJson, putJson } from './client'
import type { CostBillResponse, EditableModel, Project, ProjectCreateBody, SaveResult } from './types'
import type { StockLevelResponse } from './types'
import type { BalanceResponse, BillResponse, EntityDetail, EntityFlowsResponse, GraphResponse, Resource, SeriesResponse, SiteInfo, TreeNodeDto } from './types'
import { toApiTime } from '../lib/time'

const MINUTE = 60_000

// Chaque requête passe par `select: localize` : les `name` de la réponse sont remplacés par leur traduction (champ `names` de l'API)
// dans la langue courante, sans nouvel appel au serveur quand la personne change de langue. Une NOUVELLE requête qui renvoie des
// noms doit faire de même (ou appeler `localName(item)` / `useName()` pour chaque nom affiché).

export function useSite() {
  const localize = useLocalizer()
  return useQuery({
    queryKey: ['site'],
    queryFn: ({ signal }) => getJson<SiteInfo>('/site', undefined, signal),
    select: localize,
    refetchInterval: MINUTE,
    staleTime: 30_000,
  })
}

export function useResources() {
  const localize = useLocalizer()
  return useQuery({
    queryKey: ['resources'],
    queryFn: ({ signal }) => getJson<Resource[]>('/resources', undefined, signal),
    select: localize,
    staleTime: 10 * MINUTE,
  })
}

export function useTree() {
  const localize = useLocalizer()
  return useQuery({
    queryKey: ['tree'],
    queryFn: ({ signal }) => getJson<TreeNodeDto>('/tree', undefined, signal),
    select: localize,
    staleTime: 10 * MINUTE,
  })
}

/** `external` : équipements de l'extérieur de l'usine (zones frontière), null tant qu'ils ne sont pas connus ; `failed` : ils ne le seront pas. */
export function useZoneMembership(enabled = true) {
  const zones = useQuery({ queryKey: ['zones'], queryFn: ({ signal }) => getJson<ZoneRef[]>('/zones', undefined, signal), enabled, staleTime: 10 * MINUTE })
  const entities = useQuery({ queryKey: ['entities'], queryFn: ({ signal }) => getJson<EntityRef[]>('/entities', undefined, signal), enabled, staleTime: 10 * MINUTE })
  const external = useMemo(() => (zones.data && entities.data ? externalEntities(zones.data, entities.data) : null), [zones.data, entities.data])
  return { external, failed: external === null && (zones.isError || entities.isError) }
}

/**
 * Le diagramme à l'heure `at` (instant en ms) ; `null` = dernière heure complète, rafraîchie chaque minute.
 * `span` = "day" : le cumul de la journée qui contient cette heure (le jour en cours : depuis minuit jusqu'à la dernière heure complète).
 */
export function useGraph(at: number | null, span: 'hour' | 'day' = 'hour') {
  const localize = useLocalizer()
  return useQuery({
    queryKey: ['graph', at, span],
    queryFn: ({ signal }) =>
      getJson<GraphResponse>('/graph', { level: 'flows', at: at === null ? undefined : toApiTime(at), span: span === 'day' ? 'day' : undefined }, signal),
    select: localize,
    placeholderData: keepPreviousData,
    refetchInterval: at === null ? MINUTE : false,
    staleTime: 30_000,
  })
}

export interface SeriesParams {
  resource: string
  from: string
  to?: string
  granularity: string
  /** 'cost' = montants en euros (quantité × tarif) au lieu des quantités ; demande la permission `finance.read`. */
  value?: 'quantity' | 'cost'
  /** Faux = pas de requête (l'écran Consommations est dans l'autre mode). */
  enabled?: boolean
}

export function useSeries(p: SeriesParams) {
  const localize = useLocalizer()
  return useQuery({
    queryKey: ['series', { resource: p.resource, from: p.from, to: p.to, granularity: p.granularity, value: p.value ?? 'quantity' }],
    queryFn: ({ signal }) =>
      getJson<SeriesResponse>('/series', { resource: p.resource, from: p.from, to: p.to, granularity: p.granularity, include_losses: true, value: p.value === 'cost' ? 'cost' : undefined }, signal),
    select: localize,
    placeholderData: keepPreviousData,
    enabled: p.enabled ?? true,
    staleTime: 30_000,
  })
}

export interface EntitySeriesParams {
  entity: string | null
  from: string
  to?: string
  granularity: string
  value?: 'quantity' | 'cost'
  enabled?: boolean
}

/** Évolution jour par jour (ou heure par heure) des flux d'une machine : vue « jour par jour » de l'écran Consommations. */
export function useEntitySeries(p: EntitySeriesParams) {
  const localize = useLocalizer()
  return useQuery({
    queryKey: ['entity-series', p.entity, p.from, p.to, p.granularity, p.value ?? 'quantity'],
    queryFn: ({ signal }) =>
      getJson<SeriesResponse>(`/entities/${p.entity}/series`, { from: p.from, to: p.to, granularity: p.granularity, value: p.value === 'cost' ? 'cost' : undefined }, signal),
    select: localize,
    enabled: (p.enabled ?? true) && p.entity !== null && p.from !== '',
    placeholderData: keepPreviousData,
    staleTime: 30_000,
  })
}

/** Fiche de configuration d'un équipement : ses rendements nominaux déclarés. */
export function useEntityDetail(entity: string) {
  return useQuery({
    queryKey: ['entity', entity],
    queryFn: ({ signal }) => getJson<EntityDetail>(`/entities/${entity}`, undefined, signal),
    staleTime: 10 * MINUTE,
  })
}

/** Flux entrants et sortants d'une machine sur une période, avec valeur en euros (vue « par machine » de l'écran Consommations). */
export function useEntityFlows(entity: string | null, from: string, to: string | undefined) {
  const localize = useLocalizer()
  return useQuery({
    queryKey: ['entity-flows', entity, from, to],
    queryFn: ({ signal }) => getJson<EntityFlowsResponse>(`/entities/${entity}/flows`, { from, to }, signal),
    select: localize,
    enabled: entity !== null && from !== '',
    placeholderData: keepPreviousData,
    staleTime: 30_000,
  })
}

export function useBalance(entity: string | null, from: string, to: string | undefined) {
  const localize = useLocalizer()
  return useQuery({
    queryKey: ['balance', entity, from, to],
    queryFn: ({ signal }) => getJson<BalanceResponse>(`/entities/${entity}/balance`, { from, to }, signal),
    select: localize,
    enabled: entity !== null,
    staleTime: 60_000,
  })
}

/** Facture réelle par ressource sur une période (dates locales, `to` exclu) ; rafraîchie chaque minute si `live`. */
export function useBill(from: string, to: string, enabled: boolean, live: boolean) {
  return useQuery({
    queryKey: ['bill', from, to],
    queryFn: ({ signal }) => getJson<BillResponse>('/costs/bill', { from, to, group_by: 'resource' }, signal),
    enabled,
    placeholderData: keepPreviousData,
    refetchInterval: live ? MINUTE : false,
    staleTime: 30_000,
  })
}

/**
 * Contenu modifiable du fichier d'usine (formulaires d'ajout et de modification). Sans `select: localize` : les noms y sont tels
 * qu'écrits dans le fichier (texte ou {en, fr, it}), c'est ce que le formulaire modifie.
 */
export function useEditable(enabled: boolean) {
  return useQuery({
    queryKey: ['editable'],
    queryFn: ({ signal }) => getJson<EditableModel>('/config/editable', undefined, signal),
    enabled,
    staleTime: 0,
  })
}

export type SaveKind = 'resources' | 'zones' | 'entities' | 'flows'
export interface SaveRequest { kind: SaveKind; code: string | null; body: Record<string, unknown> }

/** Création (code nul : le code est dans le corps) ou modification. Tout est relu ensuite : arbre, ressources, diagramme. */
export function useSaveConfig() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (r: SaveRequest) =>
      r.code === null
        ? postJson<SaveResult>(`/${r.kind}`, r.body)
        : patchJson<SaveResult>(`/${r.kind}/${encodeURIComponent(r.code)}`, r.body),
    onSuccess: () => qc.invalidateQueries(),
  })
}

export interface OrderRequest { kind: 'resources' | 'groups' | 'zones' | 'entities'; parent?: string; codes: string[] }

/** Nouvel ordre d'affichage de frères (glisser-déposer) : écrit dans le fichier d'usine, donc le même pour tout le monde. */
export function useReorder() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (r: OrderRequest) => putJson<SaveResult>('/order', r),
    onSuccess: () => qc.invalidateQueries(),
  })
}

/** Facture réelle (scénario `actual`) par ressource et par période de `granularity` ; dates locales, `to` exclu. */
export function useCostBill(from: string, to: string, granularity: string, enabled: boolean) {
  return useQuery({
    queryKey: ['costs', 'bill', from, to, granularity],
    queryFn: ({ signal }) => getJson<CostBillResponse>('/costs/bill', { from, to, granularity, group_by: 'resource' }, signal),
    enabled: enabled && from !== '',
    placeholderData: keepPreviousData,
    staleTime: 30_000,
  })
}

/** Projets (usines). Liste commune à tous les projets : sa clé ne dépend pas du projet affiché (voir `queryKeyHashFn` dans main.tsx). */
export function useProjects(enabled = true) {
  return useQuery({
    queryKey: ['projects'],
    queryFn: ({ signal }) => getJson<Project[]>('/projects', undefined, signal),
    enabled,
    staleTime: MINUTE,
  })
}

/** Crée un projet (vide, ou avec ressources / machines reprises d'un autre) ; renvoie le projet créé. */
export function useCreateProject() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: ProjectCreateBody) => postJson<Project>('/projects', body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['projects'] }),
  })
}

/** Niveau d'un stock dans le temps (capteur de niveau, niveau déduit ou calculé) : courbe de la fiche d'un stock. */
export function useStockLevel(entity: string | null, from: string, to: string | undefined, granularity: string) {
  return useQuery({
    queryKey: ['stock-level', entity, from, to, granularity],
    queryFn: ({ signal }) => getJson<StockLevelResponse>(`/storage/${entity}/level`, { from, to, granularity }, signal),
    enabled: entity !== null && from !== '',
    placeholderData: keepPreviousData,
    staleTime: 30_000,
  })
}
