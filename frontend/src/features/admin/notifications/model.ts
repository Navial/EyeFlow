/** Logique PURE de l'onglet « Notifications » de l'Administration (testée dans model.test.ts). */
import type { AlertRecipient } from '../../../api/notifications'
import type { AdminUser } from '../../../api/authTypes'

/** Longueur maximale d'une adresse (comme le serveur). */
export const EMAIL_MAX = 254

/** Adresse nettoyée (espaces retirés, minuscules) ; null si elle n'a manifestement pas la forme `x@y` (le serveur refuse le reste). */
export function cleanEmail(raw: string): string | null {
  const v = raw.trim().toLowerCase()
  if (v.length < 3 || v.length > EMAIL_MAX) return null
  return /^[^\s@]+@[^\s@]+$/.test(v) ? v : null
}

/** Comptes qu'on peut encore ajouter : actifs et pas déjà dans la liste, par nom. */
export function addableAccounts(users: readonly AdminUser[], recipients: readonly Pick<AlertRecipient, 'user_id'>[]): AdminUser[] {
  const taken = new Set(recipients.map((r) => r.user_id).filter((id): id is number => id !== null))
  return users.filter((u) => u.status === 'active' && !taken.has(u.id)).sort((a, b) => a.display_name.localeCompare(b.display_name))
}

/** Ordre d'affichage : comptes d'abord (par nom), puis adresses libres (par adresse). */
export function sortRecipients(list: readonly AlertRecipient[]): AlertRecipient[] {
  return [...list].sort((a, b) => (a.kind === b.kind ? (a.name ?? a.email).localeCompare(b.name ?? b.email) : a.kind === 'account' ? -1 : 1))
}

/** Un compte qui n'est plus actif reste dans la liste (le serveur ne lui écrit plus) : on le signale. */
export const isDormant = (r: Pick<AlertRecipient, 'kind' | 'account_status'>): boolean => r.kind === 'account' && r.account_status !== 'active'
