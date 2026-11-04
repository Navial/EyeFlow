import { ApiError } from '../api/client'
import { useT } from '../i18n'
import { MAX_NAME, MIN_PASSWORD } from './model'
import { authErrorKey, isKnownCode, isRateLimited, retryAfterOf, type ErrorContext } from './errors'

/**
 * Message traduit d'une erreur d'API (par `code`, sinon par statut). `seconds` : attente restante d'un « trop de tentatives »
 * (compte à rebours tenu par l'écran) ; à défaut on prend le Retry-After de la réponse.
 */
export function AuthErrorText({ error, context = 'login', seconds }: { error: unknown; context?: ErrorContext; seconds?: number }) {
  const t = useT()
  const status = error instanceof ApiError ? error.status : 0
  const wait = seconds ?? (isRateLimited(error) ? retryAfterOf(error) : 0)
  return (
    <>
      {t(authErrorKey(error, context), { status, seconds: wait, min: MIN_PASSWORD, max: MAX_NAME })}
      {error instanceof ApiError && error.detail && !isKnownCode(error.code) && <small className="err-detail">{error.detail}</small>}
    </>
  )
}
