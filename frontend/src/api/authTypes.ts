/** Formats de l'API d'authentification et d'administration des comptes (contrat réel : NOTES_B.md). */
import type { Lang } from '../i18n/core'

export type RoleCode = 'admin' | 'manager' | 'ouvrier' | 'viewer'
export type AccountStatus = 'pending' | 'active' | 'disabled'

/** Permissions connues (registre `flowmon/auth/permissions.py`) ; l'API peut en ajouter, d'où le `string` ailleurs. */
export type Permission = 'data.read' | 'users.manage' | 'config.edit'

/** Réponse de GET /auth/me (et `user` de la connexion et de PATCH /auth/me). */
export interface AuthUser {
  id: number
  email: string
  display_name: string
  /** Code de rôle : l'un des quatre connus, mais une chaîne quelconque est tolérée (rôle ajouté en base à la main). */
  role: RoleCode | (string & {})
  status: AccountStatus
  /** null tant que la personne n'a rien choisi. */
  language: Lang | null
  must_change_password: boolean
  permissions: string[]
}

/** GET /health : `auth` vaut "off" quand le serveur tourne sans authentification (développement). */
export interface HealthInfo {
  status: 'ok' | 'error'
  database: boolean
  auth: 'on' | 'off'
}

/** Un compte vu par l'administration (GET /admin/users) ; dates en UTC (ISO). */
export interface AdminUser {
  id: number
  email: string
  display_name: string
  role: RoleCode | (string & {})
  status: AccountStatus
  language: Lang | null
  created_at: string
  approved_at: string | null
  last_login_at: string | null
  must_change_password: boolean
}

/** GET /admin/roles : `label` est en anglais (la traduction est côté interface), `permissions` ce que le rôle permet. */
export interface RoleInfo {
  code: RoleCode | (string & {})
  label: string
  permissions: string[]
}
