import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { ApiError } from '../../api/client'
import { authErrorKey } from '../../auth/errors'
import type { SiteSettings } from '../../api/settings'
import { setCurrentLang } from '../../i18n/core'
import {
  CURRENCIES, DESCRIPTION_MAX, NAME_MAX, SECTIONS, buildDeleteBody, buildIdentityBody, confirmMatches, deleteAction, deleteAsksPassword, deleteEnabled, stepAfterBack, stepAfterContinue,
  isPasswordRefusal, type DeleteForm, docLinkFor, draftFromSettings, fmtInterval, fmtPoint, identityProblems,
  isCurrencyCode, isIdentityDirty, isKnownTimeZone, isListedCurrency, isNameTaken, isSimulationRunning, normalizeCurrency, parseSection, sectionId, showDanger, timeZoneChoices,
  timezoneProblem,
} from './model'

const base: SiteSettings = {
  project: 'usine_demo', code: 'usine_demo', is_default: true, name: 'Usine démo', description: 'Texte **gras**',
  timezone: 'Europe/Brussels', currency: 'EUR', sampling_interval_minutes: 60, data_start: '2026-09-19T22:00:00Z', data_end: '2026-11-18T11:00:00Z',
  simulated: true, editable: true, can_delete: false,
}

beforeEach(() => setCurrentLang('en'))
afterEach(() => setCurrentLang('en'))

describe('rubriques', () => {
  it('parseSection : rubrique demandée, rien sinon (on reste en haut de page)', () => {
    for (const s of SECTIONS) expect(parseSection(s)).toBe(s)
    for (const bad of [null, undefined, '', 'HOURS', 'x']) expect(parseSection(bad), String(bad)).toBeNull()
  })
  it('les cinq rubriques du contrat, dans l’ordre, avec un identifiant HTML stable', () => {
    expect(SECTIONS).toEqual(['identity', 'region', 'hours', 'measures', 'danger'])
    expect(sectionId('hours')).toBe('st-hours')
  })
})

describe('identité : un nom unique, brouillon, validation, corps de l’enregistrement', () => {
  it('le brouillon reprend ce que le serveur a (UN nom, pas de traduction) ; pas de description = texte vide', () => {
    expect(draftFromSettings(base)).toEqual({ name: 'Usine démo', description: 'Texte **gras**' })
    expect(draftFromSettings({ name: '', description: null })).toEqual({ name: '', description: '' })
    expect(draftFromSettings({ name: '  Usine Sud ', description: null }).name).toBe('Usine Sud')
  })
  it('rien n’a changé : pas modifié, corps vide (le bouton Enregistrer reste désactivé)', () => {
    const d = draftFromSettings(base)
    expect(isIdentityDirty(base, d)).toBe(false)
    expect(buildIdentityBody(base, d)).toEqual({})
  })
  it('espaces autour du nom et fins de ligne : pas une modification', () => {
    const d = draftFromSettings(base)
    d.name = '  Usine démo '
    d.description = 'Texte **gras**\r\n'
    expect(isIdentityDirty(base, d)).toBe(false)
    expect(buildIdentityBody(base, d)).toEqual({})
  })
  it('un nom changé : il part seul, rogné, en texte (jamais un dictionnaire de langues)', () => {
    const d = draftFromSettings(base)
    d.name = '  Usine Nord '
    expect(isIdentityDirty(base, d)).toBe(true)
    expect(buildIdentityBody(base, d)).toEqual({ name: 'Usine Nord' })
  })
  it('seule la casse ou les accents changent : c’est une modification (le serveur tranche sur l’unicité)', () => {
    const d = draftFromSettings(base)
    d.name = 'USINE DEMO'
    expect(isIdentityDirty(base, d)).toBe(true)
    expect(buildIdentityBody(base, d)).toEqual({ name: 'USINE DEMO' })
  })
  it('la description : envoyée telle quelle, ou null une fois vidée ; le nom ne part pas avec', () => {
    const d = draftFromSettings(base)
    d.description = 'Nouveau texte'
    expect(buildIdentityBody(base, d)).toEqual({ description: 'Nouveau texte' })
    d.description = '   '
    expect(buildIdentityBody(base, d)).toEqual({ description: null })
    const none = { name: base.name, description: null }
    expect(isIdentityDirty(none, draftFromSettings(none))).toBe(false)
  })
  it('validation : un nom non vide de 80 caractères au plus, 5000 pour la description', () => {
    const ok = draftFromSettings(base)
    expect(identityProblems(ok)).toEqual([])
    expect(identityProblems({ ...ok, name: ' ' })).toEqual(['nameRequired'])
    expect(identityProblems({ ...ok, name: 'x'.repeat(NAME_MAX) })).toEqual([])
    expect(identityProblems({ ...ok, name: 'x'.repeat(NAME_MAX + 1) })).toEqual(['nameLength'])
    expect(identityProblems({ ...ok, description: 'y'.repeat(DESCRIPTION_MAX) })).toEqual([])
    expect(identityProblems({ ...ok, description: 'y'.repeat(DESCRIPTION_MAX + 1) })).toEqual(['descriptionLength'])
    expect(identityProblems({ name: '', description: 'y'.repeat(DESCRIPTION_MAX + 1) })).toEqual(['nameRequired', 'descriptionLength'])
  })
  it('isNameTaken : seulement l’erreur 409 `name_taken` du serveur', () => {
    expect(isNameTaken(new ApiError('x', 409, 'A factory is already named', 'name_taken'))).toBe(true)
    expect(isNameTaken(new ApiError('x', 409, 'conflit', 'edit_conflict'))).toBe(false)
    expect(isNameTaken(new ApiError('x', 422, '', 'edit_invalid'))).toBe(false)
    expect(isNameTaken(new Error('name_taken'))).toBe(false)
    expect(isNameTaken(null)).toBe(false)
  })
})

