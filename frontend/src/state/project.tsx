import { createContext, Fragment, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { setCurrentProject } from '../api/client'
import { useProjects } from '../api/queries'
import type { Project } from '../api/types'
import { isKnownProject } from '../features/projects/model'
import { FiltersProvider } from './filters'

const KEY = 'flowmon.project'

/** Projet mémorisé par ce navigateur (null = projet par défaut). */
function readStored(): string | null {
  try {
    return localStorage.getItem(KEY) || null
  } catch {
    return null
  }
}

interface ProjectApi {
  /** Code du projet affiché ; null = projet par défaut. */
  project: string | null
  setProject: (code: string | null) => void
  /** Projets connus du serveur (le premier est le projet par défaut). */
  projects: Project[]
}

const Ctx = createContext<ProjectApi | null>(null)

/**
 * Projet (usine) affiché. Tout ce qui est dessous est REMONTÉ quand on change de projet (clé du fragment) : filtres, instant choisi,
 * machine ouverte, formulaires repartent de zéro, et les requêtes repartent avec `?project=` (voir api/client.ts). À placer sous la
 * connexion : la liste des projets exige une session.
 * Un projet mémorisé qui n'existe plus (ou que le serveur ne liste pas) est abandonné au profit du projet par défaut.
 */
export function ProjectScope({ children }: { children: ReactNode }) {
  const [project, setProjectState] = useState<string | null>(readStored)
  setCurrentProject(project)   // synchrone : les requêtes des enfants, montés juste après, partent déjà avec le bon projet
  const listQ = useProjects()

  const setProject = useCallback((code: string | null) => {
    setCurrentProject(code)
    try {
      if (code) localStorage.setItem(KEY, code)
      else localStorage.removeItem(KEY)
    } catch {
      /* mémorisation impossible : le choix vaut pour cette session */
    }
    setProjectState(code)
  }, [])

  const projects = listQ.data
  const known = projects === undefined || isKnownProject(project, projects)
  // Projet par défaut = choix « aucun » : le paramètre `project` n'est alors jamais envoyé.
  useEffect(() => {
    if (project !== null && (listQ.isError || !known)) setProject(null)
  }, [project, listQ.isError, known, setProject])

  const api = useMemo<ProjectApi>(() => ({ project, setProject, projects: projects ?? [] }), [project, setProject, projects])
  // Projet mémorisé : on attend la liste avant de lancer les requêtes de données (évite un 404 si le projet a disparu).
  if (project !== null && projects === undefined && !listQ.isError) return null
  if (project !== null && !known) return null
  return (
    <Ctx.Provider value={api}>
      <Fragment key={project ?? ''}>
        <FiltersProvider scope={project}>{children}</FiltersProvider>
      </Fragment>
    </Ctx.Provider>
  )
}

export function useProject(): ProjectApi {
  const v = useContext(Ctx)
  if (!v) throw new Error('useProject hors de ProjectScope')
  return v
}
