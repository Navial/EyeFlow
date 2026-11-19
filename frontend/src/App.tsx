import { Menu, X } from 'lucide-react'
import { useEffect, useState, type ReactNode } from 'react'
import { useGraph, useResources, useSite, useTree } from './api/queries'
import { AuthGate } from './auth/AuthGate'
import { useAuth, useCan } from './auth/AuthContext'
import { canSeeCosts } from './auth/model'
import { UserMenu } from './auth/UserMenu'
import { Brand, BrandMark } from './components/Brand'
import { Icon } from './components/Icon'
import { ResourceTreeSelect } from './components/ResourceTreeSelect'
import { ThemeButton } from './components/ThemeButton'
import { TimeBar } from './components/TimeBar'
import { ZoneTreeSelect } from './components/ZoneTreeSelect'
import { ErrorText } from './components/ErrorText'
import { AdminView } from './features/admin/AdminView'
import { AddMenu } from './features/edit/AddMenu'
import { useCanEdit } from './features/edit/useCanEdit'
import { EditProvider } from './features/edit/EditContext'
import { usePendingCount } from './features/admin/hooks'
import { FactoryView } from './features/factory/FactoryView'
import { FlowsView } from './features/flows/FlowsView'
import { RefillPrompt } from './features/refills/RefillPrompt'
import { LanguageSwitch, RichText, useT } from './i18n'
import { CostsView } from './features/costs/CostsView'
import { DocsView } from './features/docs/DocsView'
import { PricesView } from './features/prices/PricesView'
import { LayersView } from './features/layers/LayersView'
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

/**
 * Fin de l'en-tête. Connecté : thème, puis menu utilisateur (qui contient le sélecteur de langue). Sans compte (serveur sans
 * authentification) : sélecteur de langue et thème, comme avant l'arrivée des comptes. `lead` : élément placé avant (état des données).
 */
