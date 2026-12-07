/**
 * Petits composants réutilisables pour la PROVENANCE d'une valeur (mesurée / estimée) : voir `lib/provenance.ts` et NOTES_H.md §7.
 * Règle : une part estimée nulle ou absente n'affiche RIEN (les valeurs mesurées restent exactement comme avant).
 */
import type { ReactNode } from 'react'
import { useT } from '../i18n'
import { NBSP } from '../lib/format'
import {
  APPROX, estimateTitle, flowProvenance, hasEstimate, isMixed, provenanceLabelKey, shareNote, type ProvenanceInput,
} from '../lib/provenance'

/** « ≈ » (suivi d'une espace insécable) devant une valeur estimée ; rien si la valeur est mesurée. Le sens est porté par le signe et son libellé, jamais par la couleur. */
export function Approx({ share }: { share: number | null | undefined }) {
  useT() // se redessine au changement de langue (le libellé vient de `translate`)
  if (!hasEstimate(share)) return null
  const label = estimateTitle(share) ?? ''
  return (
    <>
      <span className="prov-approx" role="img" aria-label={label} title={label}>{APPROX}</span>{NBSP}
    </>
  )
}

/** Valeur (déjà formatée) précédée de « ≈ » quand elle est estimée en tout ou en partie ; l'infobulle dit la part (« 18 % estimé »). */
export function Prov({ share, children, className }: { share: number | null | undefined; children?: ReactNode; className?: string }) {
  useT()
  if (!hasEstimate(share)) return className ? <span className={className}>{children}</span> : <>{children}</>
  return (
    <span className={`prov-v ${isMixed(share) ? 'is-mixed' : 'is-est'}${className ? ` ${className}` : ''}`} title={estimateTitle(share) ?? undefined}>
      <Approx share={share} />{children}
    </span>
  )
}

/** Mention « dont 18 % estimé » (ou « 100 % estimé ») ; rien si la valeur est mesurée. `block` : sur sa propre ligne, sous la valeur. */
export function ShareNote({ share, block = false }: { share: number | null | undefined; block?: boolean }) {
  useT()
  const text = shareNote(share)
  if (!text) return null
  return <span className={`prov-note${block ? ' is-block' : ''}`}>{text}</span>
}

/** Pastille de provenance d'un flux : Mesurée / Estimée / Mixte / Relevé manuel / Sans capteur (ou Valeur de démo si simulée) ; « ≈ » devant si elle est estimée en tout ou en partie. */
export function ProvenanceBadge(input: ProvenanceInput) {
  const t = useT()
  const kind = flowProvenance(input)
  return (
    <span className={`prov-badge is-${kind}`}>
      {(kind === 'estimated' || kind === 'mixed') && <span className="prov-approx" aria-hidden="true">{APPROX}{NBSP}</span>}
      {t(provenanceLabelKey(input))}
    </span>
  )
}
