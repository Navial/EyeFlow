import type { DocLang, DocPage, DocRow, TreeNodeDto } from '../../api/types'
import { LANGS, isLang } from '../../i18n/core'

/** État d'une langue d'une page : sert à dessiner les onglets (source, automatique, à mettre à jour, pas encore écrite). */
export interface LangTab {
  lang: DocLang
  exists: boolean
  source: boolean
  origin: 'manual' | 'auto' | null
  stale: boolean
}

/** Un onglet par langue, toujours dans le même ordre (en, fr, it) pour que les positions ne bougent pas d'une page à l'autre. */
export function langTabs(page: Pick<DocPage, 'source_lang' | 'versions'>): LangTab[] {
  return LANGS.map((lang) => {
    const v = page.versions.find((x) => x.lang === lang)
    return { lang, exists: !!v, source: lang === page.source_lang, origin: v?.origin ?? null, stale: !!v?.stale }
  })
}

/** Langue demandée par l'adresse (`?lang=fr`), sinon celle de l'interface. */
export function pickLang(param: string | null | undefined, ui: DocLang): DocLang {
  return isLang(param) ? param : ui
}

/** Adresse d'une page de la documentation (`edit` : l'ouvrir directement en écriture). */
export function docsHref(page?: number | null, lang?: DocLang | null, edit = false): string {
  const params = new URLSearchParams()
  if (page != null) params.set('page', String(page))
  if (page != null && lang) params.set('lang', lang)
  if (page != null && edit) params.set('edit', '1')
  const qs = params.toString()
  return `#/docs${qs ? `?${qs}` : ''}`
}

/** Adresse de l'écran Usine cadré sur un équipement, panneau d'information ouvert (`#/usine?entity=chaudiere`). */
export const equipmentHref = (code: string): string => `#/usine?entity=${encodeURIComponent(code)}`

/** Code de l'équipement visé par une adresse `#/usine?entity=...` (ou par son paramètre `entity`), sinon null. */
export function equipmentOfHref(href: string): string | null {
  const m = /^#\/usine\?(.*)$/.exec(href)
  return m ? new URLSearchParams(m[1]).get('entity') : null
}

/**
 * Début d'une fiche pour le panneau de l'écran Usine : sans images, tableaux ni blocs de code (que le panneau ne sait pas dessiner),
 * coupé à la fin d'un paragraphe quand le texte dépasse `max` caractères. `more` : il reste du texte dans la fiche.
 */
export function equipmentExcerpt(markdown: string, max = 600): { text: string; more: boolean } {
  const kept: string[] = []
  let code = false
  let dropped = false
  for (const line of markdown.replace(/\r\n?/g, '\n').split('\n')) {
    if (line.trimStart().startsWith('```')) { code = !code; dropped = true; continue }
    if (code || /^\s*\|/.test(line) || /^\s*!\[[^\]]*\]\([^)]*\)\s*$/.test(line) || /^\s*([-*_]\s*){3,}$/.test(line)) { dropped = true; continue }
    kept.push(line)
  }
  const paragraphs = kept.join('\n').split(/\n{2,}/).map((p) => p.trim()).filter(Boolean)
  const out: string[] = []
  let size = 0
  for (const p of paragraphs) {
    if (out.length && size + p.length > max) return { text: out.join('\n\n'), more: true }
    out.push(p)
    size += p.length
  }
  const text = out.join('\n\n')
  return text.length > max ? { text: text.slice(0, max).replace(/\s+\S*$/, '') + '…', more: true } : { text, more: dropped }
}

export interface EquipmentChoice {
  code: string
  name: string
  /** Zone qui contient l'équipement (aide à distinguer deux équipements de même nom). */
  zone: string
}

/** Équipements de l'arbre de l'usine (usine > zones > équipements), dans l'ordre de l'arbre. */
export function equipmentChoices(tree: TreeNodeDto | undefined): EquipmentChoice[] {
  const out: EquipmentChoice[] = []
  const walk = (node: TreeNodeDto, zone: string) => {
    for (const c of node.children ?? []) {
      if (c.type === 'entity') out.push({ code: c.code, name: c.name, zone })
      else walk(c, c.type === 'zone' ? c.name : zone)
    }
  }
  if (tree) walk(tree, '')
  return out
}

const fold = (s: string): string => s.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase()

