import type { GraphResponse } from '../../api/types'
import { translate } from '../../i18n/core'
import { fmtClock, fmtDay, fmtHourRange, isMidnight, zonedParts } from '../../lib/time'

/**
 * Ce que montre le diagramme, en toutes lettres : « dim. 25 oct., 17 h – 18 h » pour une heure, « dim. 25 oct. » pour une journée
 * complète, « Journée en cours : dim. 25 oct., de minuit à 17 h » tant que la journée n'est pas finie. Null sans mesure.
 */
export function graphWhen(graph: Pick<GraphResponse, 'at' | 'span' | 'to'>, tz: string): string | null {
  if (!graph.at) return null
  const at = Date.parse(graph.at)
  if (graph.span !== 'day') return fmtHourRange(at, tz)
  const upTo = graph.to ? zonedParts(Date.parse(graph.to), tz) : null
  // `to` tombe sur minuit (heure locale) quand la journée est complète (heure ET minute à zéro : à 00:30 dans un fuseau à demi-heure la journée n'est pas finie) ; sinon la journée est en cours et s'arrête à cette heure.
  return upTo && !isMidnight(upTo) ? translate('time.dayUntil', { day: fmtDay(at, tz), hour: fmtClock(upTo.h, upTo.min) }) : fmtDay(at, tz)
}
