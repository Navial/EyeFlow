import '@fontsource/ibm-plex-sans/400.css'
import '@fontsource/ibm-plex-sans/500.css'
import '@fontsource/ibm-plex-sans/600.css'
import '@fontsource/ibm-plex-sans-condensed/500.css'
import '@fontsource/ibm-plex-sans-condensed/600.css'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { ApiError, getCurrentProject } from './api/client'
import App from './App'
import { AuthProvider } from './auth/AuthContext'
import { I18nProvider } from './i18n'
import { ThemeProvider } from './state/theme'
import './styles.css'
import './auth.css'
import './features/refills/refills.css'
import './features/prices/prices.css'
import './features/docs/docs.css'
import './features/alerts/alerts.css'
import './features/settings/settings.css'
import './features/admin/admin.css'

// Une erreur 4xx (401 session perdue, 403 refus, 404...) ne change pas en réessayant : on ne la répète pas. Réseau et 5xx : un essai de plus.
const client = new QueryClient({
  defaultOptions: {
    queries: {
      retry: (failures, error) => failures < 1 && !(error instanceof ApiError && error.status >= 400 && error.status < 500),
      refetchOnWindowFocus: false,
      // Une usine (projet) a ses propres données : la clé de cache en tient compte sans que chaque requête ait à le dire.
      // Seules la liste des projets et l'administration des comptes sont communes à tous les projets.
      queryKeyHashFn: (key) => JSON.stringify(key[0] === 'projects' || key[0] === 'admin' ? key : [getCurrentProject(), key]),
    },
  },
})

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <I18nProvider>
      <QueryClientProvider client={client}>
        <ThemeProvider>
          <AuthProvider>
            <App />
          </AuthProvider>
        </ThemeProvider>
      </QueryClientProvider>
    </I18nProvider>
  </StrictMode>,
)