/** Équipements dont le nom, le code ou la zone contient chaque mot cherché (sans accents ni majuscules) ; tous si la recherche est vide. */
export function filterChoices(choices: readonly EquipmentChoice[], query: string, limit = 12): EquipmentChoice[] {
  const words = fold(query).split(/\s+/).filter(Boolean)
  const hit = (c: EquipmentChoice) => {
    const hay = fold(`${c.name} ${c.code} ${c.zone}`)
    return words.every((w) => hay.includes(w))
  }
  return choices.filter(hit).slice(0, limit)
}

export interface Piece {
  text: string
  mark: boolean
}

/** Découpe un extrait en morceaux, ceux qui sont des mots trouvés étant marqués : l'interface les met en évidence sans HTML. */
export function pieces(text: string, marks: readonly (readonly [number, number])[]): Piece[] {
  const out: Piece[] = []
  let at = 0
  for (const [a, b] of [...marks].sort((x, y) => x[0] - y[0])) {
    const start = Math.max(a, at)
    if (b <= start || start >= text.length) continue
    if (start > at) out.push({ text: text.slice(at, start), mark: false })
    out.push({ text: text.slice(start, Math.min(b, text.length)), mark: true })
    at = Math.min(b, text.length)
  }
  if (at < text.length) out.push({ text: text.slice(at), mark: false })
  return out
}

/** Version « relue » : le même texte réenregistré par une personne (le serveur la marque alors comme écrite à la main). */
export const isAutomatic = (origin: 'manual' | 'auto'): boolean => origin === 'auto'

// ----------------------------------------------------------------------------- arborescence
export interface DocNode {
  row: DocRow
  children: DocNode[]
}

/** Arbre des pages. La liste arrive déjà triée par position ; une page dont le parent est inconnu est traitée comme une racine. */
export function buildTree(rows: readonly DocRow[]): DocNode[] {
  const nodes = new Map<number, DocNode>(rows.map((row) => [row.id, { row, children: [] }]))
  const roots: DocNode[] = []
  for (const row of rows) {
    const node = nodes.get(row.id)!
    const parent = row.parent_id != null ? nodes.get(row.parent_id) : undefined
    ;(parent ?? { children: roots }).children.push(node)
  }
  return roots
}

/** Identifiants des pages au-dessus de `id`, de la racine au parent. */
export function ancestorIds(rows: readonly DocRow[], id: number): number[] {
  const byId = new Map(rows.map((r) => [r.id, r]))
  const out: number[] = []
  for (let cur = byId.get(id)?.parent_id; cur != null && !out.includes(cur) && out.length < 50; cur = byId.get(cur)?.parent_id) out.unshift(cur)
  return out
}

/** Identifiants de toutes les sous-pages (à tous les niveaux) de `id`. */
export function descendantsOf(rows: readonly DocRow[], id: number): number[] {
  const out: number[] = []
  const walk = (parent: number) => {
    for (const r of rows) if (r.parent_id === parent && !out.includes(r.id)) { out.push(r.id); walk(r.id) }
  }
  walk(id)
  return out
}

export interface ParentOption {
  id: number
  title: string
  depth: number
}

/** Pages qui peuvent servir de parent, dans l'ordre de l'arbre, avec leur profondeur ; sans `excluded` ni ses sous-pages (pas de boucle). */
export function parentOptions(rows: readonly DocRow[], excluded?: number): ParentOption[] {
  const out: ParentOption[] = []
  const walk = (nodes: DocNode[], depth: number) => {
    for (const n of nodes) {
      if (n.row.id === excluded) continue
      out.push({ id: n.row.id, title: n.row.title, depth })
      walk(n.children, depth + 1)
    }
  }
  walk(buildTree(rows), 0)
  return out
}

// ----------------------------------------------------------------------------- sommaire
export interface Heading {
  level: 2 | 3
  text: string
  /** Rang parmi les titres de la page : sert à retrouver l'élément affiché. */
  index: number
}

const plainInline = (s: string): string => s.replace(/!?\[([^\]]*)\]\([^)]*\)/g, '$1').replace(/[*_`~]/g, '').trim()

/** Titres `##` et `###` d'un texte Markdown (hors blocs de code), pour le sommaire « Sur cette page ». */
export function headingsOf(markdown: string): Heading[] {
  const out: Heading[] = []
  let code = false
  for (const line of markdown.split('\n')) {
    if (line.trimStart().startsWith('```')) { code = !code; continue }
    const m = !code && /^(#{2,3})[ \t]+(.+?)[ \t#]*$/.exec(line)
    if (m) out.push({ level: m[1].length as 2 | 3, text: plainInline(m[2]), index: out.length })
  }
  return out
}
