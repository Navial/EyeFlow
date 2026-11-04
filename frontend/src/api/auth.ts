/** Appels de l'API d'authentification et d'administration des comptes. Les erreurs sont des `ApiError` avec leur `code` (voir auth/errors.ts). */
import type { Lang } from '../i18n/core'
import { ApiError, apiError, apiUrl, getJson, patchJson, postJson } from './client'
import type { AdminUser, AuthUser, HealthInfo, RoleCode, RoleInfo } from './authTypes'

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

export async function patchUser(id: number, changes: { role?: RoleCode | string; status?: 'active' | 'disabled' }): Promise<AdminUser> {
  return (await patchJson<{ user: AdminUser }>(`/admin/users/${id}`, changes)).user
}

/** Mot de passe temporaire, renvoyé UNE seule fois par le serveur. */
export async function resetPassword(id: number): Promise<string> {
  return (await postJson<{ temporary_password: string }>(`/admin/users/${id}/reset-password`)).temporary_password
}
