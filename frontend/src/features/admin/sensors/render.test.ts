/** Rendu (côté serveur) de l'onglet Capteurs : aide à la connexion, liste avec pastilles, jetons ; jamais le secret d'un jeton. */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { SENSORS_KEY, TOKENS_KEY, type IngestToken, type SensorRow } from '../../../api/sensors'
import { setCurrentLang } from '../../../i18n/core'
import { SensorsSection } from './SensorsSection'

const reading = (hoursAgo: number) => ({ ts: new Date(Date.now() - hoursAgo * 3_600_000).toISOString(), value: 1, received_at: new Date().toISOString() })
const sensor = (code: string, over: Partial<SensorRow> = {}): SensorRow => ({
  code, model: null, protocol: 'other', status: 'installed', kind: 'flow', flow_code: 'a>b:elec', from_name: 'Tableau', to_name: 'Compresseur', level_entity: null,
  level_entity_name: null, level_resource: null, nature: null, factor: null, rollover: null, max_gap_minutes: null, ingestable: true, state: 'ok', last_reading: reading(0.5), reading_count: 3, ...over,
})
const SENSORS: SensorRow[] = [
  sensor('cpt_ok', { model: 'Compteur Acme' }),
  sensor('cpt_never', { state: 'never', last_reading: null, reading_count: 0, from_name: 'Compresseur', to_name: 'Prémousseur' }),
  sensor('cpt_silent', { state: 'silent', last_reading: reading(5) }),
  sensor('niv_citerne', { kind: 'level', flow_code: null, from_name: null, to_name: null, level_entity: 'citerne', level_entity_name: 'Citerne mazout', level_resource: 'mazout' }),
  sensor('cpt_plan', { status: 'planned', ingestable: false, state: null, last_reading: null, reading_count: 0 }),     // ancien fichier d'usine : statut hérité
  sensor('cpt_retire', { status: 'removed', ingestable: false, state: null, last_reading: null, reading_count: 0 }),
]
const tok = (id: number, name: string, over: Partial<IngestToken> = {}): IngestToken => ({
  id, name, prefix: `fmi_ab${id}c`, created_at: '2026-12-01T09:00:00+01:00', created_by_name: 'Ada', last_used_at: null, revoked_at: null, ...over,
})
const TOKENS = [tok(1, 'Atelier', { last_used_at: '2026-12-09T10:00:00+01:00' }), tok(2, 'Ancien', { revoked_at: '2026-12-05T10:00:00+01:00' })]

function html(sensors: SensorRow[] | undefined = SENSORS, tokens: IngestToken[] | undefined = TOKENS): string {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  if (sensors) qc.setQueryData(SENSORS_KEY, sensors)
  if (tokens) qc.setQueryData(TOKENS_KEY, tokens)
  return renderToStaticMarkup(createElement(QueryClientProvider, { client: qc }, createElement(SensorsSection, { timezone: 'Europe/Brussels' }))).replace(/[\u00a0\u202f]/g, ' ')
}

beforeEach(() => setCurrentLang('fr'))
afterEach(() => setCurrentLang('en'))

