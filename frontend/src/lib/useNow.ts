import { useEffect, useState } from 'react'

/** Instant courant (ms), rafraîchi deux fois par seconde tant que `active` est vrai (compte à rebours). */
export function useNow(active: boolean): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!active) return
    setNow(Date.now())
    const id = window.setInterval(() => setNow(Date.now()), 500)
    return () => window.clearInterval(id)
  }, [active])
  return now
}
