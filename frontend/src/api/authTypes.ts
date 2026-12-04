/** Formats de l'API d'authentification et d'administration des comptes (contrat réel : NOTES_B.md). */
import type { Lang } from '../i18n/core'

export type RoleCode = 'admin' | 'manager' | 'ouvrier' | 'viewer'
export type AccountStatus = 'pending' | 'active' | 'disabled'

/** Permissions connues (registre `flowmon/auth/permissions.py`) ; l'API peut en ajouter, d'où le `string` ailleurs. */
export type Permission = 'data.read' | 'users.manage' | 'config.edit' | 'alerts.ack'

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

/** GET /admin/users/{id}/sessions : une session ouverte. `id` est un identifiant OPAQUE (jamais le hachage du jeton). Dates en UTC (ISO). */
export interface AdminSession {
  id: string
  created_at: string
  last_seen_at: string | null
  expires_at: string
  ip: string | null
  /** En-tête User-Agent du navigateur (tronqué à 200 caractères par le serveur) ; null pour une session plus ancienne que la migration. */
  user_agent: string | null
  /** Vrai pour la session de la personne qui fait la requête (la révoquer la déconnecte elle-même). */
  current: boolean
}

/** Corps de POST /admin/users. `language` absent = pas de langue choisie. */
export interface CreateUserInput {
  email: string
  display_name: string
  role: RoleCode | (string & {})
  language?: Lang
}

/** Corps de PATCH /admin/users/{id} : seuls les champs présents changent. */
export interface PatchUserInput {
  role?: RoleCode | (string & {})
  status?: 'active' | 'disabled'
  display_name?: string
  email?: string
}

export type AlertSeverityLevel = 'info' | 'warning' | 'critical'

/** Corps de PUT /users/{id}/alert-notifications : un champ absent est inchangé. */
export interface UserAlertNotificationsInput {
  alert_email?: boolean
  alert_min_severity?: AlertSeverityLevel
}

/** Réponse de PUT /users/{id}/alert-notifications (réglages du compte après l'écriture). */
export interface UserAlertNotifications {
  alert_email: boolean
  alert_min_severity: AlertSeverityLevel
  smtp_configured: boolean
}