describe('mesures', () => {
  it('intervalle : heures ou minutes, dans la langue courante ; absent = null', () => {
    expect(fmtInterval(60)?.replace(/[\u00a0\u202f]/g, ' ')).toBe('1 hour')
    expect(fmtInterval(120)?.replace(/[\u00a0\u202f]/g, ' ')).toBe('2 hours')
    expect(fmtInterval(15)?.replace(/[\u00a0\u202f]/g, ' ')).toBe('15 minutes')
    setCurrentLang('fr')
    expect(fmtInterval(60)?.replace(/[\u00a0\u202f]/g, ' ')).toBe('1 heure')
    for (const bad of [0, -5, null, undefined, NaN]) expect(fmtInterval(bad as number), String(bad)).toBeNull()
  })
  it('bornes de la période : date et heure dans le fuseau du SITE (pas celui du navigateur)', () => {
    expect(fmtPoint('2026-11-18T11:00:00Z', 'Europe/Brussels')).toContain('12:00')
    expect(fmtPoint('2026-11-18T11:00:00Z', 'UTC')).toContain('11:00')
    expect(fmtPoint('2026-11-18T11:00:00Z', 'Europe/Brussels')).toContain('2026')
    expect(fmtPoint(null, 'UTC')).toBeNull()
    expect(fmtPoint('pas une date', 'UTC')).toBeNull()
    expect(fmtPoint('2026-11-18T11:00:00Z', 'Fuseau/Inconnu')).toContain('11:00')   // fuseau illisible : UTC, jamais d'erreur
  })
})

