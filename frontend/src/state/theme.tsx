import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { lighten } from '../lib/color'

export type ThemeMode = 'auto' | 'light' | 'dark'
export type ResolvedTheme = 'light' | 'dark'

interface ThemeApi {
  mode: ThemeMode
  resolved: ResolvedTheme
  cycle: () => void
}

const KEY = 'flowmon.theme'
const Ctx = createContext<ThemeApi | null>(null)

function systemTheme(): ResolvedTheme {
  return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
}

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [mode, setMode] = useState<ThemeMode>(() => {
    try {
      const v = localStorage.getItem(KEY)
      if (v === 'light' || v === 'dark') return v
    } catch {
      /* ignoré */
    }
    return 'auto'
  })
  const [system, setSystem] = useState<ResolvedTheme>(systemTheme)

  useEffect(() => {
    const mq = window.matchMedia('(prefers-color-scheme: dark)')
    const on = () => setSystem(mq.matches ? 'dark' : 'light')
    mq.addEventListener('change', on)
    return () => mq.removeEventListener('change', on)
  }, [])

  useEffect(() => {
    const root = document.documentElement
    if (mode === 'auto') root.removeAttribute('data-theme')
    else root.setAttribute('data-theme', mode)
    try {
      if (mode === 'auto') localStorage.removeItem(KEY)
      else localStorage.setItem(KEY, mode)
    } catch {
      /* ignoré */
    }
  }, [mode])

  const cycle = useCallback(() => setMode((m) => (m === 'auto' ? 'light' : m === 'light' ? 'dark' : 'auto')), [])
  const resolved = mode === 'auto' ? system : mode
  const value = useMemo(() => ({ mode, resolved, cycle }), [mode, resolved, cycle])
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export function useTheme(): ThemeApi {
  const v = useContext(Ctx)
  if (!v) throw new Error('useTheme hors de ThemeProvider')
  return v
}

/** Couleur de ressource adaptée au thème : éclaircie en sombre pour que les pictogrammes restent lisibles. */
export function useIconColor(): (color: string) => string {
  const { resolved } = useTheme()
  return useCallback((color: string) => (resolved === 'dark' ? lighten(color, 0.42) : color), [resolved])
}