function AccountTools({ lead }: { lead?: ReactNode }) {
  const { user } = useAuth()
  if (!user) return <div className="top-right">{lead}<LanguageSwitch /><ThemeButton /></div>
  return (
    <>
      <div className="top-right">{lead}<ThemeButton /></div>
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

function Workspace() {
  const t = useT()
  const [route, navigate] = useRoute()
  const { project } = useProject()
  const siteQ = useSite()
  const treeQ = useTree()
  const resQ = useResources()
  const filtersApi = useFilters()
  const graphQ = useGraph(filtersApi.at, filtersApi.span)
  const { showLosses, setShowLosses, animate, setAnimate, hiddenEntities, hiddenResources } = useFilters()
  // Administration des comptes : onglet visible seulement avec la permission `users.manage`, pastille = demandes en attente.
  const canAdmin = useCan('users.manage')
  const pending = usePendingCount(canAdmin)
  // Ajout / modification de zones, ressources et machines : permission `config.edit` et API qui connaît le fichier d'usine.
  const canEdit = useCanEdit()
  // Euros, tarifs et écran Coûts : permission `finance.read` (l'ouvrier ne les voit pas ; le serveur les lui refuse de toute façon).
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

  if (!adminRoute && (siteQ.isError || treeQ.isError)) {
    const err = (siteQ.error ?? treeQ.error) as Error
    return (
      <div className="app">
        <header className="topbar"><Brand name={t('app.title')} /><AccountTools /></header>
        <Message title={t('app.error.title')}>
          <ErrorText error={err} /> <br />
          <RichText k="app.error.hint" values={{ command: <code>flowmon serve</code> }} />
        </Message>
      </div>
    )
  }
  if (!adminRoute && (!site || !tree)) {
    return (
      <div className="app">
        <header className="topbar"><Brand name={t('app.title')} /><AccountTools /></header>
        <Message title={t('app.loading.title')}>{t('app.loading.text')}</Message>
      </div>
    )
  }
  // Projet par défaut sans aucune mesure : base à remplir (données fictives). Un autre projet vide est normal : on l'affiche et on le remplit à la main.
  if (!adminRoute && project === null && site && (!site.measurements || site.measurements.rows === 0)) {
    return (
      <div className="app">
        <header className="topbar"><Brand name={site.name} /><AccountTools /></header>
        <Message title={t('app.empty.title')}>
          <RichText k="app.empty.hint" values={{
            command: <code>flowmon simulate --config config\usine_demo.yaml --sim-config config\usine_demo.simulation.yaml --days 60</code>,
          }} />
        </Message>
      </div>
    )
  }

  const last = site?.measurements?.last ? Date.parse(site.measurements.last) : null

  const filtered = hiddenEntities.size > 0 || !showLosses || (route.name === 'usine' && hiddenResources.size > 0)
  const screenTitle = route.name === 'usine' ? t('nav.factory') : route.name === 'couches' ? t('nav.layers') : route.name === 'flux' ? t('nav.flows') : route.name === 'couts' ? t('nav.costs') : route.name === 'prix' ? t('nav.prices') : route.name === 'docs' ? t('nav.docs') : t('nav.admin')
  // Les filtres de zones et de ressources ne portent pas sur les écrans Administration et Coûts : pas de barre d'outils.
  const noToolbar = adminRoute || route.name === 'couts' || route.name === 'prix' || route.name === 'docs' || route.name === 'flux'
  // Fuseau pour les dates de l'administration : celui de l'usine, ou à défaut celui du navigateur.
  const timezone = site?.timezone ?? Intl.DateTimeFormat().resolvedOptions().timeZone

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
      </div>

      <div id="app-chrome" className={`chrome${menuOpen ? ' is-open' : ''}`}>
        <header className="topbar">
          <Brand name={site?.name ?? t('app.title')} />
          <nav className="tabs" aria-label={t('nav.screens')}>
            <a href="#/usine" aria-current={route.name === 'usine' ? 'page' : undefined}>{t('nav.factory')}</a>
            <a href="#/couches" aria-current={route.name === 'couches' ? 'page' : undefined}>{t('nav.layers')}</a>
            <a href="#/flux" aria-current={route.name === 'flux' ? 'page' : undefined}>{t('nav.flows')}</a>
            {costsAllowed && <a href="#/couts" aria-current={route.name === 'couts' ? 'page' : undefined}>{t('nav.costs')}</a>}
            {costsAllowed && <a href="#/prix" aria-current={route.name === 'prix' ? 'page' : undefined}>{t('nav.prices')}</a>}
            <a href="#/docs" aria-current={route.name === 'docs' ? 'page' : undefined}>{t('nav.docs')}</a>
            {canAdmin && (
              <a href="#/admin" aria-current={adminRoute ? 'page' : undefined}>{t('nav.admin')}<PendingBadge n={pending} /></a>
            )}
          </nav>
          <AccountTools lead={<>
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
                <label className="check"><input type="checkbox" checked={showLosses} onChange={(e) => setShowLosses(e.target.checked)} />{t('filter.losses')}</label>
                {route.name === 'usine' && (
                  <>
                    <label className="check"><input type="checkbox" checked={animate} onChange={(e) => setAnimate(e.target.checked)} />{t('filter.animation')}</label>
                    <TimeBar site={site} />
                  </>
                )}
              </div>
            </div>
          </div>
        )}
      </div>
      {menuOpen && <div className="chrome-backdrop" onClick={() => setMenuOpen(false)} aria-hidden="true" />}

      <main className="main">
        {adminRoute ? (
          <AdminView timezone={timezone} />
        ) : site && tree && site.counts.entities === 0 && project !== null ? (
          <Message title={t('project.empty.title')}>{t('project.empty.text')}</Message>
        ) : site && tree ? (
          route.name === 'usine'
            ? <FactoryView site={site} onOpenLayers={(target) => navigate('couches', target)} />
            : route.name === 'docs'
            ? <DocsView timezone={timezone} />
            : route.name === 'flux'
            ? <FlowsView params={route.params} navigate={navigate} />
            : route.name === 'prix'
            ? (costsAllowed
              ? <PricesView site={site} />
              : <Message title={t('costs.denied.title')}>{t('costs.denied.text')}</Message>)
            : route.name === 'couts'
            ? (costsAllowed
              ? <CostsView site={site} />
              : <Message title={t('costs.denied.title')}>{t('costs.denied.text')}</Message>)
            : <LayersView site={site} tree={tree} initialResource={route.params.get('resource') ?? undefined} initialEntity={route.params.get('entity') ?? undefined} />
        ) : null}
        {graphQ.isFetching && route.name === 'usine' && <span className="busy" aria-hidden="true" />}
        {route.name === 'usine' && <RefillPrompt timezone={timezone} />}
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
