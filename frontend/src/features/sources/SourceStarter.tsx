import { Calculator, Gauge, PenLine, type LucideIcon } from 'lucide-react'
import { Icon } from '../../components/Icon'
import { useT } from '../../i18n'
import type { SourceKind } from '../../api/types'
import { KINDS } from './model'
import { KIND_KEY, KIND_TEXT } from './SourceDialog'

const ICON: Record<SourceKind, LucideIcon> = { sensor: Gauge, estimate: Calculator, manual: PenLine }

/**
 * Ajout guidé d'une première source : trois cartes (capteur, estimation, relevé manuel) qui ouvrent la fenêtre d'ajout déjà réglée sur ce type,
 * et, si `onLater` est donné, un bouton pour remettre à plus tard. Utilisé par l'assistant de création d'un flux et par la fiche d'un flux sans source.
 */
export function SourceStarter({ onPick, onLater, laterLabel }: { onPick: (kind: SourceKind) => void; onLater?: () => void; laterLabel?: string }) {
  const t = useT()
  return (
    <div className="fx-starter">
      <ul className="fx-starter-cards">
        {KINDS.map((k) => (
          <li key={k}>
            <button type="button" className="fx-starter-card" onClick={() => onPick(k)}>
              <span className={`src-kind is-${k}`}><Icon icon={ICON[k]} size={13} />{t(KIND_KEY[k])}</span>
              <span className="muted">{t(KIND_TEXT[k])}</span>
            </button>
          </li>
        ))}
      </ul>
      {onLater && <button type="button" className="btn" onClick={onLater}>{laterLabel ?? t('sources.starter.later')}</button>}
    </div>
  )
}
