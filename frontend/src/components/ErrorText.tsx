import { ApiError, errorKey } from '../api/client'
import { useT } from '../i18n'

/**
 * Message d'une erreur de requête, dans la langue COURANTE (le texte est recalculé à l'affichage : changer de langue met à jour
 * une erreur déjà affichée). Le `detail` renvoyé par le serveur, lui, n'est pas traduit : il reste affiché en petit.
 */
export function ErrorText({ error }: { error: unknown }) {
  const t = useT()
  if (error instanceof ApiError) {
    return (
      <>
        {t(errorKey(error.status), { status: error.status })}
        {error.detail && <small className="err-detail">{error.detail}</small>}
      </>
    )
  }
  return <>{error instanceof Error ? error.message : String(error)}</>
}
