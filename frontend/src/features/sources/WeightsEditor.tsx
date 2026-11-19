import { useId, useState } from 'react'
import { useT } from '../../i18n'
import { fmtHour } from '../../lib/time'
import { parseWeights, weightsToCells } from './model'

/**
 * Éditeur d'un profil de 24 poids (un par heure locale, de 0 h à 23 h) : une case par heure, ou 24 nombres collés d'un coup.
 * Les poids sont relatifs : seule la forme de la journée compte. Une case vide compte pour 0.
 */
export function WeightsEditor({ label, hint, cells, onChange, error }: {
  label: string
  hint?: string
  cells: readonly string[]
  onChange: (cells: string[]) => void
  /** Message d'erreur du profil (déjà traduit). */
  error?: string
}) {
  const t = useT()
  const id = useId()
  const [pasted, setPasted] = useState('')
  const [pasteError, setPasteError] = useState<string | null>(null)

  const apply = () => {
    const r = parseWeights(pasted)
    if (r.ok) {
      onChange(weightsToCells(r.values))
      setPasteError(null)
      setPasted('')
    } else {
      setPasteError(r.error === 'count' ? t('sources.paste.count', { n: r.count }) : r.error === 'invalid' ? t('sources.paste.invalid', { value: r.bad ?? '' }) : t('sources.paste.negative'))
    }
  }

  return (
    <fieldset className="src-weights" aria-describedby={error ? `${id}-err` : undefined}>
      <legend>{label}</legend>
      {hint && <p className="field-hint">{hint}</p>}
      <div className="src-hours">
        {cells.map((c, h) => (
          <label key={h} className="src-hour">
            <span>{h}</span>
            <input inputMode="decimal" autoComplete="off" value={c} aria-label={`${label} · ${fmtHour(h)}`}
              aria-invalid={error ? true : undefined}
              onChange={(e) => onChange(cells.map((x, i) => (i === h ? e.target.value : x)))} />
          </label>
        ))}
      </div>
      <details className="src-paste">
        <summary>{t('sources.paste.title')}</summary>
        <textarea rows={2} value={pasted} onChange={(e) => { setPasted(e.target.value); setPasteError(null) }} spellCheck={false}
          aria-label={t('sources.paste.title')} placeholder="0 0 0 0 0 0 1 3 4 4 4 4 3 4 4 4 3 1 0 0 0 0 0 0" />
        <div className="src-paste-actions">
          <button type="button" className="btn btn-sm" disabled={pasted.trim() === ''} onClick={apply}>{t('sources.paste.apply')}</button>
          {pasteError && <span className="field-error" role="alert">{pasteError}</span>}
        </div>
      </details>
      {error && <div className="field-error" id={`${id}-err`}>{error}</div>}
    </fieldset>
  )
}