describe('zone sensible', () => {
  it('confirmation : le code EXACT du projet (casse comprise), espaces autour ignorés', () => {
    expect(confirmMatches('usine_nord', 'usine_nord')).toBe(true)
    expect(confirmMatches('usine_nord', '  usine_nord ')).toBe(true)
    expect(confirmMatches('usine_nord', 'Usine_Nord')).toBe(false)
    expect(confirmMatches('usine_nord', 'usine_nor')).toBe(false)
    expect(confirmMatches('usine_nord', '')).toBe(false)
    expect(confirmMatches('', '')).toBe(false)
  })
  it('visible seulement si le projet est supprimable ET la personne gère les comptes', () => {
    expect(showDanger({ can_delete: true }, true)).toBe(true)
    expect(showDanger({ can_delete: true }, false)).toBe(false)
    expect(showDanger({ can_delete: false }, true)).toBe(false)
    expect(showDanger(undefined, true)).toBe(false)
  })
})

describe('suppression en deux étapes', () => {
  const form = (over: Partial<DeleteForm> = {}): DeleteForm => ({ step: 'code', code: 'usine_nord', typed: '', password: '', asksPassword: true, pending: false, ...over })

  it('le mot de passe n’est demandé que si l’authentification est active', () => {
    expect(deleteAsksPassword({ kind: 'ready' })).toBe(true)
    expect(deleteAsksPassword({ kind: 'off' })).toBe(false)
  })
  it('étape 1 : « Continuer » exige le code exact, jamais « Supprimer »', () => {
    expect(deleteAction('code', true)).toBe('continue')
    expect(deleteEnabled(form())).toBe(false)
    expect(deleteEnabled(form({ typed: 'usine_nor' }))).toBe(false)
    expect(deleteEnabled(form({ typed: ' usine_nord ' }))).toBe(true)
    expect(deleteEnabled(form({ typed: 'usine_nord', pending: true }))).toBe(false)
  })
  it('passage à l’étape 2 seulement avec le code exact ; « Retour » revient à l’étape 1', () => {
    expect(stepAfterContinue(form({ typed: 'x' }))).toBe('code')
    expect(stepAfterContinue(form({ typed: 'usine_nord' }))).toBe('password')
    expect(stepAfterBack()).toBe('code')
    expect(stepAfterContinue(form({ step: 'password', typed: 'usine_nord' }))).toBe('password')
  })
  it('étape 2 : « Supprimer définitivement » désactivé tant que le mot de passe est vide (ou la requête en cours)', () => {
    const f = form({ step: 'password', typed: 'usine_nord' })
    expect(deleteAction('password', true)).toBe('delete')
    expect(deleteEnabled(f)).toBe(false)
    expect(deleteEnabled({ ...f, password: 'secret' })).toBe(true)
    expect(deleteEnabled({ ...f, password: ' ' })).toBe(true)          // un espace est un caractère de mot de passe
    expect(deleteEnabled({ ...f, password: 'secret', pending: true })).toBe(false)
    expect(deleteEnabled({ ...f, typed: 'autre', password: 'secret' })).toBe(false)
  })
  it('sans authentification : une seule étape, le bouton de l’étape 1 supprime, sans mot de passe', () => {
    const f = form({ asksPassword: false, typed: 'usine_nord' })
    expect(deleteAction('code', false)).toBe('delete')
    expect(deleteEnabled(f)).toBe(true)
    expect(deleteEnabled({ ...f, typed: '' })).toBe(false)
    expect(stepAfterContinue(f)).toBe('code')
    expect(buildDeleteBody(f)).toEqual({ confirm: 'usine_nord' })
  })
  it('corps envoyé : le code du projet et le mot de passe tel quel', () => {
    expect(buildDeleteBody(form({ step: 'password', typed: ' usine_nord ', password: ' s3cret ' }))).toEqual({ confirm: 'usine_nord', password: ' s3cret ' })
  })
  it('mot de passe refusé : message « mot de passe incorrect » (comme au changement de mot de passe)', () => {
    const refused = new ApiError('x', 401, 'Invalid credentials', 'invalid_credentials')
    expect(isPasswordRefusal(refused)).toBe(true)
    expect(isPasswordRefusal(new ApiError('x', 429, '', 'too_many_attempts', 30))).toBe(true)
    expect(isPasswordRefusal(new ApiError('x', 422, '', 'validation_error'))).toBe(false)
    expect(isPasswordRefusal(new Error('réseau'))).toBe(false)
    expect(authErrorKey(refused, 'password')).toBe('auth.error.current_password')
  })
})

