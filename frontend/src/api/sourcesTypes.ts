/** Valeur estimée du jour saisie à la main pour une source manuelle `params.entry: day` (GET /sources/{code}/days ; NOTES_O.md §13.1). */
export interface SourceDay {
  /** Jour local de l'usine, 'AAAA-MM-JJ'. */
  day: string
  /** Total du jour, dans l'unité de la ressource du flux (0 ou plus). */
  quantity: number
}
