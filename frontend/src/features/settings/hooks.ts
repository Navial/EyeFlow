import { useDocPages } from '../docs/hooks'
import { useLang } from '../../i18n'
import { docLinkFor, DOC_SLUG } from './model'

/**
 * Adresse « En savoir plus » : la page de documentation de slug `projet` (trouvée dans `GET /wiki/pages`, même liste que l'écran Documentation),
 * ou l'accueil de la documentation tant qu'elle n'est pas trouvée (chargement, erreur, page absente).
 */
export function useDocLink(slug: string = DOC_SLUG): string {
  const { lang } = useLang()
  const q = useDocPages(lang, '')
  return docLinkFor(q.data?.rows, slug)
}
