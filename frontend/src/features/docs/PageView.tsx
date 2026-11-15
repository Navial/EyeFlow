import { AlertTriangle, ChevronRight, FolderInput, Languages, Pencil, Plus, Sparkles, Wrench } from 'lucide-react'
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { ApiError } from '../../api/client'
import type { DocLang, DocRow } from '../../api/types'
import { Icon } from '../../components/Icon'
import { LANG_NAMES } from '../../i18n/core'
import { useT, type TKey } from '../../i18n'
import { fmtInstant } from '../admin/model'
import { useAutoTranslate, useDeleteDoc, useDeleteDocVersion, useDocPage, useSaveDocVersion, uploadDocImage } from './hooks'
import { docsHref, equipmentHref, headingsOf, langTabs } from './model'
import { MovePageDialog } from './MovePageDialog'
import { RichEditor } from './RichEditor'
import { Toc } from './Toc'

const ERROR_KEYS: Record<string, TKey> = {
  wiki_conflict: 'docs.error.conflict',
  translation_unavailable: 'docs.error.unavailable',
  translation_failed: 'docs.error.failed',
  wiki_invalid: 'docs.error.invalid',
  wiki_unknown_page: 'docs.error.notFound',
}

const go = (href: string) => { window.location.hash = href.slice(1) }

/** Un bouton qui demande confirmation à l'endroit même (pas de fenêtre du navigateur) avant d'agir. */
function InlineConfirm({ label, ask, yes, no, onConfirm, icon }: { label: string; ask: string; yes: string; no: string; onConfirm: () => void; icon?: ReactNode }) {
  const [open, setOpen] = useState(false)
  if (!open) return <button type="button" className="btn btn-sm" onClick={() => setOpen(true)}>{icon}{label}</button>
  return (
    <span className="inline-confirm" role="group" aria-label={ask}>
      <span>{ask}</span>
      <button type="button" className="btn btn-sm btn-danger" onClick={() => { setOpen(false); onConfirm() }}>{yes}</button>
      <button type="button" className="btn btn-sm" onClick={() => setOpen(false)}>{no}</button>
    </span>
  )
}

