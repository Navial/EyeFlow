/** Côté React du système de traduction : abonnement à la langue courante, sélecteur, texte avec éléments. */
import { Fragment, useCallback, useEffect, useMemo, useSyncExternalStore, type ReactNode } from 'react'
import {
  LANGS, LANG_NAMES, LOCALES, STORAGE_KEY, getLang, interpolate, langFromTag, localizeNames, pickName, setCurrentLang,
  setLang as setLangCore, subscribeLang, syncDocument, templateIn, translateIn, type Lang, type Named, type Params, type TFunction, type TKey,
} from './core'

/** Langue courante, réactive : le composant se redessine quand elle change. */
function useCurrentLang(): Lang {
  return useSyncExternalStore(subscribeLang, getLang, getLang)
}

export interface LangApi {
  lang: Lang
  /** Choix de la personne : appliqué tout de suite, mémorisé dans le navigateur et signalé au persistor (compte). */
  setLang: (lang: Lang) => void
  /** Locale Intl de la langue (en-GB, fr-BE, it-IT). */
  locale: string
}

export function useLang(): LangApi {
  const lang = useCurrentLang()
  return useMemo(() => ({ lang, setLang: setLangCore, locale: LOCALES[lang] }), [lang])
}

/** `t(clé, paramètres?)` dans la langue courante. L'identité de `t` change avec la langue : à mettre dans les dépendances des useMemo. */
export function useT(): TFunction {
  const lang = useCurrentLang()
  return useCallback((key: TKey, params?: Params) => translateIn(lang, key, params), [lang])
}

/** `(élément) => nom` pour les éléments de l'API qui portent `name` et `names`. */
export function useName(): (item: Named) => string {
  const lang = useCurrentLang()
  return useCallback((item: Named) => pickName(item.name, item.names, lang), [lang])
}

/** Fonction à passer en `select` d'une requête TanStack : remplace les `name` de la réponse par leur traduction. */
export function useLocalizer(): <T>(data: T) => T {
  const lang = useCurrentLang()
  return useCallback(<T,>(data: T) => localizeNames(data, lang), [lang])
}

/**
 * Racine : maintient <html lang> et le titre de l'onglet, et suit un changement de langue fait dans un autre onglet.
 * Les hooks ci-dessus fonctionnent aussi sans elle (l'état est dans le module), mais l'application doit l'avoir.
 */
export function I18nProvider({ children }: { children: ReactNode }) {
  const lang = useCurrentLang()
  useEffect(() => { syncDocument() }, [lang])
  useEffect(() => {
    const onStorage = (e: StorageEvent) => {
      if (e.key !== STORAGE_KEY) return
      const l = langFromTag(e.newValue)
      if (l) setCurrentLang(l)
    }
    window.addEventListener('storage', onStorage)
    return () => window.removeEventListener('storage', onStorage)
  }, [])
  return <>{children}</>
}

/**
 * Texte traduit contenant des éléments : `<RichText k="alerts.rules.notifPointer" values={{ link: <a href="#/admin">…</a> }} />`.
 * Chaque `{nom}` du texte est remplacé par la valeur (texte, nombre ou élément React).
 */
export function RichText({ k, values }: { k: TKey; values: Record<string, ReactNode> }) {
  const lang = useCurrentLang()
  const plain: Params = {}
  for (const [name, v] of Object.entries(values)) if (typeof v === 'string' || typeof v === 'number') plain[name] = v
  const template = templateIn(lang, k, plain) ?? k
  const parts = template.split(/(\{\w+\})/g)
  return (
    <>
      {parts.map((part, i) => {
        const name = /^\{(\w+)\}$/.exec(part)?.[1]
        if (name === undefined || !(name in values)) return <Fragment key={i}>{part}</Fragment>
        const v = values[name]
        return <Fragment key={i}>{typeof v === 'string' || typeof v === 'number' ? interpolate(`{${name}}`, plain) : v}</Fragment>
      })}
    </>
  )
}

/** Sélecteur de langue discret (EN / FR / IT) : en-tête, et feuille de menu sur téléphone. */
export function LanguageSwitch() {
  const { lang, setLang } = useLang()
  const t = useT()
  return (
    <div className="seg lang-switch" role="group" aria-label={t('lang.switch')}>
      {LANGS.map((l) => (
        <button key={l} type="button" lang={l} className={l === lang ? 'is-on' : ''} aria-pressed={l === lang}
          title={LANG_NAMES[l]} aria-label={LANG_NAMES[l]} onClick={() => { if (l !== lang) setLang(l) }}>
          {l.toUpperCase()}
        </button>
      ))}
    </div>
  )
}
