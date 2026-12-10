/**
 * Messages d'erreur d'authentification : le serveur renvoie un `code` (le `detail` est en anglais et ne s'affiche pas tel quel) ;
 * ce fichier en fait une clé de traduction. Fonctions PURES (testées dans model.test.ts).
 */
import { errorKey, ApiError } from '../api/client'
import type { TKey } from '../i18n/core'

/** Où l'erreur se produit : `invalid_credentials` veut dire « mauvais identifiants » à la connexion, « mauvais mot de passe actuel » au changement. */
export type ErrorContext = 'login' | 'register' | 'password' | 'admin'

const BY_CODE: Record<string, TKey> = {
  invalid_credentials: 'auth.error.invalid_credentials',
  account_pending: 'auth.error.account_pending',
  account_disabled: 'auth.error.account_disabled',
  too_many_attempts: 'auth.error.too_many_attempts',
  too_many_registrations: 'auth.error.too_many_registrations',
  registrations_full: 'auth.error.registrations_full',
  email_taken: 'auth.error.email_taken',
  invalid_email: 'auth.error.invalid_email',
  invalid_display_name: 'auth.error.invalid_display_name',
  weak_password: 'auth.error.weak_password',
  validation_error: 'auth.error.validation_error',
  not_authenticated: 'auth.error.not_authenticated',
  must_change_password: 'auth.error.must_change_password',
  forbidden: 'auth.error.forbidden',
  last_admin: 'admin.error.last_admin',
  not_found: 'admin.error.not_found',
  invalid_state: 'admin.error.invalid_state',
  invalid_role: 'admin.error.invalid_role',
  confirm_mismatch: 'admin.error.confirm_mismatch',
  self_delete: 'admin.error.self_delete',
  unknown_user: 'admin.error.not_found',
  unknown_recipient: 'admin.notif.error.gone',
  already_recipient: 'admin.notif.error.already',
  user_not_active: 'admin.notif.error.notActive',
}

/** Clé du message d'une erreur : par `code` si le contrat le connaît, sinon par statut HTTP (réseau, serveur...). */
export function authErrorKey(error: unknown, context: ErrorContext = 'login'): TKey {
  if (!(error instanceof ApiError)) return 'error.generic'
  if (error.code === 'invalid_credentials' && context === 'password') return 'auth.error.current_password'
  return BY_CODE[error.code] ?? errorKey(error.status)
}

/** Vrai si le contrat d'authentification connaît ce code (sinon on montre aussi le `detail` du serveur, en petit). */
export const isKnownCode = (code: string): boolean => code in BY_CODE

/** Gravité d'affichage : une inscription en attente n'est pas une « erreur » au sens strict, c'est une information. */
export type Tone = 'error' | 'info'
export function authErrorTone(error: unknown): Tone {
  return error instanceof ApiError && error.code === 'account_pending' ? 'info' : 'error'
}

/** Vrai si le message de cette erreur a besoin du nombre de secondes d'attente. */
export const isRateLimited = (error: unknown): error is ApiError => error instanceof ApiError && error.status === 429 && error.code === 'too_many_attempts'

/** Attente demandée par le serveur pour une erreur 429 (secondes), 60 par défaut (la valeur du serveur). */
export const retryAfterOf = (error: ApiError): number => error.retryAfter ?? 60
