import { useEffect, useId, useRef, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { useT } from '../i18n'

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'

/**
 * Fenêtre modale dans la page (pas de window.confirm / alert) : portée dans <body> pour passer au-dessus de la feuille de menu mobile,
 * Échap la ferme, Tab reste à l'intérieur, le focus revient à l'élément qui l'avait avant l'ouverture.
 * `dismissOnBackdrop` : un clic à côté ferme la fenêtre (à éviter quand elle montre un secret qu'on ne peut pas relire).
 */
export function Dialog({ title, onClose, children, dismissOnBackdrop = true, closeLabel }: {
  title: string
  onClose: () => void
  children: ReactNode
  dismissOnBackdrop?: boolean
  closeLabel?: string
}) {
  const t = useT()
  const titleId = useId()
  const box = useRef<HTMLDivElement>(null)
  const onCloseRef = useRef(onClose)
  onCloseRef.current = onClose

  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null
    // Focus initial : l'élément marqué `data-autofocus`, sinon le premier champ, sinon le premier élément actif (le bouton de fermeture en dernier recours).
    const first = box.current?.querySelector<HTMLElement>('[data-autofocus]') ??
      box.current?.querySelector<HTMLElement>('input:not([disabled]), select:not([disabled]), textarea:not([disabled])') ??
      box.current?.querySelector<HTMLElement>(FOCUSABLE)
    first?.focus()
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.stopPropagation()
        onCloseRef.current()
        return
      }
      if (e.key !== 'Tab' || !box.current) return
      const items = [...box.current.querySelectorAll<HTMLElement>(FOCUSABLE)]
      if (items.length === 0) return
      const a = items[0], z = items[items.length - 1]
      if (e.shiftKey && document.activeElement === a) { e.preventDefault(); z.focus() }
      else if (!e.shiftKey && document.activeElement === z) { e.preventDefault(); a.focus() }
    }
    document.addEventListener('keydown', onKey, true)
    return () => {
      document.removeEventListener('keydown', onKey, true)
      previous?.focus?.()
    }
  }, [])

  return createPortal(
    <div className="dialog-backdrop" onMouseDown={(e) => { if (dismissOnBackdrop && e.target === e.currentTarget) onClose() }}>
      <div className="dialog" role="dialog" aria-modal="true" aria-labelledby={titleId} ref={box}>
        <div className="dialog-head">
          <h2 id={titleId}>{title}</h2>
          <button type="button" className="icon-btn dialog-x" onClick={onClose} aria-label={closeLabel ?? t('common.close')}>×</button>
        </div>
        {children}
      </div>
    </div>,
    document.body,
  )
}
