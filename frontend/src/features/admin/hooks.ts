import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { fetchAudit, fetchAuditFacets } from '../../api/audit'
import type { AuditQuery } from '../../api/auditTypes'
import {
  createUser, deleteUser, listRoles, listSessions, listUsers, patchUser, putUserAlertNotifications, revokeAllSessions, revokeSession,
} from '../../api/auth'
import type { CreateUserInput, PatchUserInput, UserAlertNotificationsInput } from '../../api/authTypes'
import { PAGE_SIZE } from './auditModel'
import { countPending } from './model'

const MINUTE = 60_000
export const ADMIN_USERS_KEY = ['admin', 'users'] as const
export const ADMIN_ROLES_KEY = ['admin', 'roles'] as const
/** Tout le journal (lignes et listes de filtres) : une écriture sur les comptes y ajoute des entrées, on le relit. */
export const ADMIN_AUDIT_KEY = ['admin', 'audit'] as const
export const adminSessionsKey = (userId: number) => [...ADMIN_USERS_KEY, userId, 'sessions'] as const

// Pas de `select: localize` ici : aucun nom de ces réponses ne vient du fichier d'usine (rien à traduire côté données).

/** Tous les comptes (réservé à `users.manage`). Rafraîchi chaque minute : une nouvelle inscription apparaît sans recharger la page. */
export function useAdminUsers(enabled: boolean) {
  return useQuery({
    queryKey: ADMIN_USERS_KEY,
    queryFn: ({ signal }) => listUsers(signal),
    enabled,
    refetchInterval: MINUTE,
    staleTime: 15_000,
  })
}

export function useAdminRoles(enabled: boolean) {
  return useQuery({
    queryKey: ADMIN_ROLES_KEY,
    queryFn: ({ signal }) => listRoles(signal),
    enabled,
    staleTime: 10 * MINUTE,
  })
}

/** Nombre de demandes en attente (pastille de l'onglet Administration) ; undefined tant qu'on ne sait pas. */
export function usePendingCount(enabled: boolean): number | undefined {
  const q = useQuery({
    queryKey: ADMIN_USERS_KEY,
    queryFn: ({ signal }) => listUsers(signal),
    enabled,
    refetchInterval: MINUTE,
    staleTime: 15_000,
    select: countPending,
  })
  return enabled ? q.data : undefined
}

// ----------------------------------------------------------------------------- journal d'audit
/**
 * Pages du journal, du plus récent au plus ancien : `fetchNextPage` charge la suivante par curseur (`before` = identifiant du dernier élément reçu).
 * `query` doit être STABLE d'un affichage à l'autre (voir `toAuditQuery`) : il fait partie de la clé de cache.
 */
export function useAuditPages(query: AuditQuery, enabled: boolean) {
  return useInfiniteQuery({
    queryKey: [...ADMIN_AUDIT_KEY, 'rows', query],
    queryFn: ({ pageParam, signal }) => fetchAudit({ ...query, limit: PAGE_SIZE, before: pageParam }, signal),
    initialPageParam: undefined as number | undefined,
    getNextPageParam: (last) => last.next_before ?? undefined,
    enabled,
    staleTime: 30_000,
  })
}

/** Personnes, usines et actions présentes dans le journal (listes de filtres). */
export function useAuditFacets(enabled: boolean) {
  return useQuery({ queryKey: [...ADMIN_AUDIT_KEY, 'facets'], queryFn: ({ signal }) => fetchAuditFacets(signal), enabled, staleTime: 60_000 })
}

// ----------------------------------------------------------------------------- écritures sur les comptes
/** Après toute écriture : la liste des comptes (et leurs sessions) et le journal (nouvelle entrée) sont relus, même en cas d'erreur (l'état a pu changer). */
function useRefreshAccounts() {
  const qc = useQueryClient()
  return () => Promise.all([
    qc.invalidateQueries({ queryKey: ADMIN_USERS_KEY }),
    qc.invalidateQueries({ queryKey: ADMIN_AUDIT_KEY }),
  ])
}

export function useCreateAccount() {
  const refresh = useRefreshAccounts()
  return useMutation({ mutationFn: (input: CreateUserInput) => createUser(input), onSettled: refresh })
}

export interface SaveAccountInput { id: number; patch: PatchUserInput; alerts: UserAlertNotificationsInput | null }

/** Enregistre la fiche : d'abord nom / e-mail / rôle (PATCH), puis les alertes (PUT). Si le second appel échoue, le premier reste fait : la liste est relue. */
export function useSaveAccount() {
  const refresh = useRefreshAccounts()
  return useMutation({
    mutationFn: async ({ id, patch, alerts }: SaveAccountInput) => {
      if (Object.keys(patch).length > 0) await patchUser(id, patch)
      if (alerts) await putUserAlertNotifications(id, alerts)
    },
    onSettled: refresh,
  })
}

export function useDeleteAccount() {
  const refresh = useRefreshAccounts()
  return useMutation({ mutationFn: ({ id, confirm }: { id: number; confirm: string }) => deleteUser(id, confirm), onSettled: refresh })
}

/** Sessions ouvertes d'un compte (relues à l'ouverture de la fenêtre, pas en tâche de fond). */
export function useAccountSessions(userId: number) {
  return useQuery({ queryKey: adminSessionsKey(userId), queryFn: ({ signal }) => listSessions(userId, signal), staleTime: 0, gcTime: 0 })
}

/** Déconnexion forcée : une session (`session` = identifiant) ou toutes (`'all'`). */
export function useRevokeSessions(userId: number) {
  const refresh = useRefreshAccounts()
  return useMutation({
    mutationFn: (session: string | 'all') => (session === 'all' ? revokeAllSessions(userId) : revokeSession(userId, session)),
    onSettled: refresh,
  })
}
