import { AlertTriangle, ArrowDown, ArrowUp, ArrowUpDown, Check, Copy, Pencil, Plus, Search } from 'lucide-react'
import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import { useIngestTokens, useCreateToken, useRemoveSensor, useRevokeToken, useSensors, type CreatedToken, type IngestToken, type SensorRow } from '../../../api/sensors'
import { Dialog } from '../../../components/Dialog'
import { ErrorText } from '../../../components/ErrorText'
import { Notice } from '../../../components/Form'
import { Icon } from '../../../components/Icon'
import { useT, type TKey } from '../../../i18n'
import { copyText, selectContents } from '../../../lib/clipboard'
import { useRemembered } from '../../../state/remember'
import { routeHref } from '../../../state/route'
import { ConfirmDialog } from '../../sources/ConfirmDialog'
import { fmtInstant } from '../model'
import { SensorDialog } from './SensorDialog'
import {
  DEFAULT_SENSOR_SORT, NO_SENSOR_FILTERS, SENSOR_FILTERS, TOKEN_NAME_MAX, applySensorFilters, collectorUrl, hasSensorFilters, healthText, listedSensors, nextSensorSort,
  sensorCounts, sensorHealth, sensorLink, sensorTarget, sensorView, sortSensorsBy, sortTokens, tokenName, viewHint,
  type SensorFilter, type SensorFilters, type SensorHealth, type SensorKind, type SensorSort, type SensorSortKey,
} from './model'

const FILTER_KEYS: Record<SensorFilter, TKey> = { nok: 'admin.sensors.chip.nok' }
const HEALTH_TONE: Record<SensorHealth, string> = { ok: 'is-ok', nok: 'is-warn' }

/**
 * Onglet « Capteurs » : comment brancher un collecteur (adresse, jeton), l'état de chaque capteur, les jetons d'envoi.
 * Réservé à `config.edit` (création et révocation des jetons). Aucun secret n'est affiché ici, sauf celui d'un jeton qu'on vient de créer.
 */
export function SensorsSection({ timezone }: { timezone: string }) {
  return (
    <div className="admin-section">
      <ConnectionCard />
      <SensorsCard timezone={timezone} />
      <TokensCard timezone={timezone} />
    </div>
  )
}

// ----------------------------------------------------------------------------- connexion
function ConnectionCard() {
  const t = useT()
  const url = collectorUrl(typeof window === 'undefined' ? '' : window.location.origin)
  const [copied, setCopied] = useState(false)
  return (
    <section className="admin-card" aria-labelledby="sn-conn-title">
      <h3 id="sn-conn-title">{t('admin.sensors.conn.title')}</h3>
      <p className="muted">{t('admin.sensors.conn.intro')}</p>
      <ol className="sn-steps">
        <li>
          {t('admin.sensors.conn.url')}
          <span className="sn-url">
            <code>{url}</code>
            <button type="button" className="btn btn-sm" onClick={() => { void copyText(url).then(setCopied) }}>
              <Icon icon={copied ? Check : Copy} size={14} />{copied ? t('admin.temp.copied') : t('admin.temp.copy')}
            </button>
          </span>
        </li>
        <li>{t('admin.sensors.conn.token')}</li>
        <li>{t('admin.sensors.conn.code')}</li>
        <li>{t('admin.sensors.conn.state')}</li>
      </ol>
    </section>
  )
}

// ----------------------------------------------------------------------------- liste des capteurs
const COLUMNS: readonly { key: SensorSortKey; label: TKey }[] = [
  { key: 'sensor', label: 'admin.sensors.col.sensor' },
  { key: 'target', label: 'admin.sensors.col.target' },
  { key: 'state', label: 'admin.sensors.col.state' },
  { key: 'last', label: 'admin.sensors.col.last' },
]
const KIND_KEYS: Record<SensorKind, TKey> = { all: 'admin.sensors.kind.all', flow: 'admin.sensors.kind.flow', level: 'admin.sensors.kind.level' }

