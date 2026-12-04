import { translate, type TKey } from '../i18n/core'

export type Params = Record<string, string | number | boolean | null | undefined>

const BASE = `${import.meta.env.VITE_API_URL ?? ''}/api/v1`

/** Clé du message traduit pour un code d'état HTTP (0 = serveur injoignable). */
export function errorKey(status: number): TKey {
  if (status === 0) return 'error.network'
  if (status === 401) return 'error.unauthorized'
  if (status === 403) return 'error.forbidden'
  if (status === 404) return 'error.notFound'
  if (status === 422) return 'error.invalid'
  if (status >= 500) return 'error.server'
  return 'error.generic'
}

export class ApiError extends Error {
  readonly status: number
  /** Message du serveur (`detail`), tel quel : il n'est pas traduit. */
  readonly detail: string
  /** Code machine du contrat d'authentification (`invalid_credentials`, `account_pending`, `last_admin`...) ; '' s'il n'y en a pas. */
  readonly code: string
  /** Délai d'attente en secondes demandé par le serveur (en-tête Retry-After d'un 429) ; null sinon. */
  readonly retryAfter: number | null
  /** Liste d'erreurs détaillées du serveur (édition refusée : erreurs de validation de la configuration) ; vide sinon. */
  readonly errors: string[]
  constructor(message: string, status: number, detail = '', code = '', retryAfter: number | null = null, errors: string[] = []) {
    super(message)
    this.status = status
    this.detail = detail
    this.code = code
    this.retryAfter = retryAfter
    this.errors = errors
  }
}

/** Erreur de l'API avec son message traduit dans la langue courante (le détail du serveur reste à part). */
export function apiError(status: number, detail = '', code = '', retryAfter: number | null = null, errors: string[] = []): ApiError {
  return new ApiError(translate(errorKey(status), { status }), status, detail, code, retryAfter, errors)
}

/** En-tête Retry-After (secondes) -> nombre de secondes entier >= 1 ; null si absent ou illisible (une date HTTP n'est pas utilisée par l'API). */
export function parseRetryAfter(value: string | null | undefined): number | null {
  if (value === null || value === undefined) return null
  const n = Number(value.trim())
  return Number.isFinite(n) && n >= 0 ? Math.max(1, Math.ceil(n)) : null
}

// ----------------------------------------------------------------------------- événements de session
/**
 * Ce que le reste de l'application doit savoir d'une réponse d'erreur :
 * - `unauthenticated` : le serveur ne reconnaît plus la session (401 `not_authenticated`) -> retour à l'écran de connexion ;
 * - `must_change_password` : 403 du même nom -> écran de changement de mot de passe.
 * On se base sur le CODE, jamais sur le seul statut : un 401 `invalid_credentials` (mauvais mot de passe) n'est pas une session perdue.
 */
export type AuthEvent = 'unauthenticated' | 'must_change_password'

export function authEventFor(status: number, code: string): AuthEvent | null {
  if (status === 401 && code === 'not_authenticated') return 'unauthenticated'
  if (status === 403 && code === 'must_change_password') return 'must_change_password'
  return null
}

const authListeners = new Set<(event: AuthEvent) => void>()

/** S'abonne aux événements de session (un seul abonné en pratique : le fournisseur d'authentification). Renvoie la désinscription. */
export function onAuthEvent(listener: (event: AuthEvent) => void): () => void {
  authListeners.add(listener)
  return () => { authListeners.delete(listener) }
}

/**
 * « Époque » de la session : elle change à chaque connexion, déconnexion ou perte de session. Une réponse 401 qui arrive d'une requête
 * partie AVANT le changement (donc avec l'ancienne session) est ignorée : elle ne doit pas déconnecter la session toute neuve.
 */
let sessionEpoch = 0
export function bumpSessionEpoch(): number {
  return ++sessionEpoch
}

// ----------------------------------------------------------------------------- requêtes
/**
 * Projet (usine) affiché : ajouté à chaque appel de données (`?project=<code>`) ; null = projet par défaut (pas de paramètre).
 * Les comptes, la santé du serveur et la liste des projets sont communs à tous les projets : jamais de paramètre pour eux.
 */
