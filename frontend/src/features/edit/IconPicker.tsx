import type { LucideIcon } from 'lucide-react'
import { Icon } from '../../components/Icon'
import { useT } from '../../i18n'
import { ICONS } from '../../lib/icons'

/** Choix d'un pictogramme du catalogue (lib/icons.ts). `null` = automatique (d'après la catégorie ou le type de nœud). */
export function IconPicker({ value, fallback, color, onChange }: {
  value: string | null
  fallback: LucideIcon
  color?: string
  onChange: (name: string | null) => void
}) {
  const t = useT()
  return (
    <div className="icon-grid" role="radiogroup" aria-label={t('edit.icon')}>
      <button type="button" role="radio" aria-checked={value === null} className={`icon-cell is-auto${value === null ? ' is-on' : ''}`}
        onClick={() => onChange(null)} title={t('edit.iconAutoHint')} style={{ color }}>
        <Icon icon={fallback} size={18} />
        <span>{t('edit.iconAuto')}</span>
      </button>
      {Object.entries(ICONS).map(([name, glyph]) => (
        <button type="button" role="radio" aria-checked={value === name} key={name} className={`icon-cell${value === name ? ' is-on' : ''}`}
          onClick={() => onChange(name)} title={name} aria-label={name} style={{ color }}>
          <Icon icon={glyph} size={18} />
        </button>
      ))}
    </div>
  )
}
