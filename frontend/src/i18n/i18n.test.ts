import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError, errorKey } from '../api/client'
import { PERMISSION_KEYS } from '../auth/labels'
import {
  LANGS, applyAccountLanguage, getLang, hasKey, localName, localizeNames, registerLanguagePersistor, resolveInitialLang, setCurrentLang,
  translate, translateIn, translateOptional, type Lang,
} from '.'
import { setLang } from './core'
import { LanguageSwitch, RichText } from './react'
import { en } from './en'
import { fr } from './fr'
import { it as itDict } from './it'

const DICTS: Record<Lang, Record<string, string>> = { en, fr, it: itDict }
const PLURAL = /\.(zero|one|two|few|many|other)$/
const placeholders = (s: string): string[] => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort()

describe('langue de départ (resolveInitialLang)', () => {
  it('le choix mémorisé passe avant tout', () => {
    expect(resolveInitialLang({ stored: 'it', account: 'fr', navigatorLanguages: ['en-GB'] })).toBe('it')
  })
  it('sans choix mémorisé : la langue du compte', () => {
    expect(resolveInitialLang({ stored: null, account: 'fr', navigatorLanguages: ['it-IT'] })).toBe('fr')
  })
  it('sans compte : la première langue du navigateur qui est gérée, avec ou sans région', () => {
    expect(resolveInitialLang({ navigatorLanguages: ['it-IT', 'en'] })).toBe('it')
    expect(resolveInitialLang({ navigatorLanguages: ['fr-BE'] })).toBe('fr')
    expect(resolveInitialLang({ navigatorLanguages: ['de-DE', 'nl', 'it'] })).toBe('it')
    expect(resolveInitialLang({ navigatorLanguages: ['EN-us'] })).toBe('en')
  })
  it('rien d’exploitable : anglais', () => {
    expect(resolveInitialLang({})).toBe('en')
    expect(resolveInitialLang({ navigatorLanguages: ['de-DE', 'nl-BE'] })).toBe('en')
    expect(resolveInitialLang({ stored: 'klingon', account: '', navigatorLanguages: [] })).toBe('en')
    expect(resolveInitialLang({ stored: null, account: null, navigatorLanguages: null })).toBe('en')
  })
  it('une valeur mémorisée invalide laisse la main au compte', () => {
    expect(resolveInitialLang({ stored: 'xx', account: 'it' })).toBe('it')
  })
})

describe('dictionnaires', () => {
  const refKeys = Object.keys(en).sort()
  for (const lang of LANGS) {
    describe(lang, () => {
      it('mêmes clés que la référence anglaise', () => {
        const keys = Object.keys(DICTS[lang]).sort()
        expect(keys.filter((k) => !refKeys.includes(k))).toEqual([])
        expect(refKeys.filter((k) => !keys.includes(k))).toEqual([])
      })
      it('mêmes marqueurs {nom} dans chaque texte', () => {
        const bad = refKeys.filter((k) => placeholders(DICTS[lang][k]).join() !== placeholders(en[k as keyof typeof en]).join())
        expect(bad).toEqual([])
      })
      it('aucun texte vide', () => {
        expect(refKeys.filter((k) => !DICTS[lang][k]?.trim())).toEqual([])
      })
    })
  }
  it('les pluriels viennent par paire one / other', () => {
    const bases = new Set(refKeys.filter((k) => PLURAL.test(k)).map((k) => k.replace(PLURAL, '')))
    expect(bases.size).toBeGreaterThan(0)
    for (const b of bases) {
      expect(`${b}.one` in en && `${b}.other` in en, b).toBe(true)
      expect(refKeys.includes(b), `${b} existe aussi comme clé simple`).toBe(false)
    }
  })
  it('chaque pluriel porte le marqueur {n}', () => {
    for (const lang of LANGS) for (const k of refKeys.filter((x) => PLURAL.test(x))) expect(DICTS[lang][k], `${lang} ${k}`).toContain('{n}')
  })
  it('« Input » et « Output » sont les mêmes mots dans les trois langues', () => {
    for (const lang of LANGS) {
      expect(DICTS[lang]['io.input']).toBe('Input')
      expect(DICTS[lang]['io.output']).toBe('Output')
    }
  })
  it('l’anglais et l’italien ne contiennent pas de français', () => {
    const french = /Électricité|Reçoit|Reçu|Fournit|Fourni|Ressources|Pertes|Données|Heure|Revenir|Zones et équipements|Chargement|Aucun|Fermer|Détail/
    for (const lang of ['en', 'it'] as const) {
      const hits = Object.entries(DICTS[lang]).filter(([, v]) => french.test(v)).map(([k]) => k)
      expect(hits, lang).toEqual([])
    }
    const accents = Object.entries(en).filter(([, v]) => /[àâçéèêëîïôûùüœ]/i.test(v)).map(([k]) => k)
    expect(accents).toEqual([])
  })
})