describe('fuseau et devise (création d’un projet)', () => {
  it('devises usuelles, code libre de 3 lettres majuscules', () => {
    expect(CURRENCIES).toEqual(['EUR', 'USD', 'GBP', 'CHF', 'CAD', 'PLN', 'CZK', 'SEK', 'NOK', 'DKK'])
    expect(isListedCurrency('CHF')).toBe(true)
    expect(isListedCurrency('JPY')).toBe(false)
    expect(isCurrencyCode('JPY')).toBe(true)
    for (const bad of ['jp', 'JPYY', 'J1Y', '', 'jpy']) expect(isCurrencyCode(bad), bad).toBe(false)
    expect(normalizeCurrency('jp1y9')).toBe('JPY')
    expect(normalizeCurrency(' e u r o ')).toBe('EUR')
  })
  it('fuseaux : liste triée sans doublon, avec UTC et le fuseau par défaut même si le navigateur ne le connaît pas', () => {
    const zones = timeZoneChoices(['Mars/Olympus', ''])
    expect(zones).toContain('UTC')
    expect(zones).toContain('Mars/Olympus')
    expect(zones).toContain('Europe/Brussels')
    expect(new Set(zones).size).toBe(zones.length)
    expect(zones).toEqual([...zones].sort((a, b) => a.localeCompare(b)))
    expect(isKnownTimeZone(' Europe/Brussels ', zones)).toBe(true)
    expect(isKnownTimeZone('Europe/Bruxelles', zones)).toBe(false)
    expect(isKnownTimeZone('', zones)).toBe(false)
  })
})

describe('lien « En savoir plus »', () => {
  const rows = [{ id: 3, slug: 'alertes', lang: 'fr' as const }, { id: 7, slug: 'projet', lang: 'fr' as const }, { id: 9, slug: null, lang: 'en' as const }]
  it('page de slug « projet » trouvée : son adresse, dans la langue de la version listée', () => {
    expect(docLinkFor(rows)).toBe('#/docs?page=7&lang=fr')
  })
  it('page absente, liste vide ou pas encore chargée : l’accueil de la documentation', () => {
    expect(docLinkFor([{ id: 3, slug: 'alertes', lang: 'fr' }])).toBe('#/docs')
    expect(docLinkFor([])).toBe('#/docs')
    expect(docLinkFor(undefined)).toBe('#/docs')
  })
})

// ----------------------------------------------------------------------------- changement de fuseau (NOTES_O.md §13.2)
describe('fuseau horaire : validation et erreurs', () => {
  const zones = timeZoneChoices(['Europe/Brussels'])
  it('un fuseau de la liste et différent de l’actuel est enregistrable ; le même ou un inconnu non', () => {
    expect(timezoneProblem('Europe/Brussels', 'Pacific/Auckland', zones)).toBeNull()
    expect(timezoneProblem('Europe/Brussels', ' Asia/Kolkata ', zones)).toBeNull()                // espaces autour ignorés
    expect(timezoneProblem('Europe/Brussels', 'Europe/Brussels', zones)).toBe('same')
    expect(timezoneProblem('Europe/Brussels', 'Mars/Olympus', zones)).toBe('invalid')
    expect(timezoneProblem('Europe/Brussels', '', zones)).toBe('invalid')
  })
  it('refus du serveur pendant la simulation : code `simulation_running`, et lui seul', () => {
    expect(isSimulationRunning(new ApiError('Conflit', 409, 'Simulation', 'simulation_running'))).toBe(true)
    expect(isSimulationRunning(new ApiError('Conflit', 409, 'Conflit', 'edit_conflict'))).toBe(false)
    expect(isSimulationRunning(new Error('x'))).toBe(false)
    expect(isSimulationRunning(null)).toBe(false)
  })
})
