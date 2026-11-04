/** Aides pures des formulaires d'édition : codes de configuration, noms traduits, valeurs des caractéristiques. */
import type { ConfigName } from '../../api/types'
import { LANGS, type Lang } from '../../i18n/core'

export type NameFields = Record<Lang, string>

/** Nom du fichier -> un champ par langue. Un texte simple (valable pour toutes les langues) va dans le champ anglais. */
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

/** Valeur saisie d'une caractéristique : nombre (virgule ou point décimal), true / false, ou texte. */
export function parseAttrValue(text: string): string | number | boolean {
  const t = text.trim()
  if (t === 'true' || t === 'false') return t === 'true'
  const n = t.replace(/\s/g, '').replace(',', '.')
  return /^-?\d+(\.\d+)?$/.test(n) ? Number(n) : t
}