describe('traduction', () => {
  let before: Lang
  beforeEach(() => { before = getLang() })
  afterEach(() => setCurrentLang(before))

  it('suit la langue courante', () => {
    setCurrentLang('en')
    expect(translate('nav.factory')).toBe('Factory')
    setCurrentLang('fr')
    expect(translate('nav.factory')).toBe('Usine')
    setCurrentLang('it')
    expect(translate('nav.factory')).toBe('Stabilimento')
  })
  it('interpolation des {marqueurs} ; un marqueur sans valeur reste visible', () => {
    expect(translateIn('en', 'app.dataUntil', { when: 'Mon 19 Oct, 10:00' })).toBe('Data up to Mon 19 Oct, 10:00')
    expect(translateIn('fr', 'app.dataUntil', {})).toContain('{when}')
  })
  it('pluriels : règle de la langue', () => {
    expect(translateIn('en', 'layers.range.days', { n: 1 })).toBe('1 day')
    expect(translateIn('en', 'layers.range.days', { n: 7 })).toBe('7 days')
    expect(translateIn('en', 'layers.range.days', { n: 0 })).toBe('0 days')
    expect(translateIn('fr', 'layers.range.days', { n: 1 })).toBe('1 jour')
    expect(translateIn('fr', 'layers.range.days', { n: 0 })).toBe('0 jour') // le français met 0 au singulier
    expect(translateIn('fr', 'layers.range.days', { n: 30 })).toBe('30 jours')
    expect(translateIn('it', 'layers.range.days', { n: 1 })).toBe('1 giorno')
    expect(translateIn('it', 'layers.range.days', { n: 30 })).toBe('30 giorni')
  })
  it('clé inconnue : la clé elle-même (visible), jamais de texte vide', () => {
    expect(translate('does.not.exist' as never)).toBe('does.not.exist')
  })
  it('hasKey / translateOptional pour les clés construites à l’exécution', () => {
    expect(hasKey('attr.capacity')).toBe(en['attr.capacity' as keyof typeof en] !== undefined)
    expect(hasKey('layers.range.days')).toBe(true)
    expect(hasKey('attr.zzz_inconnu')).toBe(false)
    expect(translateOptional('attr.zzz_inconnu')).toBeNull()
  })
  it('traduit le titre de l’onglet et la balise html', () => {
    const doc = { documentElement: { lang: '' }, title: '' }
    vi.stubGlobal('document', doc)
    try {
      setCurrentLang(before === 'fr' ? 'en' : 'fr')
      expect(doc.documentElement.lang).toBe(getLang())
      expect(doc.title).toBe(translate('app.title'))
    } finally {
      vi.unstubAllGlobals()
    }
  })
})

