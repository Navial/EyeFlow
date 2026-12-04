/** Libellés traduits des rôles et des permissions (clés LITTÉRALES : le test « clés inutilisées » les voit). Les rôles inconnus gardent le libellé de l'API. */
import type { TFunction, TKey } from '../i18n/core'

export const ROLE_KEYS: Record<string, TKey> = {
  admin: 'role.admin',
  manager: 'role.manager',
  ouvrier: 'role.ouvrier',
  viewer: 'role.viewer',
}

export const PERMISSION_KEYS: Record<string, TKey> = {
  'data.read': 'permission.data.read',
  'finance.read': 'permission.finance.read',
  'finance.edit': 'permission.finance.edit',
  'users.manage': 'permission.users.manage',
  'config.edit': 'permission.config.edit',
  'wiki.edit': 'permission.wiki.edit',
  'alerts.ack': 'permission.alerts.ack',
  'audit.read': 'permission.audit.read',
  'data.correct': 'permission.data.correct',
}

/** Rôles proposés quand la liste de l'API n'est pas (encore) disponible, dans l'ordre du serveur. */
export const KNOWN_ROLES = ['admin', 'manager', 'ouvrier', 'viewer'] as const

export function roleLabel(t: TFunction, code: string, apiLabel?: string): string {
  const key = ROLE_KEYS[code]
  return key ? t(key) : apiLabel || code
}

export function permissionLabel(t: TFunction, code: string): string {
  const key = PERMISSION_KEYS[code]
  return key ? t(key) : code
}
