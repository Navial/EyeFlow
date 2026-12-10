/**
 * Logique PURE de l'authentification (sans React ni réseau) : état déduit de /health et /auth/me, permissions, règles de mot de passe.
 * Tout ce fichier est testé dans model.test.ts.
 */
import type { AuthUser, HealthInfo } from '../api/authTypes'

/** Longueur minimale d'un mot de passe (la même règle que le serveur : `MIN_PASSWORD_LENGTH`). */
export const MIN_PASSWORD = 8
/** Longueur maximale du nom affiché (le même plafond que le serveur : `MAX_NAME_LENGTH`). */
export const MAX_NAME = 100

// ----------------------------------------------------------------------------- état d'authentification
export type AuthState =
  /** /health ou /auth/me pas encore répondu. */
  | { kind: 'loading' }
  /** L'API ne répond pas (ou répond une erreur de serveur) : rien ne peut être décidé. */
  | { kind: 'unreachable'; error: unknown }
  /** Serveur lancé sans authentification (`--no-auth`) : l'application s'ouvre directement, comme avant. */
  | { kind: 'off' }
  /** Personne n'est connecté : écran de connexion. */
  | { kind: 'anonymous' }
  /** Connecté avec un mot de passe temporaire : changement obligatoire avant tout accès aux données. */
  | { kind: 'must_change'; user: AuthUser }
  | { kind: 'ready'; user: AuthUser }

/** Résultat de /health : la réponse, ou 'error' si le serveur est injoignable ; null = pas encore reçu. */
export type HealthResult = Pick<HealthInfo, 'auth'> | { error: unknown } | null
/** Résultat de /auth/me : l'utilisateur, 'anonymous' (401 not_authenticated), ou une erreur ; null = pas encore reçu. */
export type MeResult = { user: AuthUser } | 'anonymous' | { error: unknown } | null

/** État de l'application déduit des deux appels de démarrage. */
export function resolveAuthState(health: HealthResult, me: MeResult): AuthState {
  if (health === null) return { kind: 'loading' }
  if ('error' in health) return { kind: 'unreachable', error: health.error }
  if (health.auth === 'off') return { kind: 'off' }
  if (me === null) return { kind: 'loading' }
  if (me === 'anonymous') return { kind: 'anonymous' }
  if ('error' in me) return { kind: 'unreachable', error: me.error }
  // Un compte en attente ou désactivé n'a normalement pas de session : par prudence on le traite comme déconnecté.
  if (me.user.status !== 'active') return { kind: 'anonymous' }
  return me.user.must_change_password ? { kind: 'must_change', user: me.user } : { kind: 'ready', user: me.user }
}

/** Deux lectures du même compte sont-elles identiques ? (évite de redessiner toute l'application à chaque relecture périodique). */
export function sameUser(a: AuthUser, b: AuthUser): boolean {
  return a.id === b.id && a.email === b.email && a.display_name === b.display_name && a.role === b.role && a.status === b.status &&
    a.language === b.language && a.must_change_password === b.must_change_password &&
    a.permissions.length === b.permissions.length && a.permissions.every((p, i) => p === b.permissions[i])
}

/** Utilisateur de l'état courant (connecté, même avec un mot de passe à changer) ; null sinon. */
export function userOf(state: AuthState): AuthUser | null {
  return state.kind === 'ready' || state.kind === 'must_change' ? state.user : null
}

// ----------------------------------------------------------------------------- permissions
/** Vrai si l'utilisateur a la permission (`users.manage`...). Sans utilisateur : faux. La source est `permissions` de /auth/me. */
export function hasPermission(user: Pick<AuthUser, 'permissions'> | null | undefined, permission: string): boolean {
  return !!user && user.permissions.includes(permission)
}

export type AdminAccess = 'allowed' | 'denied' | 'auth-off'
/** Sections de l'écran Administration (`#/admin?section=...`), dans l'ordre des onglets. */
export type AdminSection = 'accounts' | 'sensors' | 'notifications' | 'audit' | 'data'
export const ADMIN_SECTIONS: readonly AdminSection[] = ['accounts', 'sensors', 'notifications', 'audit', 'data']

const readyWith = (state: AuthState, permission: string): boolean => state.kind === 'ready' && hasPermission(state.user, permission)

/** Section Comptes : permission `users.manage`. Sans authentification il n'y a pas de comptes à gérer (faux). */
export const canManageAccounts = (state: AuthState): boolean => readyWith(state, 'users.manage')
/** Section Journal : permission `audit.read` (le serveur la ferme aussi sans authentification : faux). */
export const canReadAudit = (state: AuthState): boolean => readyWith(state, 'audit.read')
/** Section Données (corriger une valeur horaire) : permission `data.correct` (admin et gestionnaire). */
export const canCorrectData = (state: AuthState): boolean => readyWith(state, 'data.correct')

/** Section Capteurs (jetons d'envoi, état des capteurs) : permission `config.edit` (admin, gestionnaire) ; le serveur ouvre tout sans authentification, mais l'Administration n'y existe pas. */
export const canManageSensors = (state: AuthState): boolean => readyWith(state, 'config.edit')

