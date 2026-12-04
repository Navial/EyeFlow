/** Formes JSON de l'API des alertes (contrat NOTES_M.md §5.1 et §5.4). Les dates sont en ISO UTC ; les heures du site en 'HH:MM' locales. */

export type AlertSeverity = 'info' | 'warning' | 'critical'
export type AlertStatus = 'open' | 'acknowledged' | 'resolved'

/** Règles du lot 1. Le serveur peut en ajouter : le code reste une chaîne partout où il vient de l'API. */
export type AlertRuleCode = 'no_data' | 'off_hours_consumption' | 'abnormal_high' | 'max_exceeded' | 'stock_low' | 'source_fallback' | 'source_drift'

/** Texte d'une alerte : une CLÉ de traduction (`alerts.msg.*`) et ses paramètres, jamais du français écrit en base. */
export interface AlertMessage {
  key: string
  params?: Record<string, unknown> | null
}

export interface AlertAck { user: string | null; at: string | null; comment: string | null }

export interface AlertRow {
  id: number
  rule: string
  severity: AlertSeverity
  status: AlertStatus
  /** Code du flux (`a>b:elec`), de l'équipement et de la ressource concernés ; null = sans objet. */
  flow: string | null
  entity: string | null
  resource: string | null
  /** Le contrat écrit `title` dans l'exemple et `message` dans le texte : on lit `message`, à défaut `title` s'il a la même forme. */
  message?: AlertMessage | null
  title?: AlertMessage | string | null
  started_at: string
  last_seen_at: string | null
  ended_at: string | null
  detail?: Record<string, unknown> | null
  ack: AlertAck | null
}

export interface AlertsResponse { total: number; rows: AlertRow[] }

/** GET /alerts/summary : de quoi dessiner la pastille de la navigation. */
export interface AlertsSummary {
  open: number
  by_severity: Partial<Record<AlertSeverity, number>>
  unacknowledged: number
}

/** Un réglage d'une règle : `int` ou `float` (borné par `min` / `max`), avec son unité (`h`, `%`...). */
export interface RuleParamSchema {
  key: string
  type: 'int' | 'float' | 'number' | (string & {})
  min?: number | null
  max?: number | null
  unit?: string | null
}

export interface AlertRuleInfo {
  rule: string
  enabled: boolean
  severity: AlertSeverity
  params: Record<string, number>
  defaults: Record<string, number>
  param_schema: RuleParamSchema[]
}

export interface AlertRuleBody { enabled: boolean; severity: AlertSeverity; params: Record<string, number> }

/** Intervalles d'un jour : [début, fin[ en heures locales du site. */
export type DayIntervals = [string, string][]

export type ClosureKind = 'closed' | 'open'

export interface ScheduleClosure {
  id?: number
  from: string
  to: string
  label: string
  kind: ClosureKind
}

/** GET /site/schedule. `weekly` : clés "1" (lundi) à "7" (dimanche). */
export interface SiteSchedule {
  timezone: string
  weekly: Record<string, DayIntervals>
  closures: ScheduleClosure[]
  /** Faux : aucun horaire déclaré (la règle « hors ouverture » est alors inactive). */
  declared: boolean
}

/** Corps de PUT /site/schedule : la même forme, sans `declared` ni `timezone`. */
export interface SiteScheduleBody { weekly: Record<string, DayIntervals>; closures: Omit<ScheduleClosure, 'id'>[] }

/** GET/PUT /me/alert-notifications (noms de colonnes de `app_user`). */
export interface AlertNotifications { alert_email: boolean; alert_min_severity: AlertSeverity }
