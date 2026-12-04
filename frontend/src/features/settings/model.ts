/**
 * Logique PURE de l'écran « Paramètres de l'usine » (NOTES_N.md §1 et §3) : rubriques, validation de l'identité, corps de l'enregistrement,
 * choix de fuseau et de devise (création d'un projet), confirmation de suppression, période des mesures. Sans React ni réseau ; testée dans settings.test.ts.
 */
import { ApiError } from '../../api/client'
import type { DeleteProjectBody, SiteSettings, SiteSettingsBody } from '../../api/settings'
import type { AuthState } from '../../auth/model'
import type { DocRow } from '../../api/types'
import { getLocale, type TKey } from '../../i18n/core'
import { docsHref } from '../docs/model'

// ----------------------------------------------------------------------------- rubriques
export type SettingsSection = 'identity' | 'region' | 'hours' | 'measures' | 'danger'
export const SECTIONS: readonly SettingsSection[] = ['identity', 'region', 'hours', 'measures', 'danger']
/** Rubrique demandée par l'adresse (`?section=hours`) ; absente ou inconnue : aucune (on reste en haut de page). */
export function parseSection(value: string | null | undefined): SettingsSection | null {
  return (SECTIONS as readonly string[]).includes(value ?? '') ? (value as SettingsSection) : null
}
/** Identifiant HTML d'une rubrique (cible du défilement). */
export const sectionId = (s: SettingsSection): string => `st-${s}`

export const SECTION_TITLE: Record<SettingsSection, TKey> = {
  identity: 'settings.identity.title', region: 'settings.region.title', hours: 'settings.hours.title',
  measures: 'settings.measures.title', danger: 'settings.danger.title',
}
export const SECTION_DESC: Record<SettingsSection, TKey> = {
  identity: 'settings.identity.desc', region: 'settings.region.desc', hours: 'settings.hours.desc',
  measures: 'settings.measures.desc', danger: 'settings.danger.desc',
}
/** Nom stable (slug) de la page de documentation qui explique ces réglages. */
export const DOC_SLUG = 'projet'

// ----------------------------------------------------------------------------- identité
export const NAME_MAX = 80
export const DESCRIPTION_MAX = 5000

/** Le nom d'une usine est UN texte, non traduit et unique entre les projets (NOTES_N.md §6). */
export interface IdentityDraft {
  name: string
  description: string
}

type Identity = Pick<SiteSettings, 'name' | 'description'>

/** Brouillon de départ : ce que le serveur a. */
export function draftFromSettings(s: Identity): IdentityDraft {
  return { name: (s.name ?? '').trim(), description: s.description ?? '' }
}

export type IdentityProblem = 'nameRequired' | 'nameLength' | 'descriptionLength'
/** Problèmes d'un brouillon (liste vide = enregistrable) : un nom non vide de 80 caractères au plus, 5000 pour la description. */
export function identityProblems(d: IdentityDraft): IdentityProblem[] {
  const out: IdentityProblem[] = []
  const name = d.name.trim()
  if (name === '') out.push('nameRequired')
  else if (name.length > NAME_MAX) out.push('nameLength')
  if (d.description.length > DESCRIPTION_MAX) out.push('descriptionLength')
  return out
}
export const PROBLEM_KEY: Record<IdentityProblem, TKey> = {
  nameRequired: 'settings.identity.problem.name', nameLength: 'settings.identity.problem.nameLength', descriptionLength: 'settings.identity.problem.descriptionLength',
}

/**
 * Le serveur refuse un nom déjà porté par une autre usine (409, code `name_taken` ; comparaison sans tenir compte de la casse, des accents ni des espaces en trop).
 * Vrai pour cette erreur-là seulement : l'écran l'affiche sous le champ du nom (Paramètres ET dialogue de création).
 */
export const isNameTaken = (error: unknown): boolean => error instanceof ApiError && error.code === 'name_taken'

/** Le brouillon diffère-t-il de ce que le serveur a ? (espaces autour du nom et fins de ligne ignorés : ils ne comptent pas comme une modification). */
export function isIdentityDirty(s: Identity, d: IdentityDraft): boolean {
  return (s.name ?? '').trim() !== d.name.trim() || normText(s.description ?? '') !== normText(d.description)
}
const normText = (text: string): string => text.replace(/\r\n/g, '\n').trim()

/** Corps de `PATCH /site` : uniquement ce qui change (nom rogné ; description vidée = `null`). Sans changement : objet vide. */
export function buildIdentityBody(s: Identity, d: IdentityDraft): SiteSettingsBody {
  const body: SiteSettingsBody = {}
  if ((s.name ?? '').trim() !== d.name.trim()) body.name = d.name.trim()
  if (normText(s.description ?? '') !== normText(d.description)) body.description = normText(d.description) === '' ? null : normText(d.description)
  return body
}

