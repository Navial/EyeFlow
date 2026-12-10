import { Menu, Settings, X } from 'lucide-react'
import { useEffect, useState, type ReactNode } from 'react'
import { useGraph, useResources, useSite, useTree } from './api/queries'
import { AuthGate } from './auth/AuthGate'
import { useAuth } from './auth/AuthContext'
import { adminAccess, canEditPrices, canManageAccounts, canReadData, canSeeCosts } from './auth/model'
import { useRefills } from './features/refills/hooks'
import { pendingCount } from './features/refills/model'
import { UserMenu } from './auth/UserMenu'
import { Brand, BrandMark } from './components/Brand'
import { NoDataBanner } from './components/NoDataBanner'
import { Icon } from './components/Icon'
import { ResourceTreeSelect } from './components/ResourceTreeSelect'
import { ThemeButton } from './components/ThemeButton'
import { TimeBar } from './components/TimeBar'
import { ZoneTreeSelect } from './components/ZoneTreeSelect'
import { ErrorText } from './components/ErrorText'
import { AdminShell } from './features/admin/AdminShell'
import { AlertsBadge } from './features/alerts/AlertsBadge'
import { AlertsView } from './features/alerts/AlertsView'
import { AddMenu } from './features/edit/AddMenu'
import { useCanEdit } from './features/edit/useCanEdit'
import { EditProvider } from './features/edit/EditContext'
import { usePendingCount } from './features/admin/hooks'
import { FactoryView } from './features/factory/FactoryView'
import { FlowsView } from './features/flows/FlowsView'
import { LanguageSwitch, useT } from './i18n'
import { CostsView } from './features/costs/CostsView'
import { DocsView } from './features/docs/DocsView'
import { PricesView } from './features/prices/PricesView'
import { SettingsView } from './features/settings/SettingsView'
import { LayersView } from './features/layers/LayersView'
import { showNoDataBanner } from './lib/noData'
import { fmtHourStart } from './lib/time'
import { useFilters } from './state/filters'
import { ProjectScope, useProject } from './state/project'
import { ProjectSelect } from './features/projects/ProjectSelect'
import { useRoute } from './state/route'

function Message({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="fullmsg">
      <h2>{title}</h2>
      <p>{children}</p>
    </div>
  )
}

/** Engrenage de l'en-tête : paramètres de l'usine (#/settings). Une icône SEULE (pas un onglet de plus : l'en-tête est déjà serré à 1280 px). */
function SettingsLink({ current }: { current: boolean }) {
  const t = useT()
  const allowed = canReadData(useAuth().state)
  if (!allowed) return null
  return (
    <a className="icon-btn settings-link" href="#/settings" aria-label={t('settings.link')} title={t('settings.link')} aria-current={current ? 'page' : undefined}>
      <Icon icon={Settings} size={18} />
    </a>
  )
}

/**
 * Fin de l'en-tête. Connecté : engrenage des paramètres, thème, puis menu utilisateur (qui contient le sélecteur de langue). Sans compte (serveur sans
 * authentification) : sélecteur de langue, engrenage et thème, comme avant l'arrivée des comptes. `lead` : élément placé avant (état des données).
 * `settings` : montre l'engrenage (seulement quand les données de l'usine sont disponibles ; `current` = l'écran Paramètres est affiché).
 */
function AccountTools({ lead, settings }: { lead?: ReactNode; settings?: { current: boolean } }) {
  const { user } = useAuth()
  const gear = settings ? <SettingsLink current={settings.current} /> : null
  if (!user) return <div className="top-right">{lead}<LanguageSwitch />{gear}<ThemeButton /></div>
  return (
    <>
      <div className="top-right">{lead}{gear}<ThemeButton /></div>
      <UserMenu />
    </>
  )
}

/** Pastille du nombre de demandes d'inscription en attente. */
function PendingBadge({ n }: { n: number | undefined }) {
  const t = useT()
  if (!n) return null
  return <span className="count-badge" aria-label={t('admin.pending.count', { n })}>{n}</span>
}

/** Pastille de l'onglet « Prix » : pleins et livraisons à chiffrer, seulement pour qui peut les chiffrer. */
function PricesBadge() {
  const allowed = canEditPrices(useAuth().state)
  const t = useT()
  const rows = useRefills(allowed).data?.rows
  const n = allowed && rows ? pendingCount(rows) : 0
  return n > 0 ? <span className="count-badge" aria-label={t('refill.list.pending', { n })}>{n}</span> : null
}