let currentProject: string | null = null
export function setCurrentProject(code: string | null): void {
  currentProject = code
}
export function getCurrentProject(): string | null {
  return currentProject
}
// `/admin/audit` : le journal est commun à toutes les usines et `project` y est un FILTRE (le serveur ne le lit pas comme le choix d'un projet).
const GLOBAL_PATHS = ['/auth', '/health', '/projects', '/admin/users', '/admin/roles', '/admin/audit']
const isGlobalPath = (path: string) => GLOBAL_PATHS.some((p) => path === p || path.startsWith(`${p}/`))

export function apiUrl(path: string, params: Params = {}): string {
  const qs = new URLSearchParams()
  if (currentProject && !isGlobalPath(path)) qs.set('project', currentProject)
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== '') qs.set(k, String(v))
  }
  const s = qs.toString()
  return `${BASE}${path}${s ? `?${s}` : ''}`
}

/** Lit le corps d'une erreur (`{detail, code, errors?}`) sans jamais échouer : un corps absent ou non JSON donne des champs vides. */
async function readErrorBody(res: Response): Promise<{ detail: string; code: string; errors: string[] }> {
  try {
    const body = await res.json()
    const detail = typeof body.detail === 'string' ? body.detail : body.detail === undefined ? '' : JSON.stringify(body.detail)
    // `errors` : liste de textes (configuration refusée) ; une erreur de format FastAPI (`detail` = liste) donne « champ : message ».
    const errors: string[] = Array.isArray(body.errors) ? body.errors.map(String)
      : Array.isArray(body.detail) ? body.detail.map((x: { loc?: unknown[]; msg?: string }) => `${(x.loc ?? []).filter((p) => p !== 'body').join('.')} : ${x.msg ?? ''}`)
      : []
    return { detail, code: typeof body.code === 'string' ? body.code : '', errors }
  } catch {
    return { detail: '', code: '', errors: [] } /* corps non JSON */
  }
}

export interface RequestOptions {
  params?: Params
  /** Corps JSON. Les requêtes qui modifient envoient TOUJOURS `Content-Type: application/json`, même sans corps (sinon le serveur répond 415). */
  body?: unknown
  signal?: AbortSignal
}

/** Requête JSON vers l'API : cookie de session (même origine), erreurs typées, événements de session. */
export async function request<T>(method: string, path: string, { params, body, signal }: RequestOptions = {}): Promise<T> {
  const epoch = sessionEpoch
  const headers: Record<string, string> = { Accept: 'application/json' }
  const init: RequestInit = { method, signal, headers, credentials: 'same-origin' }
  if (method !== 'GET') {
    headers['Content-Type'] = 'application/json'
    if (body !== undefined) init.body = JSON.stringify(body)
  }
  let res: Response
  try {
    res = await fetch(apiUrl(path, params), init)
  } catch (e) {
    if ((e as Error).name === 'AbortError') throw e
    throw apiError(0)
  }
  if (!res.ok) {
    const { detail, code, errors } = await readErrorBody(res)
    const error = apiError(res.status, detail, code, parseRetryAfter(res.headers.get('Retry-After')), errors)
    const event = authEventFor(res.status, code)
    if (event && epoch === sessionEpoch) for (const l of [...authListeners]) l(event)
    throw error
  }
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

export function getJson<T>(path: string, params?: Params, signal?: AbortSignal): Promise<T> {
  return request<T>('GET', path, { params, signal })
}

export function postJson<T = void>(path: string, body?: unknown): Promise<T> {
  return request<T>('POST', path, { body })
}

export function patchJson<T>(path: string, body: unknown): Promise<T> {
  return request<T>('PATCH', path, { body })
}

export function putJson<T>(path: string, body: unknown): Promise<T> {
  return request<T>('PUT', path, { body })
}

export function deleteJson<T = void>(path: string): Promise<T> {
  return request<T>('DELETE', path)
}