// ----------------------------------------------------------------------------- mesures
/** Durée de l'intervalle de mesure dans la langue courante (« 1 heure », « 15 minutes ») ; absent, nul ou illisible : null (l'écran écrit « Non précisé »). */
export function fmtInterval(minutes: number | null | undefined): string | null {
  if (!minutes || minutes <= 0 || !Number.isFinite(minutes)) return null
  const hours = minutes % 60 === 0
  const [value, unit] = hours ? [minutes / 60, 'hour'] : [minutes, 'minute']
  try {
    return new Intl.NumberFormat(getLocale(), { style: 'unit', unit, unitDisplay: 'long' }).format(value)
  } catch {
    return `${value} ${hours ? 'h' : 'min'}`
  }
}

/** Date et heure d'une borne de la période (ISO UTC du serveur) dans le fuseau du SITE et la langue courante : « 18 nov. 2026, 12:00 ». Illisible : null. */
export function fmtPoint(iso: string | null | undefined, timeZone: string): string | null {
  const ms = iso ? Date.parse(iso) : NaN
  if (!Number.isFinite(ms)) return null
  try {
    return new Intl.DateTimeFormat(getLocale(), { timeZone, day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' }).format(new Date(ms))
  } catch {
    return new Intl.DateTimeFormat(getLocale(), { timeZone: 'UTC', day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' }).format(new Date(ms))
  }
}

// ----------------------------------------------------------------------------- suppression
/** Le bouton rouge n'est actif que si le code tapé est EXACTEMENT celui du projet (casse comprise ; les espaces autour sont ignorés). */
export const confirmMatches = (code: string, typed: string): boolean => code !== '' && typed.trim() === code
/** Les deux étapes du dialogue de suppression : 1 = récapitulatif + code de l'usine ; 2 = « Dernière confirmation » avec le mot de passe du compte. */
export type DeleteStep = 'code' | 'password'
/** Le mot de passe est demandé sauf sans authentification (`--no-auth` : le serveur n'a aucun compte à vérifier) : l'étape 2 n'existe alors pas. */
export const deleteAsksPassword = (auth: Pick<AuthState, 'kind'>): boolean => auth.kind !== 'off'
/** Ce que fait le bouton principal : « Continuer » à l'étape 1 (si une étape 2 existe), sinon « Supprimer définitivement ». */
export const deleteAction = (step: DeleteStep, asksPassword: boolean): 'continue' | 'delete' => (step === 'code' && asksPassword ? 'continue' : 'delete')

export interface DeleteForm {
  step: DeleteStep
  code: string
  typed: string
  password: string
  asksPassword: boolean
  pending: boolean
}
/**
 * Le bouton principal est-il actif ? « Continuer » (et la suppression sans mot de passe) exigent le code exact ; « Supprimer définitivement » de l'étape 2
 * exige en plus un mot de passe non vide. Jamais actif pendant la requête.
 */
export function deleteEnabled(f: DeleteForm): boolean {
  if (f.pending || !confirmMatches(f.code, f.typed)) return false
  return deleteAction(f.step, f.asksPassword) === 'continue' || !f.asksPassword || f.password !== ''
}
/** Étape après « Continuer » : seulement si le code est exact (et qu'une étape 2 existe). */
export const stepAfterContinue = (f: DeleteForm): DeleteStep => (f.step === 'code' && f.asksPassword && confirmMatches(f.code, f.typed) ? 'password' : f.step)
/** « Retour » ramène à l'étape 1 ; le code déjà saisi est conservé par l'écran. */
export const stepAfterBack = (): DeleteStep => 'code'
/** Corps envoyé au serveur : `confirm` = le code du projet ; le mot de passe n'est joint que s'il est demandé (jamais rogné : un mot de passe peut contenir des espaces). */
export function buildDeleteBody(f: Pick<DeleteForm, 'code' | 'password' | 'asksPassword'>): DeleteProjectBody {
  return f.asksPassword ? { confirm: f.code, password: f.password } : { confirm: f.code }
}
/** Refus du mot de passe (401 `invalid_credentials`) ou trop d'essais (429) : message d'authentification (`auth/errors.ts`, contexte « password »), sinon erreur générique. */
export const isPasswordRefusal = (error: unknown): boolean => error instanceof ApiError && (error.code === 'invalid_credentials' || error.code === 'too_many_attempts')

/** La zone sensible n'existe que pour un projet supprimable ET une personne qui gère les comptes. */
export const showDanger = (s: Pick<SiteSettings, 'can_delete'> | undefined, canManage: boolean): boolean => !!s && s.can_delete === true && canManage

// ----------------------------------------------------------------------------- région (création d'un projet)
/** Devises proposées d'emblée ; toute autre (3 lettres majuscules) se saisit. */
export const CURRENCIES: readonly string[] = ['EUR', 'USD', 'GBP', 'CHF', 'CAD', 'PLN', 'CZK', 'SEK', 'NOK', 'DKK']
export const normalizeCurrency = (text: string): string => text.replace(/[^A-Za-z]/g, '').toUpperCase().slice(0, 3)
export const isCurrencyCode = (text: string): boolean => /^[A-Z]{3}$/.test(text)
export const isListedCurrency = (code: string): boolean => CURRENCIES.includes(code)

/** Fuseaux IANA connus du navigateur, plus « UTC » (que certains navigateurs ne listent pas). Repli sur une courte liste si l'API manque. */
export function timeZoneChoices(extra: readonly string[] = []): string[] {
  let zones: string[] = []
  try {
    zones = (Intl as unknown as { supportedValuesOf?: (k: string) => string[] }).supportedValuesOf?.('timeZone') ?? []
  } catch {
    zones = []
  }
  if (zones.length === 0) zones = ['Europe/Brussels', 'Europe/Paris', 'Europe/Rome', 'Europe/Berlin', 'Europe/London', 'America/New_York', 'America/Chicago', 'America/Los_Angeles']
  return [...new Set([...extra.filter(Boolean), 'UTC', ...zones, ...CURRENT_NAMES.filter(canFormat)])].sort((a, b) => a.localeCompare(b))
}

/**
 * Noms IANA actuels que `Intl.supportedValuesOf('timeZone')` ne donne pas toujours : les navigateurs y listent encore d'anciens noms (`Asia/Calcutta`,
 * `Asia/Katmandu`, `Europe/Kiev`...). Sans eux, impossible de choisir `Asia/Kolkata` ou `Asia/Kathmandu` (décalages de 30 et 45 minutes) en les tapant.
 * Le serveur (zoneinfo) connaît les deux écritures.
 */
const CURRENT_NAMES = [
  'Asia/Kolkata', 'Asia/Kathmandu', 'Asia/Yangon', 'Asia/Ho_Chi_Minh', 'Europe/Kyiv', 'Atlantic/Faroe', 'America/Nuuk', 'Pacific/Kanton', 'Pacific/Pohnpei', 'Pacific/Chuuk',
  'America/Argentina/Buenos_Aires', 'America/Argentina/Catamarca', 'America/Argentina/Cordoba', 'America/Argentina/Jujuy', 'America/Argentina/Mendoza',
  'America/Indiana/Indianapolis', 'America/Kentucky/Louisville',
]
/** Le navigateur sait-il formater ce fuseau ? (sinon l'afficher dans la liste n'aurait pas de sens) */
function canFormat(zone: string): boolean {
  try {
    new Intl.DateTimeFormat('en-GB', { timeZone: zone })
    return true
  } catch {
    return false
  }
}
export const isKnownTimeZone = (zone: string, choices: readonly string[]): boolean => choices.includes(zone.trim())

// ----------------------------------------------------------------------------- changement de fuseau (NOTES_O.md §13.2)
export type TimezoneProblem = 'invalid' | 'same'
/** Le fuseau saisi est-il enregistrable ? `invalid` : pas dans la liste ; `same` : c'est déjà celui de l'usine (rien à changer) ; null : on peut demander le changement. */
export function timezoneProblem(current: string, draft: string, choices: readonly string[]): TimezoneProblem | null {
  if (!isKnownTimeZone(draft, choices)) return 'invalid'
  return draft.trim() === current ? 'same' : null
}
/** Le serveur refuse tant que la simulation en continu écrit dans ce projet (409, code `simulation_running`). */
export const isSimulationRunning = (error: unknown): boolean => error instanceof ApiError && error.code === 'simulation_running'

/** Fuseau du navigateur, utilisé seulement quand rien d'autre n'est connu. */
export const browserTimeZone = (): string => Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'

// ----------------------------------------------------------------------------- documentation
/** Adresse de la page de documentation de slug `projet` si elle existe dans la liste, sinon l'accueil de la documentation. Pas d'ancre : la page n'en a pas. */
export function docLinkFor(rows: readonly Pick<DocRow, 'id' | 'slug' | 'lang'>[] | undefined, slug = DOC_SLUG): string {
  const page = rows?.find((r) => r.slug === slug)
  return page ? docsHref(page.id, page.lang) : docsHref()
}
