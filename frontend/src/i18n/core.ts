/**
 * Cœur du système de traduction : sans React, utilisable partout (fonctions de format, tests, hors composants).
 *
 * Langue courante = variable du module (`current`) ; les composants s'y abonnent avec `useLang()` / `useT()` (voir react.tsx).
 * Ordre de résolution au démarrage : choix mémorisé (localStorage `flowmon.lang`) > langue du compte (`applyAccountLanguage`,
 * appelée à la connexion) > `navigator.languages` (premier en/fr/it) > anglais.
 */
import { en, type Dict } from './en'
import { fr } from './fr'
import { it } from './it'

export type Lang = 'en' | 'fr' | 'it'
export const LANGS: readonly Lang[] = ['en', 'fr', 'it']
export const DEFAULT_LANG: Lang = 'en'
/** Locale Intl de chaque langue : dates, nombres, euros (24 h partout). */
export const LOCALES: Record<Lang, string> = { en: 'en-GB', fr: 'fr-BE', it: 'it-IT' }
/** Nom de chaque langue DANS cette langue (affiché tel quel, jamais traduit). */
export const LANG_NAMES: Record<Lang, string> = { en: 'English', fr: 'Français', it: 'Italiano' }
export const STORAGE_KEY = 'flowmon.lang'

const DICTS: Record<Lang, Dict> = { en, fr, it }

// ----------------------------------------------------------------------------- types des clés
type PluralSuffix = 'zero' | 'one' | 'two' | 'few' | 'many' | 'other'
type BaseKey<K extends string> = K extends `${infer B}.${PluralSuffix}` ? B : K
/** Clé de traduction valide : celles de `en.ts`, les pluriels (`xxx.one` / `xxx.other`) s'appelant `xxx`. Une clé inconnue ne compile pas. */
export type TKey = BaseKey<keyof Dict & string>
export type Params = Record<string, string | number>
export type TFunction = (key: TKey, params?: Params) => string

// ----------------------------------------------------------------------------- résolution de la langue
export const isLang = (v: unknown): v is Lang => typeof v === 'string' && (LANGS as readonly string[]).includes(v)

/** 'fr-BE' -> 'fr', 'IT' -> 'it' ; null si la langue n'est pas gérée. */
export function langFromTag(tag: string | null | undefined): Lang | null {
  if (!tag) return null
  const base = tag.trim().toLowerCase().split(/[-_]/)[0]
  return isLang(base) ? base : null
}

export interface InitialLangInput {
  /** Choix mémorisé par la personne (localStorage). */
  stored?: string | null
  /** Langue du compte connecté. */
  account?: string | null
  /** `navigator.languages`, par ordre de préférence. */
  navigatorLanguages?: readonly string[] | null
}

/** Langue de départ : choix mémorisé > compte > première langue du navigateur parmi en/fr/it > anglais. Pur. */
export function resolveInitialLang({ stored, account, navigatorLanguages }: InitialLangInput): Lang {
  const fromStored = langFromTag(stored)
  if (fromStored) return fromStored
  const fromAccount = langFromTag(account)
  if (fromAccount) return fromAccount
  for (const tag of navigatorLanguages ?? []) {
    const l = langFromTag(tag)
    if (l) return l
  }
  return DEFAULT_LANG
}

function readStored(): string | null {
  try {
    return localStorage.getItem(STORAGE_KEY)
  } catch {
    return null /* stockage indisponible (navigation privée...) */
  }
}

function writeStored(lang: Lang): void {
  try {
    localStorage.setItem(STORAGE_KEY, lang)
  } catch {
    /* ignoré */
  }
}

// ----------------------------------------------------------------------------- état global
let current: Lang = resolveInitialLang({
  stored: readStored(),
  navigatorLanguages: typeof navigator === 'undefined' ? null : (navigator.languages?.length ? navigator.languages : [navigator.language]),
})
const listeners = new Set<() => void>()
let persistor: ((lang: Lang) => void) | null = null

export const getLang = (): Lang => current
export const getLocale = (): string => LOCALES[current]
export function subscribeLang(listener: () => void): () => void {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}

/** <html lang> et titre de l'onglet suivent la langue. */
export function syncDocument(): void {
  if (typeof document === 'undefined') return
  document.documentElement.lang = current
  document.title = translate('app.title')
}

/** Change la langue courante SANS la mémoriser ni prévenir personne (tests, synchronisation entre onglets). */
export function setCurrentLang(lang: Lang): void {
  if (lang === current) return
  current = lang
  syncDocument()
  for (const l of [...listeners]) l()
}

/** Changement VOULU par la personne : appliqué, mémorisé (localStorage) et signalé au persistor (écriture sur le compte). */
export function setLang(lang: Lang): void {
  setCurrentLang(lang)
  writeStored(lang)
  persistor?.(lang)
}

