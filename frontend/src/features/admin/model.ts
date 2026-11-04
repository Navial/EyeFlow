/** Logique PURE de la page d'administration des comptes (testée dans admin.test.ts). */
import type { AccountStatus, AdminUser } from '../../api/authTypes'
import { getLocale } from '../../i18n/core'

export type StatusFilter = 'all' | AccountStatus

export const STATUS_FILTERS: readonly StatusFilter[] = ['all', 'pending', 'active', 'disabled']

/** Demandes d'inscription en attente, de la plus ancienne à la plus récente (file d'attente). */
export function pendingUsers(users: readonly AdminUser[]): AdminUser[] {
  return users.filter((u) => u.status === 'pending').sort((a, b) => Date.parse(a.created_at) - Date.parse(b.created_at) || a.id - b.id)
}

export const countPending = (users: readonly AdminUser[] | undefined): number => (users ?? []).filter((u) => u.status === 'pending').length

/** Nombre de comptes par statut (et `all`). */
export function statusCounts(users: readonly AdminUser[]): Record<StatusFilter, number> {
  const out: Record<StatusFilter, number> = { all: users.length, pending: 0, active: 0, disabled: 0 }
  for (const u of users) out[u.status] += 1
  return out
}

const fold = (s: string): string => s.normalize('NFD').replace(/[̀-ͯ]/g, '').toLocaleLowerCase()

/** Comptes affichés dans le tableau : filtre de statut + recherche (nom ou e-mail, sans tenir compte des accents ni de la casse). */
export function filterUsers(users: readonly AdminUser[], status: StatusFilter, query: string): AdminUser[] {
  const q = fold(query.trim())
  return users.filter((u) => (status === 'all' || u.status === status) && (!q || fold(u.display_name).includes(q) || fold(u.email).includes(q)))
}

/** Tri du tableau : les demandes en attente d'abord (elles attendent une décision), puis par nom. */
export function sortUsers(users: readonly AdminUser[]): AdminUser[] {
  const rank: Record<AccountStatus, number> = { pending: 0, active: 1, disabled: 2 }
  return [...users].sort((a, b) => rank[a.status] - rank[b.status] || a.display_name.localeCompare(b.display_name, getLocale(), { sensitivity: 'base' }) || a.id - b.id)
}

/** Actions qui demandent une confirmation dans la page avant d'être envoyées. */
export type ConfirmAction = 'reject' | 'disable' | 'reset' | 'demote-self'

/**
 * Un administrateur qui retire son PROPRE rôle admin perd la page d'administration à l'instant même : on le lui dit avant.
 * (Le serveur refuse de toute façon de retirer le dernier administrateur actif : code last_admin.)
 */
export function needsSelfDemotionConfirm(actorId: number | undefined, target: AdminUser, newRole: string): boolean {
  return actorId === target.id && target.role === 'admin' && newRole !== 'admin'
}

/** Date et heure d'un instant ISO dans le fuseau donné et la langue courante ; « — » quand il est absent ou illisible. */
export function fmtInstant(iso: string | null | undefined, timeZone: string): string {
  if (!iso) return '—'
  const ms = Date.parse(iso)
  if (Number.isNaN(ms)) return '—'
  return new Intl.DateTimeFormat(getLocale(), { timeZone, day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }).format(new Date(ms))
}
