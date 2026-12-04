/** Appels du journal d'audit (permission `audit.read`, réservé à l'administrateur). Lecture seule : aucune écriture n'existe. */
import { getJson } from './client'
import type { AuditFacets, AuditPage, AuditQuery } from './auditTypes'

export function fetchAudit(query: AuditQuery, signal?: AbortSignal): Promise<AuditPage> {
  return getJson<AuditPage>('/admin/audit', { ...query }, signal)
}

export function fetchAuditFacets(signal?: AbortSignal): Promise<AuditFacets> {
  return getJson<AuditFacets>('/admin/audit/facets', undefined, signal)
}
