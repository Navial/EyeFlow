import { ChevronDown, Check, SlidersHorizontal } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Icon } from '../../components/Icon'
import { useT } from '../../i18n'

type Props = {
  direction: 'RIGHT' | 'DOWN'; setDirection: (d: 'RIGHT' | 'DOWN') => void
  schematic: boolean; setSchematic: (v: boolean) => void
  animate: boolean; setAnimate: (v: boolean) => void
  canExpand: boolean; canCollapse: boolean; onExpandAll: () => void; onCollapseAll: () => void
}

/** Menu « Affichage » du plan : disposition, niveau de détail, animation, déplier / replier les zones. */
export function ViewMenu(p: Props) {
  const t = useT()
  const [shown, setShown] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!shown) return
    const onDown = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setShown(false) }
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setShown(false) }
    document.addEventListener('mousedown', onDown, true)
    document.addEventListener('keydown', onKey)
    return () => { document.removeEventListener('mousedown', onDown, true); document.removeEventListener('keydown', onKey) }
  }, [shown])

  const choice = (on: boolean, label: string, hint: string, run: () => void) => (
    <button role="menuitemradio" aria-checked={on} className="menu-item view-item" title={hint} onClick={run}>
      <span className="view-check">{on && <Check size={15} strokeWidth={2.6} aria-hidden="true" />}</span><span>{label}</span>
    </button>
  )
  return (
    <div className="tree-select view-menu" ref={box}>
      <button className="btn" aria-haspopup="menu" aria-expanded={shown} onClick={() => setShown((s) => !s)}>
        <Icon icon={SlidersHorizontal} size={15} /><span className="lbl">{t('factory.view')}</span><ChevronDown className="chev" size={13} strokeWidth={2.6} aria-hidden="true" />
      </button>
      {shown && (
        <div className="popover menu" role="menu">
          <div className="view-group" role="group" aria-label={t('factory.layout.label')}>
            <b>{t('factory.layout.label')}</b>
            {choice(p.direction === 'RIGHT', t('factory.layout.horizontal'), t('factory.layout.horizontal.hint'), () => p.setDirection('RIGHT'))}
            {choice(p.direction === 'DOWN', t('factory.layout.vertical'), t('factory.layout.vertical.hint'), () => p.setDirection('DOWN'))}
          </div>
          <div className="view-group" role="group" aria-label={t('factory.detail.label')}>
            <b>{t('factory.detail.label')}</b>
            {choice(!p.schematic, t('factory.detail.detailed'), t('factory.detail.detailed.hint'), () => p.setSchematic(false))}
            {choice(p.schematic, t('factory.detail.schematic'), t('factory.detail.schematic.hint'), () => p.setSchematic(true))}
          </div>
          <div className="view-group" role="group" aria-label={t('factory.fold.label')}>
            <b>{t('factory.fold.label')}</b>
            <button role="menuitem" className="menu-item view-item" disabled={!p.canExpand} onClick={() => { p.onExpandAll(); setShown(false) }}>
              <span className="view-check" /><span>{t('factory.expandAll')}</span>
            </button>
            <button role="menuitem" className="menu-item view-item" disabled={!p.canCollapse} onClick={() => { p.onCollapseAll(); setShown(false) }}>
              <span className="view-check" /><span>{t('factory.collapseAll')}</span>
            </button>
          </div>
          <hr className="menu-sep" />
          <button role="menuitemcheckbox" aria-checked={p.animate} className="menu-item view-item" onClick={() => p.setAnimate(!p.animate)}>
            <span className="view-check">{p.animate && <Check size={15} strokeWidth={2.6} aria-hidden="true" />}</span><span>{t('filter.animation')}</span>
          </button>
        </div>
      )}
    </div>
  )
}
