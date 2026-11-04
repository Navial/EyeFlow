import { useQuery } from '@tanstack/react-query'
import { listRoles, listUsers } from '../../api/auth'
import { countPending } from './model'

const MINUTE = 60_000
export const ADMIN_USERS_KEY = ['admin', 'users'] as const
export const ADMIN_ROLES_KEY = ['admin', 'roles'] as const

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