describe('noms venant de l’API', () => {
  const names = { en: 'Pre-expander', fr: 'Prémousseur', it: 'Preespansore' }
  afterEach(() => setCurrentLang('en'))

  it('localName : names[lang], sinon name', () => {
    setCurrentLang('it')
    expect(localName({ name: 'Pre-expander', names })).toBe('Preespansore')
    expect(localName({ name: 'Boiler', names: null })).toBe('Boiler')
    expect(localName({ name: 'Boiler' })).toBe('Boiler')
    expect(localName({ name: 'Boiler', names: { fr: 'Chaudière' } })).toBe('Boiler')
  })
  it('localizeNames : en profondeur, name/names, from_name/from_names, description/descriptions', () => {
    const data = {
      zones: [{ code: 'z', name: 'Production', names: { en: 'Production', fr: 'Production', it: 'Produzione' } }],
      edges: [{ code: 'e', from_name: 'Grid', from_names: { fr: 'Réseau' }, to_name: 'Board', to_names: null, description: 'Supply', descriptions: { fr: 'Alimentation' } }],
      untouched: { name: 'Plain' },
      n: 3,
    }
    const fr = localizeNames(data, 'fr')
    expect(fr.zones[0].name).toBe('Production')
    expect(fr.edges[0]).toMatchObject({ from_name: 'Réseau', to_name: 'Board', description: 'Alimentation' })
    expect(fr.untouched.name).toBe('Plain')
    expect(localizeNames(data, 'it').zones[0].name).toBe('Produzione')
    expect(localizeNames(data, 'en').edges[0].from_name).toBe('Grid')
    // l'original n'est pas modifié
    expect(data.edges[0].from_name).toBe('Grid')
  })
})

describe('mémorisation et compte', () => {
  const store = new Map<string, string>()
  const persisted: Lang[] = []
  let off: () => void
  beforeEach(() => {
    store.clear(); persisted.length = 0
    vi.stubGlobal('localStorage', { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => void store.set(k, v) })
    setCurrentLang('en')
    off = registerLanguagePersistor((l) => persisted.push(l))
  })
  afterEach(() => { off(); setCurrentLang('en'); vi.unstubAllGlobals() })

  it('un choix de la personne est appliqué, mémorisé (flowmon.lang) et signalé au persistor', () => {
    setLang('it')
    expect(getLang()).toBe('it')
    expect(store.get('flowmon.lang')).toBe('it')
    expect(persisted).toEqual(['it'])
  })
  it('la langue du compte est appliquée et mémorisée, sans réécrire le compte', () => {
    applyAccountLanguage('fr')
    expect(getLang()).toBe('fr')
    expect(store.get('flowmon.lang')).toBe('fr')
    expect(persisted).toEqual([])
  })
  it('une langue de compte inconnue ou vide est ignorée', () => {
    applyAccountLanguage('de')
    applyAccountLanguage(null)
    applyAccountLanguage('')
    expect(getLang()).toBe('en')
    expect(store.size).toBe(0)
  })
  it('le persistor débranché n’est plus appelé', () => {
    off()
    setLang('fr')
    expect(persisted).toEqual([])
  })
})

describe('composants', () => {
  afterEach(() => setCurrentLang('en'))
  it('LanguageSwitch : trois boutons, la langue courante est pressée', () => {
    setCurrentLang('fr')
    const html = renderToStaticMarkup(createElement(LanguageSwitch))
    expect(html.match(/<button/g)).toHaveLength(3)
    expect(html).toContain('>EN<')
    expect(html).toContain('>FR<')
    expect(html).toContain('>IT<')
    expect(html).toMatch(/aria-pressed="true"[^>]*>FR</)
    expect(html).toContain('aria-label="Langue"')
  })
  it('RichText : les éléments remplacent les marqueurs', () => {
    setCurrentLang('en')
    const html = renderToStaticMarkup(createElement(RichText, { k: 'alerts.rules.notifPointer', values: { link: createElement('code', null, 'Notifications') } }))
    expect(html).toContain('<code>Notifications</code>')
    expect(html).not.toContain('{link}')
  })
})

