/**
 * Ordre des rubriques d'un écran, choisi par chaque personne et mémorisé dans son navigateur (comme le repli des rubriques).
 * L'ordre mémorisé est toujours rapproché de la liste actuelle : une rubrique disparue est ignorée, une rubrique nouvelle prend sa place par défaut.
 */
export function normalizeOrder(saved: unknown, defaults: readonly string[]): string[] {
  const known = new Set(defaults)
  const out: string[] = []
  if (Array.isArray(saved)) for (const id of saved) if (typeof id === 'string' && known.has(id) && !out.includes(id)) out.push(id)
  for (const id of defaults) if (!out.includes(id)) out.push(id)
  return out
}

export function loadOrder(key: string, defaults: readonly string[]): string[] {
  try {
    return normalizeOrder(JSON.parse(localStorage.getItem(key) ?? 'null'), defaults)
  } catch {
    return [...defaults]
  }
}

export function saveOrder(key: string, order: readonly string[]): void {
  try {
    localStorage.setItem(key, JSON.stringify(order))
  } catch {
    /* mémorisation impossible : l'ordre vaut pour cette session */
  }
}
