/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Adresse de l'API si elle n'est pas servie sur la même origine (ex. https://api.exemple.be). */
  readonly VITE_API_URL?: string
}
