/**
 * Paramètres de l'usine (projet courant) : lecture `GET /site/settings` (data.read), écriture `PATCH /site` (config.edit), suppression d'un projet
 * `POST /projects/{code}/delete` avec `{confirm, password}` (users.manage ; NOTES_O.md §9.3). Contrat : NOTES_N.md §2. Les horaires gardent leurs routes (`api/alerts.ts`).
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { getJson, patchJson, postJson } from './client'

export interface SiteSettings {
  /** Code du projet affiché (`usine_demo` pour le projet par défaut). */
  project: string
  code: string
  is_default: boolean
  /** Nom de l'usine : UN texte, non traduit, unique entre les projets (NOTES_N.md §6). */
  name: string
  /** Mini-Markdown, une seule langue ; null = aucune. */
  description: string | null
  /** Fuseau IANA : modifiable (`PATCH /site {timezone}`, NOTES_O.md §13.2). Devise : fixée à la création, jamais modifiable ensuite. */
  timezone: string
  currency: string
  sampling_interval_minutes: number
  data_start: string | null
  data_end: string | null
  simulated: boolean
  /** Faux : le fichier du projet est introuvable (l'écriture répondrait 409). */
  editable: boolean
  can_delete: boolean
}

/** Corps de `PATCH /site` : clés facultatives. Un nom déjà pris par une autre usine : 409 `name_taken`. */
export interface SiteSettingsBody {
  name?: string
  description?: string | null
}

export const settingsKey = ['site', 'settings'] as const

/** Paramètres du projet courant ; `project` = un AUTRE projet (région par défaut du dialogue de création), sans changer de projet affiché. */
export function useSiteSettings(project?: string | null, enabled = true) {
  return useQuery({
    queryKey: project ? [...settingsKey, project] : settingsKey,
    queryFn: ({ signal }) => getJson<SiteSettings>('/site/settings', project ? { project } : undefined, signal),
    enabled,
    staleTime: 30_000,
  })
}

/**
 * Change le fuseau horaire de l'usine (`PATCH /site {timezone}`, `config.edit`). Le serveur redécoupe les jours, recrée l'agrégat journalier et redistribue les relevés manuels
 * et les estimations, dans UNE transaction. Refus : 422 `edit_invalid` (fuseau inconnu), 409 `simulation_running` (la simulation en continu écrit dans ce projet).
 * Tout ce qui est affiché dépend du fuseau : on relit TOUT (jours, heures, courbes, coûts, alertes...).
 */
export function useChangeTimezone() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (timezone: string) => patchJson<SiteSettings>('/site', { timezone }),
    onSuccess: (data) => {
      if (data) qc.setQueryData(settingsKey, data)
      void qc.invalidateQueries()
    },
  })
}

/** Enregistre le nom et / ou la description ; renvoie les paramètres à jour. Le nom apparaît dans l'en-tête, la liste des projets et l'arbre : on les relit. */
export function useSaveSiteSettings() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: SiteSettingsBody) => patchJson<SiteSettings>('/site', body),
    onSuccess: (data) => {
      if (data) qc.setQueryData(settingsKey, data)
      void qc.invalidateQueries({ queryKey: ['site'] })
      void qc.invalidateQueries({ queryKey: ['projects'] })
      void qc.invalidateQueries({ queryKey: ['tree'] })
    },
  })
}

/** Corps de `POST /projects/{code}/delete` : `confirm` = le code du projet, répété ; `password` = mot de passe du compte connecté (absent sans authentification, `--no-auth`). */
export interface DeleteProjectBody {
  confirm: string
  password?: string
}

/**
 * Supprime un projet (schéma, fichier, mesures). Refusé pour le projet par défaut. Le serveur vérifie le mot de passe : refus = 401 `invalid_credentials`
 * (même erreur que le changement de mot de passe), rien n'est supprimé. Il n'y a plus de route `DELETE` (elle contournerait la 2e confirmation).
 */
export function useDeleteProject() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ code, body }: { code: string; body: DeleteProjectBody }) => postJson(`/projects/${encodeURIComponent(code)}/delete`, body),
    onSuccess: () => { void qc.invalidateQueries() },
  })
}
