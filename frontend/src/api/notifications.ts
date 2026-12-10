/**
 * Destinataires des e-mails d'alerte de l'usine (Administration > Notifications), permission `users.manage` (le serveur la contrôle).
 * Un destinataire est un compte actif (sa langue est celle du compte) ou une adresse libre (avec sa langue), chacun avec une gravité minimale.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import type { AlertSeverity } from './alertTypes'
import { deleteJson, getJson, patchJson, postJson } from './client'

export type RecipientLanguage = 'fr' | 'en' | 'it'

export interface AlertRecipient {
  id: number
  kind: 'account' | 'email'
  user_id: number | null
  /** Nom du compte ; null pour une adresse libre. */
  name: string | null
  email: string
  account_status: string | null
  language: RecipientLanguage | null
  min_severity: AlertSeverity
}

export interface AlertRecipients { recipients: AlertRecipient[]; smtp_configured: boolean }

/** Corps de l'ajout : un compte (`user_id`) OU une adresse libre (`email`, `language`). */
export interface NewRecipient { user_id?: number; email?: string; language?: RecipientLanguage; min_severity: AlertSeverity }

export const RECIPIENTS_KEY = ['admin', 'alert-recipients'] as const

export function useAlertRecipients(enabled = true) {
  return useQuery({
    queryKey: RECIPIENTS_KEY,
    queryFn: ({ signal }) => getJson<AlertRecipients>('/alert-recipients', undefined, signal),
    enabled,
    staleTime: 15_000,
  })
}

function useAfterWrite() {
  const qc = useQueryClient()
  return () => { void qc.invalidateQueries({ queryKey: RECIPIENTS_KEY }); void qc.invalidateQueries({ queryKey: ['admin', 'audit'] }) }
}

export function useAddRecipient() {
  const done = useAfterWrite()
  return useMutation({ mutationFn: (body: NewRecipient) => postJson<AlertRecipient>('/alert-recipients', body), onSuccess: done })
}

export function useEditRecipient() {
  const done = useAfterWrite()
  return useMutation({
    mutationFn: ({ id, body }: { id: number; body: { min_severity?: AlertSeverity; language?: RecipientLanguage } }) => patchJson<AlertRecipient>(`/alert-recipients/${id}`, body),
    onSuccess: done,
  })
}

export function useRemoveRecipient() {
  const done = useAfterWrite()
  return useMutation({ mutationFn: (id: number) => deleteJson(`/alert-recipients/${id}`), onSuccess: done })
}
