/**
 * Ce qu'il faut faire pour une alerte : une phrase d'action et, quand on sait où regarder, un bouton qui y mène (le flux, les consommations de
 * l'équipement, le stock). Logique PURE, testée dans actions.test.ts. Une alerte résolue ou d'une règle inconnue n'a pas d'action.
 */
import type { AlertRow } from '../../api/alertTypes'
import type { TKey } from '../../i18n/core'
import { routeHref } from '../../state/route'
import { messageOf, variantOf, type MessageVariant } from './messages'
import { flowLink } from './model'

export interface AlertAction {
  /** Phrase d'action (clé de traduction, sans marqueur). */
  sentence: TKey
  /** Libellé du bouton ; null = pas de bouton (on ne sait pas où regarder). */
  label: TKey | null
  href: string | null
}

const SENTENCE: Record<MessageVariant, TKey> = {
  no_data: 'alerts.act.no_data',
  off_hours_consumption: 'alerts.act.off_hours_consumption',
  abnormal_high: 'alerts.act.abnormal_high',
  max_exceeded: 'alerts.act.max_exceeded',
  stock_low: 'alerts.act.stock_low',
  source_fallback: 'alerts.act.source_fallback',
  source_none: 'alerts.act.source_none',
  source_drift: 'alerts.act.source_drift',
}

/** Variante de l'alerte : celle de son message, à défaut celle de sa règle. */
const variantOfAlert = (row: Pick<AlertRow, 'message' | 'title' | 'rule'>): MessageVariant | null =>
  variantOf(messageOf(row)?.key) ?? variantOf(`alerts.msg.${row.rule}`)

export function alertAction(row: Pick<AlertRow, 'message' | 'title' | 'rule' | 'status' | 'flow' | 'entity' | 'resource'>): AlertAction | null {
  if (row.status === 'resolved') return null
  const variant = variantOfAlert(row)
  if (!variant) return null
  const sentence = SENTENCE[variant]
  if (variant === 'off_hours_consumption' || variant === 'abnormal_high') {
    const href = row.entity ? routeHref('consommations', row.resource ? { entity: row.entity, resource: row.resource } : { entity: row.entity }) : null
    return { sentence, label: href ? 'alerts.act.openConsumption' : null, href }
  }
  if (variant === 'stock_low') {
    const href = row.entity ? routeHref('usine', { entity: row.entity }) : null
    return { sentence, label: href ? 'alerts.act.openStock' : null, href }
  }
  const href = flowLink(row)
  return { sentence, label: href ? 'alerts.detail.openFlow' : null, href }
}
