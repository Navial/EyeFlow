/**
 * Capteurs et jetons d'envoi (Administration > Capteurs). Lecture des capteurs : `data.read` ; jetons : `config.edit` (le serveur le contrôle).
 * Le secret d'un jeton n'est renvoyé qu'une fois, à sa création : il n'est ni gardé dans le cache des requêtes ni relu ensuite.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useLocalizer } from '../i18n'
import { deleteJson, getJson, postJson } from './client'
import type { NameMap } from './types'

const MINUTE = 60_000

export type SensorReceptionState = 'never' | 'silent' | 'ok'

export interface SensorRow {
  code: string
  model: string | null
  protocol: string
  /** `planned`, `installed`, `faulty`, `removed`... */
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
  /** Le capteur reçoit des lectures (ni simulé, ni prévu, ni en défaut, ni retiré). */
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