describe('erreurs de l’API', () => {
  afterEach(() => setCurrentLang('en'))
  it('un message par code d’état, dans la langue courante', () => {
    expect(errorKey(0)).toBe('error.network')
    expect(errorKey(401)).toBe('error.unauthorized')
    expect(errorKey(403)).toBe('error.forbidden')
    expect(errorKey(404)).toBe('error.notFound')
    expect(errorKey(422)).toBe('error.invalid')
    expect(errorKey(500)).toBe('error.server')
    expect(errorKey(503)).toBe('error.server')
    expect(errorKey(418)).toBe('error.generic')
    setCurrentLang('fr')
    expect(translate(errorKey(404))).toBe('Introuvable.')
  })
  it('le détail du serveur reste à part, non traduit', () => {
    const e = new ApiError('x', 422, 'valeur invalide')
    expect(e.detail).toBe('valeur invalide')
    expect(e.message).toBe('x')
  })
})

// ------------------------------------------------------------------------------------------------ garde sur le code source
function sources(dir: string, out: string[] = []): string[] {
  for (const name of readdirSync(dir)) {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) {
      if (name === '__fixtures__') continue
      sources(path, out)
    } else if (/\.tsx?$/.test(name) && !/\.test\.tsx?$/.test(name)) out.push(path)
  }
  return out
}
const SRC = new URL('..', import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, '$1')

describe('code source', () => {
  const files = sources(SRC)
  const namespaces = new Set(Object.keys(en).map((k) => k.split('.')[0]))
  const nonDictionary = files.filter((f) => !/[\\/]i18n[\\/](en|fr|it)\.ts$/.test(f))

  it('toute clé citée dans le code existe dans le dictionnaire (échoue sur une clé inconnue)', () => {
    const unknown: string[] = []
    for (const f of nonDictionary) {
      const text = readFileSync(f, 'utf8')
      for (const m of text.matchAll(/(['"`])([a-z][A-Za-z0-9]*(?:\.[A-Za-z0-9]+)+)\1/g)) {
        const key = m[2]
        if (!namespaces.has(key.split('.')[0])) continue
        if (key in PERMISSION_KEYS) continue            // code de permission (`audit.read`), pas une clé de traduction
        if (!hasKey(key)) unknown.push(`${f.slice(SRC.length)}: ${key}`)
      }
    }
    expect(unknown).toEqual([])
  })
  it('aucun texte français en dur dans les composants', () => {
    const french = /\b(Reçoit|Fournit|Reçu|Fourni|Électricité|Ressources|Pertes|Données|Heure|Revenir|Chargement|Fermer|Aucun|Rien à)\b/
    const hits: string[] = []
    for (const f of nonDictionary) {
      const lines = readFileSync(f, 'utf8').split('\n')
      lines.forEach((line, i) => {
        if (/^\s*(\/\/|\*|\/\*)/.test(line)) return
        const code = line.replace(/\/\/.*$/, '').replace(/\/\*.*?\*\//g, '')
        if (french.test(code)) hits.push(`${f.slice(SRC.length)}:${i + 1}`)
      })
    }
    expect(hits).toEqual([])
  })
  it('les clés du dictionnaire sont toutes utilisées (ou construites à l’exécution)', () => {
    const corpus = nonDictionary.map((f) => readFileSync(f, 'utf8')).join('\n')
    const bases = [...new Set(Object.keys(en).map((k) => k.replace(PLURAL, '')))]
    // familles construites à l'exécution : `attr.${clé}`, `tariff.period.${période}`, `kind.${type}`...
    const dynamic = /^(admin\.sensors\.(state|off|hint)|attr|tariff\.period|kind|group|zone\.split|gran|layers\.gran|layers\.mode|panel\.measure)\./
    const unused = bases.filter((k) => !dynamic.test(k) && !corpus.includes(`'${k}'`) && !corpus.includes(`"${k}"`) && !corpus.includes(`\`${k}\``))
    expect(unused).toEqual([])
  })
})
