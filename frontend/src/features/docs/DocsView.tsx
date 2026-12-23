import { ArrowLeft, ChevronRight, Plus, Search, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useAuth } from '../../auth/AuthContext'
import { canWriteDocs } from '../../auth/model'
import { Icon } from '../../components/Icon'
import { useLang, useT } from '../../i18n'
import { useRemembered } from '../../state/remember'
import { useRoute } from '../../state/route'
import { DocTree } from './DocTree'
import { useDocPages, useDocsConfig, useMoveDoc } from './hooks'
import { buildTree, docsHref, pickLang, pieces } from './model'
import { NewPageDialog } from './NewPageDialog'
import { PageView } from './PageView'

function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value)
  useEffect(() => { const h = window.setTimeout(() => setV(value), ms); return () => window.clearTimeout(h) }, [value, ms])
  return v
}

const go = (href: string) => { window.location.hash = href.slice(1) }

/** Documentation : l'arbre des pages (et la recherche) à gauche, la page à droite (sur téléphone : l'un ou l'autre). */
export function DocsView({ timezone }: { timezone: string }) {
  const t = useT()
  const { lang: ui } = useLang()
  const [route] = useRoute()
  const canWrite = canWriteDocs(useAuth().state)
  const config = useDocsConfig()
  const move = useMoveDoc()
  const [search, setSearch] = useRemembered('docs.search', '')
  const [creating, setCreating] = useState<{ parent: number | null } | null>(null)
  const q = useDebounced(search, 250)
  const all = useDocPages(ui, '')
  const found = useDocPages(ui, q)

  const pageParam = Number(route.params.get('page'))
  const pageId = Number.isInteger(pageParam) && pageParam > 0 ? pageParam : null
  const lang = pickLang(route.params.get('lang'), ui)
  const rows = all.data?.rows ?? []
  const searching = q.trim() !== ''
  const results = found.data?.rows ?? []
  const roots = buildTree(rows)

  return (
    <div className={`docs${pageId !== null ? ' has-page' : ''}`}>
      <aside className="docs-side" aria-label={t('docs.title')}>
        <div className="docs-side-card">
          <div className="docs-side-head">
            <h2>{t('docs.title')}</h2>
            {canWrite && <button type="button" className="btn btn-sm btn-solid" onClick={() => setCreating({ parent: null })}><Icon icon={Plus} size={14} />{t('docs.new')}</button>}
          </div>
          <div className="docs-search">
            <Icon icon={Search} size={16} />
            <input type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder={t('docs.search')} aria-label={t('docs.search')} maxLength={200} />
            {search && <button type="button" className="icon-btn" onClick={() => setSearch('')} aria-label={t('docs.search.clear')}><Icon icon={X} size={14} /></button>}
          </div>
          {(all.isError || found.isError) && <p className="form-error" role="alert">{((all.error ?? found.error) as Error).message}</p>}
          {searching ? (
            <>
              {results.length === 0 && !found.isPending && <p className="muted docs-empty">{t('docs.list.none', { q: q.trim() })}</p>}
              <ul className="docs-results">
                {results.map((r) => (
                  <li key={r.id}>
                    <a className={`docs-hit${r.id === pageId ? ' is-on' : ''}`} href={docsHref(r.id)}>
                      <span className="docs-hit-title">{r.title}{r.lang !== ui && <b>{r.lang.toUpperCase()}</b>}</span>
                      {r.snippet && <span className="docs-snippet">{pieces(r.snippet.text, r.snippet.marks).map((p, i) => (p.mark ? <mark key={i}>{p.text}</mark> : <span key={i}>{p.text}</span>))}</span>}
                    </a>
                  </li>
                ))}
              </ul>
            </>
          ) : (
            <>
              {rows.length === 0 && !all.isPending && <p className="muted docs-empty">{canWrite ? t('docs.list.emptyWrite') : t('docs.list.empty')}</p>}
              <DocTree rows={rows} activeId={pageId} ui={ui} canWrite={canWrite}
                onReorder={(id, parent, before) => move.mutateAsync({ id, parent_id: parent, before_id: before })} />
            </>
          )}
        </div>
      </aside>

      <section className="docs-content">
        {pageId !== null ? (
          <>
            <a className="docs-back" href={docsHref()}><Icon icon={ArrowLeft} size={15} />{t('docs.back')}</a>
            <PageView key={pageId} id={pageId} lang={lang} startEditing={route.params.get('edit') === '1'} canWrite={canWrite}
              autoAvailable={!!config.data?.auto_translation} timezone={timezone} rows={rows} onAddChild={(parent) => setCreating({ parent })} />
          </>
        ) : (
          <div className="doc-layout">
            <div className="doc-home">
              <h1>{t('docs.title')}</h1>
              {roots.length > 0 && <p className="muted">{t('docs.home.lead')}</p>}
              {roots.length > 0 && (
                <ul className="doc-home-grid">
                  {roots.map((n) => (
                    <li key={n.row.id}>
                      <a href={docsHref(n.row.id)}>
                        <b>{n.row.title}</b>
                        <span className="muted">{n.children.length > 0 ? t('docs.home.pages', { n: n.children.length }) : t('docs.home.page')}</span>
                        <Icon icon={ChevronRight} size={16} />
                      </a>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        )}
      </section>

      {creating && <NewPageDialog rows={rows} parentId={creating.parent} onClose={() => setCreating(null)} onCreated={(p) => { setCreating(null); go(docsHref(p.id, p.source_lang, true)) }} />}
    </div>
  )
}
