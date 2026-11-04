import { Boxes, ChevronDown, Cog, Layers, Plus } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Icon } from '../../components/Icon'
import { useT, type TKey } from '../../i18n'
import { useEditor, type EditTarget } from './EditContext'

const ITEMS: { type: EditTarget['type']; label: TKey; hint: TKey; icon: typeof Cog }[] = [
  { type: 'entity', label: 'edit.menu.entity', hint: 'edit.menu.entityHint', icon: Cog },
  { type: 'resource', label: 'edit.menu.resource', hint: 'edit.menu.resourceHint', icon: Boxes },
  { type: 'zone', label: 'edit.menu.zone', hint: 'edit.menu.zoneHint', icon: Layers },
]

/** Bouton « Ajouter » de la barre du haut : ouvre le formulaire de création choisi. */
export function AddMenu() {
  const t = useT()
  const { open } = useEditor()
  const [shown, setShown] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!shown) return
    const onDown = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setShown(false) }
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setShown(false) }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => { document.removeEventListener('mousedown', onDown); document.removeEventListener('keydown', onKey) }
  }, [shown])

  return (
    <div className="tree-select add-menu" ref={box}>
      <button className="btn" aria-haspopup="menu" aria-expanded={shown} onClick={() => setShown((s) => !s)}>
        <Icon icon={Plus} size={16} />{t('edit.add')}<ChevronDown className="chev" size={13} strokeWidth={2.6} aria-hidden="true" />
      </button>
      {shown && (
        <div className="popover menu" role="menu">
          {ITEMS.map((it) => (
            <button key={it.type} role="menuitem" className="menu-item" onClick={() => { setShown(false); open({ type: it.type, code: null }) }}>
              <Icon icon={it.icon} size={17} />
              <span><b>{t(it.label)}</b><em>{t(it.hint)}</em></span>
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
