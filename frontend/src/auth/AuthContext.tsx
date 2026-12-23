/**
 * Fournisseur d'authentification : au chargement GET /health (l'authentification est-elle active ?) puis GET /auth/me,
 * et expose l'état (`resolveAuthState`, pur) et les actions (connexion, déconnexion, changement de mot de passe).
 *
 * - `auth: "off"` (serveur lancé avec --no-auth) : l'application s'ouvre sans connexion, comme avant.
 * - Un 401 `not_authenticated` renvoyé par N'IMPORTE QUELLE requête (événement global de api/client.ts) ramène à l'écran de connexion.
 * - À chaque connexion ou déconnexion le cache TanStack Query est vidé : aucune donnée d'un compte ne survit chez le suivant.
 * - Langue : à la connexion celle du compte prime (`applyAccountLanguage`) ; un compte sans langue reçoit la langue courante ;
 *   ensuite chaque changement de langue de la personne est écrit sur le compte (`registerLanguagePersistor`).
 */
import { useQueryClient } from '@tanstack/react-query'
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import * as api from '../api/auth'
import type { AuthUser } from '../api/authTypes'
import { forgetViews } from '../state/remember'
import { bumpSessionEpoch, onAuthEvent } from '../api/client'
import { applyAccountLanguage, getLang, registerLanguagePersistor } from '../i18n'
import { resolveAuthState, sameUser, userOf, type AuthState, type HealthResult, type MeResult } from './model'

export interface AuthApi {
  state: AuthState
  /** Utilisateur connecté (même s'il doit encore changer son mot de passe) ; null sinon, et aussi quand l'authentification est désactivée. */
  user: AuthUser | null
  /** Vrai quand une session qui existait vient d'être perdue (expirée ou coupée par un administrateur) : message sur l'écran de connexion. */
  expired: boolean
  /** Lève une `ApiError` (code invalid_credentials, account_pending, too_many_attempts...) que l'écran traduit. */
  login: (email: string, password: string) => Promise<void>
  logout: () => Promise<void>
  /** Change le mot de passe de la session courante, puis relit le compte (le changement forcé est levé). */
  changePassword: (current: string, next: string) => Promise<void>
  /** Relit le compte (rôle, permissions) : après un changement de rôle de soi-même, ou un 403 `forbidden` inattendu. */
  refresh: () => Promise<void>
  /** Relance les deux appels de démarrage (bouton « Réessayer » quand l'API ne répond pas). */
  retry: () => void
}

const Ctx = createContext<AuthApi | null>(null)

export function useAuth(): AuthApi {
  const v = useContext(Ctx)
  if (!v) throw new Error('useAuth hors de AuthProvider')
  return v
}

/** Vrai si l'utilisateur connecté a la permission (voir `hasPermission`) ; faux sans session ou sans authentification. */
export function useCan(permission: string): boolean {
  const { user } = useAuth()
  return !!user && user.permissions.includes(permission)
}

/**
 * Langue du compte à la connexion : celle du compte si elle est définie (elle prime), sinon on enregistre la langue courante.
 * Renvoie l'utilisateur à jour. N'échoue jamais : la langue est un confort, pas une condition de connexion.
 */