/** Sections ouvertes à l'utilisateur, dans l'ordre des onglets (vide : aucune). */
export function allowedAdminSections(state: AuthState): AdminSection[] {
  return ADMIN_SECTIONS.filter((s) => (s === 'accounts' || s === 'notifications' ? canManageAccounts(state) : s === 'sensors' ? canManageSensors(state) : s === 'audit' ? canReadAudit(state) : canCorrectData(state)))
}

/** Section demandée par `?section=` ; null si absente ou inconnue (on prend alors la première section autorisée). */
export function parseAdminSection(value: string | null | undefined): AdminSection | null {
  return (ADMIN_SECTIONS as readonly string[]).includes(value ?? '') ? (value as AdminSection) : null
}

/** Ajouter / modifier zones, ressources et équipements : permission `config.edit` ; sans authentification le serveur ouvre tout. */
export function canEditConfig(state: AuthState): boolean {
  return state.kind === 'off' || (state.kind === 'ready' && hasPermission(state.user, 'config.edit'))
}

/** Supprimer une usine : permission `users.manage` ; sans authentification le serveur ouvre tout (comme les autres routes d'édition). */
export function canDeleteProject(state: AuthState): boolean {
  return state.kind === 'off' || (state.kind === 'ready' && hasPermission(state.user, 'users.manage'))
}

/** Lire les données (et donc les paramètres de l'usine) : permission `data.read` (tous les rôles) ; sans authentification le serveur ouvre tout. */
export function canReadData(state: AuthState): boolean {
  return state.kind === 'off' || (state.kind === 'ready' && hasPermission(state.user, 'data.read'))
}

/** Écrans Facture et Prix, montants en euros : permission `finance.read` (tous les rôles sauf ouvrier) ; sans authentification le serveur ouvre tout. */
export function canSeeCosts(state: AuthState): boolean {
  return state.kind === 'off' || (state.kind === 'ready' && hasPermission(state.user, 'finance.read'))
}

/** Saisir le prix d'un plein (tout stock livré) : permission `finance.edit` (admin, gestionnaire) ; sans authentification le serveur ouvre tout. */
export function canEditPrices(state: AuthState): boolean {
  return state.kind === 'off' || (state.kind === 'ready' && hasPermission(state.user, 'finance.edit'))
}

/** Écrire, traduire et supprimer des pages de documentation : permission `wiki.edit` (admin, gestionnaire) ; sans authentification le serveur ouvre tout. */
export function canWriteDocs(state: AuthState): boolean {
  return state.kind === 'off' || (state.kind === 'ready' && hasPermission(state.user, 'wiki.edit'))
}

/** Acquitter une alerte : permission `alerts.ack` (admin, gestionnaire, ouvrier ; pas le lecteur) ; sans authentification le serveur ouvre tout. */
export function canAckAlerts(state: AuthState): boolean {
  return state.kind === 'off' || (state.kind === 'ready' && hasPermission(state.user, 'alerts.ack'))
}

/**
 * Accès à l'écran Administration : il suffit d'UNE des trois permissions (`users.manage`, `audit.read`, `data.correct`) ;
 * sans authentification il n'y a pas de comptes à gérer ('auth-off').
 */
export function adminAccess(state: AuthState): AdminAccess {
  if (state.kind === 'off') return 'auth-off'
  return allowedAdminSections(state).length > 0 ? 'allowed' : 'denied'
}

/** Initiales pour la pastille du menu : deux lettres au plus, première lettre du premier et du dernier mot. */
export function initials(name: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean)
  if (words.length === 0) return '?'
  const first = Array.from(words[0])[0]
  const last = words.length > 1 ? Array.from(words[words.length - 1])[0] : ''
  return (first + last).toLocaleUpperCase()
}

// ----------------------------------------------------------------------------- mots de passe
export interface PasswordChecks {
  /** Au moins MIN_PASSWORD caractères. */
  longEnough: boolean
  /** Le mot de passe et sa confirmation sont identiques (et non vides). */
  matches: boolean
  /** Différent du mot de passe actuel (toujours vrai quand il n'y a pas de mot de passe actuel à comparer). */
  differs: boolean
}

export function passwordChecks(password: string, confirmation: string, current?: string): PasswordChecks {
  return {
    longEnough: Array.from(password).length >= MIN_PASSWORD,
    matches: password.length > 0 && password === confirmation,
    differs: current === undefined || password !== current,
  }
}

export const passwordOk = (c: PasswordChecks): boolean => c.longEnough && c.matches && c.differs

/** Forme minimale d'une adresse e-mail (le serveur fait la vraie vérification) : un @ avec du texte de chaque côté et un point à droite. */
export const looksLikeEmail = (v: string): boolean => /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v.trim())

// ----------------------------------------------------------------------------- délai d'attente (429 Retry-After)
/** Secondes restantes avant `until` (instant en ms), arrondies au supérieur ; 0 quand c'est passé. */
export function secondsLeft(until: number, now: number): number {
  return Math.max(0, Math.ceil((until - now) / 1000))
}
