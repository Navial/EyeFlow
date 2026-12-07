import { TriangleAlert } from 'lucide-react'
import { Children, Fragment, isValidElement, type ReactNode } from 'react'
import { Icon } from '../../components/Icon'
import { useT } from '../../i18n'
import { fmtClock, fmtDay, fmtHourStart, zonedParts } from '../../lib/time'
import type { Coverage } from './buckets'

/** Fin de la dernière heure couverte, écrite comme le début de la suivante (« lun. 7 déc., 00 h »). */
function fmtEnd(epoch: number, tz: string): string {
  const p = zonedParts(epoch, tz)
  return `${fmtDay(epoch, tz)}, ${fmtClock(p.h, p.min)}`
}

/** Un fragment dont toutes les conditions sont fausses ne compte pas comme une remarque. */
function hasContent(node: ReactNode): boolean {
  return isValidElement<{ children?: ReactNode }>(node) && node.type === Fragment ? Children.toArray(node.props.children).some(hasContent) : true
}

/** Prix connus, rapportés aux heures mesurées des SEULS flux qui peuvent avoir un prix et sont affichés. */
export interface PriceNote { measured: Coverage; full: Coverage; some: Coverage }

/**
 * Bandeau au-dessus des chiffres : ce que la période contient vraiment (mesures, et en euros : prix). Caché quand tout est complet.
 * `children` : remarques en plus (écart « non attribué »...).
 */
export function PeriodNote({ coverage, price, timezone, children }: { coverage: Coverage | null; price?: PriceNote | null; timezone: string; children?: ReactNode }) {
  const t = useT()
  const partialData = coverage !== null && coverage.first !== null && coverage.end !== null && coverage.hours < coverage.total
  const partialPrice = price && price.full.hours < price.measured.hours ? price : null
  const hasNotes = Children.toArray(children).some(hasContent)
  if (!partialData && !partialPrice && !hasNotes) return null
  return (
    <div className="period-note" role="note">
      <Icon icon={TriangleAlert} size={16} />
      <div>
        {partialPrice && (
          <p><b>
            {partialPrice.some.hours > partialPrice.full.hours
              ? t('layers.cover.priceMixed', { n: partialPrice.full.hours, total: partialPrice.measured.hours, some: partialPrice.some.hours - partialPrice.full.hours })
              : t('layers.cover.price', { n: partialPrice.full.hours, total: partialPrice.measured.hours })}
          </b></p>
        )}
        {partialData && <p>{t('layers.cover.data', { from: fmtHourStart(coverage.first!, timezone), to: fmtEnd(coverage.end!, timezone), n: coverage.hours, total: coverage.total })}</p>}
        {children}
      </div>
    </div>
  )
}