function Workspace() {
  const t = useT()
  const [route, navigate] = useRoute()
  const { project } = useProject()
  const siteQ = useSite()
  const treeQ = useTree()
  const resQ = useResources()
  const filtersApi = useFilters()
  const graphQ = useGraph(filtersApi.at, filtersApi.span)
  const { showLosses, setShowLosses, hiddenEntities, hiddenResources } = useFilters()
  // Administration : onglet visible dès qu'un des droits `users.manage`, `audit.read` ou `data.correct` est présent ; pastille = demandes en attente (`users.manage`).
  const authState = useAuth().state
  const canAdmin = adminAccess(authState) === 'allowed'
  const pending = usePendingCount(canManageAccounts(authState))
  // Ajout / modification de zones, ressources et machines : permission `config.edit` et API qui connaît le fichier d'usine.
  const canEdit = useCanEdit()
  // Euros, tarifs, écrans Facture et Prix : permission `finance.read` (l'ouvrier ne les voit pas ; le serveur les lui refuse de toute façon).
  const costsAllowed = canSeeCosts(useAuth().state)
  // Téléphone : le menu (écrans, filtres, heure) est rangé par défaut derrière une barre très fine. Sur grand écran il reste affiché.
  const [menuOpen, setMenuOpen] = useState(false)
  useEffect(() => setMenuOpen(false), [route.name])
  useEffect(() => {
    if (!menuOpen) return
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setMenuOpen(false) }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [menuOpen])

  const site = siteQ.data
  const tree = treeQ.data
  // L'administration des comptes ne dépend pas des données de l'usine : elle reste accessible même si l'API de données est en panne ou vide.
  const adminRoute = route.name === 'admin'
  // Les paramètres de l'usine non plus : un projet vide (ou sans mesure) doit pouvoir être renommé, réglé et supprimé ; l'écran gère lui-même ses erreurs.
  const selfContained = adminRoute || route.name === 'settings'

  if (!selfContained && (siteQ.isError || treeQ.isError)) {
    const err = (siteQ.error ?? treeQ.error) as Error
    return (
      <div className="app">
        <header className="topbar"><Brand name={t('app.title')} /><AccountTools /></header>
        <Message title={t('app.error.title')}>
          <ErrorText error={err} /> <br />
          {t('app.error.hint')}
          <div><button type="button" className="btn" onClick={() => { void siteQ.refetch(); void treeQ.refetch() }}>{t('auth.retry')}</button></div>
        </Message>
      </div>
    )
  }
  if (!selfContained && (!site || !tree)) {
    return (
      <div className="app">
        <header className="topbar"><Brand name={t('app.title')} /><AccountTools /></header>
        <Message title={t('app.loading.title')}>{t('app.loading.text')}</Message>
      </div>
    )
  }
  const last = site?.measurements?.last ? Date.parse(site.measurements.last) : null

  const filtered = hiddenEntities.size > 0 || !showLosses || (route.name === 'usine' && hiddenResources.size > 0)
  const screenTitle = route.name === 'usine' ? t('nav.factory') : route.name === 'consommations' ? t('nav.layers') : route.name === 'flux' ? t('nav.flows') : route.name === 'alerts' ? t('nav.alerts') : route.name === 'facture' ? t('nav.costs') : route.name === 'prix' ? t('nav.prices') : route.name === 'docs' ? t('nav.docs') : route.name === 'settings' ? t('settings.title') : t('nav.admin')
  // Les filtres de zones et de ressources ne portent pas sur les écrans Administration, Facture et Prix : pas de barre d'outils.
  const noToolbar = selfContained || route.name === 'facture' || route.name === 'prix' || route.name === 'docs' || route.name === 'flux' || route.name === 'alerts'
  // Fuseau pour les dates de l'administration : celui de l'usine (réglable dans les Paramètres, relu après chaque changement), à défaut UTC. Jamais celui du navigateur.
  const timezone = site?.timezone ?? 'UTC'

  return (
    <div className={`app${noToolbar ? ' no-toolbar' : ''}`}>
      <div className="mbar">
        <button className="mbar-toggle" onClick={() => setMenuOpen((o) => !o)} aria-expanded={menuOpen} aria-controls="app-chrome"
          aria-label={menuOpen ? t('app.menu.close') : t('app.menu.open')}>
          <Icon icon={menuOpen ? X : Menu} size={20} />
          {filtered && !menuOpen && !noToolbar && <span className="mbar-dot" role="img" aria-label={t('app.filtersActive')} />}
        </button>
        <BrandMark size={22} />
        <span className="mbar-title">{screenTitle}</span>
        {adminRoute && <PendingBadge n={pending} />}
        {!adminRoute && <AlertsBadge />}
      </div>

      <div id="app-chrome" className={`chrome${menuOpen ? ' is-open' : ''}`}>
        <header className="topbar">
          <Brand name={site?.name ?? t('app.title')} />
          <nav className="tabs" aria-label={t('nav.screens')}>
            <a href="#/usine" aria-current={route.name === 'usine' ? 'page' : undefined}>{t('nav.factory')}</a>
            <a href="#/consommations" aria-current={route.name === 'consommations' ? 'page' : undefined}>{t('nav.layers')}</a>
            <a href="#/flux" aria-current={route.name === 'flux' ? 'page' : undefined}>{t('nav.flows')}</a>
            <a href="#/alerts" aria-current={route.name === 'alerts' ? 'page' : undefined}>{t('nav.alerts')}<AlertsBadge /></a>
            {costsAllowed && <a href="#/facture" aria-current={route.name === 'facture' ? 'page' : undefined}>{t('nav.costs')}</a>}
            {costsAllowed && <a href="#/prix" aria-current={route.name === 'prix' ? 'page' : undefined}>{t('nav.prices')}<PricesBadge /></a>}
            <a href="#/docs" aria-current={route.name === 'docs' ? 'page' : undefined}>{t('nav.docs')}</a>
            {canAdmin && (
              <a href="#/admin" aria-current={adminRoute ? 'page' : undefined}>{t('nav.admin')}<PendingBadge n={pending} /></a>
            )}
          </nav>
          <AccountTools settings={{ current: route.name === 'settings' }} lead={<>
            {last !== null && site ? <span className="data-status" title={t('app.dataUntilHint')}>{t('app.dataUntil', { when: fmtHourStart(last, site.timezone) })}</span> : null}
            {last !== null && site?.measurements?.simulated ? <span className="sim-pill" title={t('app.simulatedHint')}>{t('app.simulated')}</span> : null}
            {canEdit && !adminRoute && <AddMenu />}
          </>} />
        </header>

        {!noToolbar && site && tree && (
          <div className="toolbar">
            <div className="toolbar-body">
              <div className="toolbar-row">
                <ProjectSelect />
                <ZoneTreeSelect tree={tree} />
                {route.name === 'usine' && resQ.data && <ResourceTreeSelect resources={resQ.data} />}
                {route.name !== 'usine' && <label className="check"><input type="checkbox" checked={showLosses} onChange={(e) => setShowLosses(e.target.checked)} />{t('filter.losses')}</label>}
                {route.name === 'usine' && <TimeBar site={site} />}
              </div>
            </div>
          </div>
        )}
      </div>
      {menuOpen && <div className="chrome-backdrop" onClick={() => setMenuOpen(false)} aria-hidden="true" />}

      <main className="main">
        {showNoDataBanner(site, route.name) && !(site && site.counts.entities === 0 && project !== null) && <NoDataBanner />}
        {adminRoute ? (
          <AdminShell params={route.params} timezone={timezone} />
        ) : route.name === 'settings' ? (
          <SettingsView params={route.params} />
        ) : site && tree && site.counts.entities === 0 && project !== null ? (
          <Message title={t('project.empty.title')}>{t('project.empty.text')}</Message>
        ) : site && tree ? (
          route.name === 'usine'
            ? <FactoryView site={site} onOpenLayers={(target) => navigate('consommations', target)} />
            : route.name === 'docs'
            ? <DocsView timezone={timezone} />
            : route.name === 'flux'
            ? <FlowsView params={route.params} navigate={navigate} />
            : route.name === 'alerts'
            ? <AlertsView params={route.params} timezone={timezone} />
            : route.name === 'prix'
            ? (costsAllowed
              ? <PricesView site={site} />
              : <Message title={t('costs.denied.title')}>{t('costs.denied.text')}</Message>)
            : route.name === 'facture'
            ? (costsAllowed
              ? <CostsView site={site} />
              : <Message title={t('costs.denied.title')}>{t('costs.denied.text')}</Message>)
            : <LayersView site={site} tree={tree} initialResource={route.params.get('resource') ?? undefined} initialEntity={route.params.get('entity') ?? undefined} />
        ) : null}
        {graphQ.isFetching && route.name === 'usine' && <span className="busy" aria-hidden="true" />}
      </main>
    </div>
  )
}

/** L'application n'est montée (et ne lance ses requêtes) qu'une fois l'accès autorisé : session valide, ou serveur sans authentification. */
export default function App() {
  return (
    <AuthGate>
      <ProjectScope>
        <EditProvider>
          <Workspace />
        </EditProvider>
      </ProjectScope>
    </AuthGate>
  )
}
