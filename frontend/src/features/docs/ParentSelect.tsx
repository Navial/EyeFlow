import type { DocRow } from '../../api/types'
import { useT } from '../../i18n'
import { parentOptions } from './model'

/** Liste déroulante « sous quelle page » : l'arbre à plat, indenté ; `excluded` = pages qu'on ne peut pas choisir (la page et ses sous-pages). */
export function ParentSelect({ id, label, rows, value, onChange, excluded }: {
  id: string
  label: string
  rows: readonly DocRow[]
  value: number | null
  onChange: (id: number | null) => void
  excluded?: ReadonlySet<number>
}) {
  const t = useT()
  const options = parentOptions(rows).filter((o) => !excluded?.has(o.id))
  return (
    <div className="form-field">
      <label htmlFor={id}>{label}</label>
      <select id={id} value={value ?? ''} onChange={(e) => onChange(e.target.value === '' ? null : Number(e.target.value))}>
        <option value="">{t('docs.move.top')}</option>
        {options.map((o) => <option key={o.id} value={o.id}>{' '.repeat(o.depth)}{o.title}</option>)}
      </select>
    </div>
  )
}
