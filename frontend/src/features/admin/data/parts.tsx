import { useEffect, useState } from 'react'
import { ApiError } from '../../../api/client'
import { ErrorText } from '../../../components/ErrorText'
import { Notice } from '../../../components/Form'
import { useT } from '../../../i18n'
import { fmtHourStart, zonedParts } from '../../../lib/time'
import { dataErrorKey, isRepeatedHour, offsetLabel } from './model'

/** Instant courant, relu chaque minute : une heure qui vient de se terminer devient visible (et corrigeable) sans recharger la page. */
export function useMinute(): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), 60_000)
    return () => window.clearInterval(id)
  }, [])
  return now
}

/** Message d'une erreur de l'API : le code du contrat (§7.8.3) donne un texte clair dans la langue courante ; sinon le message du statut HTTP. */
export function DataError({ error }: { error: unknown }) {
  const t = useT()
  const key = error instanceof ApiError ? dataErrorKey(error) : null
  if (!key) return <Notice tone="error"><ErrorText error={error} /></Notice>
  const list = error instanceof ApiError ? error.errors : []
  return (
    <Notice tone="error">
      {t(key)}
      {list.length > 0 && <ul className="dv-errlist">{list.map((e) => <li key={e}>{e}</li>)}</ul>}
    </Notice>
  )
}

/** « dim. 25 oct., 2 h » ; pour l'heure répétée du passage à l'heure d'hiver, le décalage est ajouté (« 2 h (UTC+01:00) »). */
export function hourText(t: string, tz: string): string {
  const e = Date.parse(t)
  if (Number.isNaN(e)) return t
  return isRepeatedHour(t, tz) ? `${fmtHourStart(e, tz)} (${offsetLabel(t)})` : fmtHourStart(e, tz)
}

/** Heure murale sur deux chiffres : tri visuel dans les infobulles de graphique. */
export const wallHour = (t: string, tz: string): number => zonedParts(Date.parse(t), tz).h
