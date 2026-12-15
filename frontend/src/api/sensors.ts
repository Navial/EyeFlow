/**
 * Capteurs et jetons d'envoi (Administration > Capteurs). Lecture des capteurs : `data.read` ; jetons : `config.edit` (le serveur le contrôle).
 * Le secret d'un jeton n'est renvoyé qu'une fois, à sa création : il n'est ni gardé dans le cache des requêtes ni relu ensuite.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useLocalizer } from '../i18n'
import { isAffectedKey } from '../features/sources/model'
import { STOCKS_KEY } from '../features/refills/hooks'
import { deleteJson, getJson, postJson, putJson } from './client'
import type { NameMap } from './types'

const MINUTE = 60_000

export type SensorReceptionState = 'never' | 'silent' | 'ok'

export interface SensorRow {
  code: string
  model: string | null
  protocol: string
  /** `installed`, `faulty`, `removed`, `simulated` (un fichier d'usine ancien peut encore porter `planned`). */
  status: string
  /** `flow` : mesure un flux (entre deux équipements) ; `level` : niveau d'un stock. */
  kind: 'flow' | 'level'
  flow_code: string | null
  from_name: string | null
  from_names?: NameMap | null
  to_name: string | null
  to_names?: NameMap | null
  level_entity: string | null
  level_entity_name: string | null
  level_entity_names?: NameMap | null
  level_resource: string | null
  /** Unité de la ressource mesurée (kWh, m3, L...). */
  unit?: string | null
  /** Réglages de réception, tels que le serveur les applique ; null quand le capteur ne reçoit rien (et `nature`, `rollover` toujours null pour un niveau). */
  nature: 'index' | 'rate' | null
  factor: number | null
  rollover: number | null
  max_gap_minutes: number | null
  /** Le capteur reçoit des lectures (ni simulé, ni en défaut déclaré pour un flux, ni retiré). */
  ingestable: boolean
  /** Null quand le capteur n'est pas ingérable. */
  state: SensorReceptionState | null
  last_reading: { ts: string; value: number; received_at: string } | null
  reading_count: number
}

export interface IngestToken {
  id: number
  name: string
  /** Début du jeton (pour le reconnaître), jamais le secret. */
  prefix: string
  created_at: string
  created_by_name: string | null
  last_used_at: string | null
  revoked_at: string | null
}

/** Réponse de la création : le jeton, plus son secret (affiché une seule fois). */
export interface CreatedToken extends IngestToken { token: string }

export const SENSORS_KEY = ['admin', 'sensors'] as const
export const TOKENS_KEY = ['admin', 'ingest-tokens'] as const

/** Tous les capteurs avec leur état de réception ; relus chaque minute (un capteur qui se tait apparaît sans recharger). */
export function useSensors(enabled = true) {
  const localize = useLocalizer()
  return useQuery({
    queryKey: SENSORS_KEY,
    queryFn: ({ signal }) => getJson<SensorRow[]>('/sensors', undefined, signal),
    select: localize,
    enabled,
    refetchInterval: MINUTE,
    staleTime: 30_000,
  })
}

export function useIngestTokens(enabled = true) {
  return useQuery({
    queryKey: TOKENS_KEY,
    queryFn: ({ signal }) => getJson<IngestToken[]>('/ingest/tokens', undefined, signal),
    enabled,
    staleTime: 15_000,
  })
}

/** Crée un jeton. Le secret est dans la réponse seulement : l'appelant l'affiche, il n'est pas mis en cache. */
export function useCreateToken() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (name: string) => postJson<CreatedToken>('/ingest/tokens', { name }),
    onSuccess: () => { void qc.invalidateQueries({ queryKey: TOKENS_KEY }); void qc.invalidateQueries({ queryKey: ['admin', 'audit'] }) },
  })
}

export function useRevokeToken() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => deleteJson(`/ingest/tokens/${id}`),
    onSuccess: () => { void qc.invalidateQueries({ queryKey: TOKENS_KEY }); void qc.invalidateQueries({ queryKey: ['admin', 'audit'] }) },
  })
}

// ----------------------------------------------------------------------------- ajouter, régler, retirer un capteur (Administration > Capteurs, `config.edit`)
/** Corps de `POST /sensors` (avec `code` et la cible : `flow`, ou `entity` [+ `resource`]) et de `PUT /sensors/{code}` (champs absents inchangés). */
export interface SensorInput {
  code?: string
  flow?: string
  entity?: string
  resource?: string
  model?: string | null
  protocol?: string
  status?: 'installed' | 'faulty'
  nature?: 'index' | 'rate'
  factor?: number | null
  rollover?: number | null
  max_gap_minutes?: number | null
}

/** Un capteur écrit : la liste, les stocks, le journal, et tout ce que le recalcul des valeurs touche, sont relus. */
function useAfterSensorWrite() {
  const qc = useQueryClient()
  return () => Promise.all([
    qc.invalidateQueries({ queryKey: SENSORS_KEY }),
    qc.invalidateQueries({ queryKey: STOCKS_KEY }),
    qc.invalidateQueries({ queryKey: ['admin', 'audit'] }),
    qc.invalidateQueries({ predicate: (q) => isAffectedKey(q.queryKey) }),
  ])
}

export function useCreateSensor() {
  const done = useAfterSensorWrite()
  return useMutation({ mutationFn: (body: SensorInput) => postJson<SensorRow>('/sensors', body), onSuccess: done })
}

export function useUpdateSensor() {
  const done = useAfterSensorWrite()
  return useMutation({ mutationFn: ({ code, body }: { code: string; body: SensorInput }) => putJson<SensorRow>(`/sensors/${encodeURIComponent(code)}`, body), onSuccess: done })
}

/** « Retirer » : le capteur passe en `removed` (ses lectures restent) et sort de la liste. */
export function useRemoveSensor() {
  const done = useAfterSensorWrite()
  return useMutation({ mutationFn: (code: string) => deleteJson(`/sensors/${encodeURIComponent(code)}`), onSuccess: done })
}
