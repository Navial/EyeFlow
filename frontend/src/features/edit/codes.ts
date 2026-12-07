/** Aides pures des formulaires d'édition : codes de configuration, noms (un seul champ ; traductions héritées du fichier), valeurs des caractéristiques. */
import type { ConfigName } from '../../api/types'
import { LANGS, type Lang } from '../../i18n/core'

export type NameFields = Record<Lang, string>

/** Nom du fichier -> un champ par langue (encore utilisé par le dialogue des sources d'un flux). Un texte simple (valable pour toutes les langues) va dans le champ anglais. */
export function nameFields(name: ConfigName | null | undefined): NameFields {
  const out: NameFields = { en: '', fr: '', it: '' }
  if (typeof name === 'string') out.en = name
  else if (name) for (const l of LANGS) out[l] = name[l] ?? ''
  return out
}

/** Champs -> ce qu'on écrit : un dictionnaire des langues remplies ; null si aucune ne l'est. */
export function namePayload(fields: NameFields): Partial<Record<Lang, string>> | null {
  const out: Partial<Record<Lang, string>> = {}
  for (const l of LANGS) if (fields[l].trim()) out[l] = fields[l].trim()
  return Object.keys(out).length ? out : null
}

/**
 * Texte du champ « Nom » (un seul champ, valable pour toutes les langues) : le texte simple du fichier, sinon sa traduction
 * française, sinon l'anglais, sinon la première langue remplie. Enregistrer l'élément remplace ses traductions par ce texte.
 */
export function singleName(name: ConfigName | null | undefined): string {
  if (typeof name === 'string') return name
  if (!name) return ''
  return name.fr || name.en || LANGS.map((l) => name[l]).find(Boolean) || ''
}

/** Forme de comparaison d'un nom : sans casse ni espaces en début / fin (même règle que le serveur, `config_edit.name_key`). */
export const nameKey = (text: string): string => text.normalize('NFC').trim().toLowerCase()

/** Toutes les formes d'un nom du fichier (texte simple ou chacune de ses traductions). */
export function nameVariants(name: ConfigName | null | undefined): Set<string> {
  const texts = typeof name === 'string' ? [name] : name ? Object.values(name) : []
  return new Set(texts.filter((x): x is string => typeof x === 'string' && x.trim() !== '').map(nameKey))
}

/**
 * Élément (de la même liste) qui porte déjà ce nom, dans n'importe laquelle de ses langues ; null si le nom est libre.
 * Comme le serveur (409 `name_taken`), une forme que l'élément modifié porte déjà (`code`) n'est pas un doublon : un doublon
 * hérité du fichier ne bloque pas l'enregistrement tant que le nom ne change pas.
 */
export function nameTakenBy<T extends { code: string; name: ConfigName }>(text: string, items: readonly T[], code: string | null): T | null {
  const key = nameKey(text)
  if (!key) return null
  const own = items.find((x) => x.code === code)
  if (own && nameVariants(own.name).has(key)) return null
  return items.find((x) => x.code !== code && nameVariants(x.name).has(key)) ?? null
}

/** Nom à afficher dans la langue demandée, sinon l'anglais, sinon la première langue remplie, sinon le code. */
export function displayName(name: ConfigName | null | undefined, lang: Lang, code = ''): string {
  if (typeof name === 'string') return name || code
  if (!name) return code
  return name[lang] || name.en || LANGS.map((l) => name[l]).find(Boolean) || code
}

/** Code de configuration tiré d'un nom : minuscules sans accents, chiffres et _ (« Broyeur n°2 » -> « broyeur_n_2 »). */
export function codeFromName(name: string): string {
  const base = name
    .normalize('NFD').replace(/[̀-ͯ]/g, '')
    .toLowerCase().replace(/œ/g, 'oe').replace(/æ/g, 'ae')
    .replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '')
    .slice(0, 40).replace(/_+$/, '')
  if (!base) return ''
  return /^[a-z]/.test(base) ? base : `x_${base}`
}

/** Premier code libre : `code`, puis `code_2`, `code_3`... */
export function uniqueCode(code: string, taken: ReadonlySet<string>): string {
  if (!code || !taken.has(code)) return code
  for (let i = 2; ; i++) if (!taken.has(`${code}_${i}`)) return `${code}_${i}`
}

export const CODE_RE = /^[a-z][a-z0-9_]*$/

/** Nombre saisi (virgule ou point décimal, espaces ignorés) ; NaN si le texte n'est pas un nombre. */
export function parseQuantity(text: string): number {
  const n = text.trim().replace(/\s/g, '').replace(',', '.')
  return /^-?\d+(\.\d+)?$/.test(n) ? Number(n) : NaN
}
