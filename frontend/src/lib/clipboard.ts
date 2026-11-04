/**
 * Copie un texte dans le presse-papiers. Renvoie false si le navigateur refuse (permission, contexte non sécurisé...) :
 * l'appelant doit alors montrer le texte sélectionné pour que la personne le copie à la main.
 */
export async function copyText(text: string): Promise<boolean> {
  try {
    if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text)
      return true
    }
  } catch {
    /* refusé : on tente le repli ci-dessous */
  }
  try {
    const area = document.createElement('textarea')
    area.value = text
    area.setAttribute('readonly', '')
    area.style.cssText = 'position:fixed;top:0;left:0;opacity:0;pointer-events:none'
    document.body.appendChild(area)
    area.select()
    const ok = document.execCommand('copy')
    area.remove()
    return ok
  } catch {
    return false
  }
}

/** Sélectionne tout le contenu d'un élément (pour que Ctrl+C copie son texte quand le presse-papiers est refusé). */
export function selectContents(el: HTMLElement | null): void {
  if (!el) return
  const selection = window.getSelection()
  if (!selection) return
  const range = document.createRange()
  range.selectNodeContents(el)
  selection.removeAllRanges()
  selection.addRange(range)
}
