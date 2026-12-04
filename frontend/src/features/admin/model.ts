/** Logique PURE de la page d'administration des comptes (testée dans admin.test.ts). */
import type { AccountStatus, AdminUser } from '../../api/authTypes'
import type { AdminSection } from '../../auth/model'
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

// ----------------------------------------------------------------------------- navigateur et système d'une session
export type BrowserName = 'Chrome' | 'Firefox' | 'Safari' | 'Edge'
export type SystemName = 'Windows' | 'macOS' | 'Linux' | 'Android' | 'iOS'

/**
 * Navigateur et système reconnus SIMPLEMENT dans l'en-tête User-Agent d'une session ; null = « Inconnu » (le texte vient de l'interface).
 * L'ordre compte : Edge, Firefox et Chrome mentionnent tous « Chrome » ou « Safari » dans leur en-tête, iOS mentionne « Mac OS X ».
 * Opera, Brave sous un autre nom... : non reconnus (null) plutôt que mal étiquetés.
 */
export function parseUserAgent(ua: string | null | undefined): { browser: BrowserName | null; system: SystemName | null } {
  const s = ua ?? ''
  let browser: BrowserName | null = null
  if (/\bOPR\/|\bOpera\b|\bOPT\//.test(s)) browser = null
  else if (/\bEdg(e|A|iOS)?\//.test(s)) browser = 'Edge'
  else if (/\bFirefox\/|\bFxiOS\//.test(s)) browser = 'Firefox'
  else if (/\bChrome\/|\bCriOS\//.test(s)) browser = 'Chrome'
  else if (/\bSafari\//.test(s)) browser = 'Safari'
  let system: SystemName | null = null
  if (/\b(iPhone|iPad|iPod)\b/.test(s)) system = 'iOS'
  else if (/\bAndroid\b/.test(s)) system = 'Android'
  else if (/\bWindows\b/.test(s)) system = 'Windows'
  else if (/\b(Macintosh|Mac OS X)\b/.test(s)) system = 'macOS'
  else if (/\b(Linux|X11|CrOS)\b/.test(s)) system = 'Linux'
  return { browser, system }
}

// ----------------------------------------------------------------------------- formulaires de compte
/** Un e-mail comparé comme le serveur : sans espaces autour et sans casse. */
export const normalizeEmail = (v: string): string => v.trim().toLowerCase()

export interface AccountDraft {
  email: string
  name: string
  role: string
}

export type AccountProblem = 'email' | 'name'

/** Erreurs de saisie d'un compte (le serveur refait la vraie vérification : codes `invalid_email`, `invalid_display_name`). */
export function accountProblems(d: AccountDraft, maxName: number): AccountProblem[] {
  const out: AccountProblem[] = []
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(d.email.trim())) out.push('email')
  const len = Array.from(d.name.trim()).length
  if (len === 0 || len > maxName) out.push('name')
  return out
}

/** Champs de PATCH /admin/users/{id} qui changent vraiment (rien d'envoyé pour ce qui n'a pas bougé : le serveur n'écrit alors rien). */
export function buildAccountPatch(user: Pick<AdminUser, 'email' | 'display_name' | 'role'>, draft: AccountDraft): { email?: string; display_name?: string; role?: string } {
  const out: { email?: string; display_name?: string; role?: string } = {}
  if (normalizeEmail(draft.email) !== normalizeEmail(user.email)) out.email = draft.email.trim()
  if (draft.name.trim() !== user.display_name) out.display_name = draft.name.trim()
  if (draft.role !== user.role) out.role = draft.role
  return out
}

export type AlertChoice = 'keep' | 'on' | 'off'
export type SeverityChoice = 'keep' | 'info' | 'warning' | 'critical'

/**
 * Corps de PUT /users/{id}/alert-notifications. L'API ne permet pas de LIRE les réglages d'un autre compte : le formulaire part de « inchangé »
 * et n'envoie que ce que l'administrateur choisit. Corps vide = rien à envoyer (null).
 */
export function buildAlertBody(email: AlertChoice, severity: SeverityChoice): { alert_email?: boolean; alert_min_severity?: 'info' | 'warning' | 'critical' } | null {
  const body: { alert_email?: boolean; alert_min_severity?: 'info' | 'warning' | 'critical' } = {}
  if (email !== 'keep') body.alert_email = email === 'on'
  if (severity !== 'keep') body.alert_min_severity = severity
  return Object.keys(body).length > 0 ? body : null
}

/** La zone « Supprimer » n'apparaît que pour un compte DÉSACTIVÉ qui n'est pas soi-même (le serveur refuse sinon : `invalid_state`, `self_delete`). */
export const canDeleteAccount = (user: Pick<AdminUser, 'id' | 'status'>, meId: number | undefined): boolean => user.status === 'disabled' && user.id !== meId

/** Le bouton de suppression n'est actif que si l'e-mail tapé est celui du compte (sans espaces ni casse, comme le serveur). */
export const deleteConfirmMatches = (email: string, typed: string): boolean => email !== '' && normalizeEmail(typed) === normalizeEmail(email)

/** Révoquer ces sessions déconnecte-t-il la personne qui agit ? (`current` vient du serveur ; supprimer TOUTES les sessions de SON compte aussi). */
export function revokesOwnSession(sessions: readonly { id: string; current: boolean }[], target: string | 'all', ownAccount: boolean): boolean {
  if (target === 'all') return ownAccount || sessions.some((s) => s.current)
  return sessions.some((s) => s.id === target && s.current)
}

/** Sessions de la plus récemment active à la plus ancienne ; la session courante d'abord. */
export function sortSessions<T extends { current: boolean; last_seen_at: string | null; created_at: string }>(sessions: readonly T[]): T[] {
  const at = (s: T) => Date.parse(s.last_seen_at ?? s.created_at) || 0
  return [...sessions].sort((a, b) => Number(b.current) - Number(a.current) || at(b) - at(a))
}

// ----------------------------------------------------------------------------- sections de l'écran
/**
 * Section à afficher : celle de `?section=` si elle est valide, sinon la première section autorisée (ancienne adresse `#/admin`).
 * `denied` : aucune section autorisée, ou section demandée interdite à cette personne (le texte d'accès refusé s'affiche alors).
 */
export function resolveSection(allowed: readonly AdminSection[], requested: AdminSection | null): { section: AdminSection | null; denied: boolean } {
  if (allowed.length === 0) return { section: requested, denied: true }
  if (requested === null) return { section: allowed[0], denied: false }
  return { section: requested, denied: !allowed.includes(requested) }
}