function SensorsCard({ timezone }: { timezone: string }) {
  const t = useT()
  const q = useSensors()
  const [filters, setFilters] = useRemembered<SensorFilters>('capteurs.filters', NO_SENSOR_FILTERS)
  const [sort, setSort] = useRemembered<SensorSort>('capteurs.sort', DEFAULT_SENSOR_SORT)
  const [editing, setEditing] = useState<SensorRow | 'new' | null>(null)
  const [removing, setRemoving] = useState<SensorRow | null>(null)
  const remove = useRemoveSensor()
  const rows = listedSensors(q.data ?? [])
  const set = (patch: Partial<SensorFilters>) => setFilters((f) => ({ ...f, ...patch }))
  const counts = sensorCounts(applySensorFilters(rows, { ...filters, view: null }))     // les pastilles tiennent compte de la recherche et du type
  const shown = sortSensorsBy(applySensorFilters(rows, filters), sort)
  const now = q.dataUpdatedAt || 0
  return (
    <section className="admin-card" aria-labelledby="sn-list-title">
      <div className="admin-card-head">
        <h3 id="sn-list-title">{t('admin.sensors.title')}</h3>
        <button type="button" className="btn btn-primary btn-sm" onClick={() => setEditing('new')}>
          <Icon icon={Plus} size={15} />{t('admin.sensors.add')}
        </button>
      </div>
      {q.isError && !q.data ? (
        <div role="alert"><p className="form-error"><ErrorText error={q.error} /></p><button type="button" className="btn" onClick={() => { void q.refetch() }}>{t('auth.retry')}</button></div>
      ) : !q.data ? (
        <p className="muted">{t('admin.sensors.loading')}</p>
      ) : rows.length === 0 ? (
        <p className="muted">{t('admin.sensors.none')}</p>
      ) : (
        <>
          <div className="fx-filters">
            <label className="search-box">
              <Icon icon={Search} size={16} />
              <input type="search" value={filters.text} onChange={(e) => set({ text: e.target.value })} placeholder={t('admin.sensors.search')} aria-label={t('admin.sensors.searchLabel')} />
            </label>
            <label className="fx-select">
              <span className="sr-only">{t('admin.sensors.kind.label')}</span>
              <select value={filters.kind} onChange={(e) => set({ kind: e.target.value as SensorKind })} aria-label={t('admin.sensors.kind.label')}>
                {(['all', 'flow', 'level'] as const).map((k) => <option key={k} value={k}>{t(KIND_KEYS[k])}</option>)}
              </select>
            </label>
            {hasSensorFilters(filters) && <button type="button" className="link-btn" onClick={() => setFilters(NO_SENSOR_FILTERS)}>{t('admin.sensors.clear')}</button>}
          </div>
          <div className="fx-summary" role="group" aria-label={t('admin.sensors.chips')}>
            {SENSOR_FILTERS.filter((f) => counts[f] > 0 || filters.view === f).map((f) => (
              <button key={f} type="button" className="fx-chip" aria-pressed={filters.view === f} onClick={() => set({ view: filters.view === f ? null : f })}>
                {t(FILTER_KEYS[f], { n: counts[f] })}
              </button>
            ))}
          </div>
          <p className="muted fx-count" role="status" aria-live="polite">{t('admin.sensors.shown', { n: shown.length, total: rows.length })}</p>
          {shown.length === 0 ? (
            <div className="fx-empty">
              <h4>{t('admin.sensors.noMatch.title')}</h4>
              <p>{t('admin.sensors.noMatch.text')}</p>
              <button type="button" className="btn" onClick={() => setFilters(NO_SENSOR_FILTERS)}>{t('admin.sensors.clear')}</button>
            </div>
          ) : (
            <div className="fx-scroll">
              <table className="users-table sn-table">
                <thead>
                  <tr>
                    {COLUMNS.map((c) => {
                      const active = sort.key === c.key
                      return (
                        <th key={c.key} scope="col" aria-sort={active ? (sort.dir === 'asc' ? 'ascending' : 'descending') : 'none'}>
                          <button type="button" className="fx-sort" onClick={() => setSort(nextSensorSort(sort, c.key))} title={t('admin.sensors.sortBy', { col: t(c.label) })}>
                            {t(c.label)}
                            <Icon icon={active ? (sort.dir === 'asc' ? ArrowUp : ArrowDown) : ArrowUpDown} size={13} />
                          </button>
                        </th>
                      )
                    })}
                    <th scope="col"><span className="sr-only">{t('admin.col.actions')}</span></th>
                  </tr>
                </thead>
                <tbody>
                  {shown.map((s) => {
                    const view = sensorView(s)
                    const health = sensorHealth(s)
                    const hint = viewHint(view, s, now)
                    const link = sensorLink(s)
                    return (
                      <tr key={s.code}>
                        <td><span className="sn-code">{s.code}</span>{s.model && <span className="sn-model muted">{s.model}</span>}</td>
                        <td>{sensorTarget(s)}</td>
                        <td>
                          <span className={`prov-badge sn-state ${HEALTH_TONE[health]}`}>
                            {health === 'nok' && <Icon icon={AlertTriangle} size={13} />}
                            {healthText(health)}
                          </span>
                          {hint && <span className="sn-model muted">{hint}</span>}
                        </td>
                        <td>{s.last_reading ? fmtInstant(s.last_reading.ts, timezone) : '—'}</td>
                        <td className="cell-actions">
                          <div className="row-actions">
                            <button type="button" className="btn btn-sm" onClick={() => setEditing(s)}><Icon icon={Pencil} size={14} />{t('admin.sensors.edit')}</button>
                            {link && <a className="btn btn-sm" href={routeHref(link.route, link.params)}>{t(link.label)}</a>}
                            <button type="button" className="btn btn-sm" onClick={() => setRemoving(s)}>{t('admin.sensors.remove')}</button>
                          </div>
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
      {editing !== null && <SensorDialog sensor={editing === 'new' ? null : editing} onClose={() => setEditing(null)} />}
      {removing !== null && (
        <ConfirmDialog title={t('admin.sensor.remove.title', { code: removing.code })} confirmLabel={t('admin.sensors.remove')} pending={remove.isPending} error={remove.error}
          onClose={() => { setRemoving(null); remove.reset() }} onConfirm={() => remove.mutate(removing.code, { onSuccess: () => setRemoving(null) })}>
          <p>{t('admin.sensor.remove.text')}</p>
        </ConfirmDialog>
      )}
    </section>
  )
}

// ----------------------------------------------------------------------------- jetons d'envoi
function TokensCard({ timezone }: { timezone: string }) {
  const t = useT()
  const q = useIngestTokens()
  const create = useCreateToken()
  const revoke = useRevokeToken()
  const nameId = useId()
  const [name, setName] = useState('')
  const [created, setCreated] = useState<CreatedToken | null>(null)
  const [asking, setAsking] = useState<number | null>(null)
  const valid = tokenName(name)

  function submit(e: FormEvent) {
    e.preventDefault()
    if (valid === null) return
    create.mutate(valid, { onSuccess: (token) => { setCreated(token); setName('') } })
  }
  const tokens = sortTokens(q.data ?? [])
  return (
    <section className="admin-card" aria-labelledby="sn-tok-title">
      <h3 id="sn-tok-title">{t('admin.tokens.title')}</h3>
      <p className="muted">{t('admin.tokens.intro')}</p>
      <form className="sn-new" onSubmit={submit}>
        <div className="form-field">
          <label htmlFor={nameId}>{t('admin.tokens.name')}</label>
          <input id={nameId} type="text" value={name} maxLength={TOKEN_NAME_MAX} placeholder={t('admin.tokens.namePh')} onChange={(e) => setName(e.target.value)} />
        </div>
        <button type="submit" className="btn btn-primary" disabled={valid === null || create.isPending}><Icon icon={Plus} size={16} />{t('admin.tokens.create')}</button>
      </form>
      {create.isError && <p className="form-error" role="alert"><ErrorText error={create.error} /></p>}
      {revoke.isError && <p className="form-error" role="alert"><ErrorText error={revoke.error} /></p>}
      {q.isError && !q.data ? (
        <div role="alert"><p className="form-error"><ErrorText error={q.error} /></p><button type="button" className="btn" onClick={() => { void q.refetch() }}>{t('auth.retry')}</button></div>
      ) : !q.data ? (
        <p className="muted">{t('admin.sensors.loading')}</p>
      ) : tokens.length === 0 ? (
        <p className="muted">{t('admin.tokens.none')}</p>
      ) : (
        <div className="fx-scroll">
          <table className="users-table sn-table">
            <thead>
              <tr>
                <th scope="col">{t('admin.tokens.col.name')}</th>
                <th scope="col">{t('admin.tokens.col.prefix')}</th>
                <th scope="col">{t('admin.tokens.col.created')}</th>
                <th scope="col">{t('admin.tokens.col.used')}</th>
                <th scope="col"><span className="sr-only">{t('admin.col.actions')}</span></th>
              </tr>
            </thead>
            <tbody>
              {tokens.map((tok) => (
                <TokenRow key={tok.id} tok={tok} timezone={timezone} asking={asking === tok.id} busy={revoke.isPending}
                  onAsk={() => setAsking(tok.id)} onCancel={() => setAsking(null)}
                  onRevoke={() => revoke.mutate(tok.id, { onSettled: () => setAsking(null) })} />
              ))}
            </tbody>
          </table>
        </div>
      )}
      {created && <TokenSecretDialog token={created} onClose={() => setCreated(null)} />}
    </section>
  )
}

function TokenRow({ tok, timezone, asking, busy, onAsk, onCancel, onRevoke }: {
  tok: IngestToken; timezone: string; asking: boolean; busy: boolean; onAsk: () => void; onCancel: () => void; onRevoke: () => void
}) {
  const t = useT()
  const revoked = !!tok.revoked_at
  return (
    <tr className={revoked ? 'sn-revoked' : undefined}>
      <td>{tok.name}{revoked && <span className="prov-badge sn-state is-muted">{t('admin.tokens.revoked', { when: fmtInstant(tok.revoked_at, timezone) })}</span>}</td>
      <td><code>{tok.prefix}…</code></td>
      <td>{fmtInstant(tok.created_at, timezone)}{tok.created_by_name ? <span className="sn-model muted">{tok.created_by_name}</span> : null}</td>
      <td>{tok.last_used_at ? fmtInstant(tok.last_used_at, timezone) : t('admin.tokens.neverUsed')}</td>
      <td className="cell-actions">
        {revoked ? null : asking ? (
          <div className="confirm" role="group" aria-label={t('admin.tokens.confirm', { name: tok.name })}>
            <p>{t('admin.tokens.confirm', { name: tok.name })}</p>
            <div className="row-actions">
              <button type="button" className="btn btn-danger" onClick={onRevoke} disabled={busy} autoFocus>{t('common.confirm')}</button>
              <button type="button" className="btn" onClick={onCancel} disabled={busy}>{t('common.cancel')}</button>
            </div>
          </div>
        ) : (
          <button type="button" className="btn btn-sm" onClick={onAsk}>{t('admin.tokens.revoke')}</button>
        )}
      </td>
    </tr>
  )
}

/** Le secret d'un jeton qu'on vient de créer : affiché une seule fois (le serveur n'en garde qu'une empreinte). */
function TokenSecretDialog({ token, onClose }: { token: CreatedToken; onClose: () => void }) {
  const t = useT()
  const code = useRef<HTMLElement>(null)
  const [copied, setCopied] = useState<'idle' | 'ok' | 'failed'>('idle')
  useEffect(() => { selectContents(code.current) }, [])
  async function copy() {
    const ok = await copyText(token.token)
    setCopied(ok ? 'ok' : 'failed')
    if (!ok) selectContents(code.current)
  }
  return (
    <Dialog title={t('admin.tokens.secret.title', { name: token.name })} onClose={onClose} dismissOnBackdrop={false}>
      <div className="dialog-body">
        <p>{t('admin.tokens.secret.intro')}</p>
        <div className="temp-box">
          <code ref={code} className="temp-pass" tabIndex={0} aria-label={t('admin.tokens.secret.label')}>{token.token}</code>
          <button type="button" className="btn btn-primary" onClick={() => { void copy() }} data-autofocus>
            <Icon icon={copied === 'ok' ? Check : Copy} size={16} />{copied === 'ok' ? t('admin.temp.copied') : t('admin.temp.copy')}
          </button>
        </div>
        {copied === 'failed' && <Notice tone="info">{t('admin.temp.copyFailed')}</Notice>}
        <Notice tone="info">{t('admin.tokens.secret.once')}</Notice>
        <div className="dialog-actions">
          <button type="button" className="btn" onClick={onClose}>{t('common.close')}</button>
        </div>
      </div>
    </Dialog>
  )
}
