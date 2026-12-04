/** Appels de l'API d'authentification et d'administration des comptes. Les erreurs sont des `ApiError` avec leur `code` (voir auth/errors.ts). */
import type { Lang } from '../i18n/core'
import { ApiError, apiError, apiUrl, deleteJson, getJson, patchJson, postJson, putJson } from './client'
import type {
  AdminSession, AdminUser, AuthUser, CreateUserInput, HealthInfo, PatchUserInput, RoleInfo, UserAlertNotifications, UserAlertNotificationsInput,
} from './authTypes'

/**
 * GET /health. Route ouverte : renvoie aussi `auth` quand la base ne répond pas (503), ce qui permet de savoir s'il faut une connexion.
 * Une réponse illisible ou un serveur injoignable lève une `ApiError`.
 */
export async function fetchHealth(signal?: AbortSignal): Promise<HealthInfo> {
  let res: Response
  try {
    res = await fetch(apiUrl('/health'), { signal, headers: { Accept: 'application/json' }, credentials: 'same-origin' })
  } catch (e) {
    if ((e as Error).name === 'AbortError') throw e
    throw apiError(0)
  }
  let body: Partial<HealthInfo> = {}
  try {
    body = await res.json()
  } catch {
    /* corps non JSON : traité comme une panne ci-dessous */
  }
  if (body.auth !== 'on' && body.auth !== 'off') throw apiError(res.status || 500)
  return { status: body.status === 'ok' ? 'ok' : 'error', database: body.database === true, auth: body.auth }
}

/** Utilisateur connecté, ou `null` si aucune session (401 `not_authenticated`). Toute autre erreur est relancée. */
export async function fetchMe(signal?: AbortSignal): Promise<AuthUser | null> {
  try {
    return await getJson<AuthUser>('/auth/me', undefined, signal)
  } catch (e) {
    if (e instanceof ApiError && e.status === 401 && e.code === 'not_authenticated') return null
    throw e
  }
}

export async function login(email: string, password: string): Promise<AuthUser> {
  return (await postJson<{ user: AuthUser }>('/auth/login', { email, password })).user
}

export async function register(input: { email: string; password: string; display_name: string; language: Lang }): Promise<void> {
  await postJson('/auth/register', input)
}

export function logout(): Promise<void> {
  return postJson('/auth/logout')
}

export async function updateLanguage(language: Lang | null): Promise<AuthUser> {
  return (await patchJson<{ user: AuthUser }>('/auth/me', { language })).user
}

export function changePassword(currentPassword: string, newPassword: string): Promise<void> {
  return postJson('/auth/change-password', { current_password: currentPassword, new_password: newPassword })
}

// ----------------------------------------------------------------------------- administration (permission users.manage)
export async function listUsers(signal?: AbortSignal): Promise<AdminUser[]> {
  return (await getJson<{ users: AdminUser[] }>('/admin/users', undefined, signal)).users
}

export async function listRoles(signal?: AbortSignal): Promise<RoleInfo[]> {
  return (await getJson<{ roles: RoleInfo[] }>('/admin/roles', undefined, signal)).roles
}

export async function approveUser(id: number): Promise<AdminUser> {
  return (await postJson<{ user: AdminUser }>(`/admin/users/${id}/approve`)).user
}

export function rejectUser(id: number): Promise<void> {
  return postJson(`/admin/users/${id}/reject`)
}

export async function patchUser(id: number, changes: PatchUserInput): Promise<AdminUser> {
  return (await patchJson<{ user: AdminUser }>(`/admin/users/${id}`, changes)).user
}

/** Mot de passe temporaire, renvoyé UNE seule fois par le serveur. */
export async function resetPassword(id: number): Promise<string> {
  return (await postJson<{ temporary_password: string }>(`/admin/users/${id}/reset-password`)).temporary_password
}

/** Crée un compte ACTIF sans passer par l'inscription ; le mot de passe temporaire n'est renvoyé qu'ici (une seule fois). */
export async function createUser(input: CreateUserInput): Promise<{ user: AdminUser; temporary_password: string }> {
  return postJson<{ user: AdminUser; temporary_password: string }>('/admin/users', input)
}

/** Supprime un compte DÉSACTIVÉ ; `confirm` = son adresse e-mail (le serveur la compare : 422 `confirm_mismatch`). */
export function deleteUser(id: number, confirm: string): Promise<void> {
  return deleteJson(`/admin/users/${id}?confirm=${encodeURIComponent(confirm)}`)
}

export function listSessions(id: number, signal?: AbortSignal): Promise<AdminSession[]> {
  return getJson<AdminSession[]>(`/admin/users/${id}/sessions`, undefined, signal)
}

/** Force la déconnexion d'UNE session (identifiant opaque donné par la liste). 204 sans corps. */
export function revokeSession(userId: number, sessionId: string): Promise<void> {
  return deleteJson(`/admin/users/${userId}/sessions/${encodeURIComponent(sessionId)}`)
}

/** Force la déconnexion du compte : supprime TOUTES ses sessions. 204 sans corps. */
export function revokeAllSessions(userId: number): Promise<void> {
  return deleteJson(`/admin/users/${userId}/sessions`)
}

/** Règle l'e-mail d'alerte et la gravité minimale d'un compte (permission users.manage) ; les champs absents ne changent pas. */
export function putUserAlertNotifications(id: number, body: UserAlertNotificationsInput): Promise<UserAlertNotifications> {
  return putJson<UserAlertNotifications>(`/users/${id}/alert-notifications`, body)
}