async function adoptAccountLanguage(user: AuthUser): Promise<AuthUser> {
  if (user.language) {
    applyAccountLanguage(user.language)
    return user
  }
  try {
    return await api.updateLanguage(getLang())
  } catch {
    return user
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient()
  const [health, setHealth] = useState<HealthResult>(null)
  const [me, setMe] = useState<MeResult>(null)
  const [expired, setExpired] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const meRef = useRef<MeResult>(null)
  useEffect(() => { meRef.current = me }, [me])

  // ---- démarrage : /health puis /auth/me
  useEffect(() => {
    const ac = new AbortController()
    setHealth(null)
    setMe(null)
    void (async () => {
      let info
      try {
        info = await api.fetchHealth(ac.signal)
      } catch (error) {
        if (!ac.signal.aborted) setHealth({ error })
        return
      }
      setHealth({ auth: info.auth })
      if (info.auth === 'off') return
      try {
        const user = await api.fetchMe(ac.signal)
        if (ac.signal.aborted) return
        if (!user) { setMe('anonymous'); return }
        // La langue du compte est appliquée AVANT d'afficher l'application (pas de clignotement d'une langue à l'autre).
        if (user.language) applyAccountLanguage(user.language)
        setMe({ user })
        if (!user.language) void adoptAccountLanguage(user).then((u) => { if (!ac.signal.aborted) setMe({ user: u }) })
      } catch (error) {
        if (!ac.signal.aborted) setMe({ error })
      }
    })()
    return () => ac.abort()
  }, [attempt])

  const state = useMemo(() => resolveAuthState(health, me), [health, me])
  const user = userOf(state)

  // ---- événements de session venant de n'importe quelle requête
  useEffect(() => onAuthEvent((event) => {
    if (event === 'unauthenticated') {
      const wasSignedIn = meRef.current !== null && typeof meRef.current === 'object' && 'user' in meRef.current
      if (wasSignedIn) setExpired(true)
      bumpSessionEpoch()
      void queryClient.cancelQueries()
      queryClient.clear()
      setMe('anonymous')
    } else {
      // 403 must_change_password : le compte a un mot de passe temporaire (posé par un administrateur) -> écran de changement forcé
      void api.fetchMe().then((u) => { if (u) setMe({ user: u }) }).catch(() => { /* l'écran courant montre déjà l'erreur */ })
    }
  }), [queryClient])

  // ---- la langue choisie par la personne est écrite sur son compte
  const signedInId = user?.id ?? null
  useEffect(() => {
    if (signedInId === null) return
    return registerLanguagePersistor((lang) => {
      api.updateLanguage(lang)
        .then((updated) => setMe((prev) => (prev && typeof prev === 'object' && 'user' in prev && prev.user.id === updated.id ? { user: updated } : prev)))
        .catch(() => { /* hors ligne ou session perdue : le choix reste mémorisé dans le navigateur */ })
    })
  }, [signedInId])

  const login = useCallback(async (email: string, password: string) => {
    const logged = await api.login(email, password)
    const user = await adoptAccountLanguage(logged)
    bumpSessionEpoch()
    void queryClient.cancelQueries()
    queryClient.clear()
    setExpired(false)
    setMe({ user })
  }, [queryClient])

  const logout = useCallback(async () => {
    try {
      await api.logout()
    } catch {
      /* la déconnexion locale a lieu quoi qu'il arrive : le serveur coupe de toute façon une session inconnue */
    }
    bumpSessionEpoch()
    void queryClient.cancelQueries()
    queryClient.clear()
    forgetViews()
    setExpired(false)
    setMe('anonymous')
  }, [queryClient])

  const changePassword = useCallback(async (current: string, next: string) => {
    await api.changePassword(current, next)
    const fresh = await api.fetchMe()
    setMe(fresh ? { user: fresh } : 'anonymous')
  }, [])

  const refresh = useCallback(async () => {
    try {
      const fresh = await api.fetchMe()
      setMe((prev) => {
        if (!fresh) return 'anonymous'
        return prev && typeof prev === 'object' && 'user' in prev && sameUser(prev.user, fresh) ? prev : { user: fresh }
      })
    } catch {
      /* injoignable : l'état actuel est conservé */
    }
  }, [])

  // Le serveur relit le rôle à chaque requête ; l'interface, elle, relit le compte toutes les 5 minutes et quand l'onglet redevient visible
  // (un rôle changé par un administrateur, un compte désactivé ou une session coupée y apparaissent sans recharger la page).
  useEffect(() => {
    if (signedInId === null) return
    const tick = () => { if (document.visibilityState === 'visible') void refresh() }
    const id = window.setInterval(tick, 5 * 60_000)
    document.addEventListener('visibilitychange', tick)
    return () => {
      window.clearInterval(id)
      document.removeEventListener('visibilitychange', tick)
    }
  }, [signedInId, refresh])

  const retry = useCallback(() => setAttempt((a) => a + 1), [])

  const value = useMemo<AuthApi>(
    () => ({ state, user, expired, login, logout, changePassword, refresh, retry }),
    [state, user, expired, login, logout, changePassword, refresh, retry],
  )
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}
