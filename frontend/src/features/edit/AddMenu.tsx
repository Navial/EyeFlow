import { ArrowRightLeft, Banknote, Boxes, ChevronDown, Cog, Factory, Layers, Plus } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Icon } from '../../components/Icon'
import { useT, type TKey } from '../../i18n'
import { useAuth } from '../../auth/AuthContext'
import { canEditPrices } from '../../auth/model'
import { AddPrice } from '../prices/AddPrice'
import { routeHref } from '../../state/route'
import { useEditor, type EditTarget } from './EditContext'

/** `flow` n'est pas une fenêtre : « Flux » ouvre l'assistant de la page Flux (#/flux?new=1). */
const ITEMS: { type: EditTarget['type'] | 'flow'; label: TKey; hint: TKey; icon: typeof Cog }[] = [
  { type: 'entity', label: 'edit.menu.entity', hint: 'edit.menu.entityHint', icon: Cog },
  { type: 'resource', label: 'edit.menu.resource', hint: 'edit.menu.resourceHint', icon: Boxes },
  { type: 'zone', label: 'edit.menu.zone', hint: 'edit.menu.zoneHint', icon: Layers },
  { type: 'flow', label: 'edit.menu.flow', hint: 'edit.menu.flowHint', icon: ArrowRightLeft },
]

/** Bouton « Ajouter » de la barre du haut : ouvre le formulaire de création choisi. */
export function AddMenu() {
  const t = useT()
  const { open, openProject } = useEditor()
  const [shown, setShown] = useState(false)
  const [pricing, setPricing] = useState(false)
  const canPrice = canEditPrices(useAuth().state)
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!shown) return
    const onDown = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setShown(false) }
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setShown(false) }
    document.addEventListener('mousedown', onDown, true)
    document.addEventListener('keydown', onKey)
    return () => { document.removeEventListener('mousedown', onDown, true); document.removeEventListener('keydown', onKey) }
  }, [shown])

  return (
    <div className="tree-select add-menu" ref={box}>
      <button className="btn" aria-haspopup="menu" aria-expanded={shown} onClick={() => setShown((s) => !s)}>
        <Icon icon={Plus} size={16} />{t('edit.add')}<ChevronDown className="chev" size={13} strokeWidth={2.6} aria-hidden="true" />
      </button>
      {shown && (
        <div className="popover menu" role="menu">
          {ITEMS.map((it) => {
            const inner = <><Icon icon={it.icon} size={17} /><span><b>{t(it.label)}</b><em>{t(it.hint)}</em></span></>
            const type = it.type
            return type === 'flow'
              ? <a key={type} role="menuitem" className="menu-item" href={routeHref('flux', { new: '1' })} onClick={() => setShown(false)}>{inner}</a>
              : <button key={type} role="menuitem" className="menu-item" onClick={() => { setShown(false); open({ type, code: null }) }}>{inner}</button>
          })}
          {canPrice && (
            <button role="menuitem" className="menu-item" onClick={() => { setShown(false); setPricing(true) }}>
              <Icon icon={Banknote} size={17} />
              <span><b>{t('edit.menu.price')}</b><em>{t('edit.menu.priceHint')}</em></span>
            </button>
          )}
          <hr className="menu-sep" />
          <button role="menuitem" className="menu-item" onClick={() => { setShown(false); openProject() }}>
            <Icon icon={Factory} size={17} />
            <span><b>{t('edit.menu.project')}</b><em>{t('edit.menu.projectHint')}</em></span>
          </button>
        </div>
      )}
      {pricing && <AddPrice onClose={() => setPricing(false)} />}
    </div>
  )
}
