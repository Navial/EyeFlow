import type { LucideIcon } from 'lucide-react'
import { Fragment } from 'react'
import { Icon } from '../../components/Icon'
import { useT } from '../../i18n'
import { ICONS, PICTOGRAMS } from '../../lib/icons'
import { EQUIPMENT_SYMBOLS, RESOURCE_SYMBOLS } from '../../lib/symbols'

/** Choix d'un symbole technique (lib/symbols.tsx) ou d'un pictogramme (lib/icons.ts). `null` = automatique (d'après la catégorie ou le type de nœud). */
export function IconPicker({ kind, value, fallback, color, onChange }: {
  kind: 'entity' | 'resource'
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
      {(kind === 'entity' ? EQUIPMENT_SYMBOLS : RESOURCE_SYMBOLS).map((group) => (
        <Fragment key={group.label}>
          <h5 className="icon-group">{t(group.label)}</h5>
          {Object.entries(group.symbols).map(([name, symbol]) => (
            <button type="button" role="radio" aria-checked={value === name} key={name} className={`icon-cell is-symbol${value === name ? ' is-on' : ''}`}
              onClick={() => onChange(name)}>
              <span style={{ color }}><Icon icon={ICONS[name]} size={28} /></span>
              <span>{t(symbol.label)}</span>
            </button>
          ))}
        </Fragment>
      ))}
      <h5 className="icon-group">{t('symbols.group.pictograms')}</h5>
      {Object.entries(PICTOGRAMS).map(([name, glyph]) => (
        <button type="button" role="radio" aria-checked={value === name} key={name} className={`icon-cell${value === name ? ' is-on' : ''}`}
          onClick={() => onChange(name)} title={name} aria-label={name} style={{ color }}>
          <Icon icon={glyph} size={18} />
        </button>
      ))}
    </div>
  )
}
