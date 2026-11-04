import type { ReactNode } from 'react'
import { Brand } from '../components/Brand'
import { ErrorText } from '../components/ErrorText'
import { ThemeButton } from '../components/ThemeButton'
import { LanguageSwitch, RichText, useT } from '../i18n'
import { AccountScreens, ForcedPasswordScreen } from './AccountScreens'
import { useAuth } from './AuthContext'

/**
 * Barrière d'authentification : `children` (l'application et ses requêtes de données) n'est monté que si l'accès est autorisé
 * (session valide, ou serveur sans authentification). Sinon : chargement, API injoignable, connexion / inscription, changement forcé.
 */
export function AuthGate({ children }: { children: ReactNode }) {
  const t = useT()
  const auth = useAuth()
  const { state } = auth
  if (state.kind === 'ready' || state.kind === 'off') return <>{children}</>
  if (state.kind === 'anonymous') return <AccountScreens />
  if (state.kind === 'must_change') return <ForcedPasswordScreen />
  return (
    <div className="app">
      <header className="topbar"><Brand name={t('app.title')} /><div className="top-right"><LanguageSwitch /><ThemeButton /></div></header>
      <div className="fullmsg">
        {state.kind === 'loading' ? (
          <>
            <h2>{t('app.loading.title')}</h2>
            <p>{t('app.loading.text')}</p>
          </>
        ) : (
          <>
            <h2>{t('app.error.title')}</h2>
            <p>
              <ErrorText error={state.error} /> <br />
              <RichText k="app.error.hint" values={{ command: <code>flowmon serve</code> }} />
            </p>
            <div><button type="button" className="btn" onClick={auth.retry}>{t('auth.retry')}</button></div>
          </>
        )}
      </div>
    </div>
  )
}
