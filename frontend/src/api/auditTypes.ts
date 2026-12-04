/** Formes JSON du journal d'audit (contrat NOTES_N.md §7.2 et §7.8.1). Dates en UTC (ISO) ; le serveur n'envoie PAS de phrase. */

export type AuditCategory = 'auth' | 'account' | 'config' | 'data'
export type AuditSource = 'api' | 'cli'

/** Personne (auteur ou compte visé) : copie d'audit prise au moment de l'action, elle survit à la suppression du compte. */
export interface AuditActor { id: number | null; email: string | null; name: string | null }

/** Objet visé par l'action (ressource, zone, compte, flux...). `type` : resource, zone, entity, flow, site, source, alert_rule, schedule, price_version... */
export interface AuditTarget { type: string | null; code: string | null; label: string | null }

/** `details.changes` : `{ champ: [ancien, nouveau] }` ; les autres clés dépendent de l'action (reason, scope, count, hour...). */
export type AuditChanges = Record<string, [unknown, unknown]>
export interface AuditDetails {
  changes?: AuditChanges
  [key: string]: unknown
}

export interface AuditRow {
  id: number
  ts: string
  /** null : pas d'auteur (ligne de commande, serveur sans authentification, ou connexion refusée : alors le compte visé est dans `target`). */
  actor: AuditActor | null
  source: AuditSource
  category: AuditCategory | (string & {})
  /** Code stable (`config.price_version_add`...) : sert de clé de traduction `audit.action.<code>`. */
  action: string
  /** Code de l'usine ; null = action commune à toutes les usines (comptes). */
  project: string | null
  target: AuditTarget | null
  details: AuditDetails
  ip: string | null
}

/** GET /admin/audit : du plus récent au plus ancien ; `next_before` = id du dernier élément s'il en reste, sinon null. */
export interface AuditPage { rows: AuditRow[]; next_before: number | null }

/** GET /admin/audit/facets : de quoi remplir les listes de filtres (auteurs lus dans le journal : comptes supprimés compris). */
export interface AuditFacets {
  actors: { id: number; email: string | null; name: string | null }[]
  projects: { code: string; name: string | null }[]
  actions: string[]
}

/** Paramètres de GET /admin/audit (les absents ne sont pas envoyés). `project` = code ou `none` (actions communes). */
export interface AuditQuery {
  from?: string
  to?: string
  category?: string
  action?: string
  actor?: number
  project?: string
  q?: string
  limit?: number
  before?: number
}