/** Une page de la documentation : fil d'Ariane, titre, langues, texte et sommaire ; en écriture, barre d'enregistrement et éditeur. */
export function PageView({ id, lang, startEditing, canWrite, autoAvailable, timezone, rows, onAddChild }: {
  id: number
  lang: DocLang
  startEditing: boolean
  canWrite: boolean
  autoAvailable: boolean
  timezone: string
  /** Liste des pages (pour « Déplacer »). */
  rows: readonly DocRow[]
  onAddChild: (parentId: number) => void
}) {
  const t = useT()
  const q = useDocPage(id, lang)
  const save = useSaveDocVersion(id)
  const auto = useAutoTranslate(id)
  const delVersion = useDeleteDocVersion(id)
  const delPage = useDeleteDoc()
  const [editing, setEditing] = useState(startEditing && canWrite)
  const [draft, setDraft] = useState<{ title: string; body: string } | null>(null)
  const [discarding, setDiscarding] = useState(false)
  const [askOverwrite, setAskOverwrite] = useState(false)
  const [moving, setMoving] = useState(false)
  const [zoom, setZoom] = useState<{ src: string; alt: string } | null>(null)
  const [imageError, setImageError] = useState(false)
  const body = useRef<HTMLDivElement>(null)
  const page = q.data
  const tabs = useMemo(() => (page ? langTabs(page) : []), [page])
  const headings = useMemo(() => (page ? headingsOf(page.shown.body) : []), [page])

  useEffect(() => {
    if (!zoom) return
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setZoom(null) }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [zoom])

  if (q.isError) {
    const e = q.error
    return <div className="doc-layout"><article className="doc"><p className="form-error" role="alert">{e instanceof ApiError && e.code === 'wiki_unknown_page' ? t('docs.error.notFound') : e instanceof Error ? e.message : String(e)}</p></article></div>
  }
  if (!page) return <div className="doc-layout"><article className="doc"><p className="muted">{t('docs.loading')}</p></article></div>

  const shown = page.shown
  const fallback = shown.fallback
  const source = page.source_lang
  const name = (l: DocLang) => LANG_NAMES[l]
  const hasVersion = !fallback
  const isSource = lang === source

  const startEdit = () => { setDraft({ title: shown.title, body: shown.body }); setDiscarding(false); setImageError(false); setEditing(true) }
  const leave = () => { setEditing(false); setDraft(null); setDiscarding(false); setImageError(false); save.reset() }
  // Ouverture directe en écriture (page neuve) : le brouillon part de la version affichée.
  const current = editing ? (draft ?? { title: shown.title, body: shown.body }) : null
  const dirty = !!draft && (draft.title !== shown.title || draft.body !== shown.body)
  const onSave = () => {
    if (!current || !current.title.trim()) return
    save.mutate({ lang, title: current.title.trim(), body: current.body, baseRev: hasVersion ? shown.rev : undefined }, { onSuccess: () => { leave(); go(docsHref(id, lang)) } })
  }
  const markReviewed = () => save.mutate({ lang, title: shown.title, body: shown.body, baseRev: shown.rev })
  const translate = (overwrite: boolean) => {
    setAskOverwrite(false)
    auto.mutate({ lang, overwrite }, { onError: (e) => { if (e instanceof ApiError && e.code === 'wiki_overwrite') setAskOverwrite(true) } })
  }
  const error = (save.error ?? (askOverwrite ? null : auto.error) ?? delVersion.error ?? delPage.error) as unknown
  const errorText = error instanceof ApiError ? (ERROR_KEYS[error.code] ? t(ERROR_KEYS[error.code]) : error.message) : error instanceof Error ? error.message : null

  const meta = shown.updated_by
    ? t('docs.meta.by', { when: fmtInstant(shown.updated_at, timezone), name: shown.updated_by })
    : t('docs.meta', { when: fmtInstant(shown.updated_at, timezone) })
  const busy = save.isPending || auto.isPending
  const crumbs = (
    <nav className="doc-crumbs" aria-label={t('docs.crumbs')}>
      <a href={docsHref()}>{t('docs.title')}</a>
      {page.breadcrumb.map((c) => <span key={c.id}><Icon icon={ChevronRight} size={13} /><a href={docsHref(c.id)}>{c.title}</a></span>)}
    </nav>
  )

  const banners = (
    <>
      {!editing && fallback && (
        <div className="doc-banner" role="status">
          <span>{t('docs.banner.fallback', { lang: name(lang), source: name(source) })}</span>
          {canWrite && (
            <span className="doc-banner-actions">
              <button type="button" className="btn btn-sm btn-solid" onClick={startEdit} title={t('docs.action.writeHint', { source: name(source) })}><Icon icon={Pencil} size={14} />{t('docs.action.write', { lang: name(lang) })}</button>
              {autoAvailable && <button type="button" className="btn btn-sm" onClick={() => translate(false)} disabled={busy}><Icon icon={Sparkles} size={14} />{t('docs.action.auto')}</button>}
            </span>
          )}
        </div>
      )}
      {!editing && !fallback && shown.origin === 'auto' && (
        <div className="doc-banner is-auto" role="status">
          <span><Icon icon={Languages} size={15} /> {t('docs.banner.auto')}</span>
          {canWrite && <button type="button" className="btn btn-sm" onClick={markReviewed} disabled={busy}>{t('docs.action.reviewed')}</button>}
        </div>
      )}
      {!editing && !fallback && shown.stale && (
        <div className="doc-banner is-stale" role="status">
          <span>{t('docs.banner.stale', { source: name(source) })}</span>
          {canWrite && autoAvailable && <button type="button" className="btn btn-sm" onClick={() => translate(false)} disabled={busy}><Icon icon={Sparkles} size={14} />{t('docs.action.autoAgain')}</button>}
        </div>
      )}
      {askOverwrite && (
        <div className="doc-banner is-stale" role="alertdialog">
          <span>{t('docs.error.overwrite', { lang: name(lang) })}</span>
          <span className="doc-banner-actions">
            <button type="button" className="btn btn-sm btn-danger" onClick={() => translate(true)}>{t('docs.overwrite.yes')}</button>
            <button type="button" className="btn btn-sm" onClick={() => setAskOverwrite(false)}>{t('docs.overwrite.no')}</button>
          </span>
        </div>
      )}
      {(errorText || imageError) && (
        <div className="doc-banner is-error" role="alert">
          <span>{errorText ?? t('docs.error.image')}{error instanceof ApiError && error.detail && error.code !== 'wiki_conflict' && <small className="err-detail">{error.detail}</small>}</span>
          {error instanceof ApiError && error.code === 'wiki_conflict' && <button type="button" className="btn btn-sm" onClick={() => { leave(); void q.refetch() }}>{t('docs.action.reload')}</button>}
        </div>
      )}
    </>
  )

  if (editing && current) {
    return (
      <div className="doc-layout is-editing">
        <article className="doc">
          <div className="doc-editbar">
            <span className="doc-editing"><Icon icon={Pencil} size={15} />{t('docs.editing', { lang: name(lang) })}</span>
            <span className="doc-editbar-actions">
              {discarding ? (
                <span className="inline-confirm"><span>{t('docs.discard.ask')}</span>
                  <button type="button" className="btn btn-sm btn-danger" onClick={leave}>{t('docs.discard.yes')}</button>
                  <button type="button" className="btn btn-sm" onClick={() => setDiscarding(false)}>{t('docs.discard.no')}</button>
                </span>
              ) : (
                <button type="button" className="btn" onClick={() => (dirty ? setDiscarding(true) : leave())}>{t('docs.cancel')}</button>
              )}
              <button type="button" className="btn btn-solid" onClick={onSave} disabled={save.isPending || !current.title.trim()}>{save.isPending ? t('docs.saving') : t('docs.save')}</button>
            </span>
          </div>
          {banners}
          <label className="doc-title-field">
            <span>{t('docs.field.title')}</span>
            <input value={current.title} maxLength={200} onChange={(e) => setDraft({ ...current, title: e.target.value })} />
          </label>
          <RichEditor key={`${id}-${lang}-${shown.rev}-edit`} value={current.body} editable placeholder={t('docs.body.placeholder')}
            onChange={(text) => setDraft({ ...(draft ?? current), body: text })}
            onUploadImage={async (file) => { setImageError(false); return (await uploadDocImage(file)).url }} onImageError={() => setImageError(true)} />
        </article>
      </div>
    )
  }

  return (
    <div className="doc-layout">
      <article className="doc">
        {crumbs}
        <header className="doc-head">
          <h1>{shown.title}</h1>
          <div className="doc-actions">
            <nav className="doc-langs" role="tablist" aria-label={t('docs.tabs')}>
              {tabs.map((tab) => {
                const label = [name(tab.lang), tab.source ? t('docs.lang.source') : null, tab.origin === 'auto' ? t('docs.lang.auto') : null, tab.stale ? t('docs.lang.stale') : null].filter(Boolean).join(' · ')
                return (
                  <a key={tab.lang} role="tab" aria-selected={tab.lang === lang} className={`${tab.lang === lang ? 'is-on' : ''}${tab.exists ? '' : ' is-missing'}`}
                    href={docsHref(id, tab.lang)} title={tab.exists ? label : t('docs.lang.missing', { lang: name(tab.lang) })}>
                    {tab.lang.toUpperCase()}
                    {tab.stale ? <Icon icon={AlertTriangle} size={12} /> : tab.origin === 'auto' ? <Icon icon={Sparkles} size={12} /> : !tab.exists ? <Icon icon={Plus} size={12} /> : null}
                  </a>
                )
              })}
            </nav>
            {page.entity_code && <a className="btn btn-sm" href={equipmentHref(page.entity_code)}><Icon icon={Wrench} size={14} />{t('docs.equip.show')}</a>}
            {canWrite && (
              <>
                <button type="button" className="btn btn-sm" onClick={() => onAddChild(id)} title={t('docs.page.add')}><Icon icon={Plus} size={14} />{t('docs.page.add')}</button>
                <button type="button" className="btn btn-sm" onClick={() => setMoving(true)}><Icon icon={FolderInput} size={14} />{t('docs.page.move')}</button>
                {hasVersion && <button type="button" className="btn btn-sm btn-solid" onClick={startEdit}><Icon icon={Pencil} size={14} />{t('docs.edit')}</button>}
              </>
            )}
          </div>
        </header>
        <p className="doc-meta">{t('docs.meta.source', { lang: name(source) })} · {meta}</p>
        {banners}
        {shown.body.trim()
          ? (
            <div className="doc-body" ref={body} onClick={(e) => { const el = e.target as HTMLElement; if (el instanceof HTMLImageElement) setZoom({ src: el.currentSrc || el.src, alt: el.alt }) }}>
              <RichEditor key={`${id}-${lang}-${shown.rev}-read`} value={shown.body} editable={false} />
            </div>
          )
          : <p className="muted">{t('docs.empty.body')}</p>}
        {page.children.length > 0 && (
          <section className="doc-kids" aria-label={t('docs.children')}>
            <h2>{t('docs.children')}</h2>
            <ul>{page.children.map((c) => <li key={c.id}><a href={docsHref(c.id)}>{c.title}<Icon icon={ChevronRight} size={15} /></a></li>)}</ul>
          </section>
        )}
        {canWrite && hasVersion && (
          <footer className="doc-foot">
            {!isSource && <InlineConfirm label={t('docs.delete.version')} ask={t('docs.delete.ask')} yes={t('docs.delete.yes')} no={t('docs.delete.no')}
              onConfirm={() => delVersion.mutate(lang, { onSuccess: () => go(docsHref(id, source)) })} />}
            {isSource && <InlineConfirm label={t('docs.delete.page')} ask={page.children.length > 0 ? t('docs.delete.askKids') : t('docs.delete.ask')} yes={t('docs.delete.yes')} no={t('docs.delete.no')}
              onConfirm={() => delPage.mutate(id, { onSuccess: () => go(page.parent_id ? docsHref(page.parent_id) : docsHref()) })} />}
          </footer>
        )}
      </article>
      <Toc headings={headings} box={body} />
      {moving && <MovePageDialog page={page} title={shown.title} rows={rows} onClose={() => setMoving(false)} onMoved={() => setMoving(false)} />}
      {zoom && (
        <div className="doc-zoom" role="dialog" aria-modal="true" aria-label={zoom.alt || t('docs.zoom')} onClick={() => setZoom(null)}>
          <img src={zoom.src} alt={zoom.alt} />
          <button type="button" className="btn" onClick={() => setZoom(null)}>{t('docs.zoom.close')}</button>
        </div>
      )}
    </div>
  )
}
