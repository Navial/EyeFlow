/**
 * Requêtes et écritures des alertes (NOTES_M.md §5.4). Lecture : `data.read` ; acquittement : `alerts.ack` ; règles et horaires : `config.edit` ;
 * notifications : chacun règle les siennes. Toutes les requêtes ont une clé qui commence par `alerts` : une écriture les relit d'un coup.
 */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { getJson, postJson, putJson } from './client'
import type {
  AlertNotifications, AlertRow, AlertRuleBody, AlertRuleInfo, AlertSeverity, AlertStatus, AlertsResponse, AlertsSummary, SiteSchedule, SiteScheduleBody,
} from './alertTypes'

const MINUTE = 60_000
export const ALERTS_KEY = 'alerts'

/** Ce qu'on demande au serveur (le filtre de texte, lui, se fait dans le navigateur). `severity` / `rule` vides = tous. */
export interface AlertsQuery {
  statuses: readonly AlertStatus[]
  severity: AlertSeverity | ''
  rule: string
  limit: number
}

/** Clé de la liste : exportée pour que les tests sèment le cache sans réseau. */
export const alertsKey = (q: AlertsQuery) => [ALERTS_KEY, 'list', [...q.statuses].sort().join(','), q.severity, q.rule, q.limit] as const

/** Alertes selon les filtres ; relues chaque minute (une alerte apparaît sans recharger), sans clignoter quand un filtre change. */
export function useAlerts(q: AlertsQuery, enabled = true) {
  return useQuery({
    queryKey: alertsKey(q),
    queryFn: ({ signal }) => getJson<AlertsResponse>('/alerts', {
      status: q.statuses.length > 0 ? [...q.statuses].join(',') : undefined, severity: q.severity, rule: q.rule, limit: q.limit,
    }, signal),
    enabled,
    placeholderData: keepPreviousData,
    refetchInterval: MINUTE,
    staleTime: 30_000,
  })
}

export const summaryKey = [ALERTS_KEY, 'summary'] as const

/** Compteurs de la pastille : relus toutes les 60 s. Une erreur (ancien serveur sans alertes) n'affiche simplement pas de pastille. */
export function useAlertsSummary(enabled = true) {
  return useQuery({
    queryKey: summaryKey,
    queryFn: ({ signal }) => getJson<AlertsSummary>('/alerts/summary', undefined, signal),
    enabled,
    refetchInterval: MINUTE,
    staleTime: 30_000,
  })
}

function useAfterWrite() {
  const qc = useQueryClient()
  return () => qc.invalidateQueries({ queryKey: [ALERTS_KEY] })
}

/** Acquitte une alerte, avec un commentaire facultatif (permission `alerts.ack`). */
export function useAckAlert() {
  const done = useAfterWrite()
  return useMutation({
    mutationFn: ({ id, comment }: { id: number; comment: string }) => postJson<AlertRow | void>(`/alerts/${id}/ack`, { comment }),
    onSuccess: done,
  })
}

export function useUnackAlert() {
  const done = useAfterWrite()
  return useMutation({ mutationFn: (id: number) => postJson<AlertRow | void>(`/alerts/${id}/unack`), onSuccess: done })
}

export const rulesKey = [ALERTS_KEY, 'rules'] as const

/** Les règles avec leurs réglages, leurs valeurs par défaut et le schéma de validation. */
export function useAlertRules() {
  return useQuery({
    queryKey: rulesKey,
    queryFn: ({ signal }) => getJson<AlertRuleInfo[]>('/alerts/rules', undefined, signal),
    staleTime: 30_000,
  })
}

export function useSaveAlertRule() {
  const done = useAfterWrite()
  return useMutation({
    mutationFn: ({ rule, body }: { rule: string; body: AlertRuleBody }) => putJson<AlertRuleInfo | void>(`/alerts/rules/${encodeURIComponent(rule)}`, body),
    onSuccess: done,
  })
}

export const scheduleKey = [ALERTS_KEY, 'schedule'] as const

/** Horaires d'ouverture et fermetures de l'usine (heures locales du site). */
export function useSiteSchedule() {
  return useQuery({
    queryKey: scheduleKey,
    queryFn: ({ signal }) => getJson<SiteSchedule>('/site/schedule', undefined, signal),
    staleTime: 30_000,
  })
}

export function useSaveSiteSchedule() {
  const done = useAfterWrite()
  return useMutation({ mutationFn: (body: SiteScheduleBody) => putJson<SiteSchedule | void>('/site/schedule', body), onSuccess: done })
}

export const myNotificationsKey = [ALERTS_KEY, 'mine'] as const

/** Réglages d'e-mail du compte connecté. `enabled` faux (serveur sans comptes) : aucune requête. */
export function useMyAlertNotifications(enabled = true) {
  return useQuery({
    queryKey: myNotificationsKey,
    queryFn: ({ signal }) => getJson<AlertNotifications>('/me/alert-notifications', undefined, signal),
    enabled,
    staleTime: 30_000,
  })
}

export function useSaveMyAlertNotifications() {
  const done = useAfterWrite()
  return useMutation({ mutationFn: (body: AlertNotifications) => putJson<AlertNotifications | void>('/me/alert-notifications', body), onSuccess: done })
}
