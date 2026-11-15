import type { Project, ProjectCreateBody } from '../../api/types'

/** Corps de la création d'un projet : une copie n'est demandée que si un projet source est choisi ET qu'au moins une case est cochée. */
export function createBody(name: string, from: string, resources: boolean, machines: boolean): ProjectCreateBody {
  const body: ProjectCreateBody = { name: name.trim() }
  if (from !== '' && (resources || machines)) {
    body.copy_from = from
    body.copy_resources = resources
    body.copy_machines = machines
  }
  return body
}

/** `selected` = code du projet affiché (null = projet par défaut). */
export const isCurrent = (selected: string | null, p: Pick<Project, 'code' | 'is_default'>): boolean =>
  selected === null ? p.is_default : p.code === selected

/** Code à mémoriser quand on choisit `p` : le projet par défaut s'enregistre comme « aucun » (jamais de paramètre `project`). */
export const codeToStore = (p: Pick<Project, 'code' | 'is_default'>): string | null => (p.is_default ? null : p.code)

/** Un projet mémorisé qui n'est plus dans la liste du serveur est abandonné (retour au projet par défaut). */
export const isKnownProject = (selected: string | null, projects: Project[]): boolean =>
  selected === null || projects.some((p) => p.code === selected)