describe('onglet Capteurs', () => {
  it('trois cartes : connexion, capteurs, jetons', () => {
    const out = html()
    for (const t of ['Brancher un collecteur', 'Capteurs', 'Jetons d&#x27;envoi']) expect(out).toContain(t)
    expect(out).toContain('Adresse de flowmon')
  })
  it('liste : les capteurs à traiter d’abord, avec ce qu’ils mesurent et leur état', () => {
    const out = html()
    const codes = [...out.matchAll(/class="sn-code">([^<]+)</g)].map((m) => m[1])
    expect(codes).toEqual(['cpt_silent', 'cpt_never', 'cpt_plan', 'cpt_ok', 'niv_citerne'])
    expect(out).toContain('Muet depuis 5 h')
    expect(out).toContain('Aucune lecture reçue pour l&#x27;instant')
    expect(out.match(/>NOK</g)).toHaveLength(3)                                    // muet, jamais reçu, hors service
    expect(out.match(/>OK</g)).toHaveLength(2)                                     // en ordre : le capteur de flux et celui du niveau
    expect(out).not.toMatch(/prévu|Prévu|En ordre|Jamais reçu|Hors service/)       // plus de « prévu, pas posé » ni d'autres états que OK / NOK
    expect(out).not.toContain('cpt_retire')                                        // un capteur retiré n'est plus listé
    expect(out).toContain('Compresseur → Prémousseur')
    expect(out).toContain('Niveau : Citerne mazout')
    expect(out).toContain('Compteur Acme')
  })
  it('pastille de résumé : le nombre de NOK, seulement s’il y en a', () => {
    const out = html()
    expect(out).toContain('NOK : 3')
    const calm = html([sensor('a'), sensor('b')])
    expect(calm).not.toContain('NOK :')
    expect(calm).not.toContain('fx-chip')
  })
  it('un capteur qui n’a rien reçu n’affiche pas de dernière lecture inventée', () => {
    const out = html([sensor('cpt_never', { state: 'never', last_reading: null, reading_count: 0 })])
    expect(out).toMatch(/Aucune lecture reçue pour l&#x27;instant<\/span><\/td><td>—<\/td>/)
  })
  it('recherche, filtre de type, nombre affiché, en-têtes triables', () => {
    const out = html()
    expect(out).toContain('5 capteurs affichés sur 5')
    expect(out).toContain('aria-label="Rechercher dans les capteurs"')
    expect(out).toContain('Niveaux de stock')
    expect(out.match(/aria-sort="none"/g)).toHaveLength(3)                         // les trois colonnes non triées
    expect(out).toMatch(/aria-sort="ascending"[^>]*><button[^>]*>État/)            // tri par défaut : à traiter d'abord
    expect(out).not.toContain('Effacer les filtres')                               // aucun filtre actif
  })
  it('chaque ligne explique son état et mène au bon écran', () => {
    const out = html()
    expect(out.match(/Ce capteur ne reçoit aucune lecture\./g)).toHaveLength(1)
    expect(out).toContain('href="#/flux?flow=a%3Eb%3Aelec&amp;step=valeur"')
    expect(out).toContain('href="#/consommations?entity=citerne"')
    expect(out.match(/>Ouvrir le flux</g)).toHaveLength(4)
    expect(out.match(/>Voir le stock</g)).toHaveLength(1)
    expect(out.match(/>Modifier</g)).toHaveLength(5)                                // chaque capteur se règle, flux ou stock
    expect(out.match(/>Retirer</g)).toHaveLength(5)
    expect(out).toContain('Ajouter un capteur')                                     // le bouton d'ajout
  })
  it('aucun capteur : le dit, et le bouton d’ajout reste là', () => {
    const out = html([])
    expect(out).toContain('Aucun capteur dans cette usine')
    expect(out).toContain('Ajouter un capteur')
  })
  it('jetons : nom, début du jeton (jamais le secret), dernier usage, révocation ; les actifs d’abord', () => {
    const out = html()
    expect(out).toContain('fmi_ab1c…')
    expect(out.indexOf('Atelier')).toBeLessThan(out.indexOf('Ancien'))
    expect(out).toContain('Jamais utilisé')                                       // le jeton révoqué n'a jamais servi
    expect(out).toContain('Révoqué le')
    expect(out.match(/>Révoquer</g)).toHaveLength(1)                              // pas de bouton sur le jeton déjà révoqué
    expect(out).toContain('>Créer un jeton<')
    expect(out).not.toMatch(/fmi_[A-Za-z0-9_-]{20,}/)                             // aucun secret complet dans la page
  })
  it('aucun jeton : le dit', () => {
    expect(html(SENSORS, [])).toContain('aucun collecteur ne peut encore envoyer')
  })
  it('trois langues', () => {
    for (const [lang, text] of [['en', 'Connect a collector'], ['it', 'Collegare un collettore']] as const) {
      setCurrentLang(lang)
      expect(html(), lang).toContain(text)
    }
  })
})