/**
 * Langue du compte, appliquée à la connexion : elle prime sur le choix mémorisé du visiteur. Elle est mémorisée dans
 * localStorage (même langue au prochain rechargement, avant que le compte soit relu) mais le persistor n'est PAS appelé
 * (on ne réécrit pas en base ce qu'on vient d'en lire). Une langue inconnue est ignorée.
 */
export function applyAccountLanguage(lang: string | null | undefined): void {
  const l = langFromTag(lang)
  if (!l) return
  setCurrentLang(l)
  writeStored(l)
}

/** Branche l'écriture de la langue sur le compte (flux E) ; renvoie la fonction qui la débranche. */
export function registerLanguagePersistor(fn: (lang: Lang) => void): () => void {
  persistor = fn
  return () => { if (persistor === fn) persistor = null }
}

// ----------------------------------------------------------------------------- traduction
const pluralRules = new Map<Lang, Intl.PluralRules>()
function pluralCategory(lang: Lang, n: number): string {
  let rules = pluralRules.get(lang)
  if (!rules) pluralRules.set(lang, (rules = new Intl.PluralRules(LOCALES[lang])))
  return rules.select(n)
}

/** Texte brut (avec ses `{marqueurs}`) d'une clé dans une langue ; pluriel choisi si `params.n` est un nombre. undefined si absent. */
export function templateIn(lang: Lang, key: string, params?: Params): string | undefined {
  const dict = DICTS[lang] as Record<string, string>
  const fallback = DICTS[DEFAULT_LANG] as Record<string, string>
  if (typeof params?.n === 'number') {
    const category = pluralCategory(lang, params.n)
    const plural = dict[`${key}.${category}`] ?? dict[`${key}.other`] ?? fallback[`${key}.${category}`] ?? fallback[`${key}.other`]
    if (plural !== undefined) return plural
  }
  return dict[key] ?? fallback[key]
}

export function interpolate(template: string, params?: Params): string {
  if (!params) return template
  return template.replace(/\{(\w+)\}/g, (whole, name: string) => (name in params ? String(params[name]) : whole))
}

/** Traduit dans une langue donnée. Clé introuvable (ne peut arriver qu'avec une clé dynamique) : la clé elle-même, bien visible. */
export function translateIn(lang: Lang, key: TKey, params?: Params): string {
  const template = templateIn(lang, key, params)
  return template === undefined ? key : interpolate(template, params)
}

/** `t` hors React : dans la langue courante. */
export function translate(key: TKey, params?: Params): string {
  return translateIn(current, key, params)
}

/** Vrai si la clé (éventuellement construite à l'exécution) existe dans le dictionnaire de référence. */
export function hasKey(key: string): key is TKey {
  const dict = en as Record<string, string>
  return key in dict || `${key}.other` in dict
}

/** Traduction d'une clé construite à l'exécution (`attr.${nom}`, `tariff.period.${plage}`) ; null si elle n'existe pas. */
export function translateOptional(key: string, params?: Params): string | null {
  return hasKey(key) ? translate(key, params) : null
}

// ----------------------------------------------------------------------------- noms venant de l'API
/** Traductions d'un nom, telles que l'API les renvoie dans `names` (seulement les langues fournies, ou null). */
export type NameMap = Partial<Record<Lang, string>> | null | undefined
export interface Named { name: string; names?: NameMap }

export const pickName = (name: string, names: NameMap, lang: Lang): string => names?.[lang] || name

/** Nom d'un élément renvoyé par l'API dans la langue courante : `item.names?.[lang] ?? item.name`. */
export function localName(item: Named): string {
  return pickName(item.name, item.names, current)
}

/**
 * Remplace, dans une réponse de l'API, chaque `name` par sa traduction (`names[lang]`) : un objet qui a `names` ET `name`,
 * et de même `from_names`/`from_name`, `descriptions`/`description`... (la clé au pluriel donne la traduction de sa version au singulier).
 * Renvoie une copie ; ce qui n'a pas de traduction est laissé tel quel (le `name` de l'API est l'anglais ou le texte du fichier d'usine).
 */
export function localizeNames<T>(value: T, lang: Lang): T {
  if (Array.isArray(value)) return value.map((v) => localizeNames(v, lang)) as T
  if (value === null || typeof value !== 'object') return value
  const out: Record<string, unknown> = {}
  const source = value as Record<string, unknown>
  for (const [key, v] of Object.entries(source)) out[key] = localizeNames(v, lang)
  for (const [key, v] of Object.entries(source)) {
    if (!/(names|descriptions)$/.test(key) || v === null || typeof v !== 'object' || Array.isArray(v)) continue
    const single = key.slice(0, -1)
    const base = source[single]
    if (typeof base === 'string') out[single] = pickName(base, v as NameMap, lang)
  }
  return out as T
}

syncDocument()
