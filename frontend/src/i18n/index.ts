/**
 * API PUBLIQUE de la traduction (stable : les écrans des autres flux s'appuient dessus).
 *
 *   const t = useT();  t('io.input');  t('node.members', { n: 3 })     // interpolation {nom}, pluriel via { n }
 *   translate('io.output')                                              // hors React, langue courante
 *   const { lang, setLang, locale } = useLang()                         // langue courante, changement voulu, locale Intl
 *   localName(item) / useName()(item)                                   // nom d'un élément de l'API : item.names?.[lang] ?? item.name
 *   <LanguageSwitch />                                                  // sélecteur EN / FR / IT
 *   registerLanguagePersistor((lang) => ...)                            // le flux E y branche l'écriture sur le compte
 *   applyAccountLanguage(account.language)                              // à la connexion : la langue du compte prime, sans appeler le persistor
 *
 * Ajouter une clé : la déclarer dans en.ts, puis fr.ts et it.ts (TypeScript refuse un dictionnaire incomplet). Ajouter une langue : voir NOTES_C.md.
 */
export {
  DEFAULT_LANG, LANGS, LANG_NAMES, LOCALES, STORAGE_KEY, applyAccountLanguage, getLang, getLocale, hasKey, isLang, langFromTag,
  localName, localizeNames, registerLanguagePersistor, resolveInitialLang, setCurrentLang, translate, translateIn, translateOptional,
  type InitialLangInput, type Lang, type NameMap, type Named, type Params, type TFunction, type TKey,
} from './core'
export { I18nProvider, LanguageSwitch, RichText, useLang, useLocalizer, useName, useT } from './react'
