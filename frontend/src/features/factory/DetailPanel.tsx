import { useMemo, type ReactNode } from 'react'
import { useBalance } from '../../api/queries'
import type { BalanceLine, GraphResponse, Resource, SiteInfo } from '../../api/types'
import { Pencil, X } from 'lucide-react'
import { useAuth } from '../../auth/AuthContext'
import { canEditConfig } from '../../auth/model'
import { Icon } from '../../components/Icon'
import { Prov, ProvenanceBadge, ShareNote } from '../../components/Provenance'
import { useLang, useT } from '../../i18n'
import { fmtGain, fmtMoney, fmtQty, fmtUnitPrice } from '../../lib/format'
import { resourceIcon } from '../../lib/icons'
import { hasProvenanceDetail, isMixed, provenanceLabelKey } from '../../lib/provenance'
import { useIconColor } from '../../state/theme'
import { addDays, localDate } from '../../lib/time'
import { graphWhen } from './when'
import { useEditor, type EditTarget } from '../edit/EditContext'
import { routeHref } from '../../state/route'
import { MONEY_EPS, nodeRoles, type DisplayEdge, type Structure } from './model'
import { periodLabel } from './CostStrip'
import { Markdown } from '../../components/Markdown'
import { NodeIcon } from './nodes'
import { StockSection } from '../refills/StockSection'
import { SourcesSection } from '../sources/SourcesSection'
import { useEquipmentDoc } from '../docs/hooks'
import { docsHref, equipmentExcerpt } from '../docs/model'

export type Selection = { type: 'node'; id: string } | { type: 'edge'; id: string }

interface Props {
  site: SiteInfo
  graph: GraphResponse | null
  selection: Selection | null
  structure: Structure | null
  edges: DisplayEdge[]
  onClose: () => void
  onOpenLayers: (target: LayersTarget) => void
  onToggleGroup: (groupId: string) => void
}

/**
 * Description de l'équipement : le début de sa fiche dans la documentation, avec un lien vers la page entière. Tant qu'aucune fiche n'existe,
 * on montre la description du fichier d'usine (elle devient une fiche au prochain démarrage du serveur ou à la première modification).
 */
function EquipmentDocSection({ code, legacy }: { code: string; legacy: string | null | undefined }) {
  const t = useT()
  const { lang } = useLang()
  const doc = useEquipmentDoc(code, lang).data?.page ?? null
  const excerpt = useMemo(() => (doc ? equipmentExcerpt(doc.body) : null), [doc])
  if (!doc) return legacy ? <section className="panel-sec"><h3>{t('panel.documentation')}</h3><Markdown text={legacy} /></section> : null
  return (
    <section className="panel-sec">
      <h3>{t('panel.documentation')}</h3>
      {excerpt && excerpt.text && <Markdown text={excerpt.text} />}
      <a className="panel-doclink" href={docsHref(doc.id, lang)}>{t(excerpt?.more ? 'panel.docMore' : 'panel.docOpen')}</a>
    </section>
  )
}

interface Fmt { resources: ReadonlyMap<string, Resource>; currency: string }

function ResIcon({ resource, color, fmt }: { resource: string; color: string; fmt: Fmt }) {
  const r = fmt.resources.get(resource)
  const tint = useIconColor()
  return <span className="fl-ico" style={{ color: tint(color) }}><Icon icon={resourceIcon(r ?? { category: 'utility' })} size={15} stroke={2.1} /></span>
}

/** Montant d'un flux : coût, ou argent reçu (coût négatif) écrit « +0,60 € » en vert. */
function Money({ cost, currency, share }: { cost: number | null; currency: string; share?: number }) {
  const earned = cost !== null && cost < -MONEY_EPS
  return <em className={`fl-eur${earned ? ' is-gain' : ''}`}><Prov share={share}>{earned ? fmtGain(cost, currency) : fmtMoney(cost, currency)}</Prov></em>
}

/** Plus-value d'une source (solaire) : achat évité au réseau + revenu de l'injection, détaillés flux par flux. */
function GainSection({ rows, nameOf, labelOf, fmt }: { rows: DisplayEdge[]; nameOf: (r: string) => string; labelOf: (id: string) => string; fmt: Fmt }) {
  const t = useT()
  const lines = rows.filter((r) => r.gain !== null && Math.abs(r.gain) >= MONEY_EPS)
  const total = lines.reduce((s, r) => s + (r.gain ?? 0), 0)
  if (total < MONEY_EPS) return null
  return (
    <section className="panel-sec gain-sec">
      <h3>{t('panel.gain.title')}</h3>
      <div className="big-gain">{fmtGain(total, fmt.currency)}</div>
      <ul className="flow-list">
        {lines.map((r) => (
          <li key={r.id}>
            <span className="fl-name">
              {t('panel.gain.to', { resource: nameOf(r.resource), target: labelOf(r.target) })}
              <em>{r.cost !== null && r.cost < -MONEY_EPS ? t('panel.gain.revenue') : t('panel.gain.avoided')}</em>
            </span>
            <span className="fl-val gain">{fmtGain(r.gain, fmt.currency)}</span>
          </li>
        ))}
      </ul>
      <p className="muted">{t('panel.gain.hint')}</p>
    </section>
  )
}

function FlowList({ title, rows, nameOf, fmt }: { title: string; rows: DisplayEdge[]; nameOf: (r: string) => string; fmt: Fmt }) {
  const t = useT()
  if (rows.length === 0) return null
  return (
    <section className="panel-sec">
      <h3>{title}</h3>
      <ul className="flow-list">
        {rows.map((r) => (
          <li key={r.id}>
            <ResIcon resource={r.resource} color={r.color} fmt={fmt} />
            <span className="fl-name">{nameOf(r.resource)}{r.isLoss && <em> ({t('edge.loss')})</em>}{isMixed(r.estimatedShare) && <ShareNote share={r.estimatedShare} block />}</span>
            <span className="fl-val">
              <Prov share={r.estimatedShare}>{fmtQty(r.quantity, r.unit)}</Prov>
              {r.valued && <Money cost={r.cost} currency={fmt.currency} share={r.estimatedShare} />}
            </span>
          </li>
        ))}
      </ul>
    </section>
  )
}

function Totals({ title, lines, fmt }: { title: string; lines: (BalanceLine & { code: string })[]; fmt: Fmt }) {
  if (lines.length === 0) return null
  return (
    <>
      <h4>{title}</h4>
      <ul className="flow-list">
        {lines.map((l, i) => (
          <li key={`${l.resource}${i}`}>
            <ResIcon resource={l.code} color={l.color} fmt={fmt} />
            <span className="fl-name">{l.resource}</span>
            <span className="fl-val">{fmtQty(l.total, l.unit)}</span>
          </li>
        ))}
      </ul>
    </>
  )
}

function Balance({ site, entity, graph, nameOf, fmt }: { site: SiteInfo; entity: string; graph: GraphResponse; nameOf: (r: string) => string; fmt: Fmt }) {
  const t = useT()
  const ref = graph.at ? Date.parse(graph.at) : Date.now()
  const day = localDate(ref, site.timezone)
  const q = useBalance(entity, addDays(day, -6), addDays(day, 1))
  if (q.isLoading) return <p className="muted">{t('panel.balance.loading')}</p>
  if (q.isError || !q.data) return null
  const named = (ls: BalanceLine[]) => ls.map((l) => ({ ...l, code: l.resource, resource: nameOf(l.resource) }))
  const b = q.data
  return (
    <section className="panel-sec">
      <h3>{t('panel.balance.title')}</h3>
      <Totals title={t('io.input')} lines={named(b.inputs)} fmt={fmt} />
      <Totals title={t('io.output')} lines={named(b.outputs)} fmt={fmt} />
      <Totals title={t('io.losses')} lines={named(b.losses)} fmt={fmt} />
      {b.inputs.length + b.outputs.length + b.losses.length === 0 && <p className="muted">{t('panel.balance.none')}</p>}
    </section>
  )
}

/** Où mène le bouton du panneau : la fiche pour un équipement, sinon la vue d'ensemble de la ressource. */
export type LayersTarget = { resource: string } | { entity: string }

export function DetailPanel({ site, graph, selection, structure, edges, onClose, onOpenLayers, onToggleGroup }: Props) {
  const t = useT()
  const editor = useEditor()
  // Crayon : seulement si l'API sait modifier le fichier d'usine et si le compte en a le droit.
  const canEdit = canEditConfig(useAuth().state) && site.editing?.enabled === true
  const resources = useMemo(() => new Map((graph?.resources ?? []).map((r) => [r.code, r])), [graph])
  const nameOf = (code: string) => resources.get(code)?.name ?? code
  const fmt: Fmt = { resources, currency: graph?.currency ?? site.currency }
  const labelOfNode = (id: string): string => {
    if (!structure) return id
    if (id.startsWith('g:')) return structure.groups.get(id.slice(2))?.label ?? id
    return structure.nodes.get(id.slice(2))?.name ?? id
  }

  const roles = useMemo(() => (graph ? nodeRoles(graph) : null), [graph])
  const content = useMemo(() => {
    if (!selection || !graph || !structure) return null
    if (selection.type === 'edge') {
      const e = edges.find((x) => x.id === selection.id)
      if (!e) return null
      return { kind: 'edge' as const, edge: e }
    }
    const id = selection.id
    const related = edges.filter((e) => e.source === id || e.target === id)
    if (id.startsWith('g:')) return { kind: 'group' as const, id, groupId: id.slice(2), related }
    const code = id.slice(2)
    const node = graph.nodes.find((n) => n.code === code)
    if (!node) return null
    return { kind: 'entity' as const, id, code, node, related }
  }, [selection, graph, structure, edges])

  if (!content || !graph) return null

  const biggestResource = (rows: DisplayEdge[]) => [...rows].sort((a, b) => (b.quantity ?? 0) - (a.quantity ?? 0))[0]?.resource

  let title = '', subtitle = '', icon: Parameters<typeof NodeIcon>[0]['kind'] = 'entity'
  let iconName: string | null | undefined
  let body: ReactNode = null
  let openResource: string | undefined
  let openEntity: string | undefined
  let edit: EditTarget | null = null
  // Flux seul : la configuration (trajet, sources, contrôle) vit dans la page « Flux ».
  let configureFlow: string | null = null

  if (content.kind === 'edge') {
    const e = content.edge
    const edgePrice = e.count === 1 ? graph.edges.find((x) => x.code === e.codes[0]) : undefined
    const edgeInfo = edgePrice
    const earned = e.cost !== null && e.cost < -MONEY_EPS
    // Libellé de la mesure : Mesurée / Estimée / Mixte / Relevé manuel / Sans capteur (« Valeur de démo » si la valeur est simulée), d'après la source de
    // référence puis le mode.
    // Sans part estimée ni source déclarée (flux d'avant les sources, ou ancien serveur) : le texte simple, comme avant ; sinon une pastille (« ≈ » si estimée).
    const provInput = { mode: e.mode, sourceKind: e.sourceKind, share: e.estimatedShare, simulated: e.simulated }
    const provenanceCell = !hasProvenanceDetail(provInput)
      ? t(provenanceLabelKey(provInput))
      : <><ProvenanceBadge {...provInput} />{isMixed(e.estimatedShare) && <> <ShareNote share={e.estimatedShare} /></>}</>
    title = nameOf(e.resource)
    subtitle = `${labelOfNode(e.source)} → ${labelOfNode(e.target)}`
    icon = 'entity'
    openResource = e.resource
    if (e.count === 1) configureFlow = e.codes[0]
    else edit = { type: 'resource', code: e.resource }
    body = (
      <>
        <section className="panel-sec">
          <div className="big-number"><Prov share={e.estimatedShare}>{fmtQty(e.quantity, e.unit)}</Prov></div>
          {e.valued && (earned
            ? <div className="big-eur is-gain"><Prov share={e.estimatedShare}>{fmtGain(e.cost, fmt.currency)}</Prov> <small>{t('panel.gain.revenueSuffix')}</small></div>
            : <div className="big-eur"><Prov share={e.estimatedShare}>{fmtMoney(e.cost, fmt.currency)}</Prov></div>)}
          {isMixed(e.estimatedShare) && <p className="muted"><ShareNote share={e.estimatedShare} /></p>}
          {e.gain !== null && e.gain >= MONEY_EPS && !earned && (
            <p className="gain">{t('panel.gain.edge', { value: fmtGain(e.gain, fmt.currency) })}</p>
          )}
          {graph.at && <p className="muted">{graphWhen(graph, site.timezone)}</p>}
          {e.count === 1 && (
            <a className="btn fx-configure" href={routeHref('flux', { flow: e.codes[0] })}>{t(canEdit ? 'panel.configureFlow' : 'panel.viewFlow')}</a>
          )}
          <dl className="kv">
            {edgeInfo?.description && (<><dt>{t('panel.description')}</dt><dd>{edgeInfo.description}</dd></>)}
            {e.valued && e.count === 1 && edgePrice && (<><dt>{t('panel.price')}</dt><dd>{fmtUnitPrice(edgePrice.unit_price, fmt.currency, e.unit)}{edgePrice.price_period ? `, ${periodLabel(edgePrice.price_period)}` : ''}</dd></>)}
            <dt>{t('panel.type')}</dt><dd>{e.isLoss ? t('panel.type.loss') : t('panel.type.useful')}</dd>
            <dt>{t('panel.measure')}</dt><dd>{provenanceCell}</dd>
            {e.count > 1 && (<><dt>{t('panel.merged')}</dt><dd>{e.count}</dd></>)}
          </dl>
        </section>
        {e.count === 1 && <SourcesSection flow={e.codes[0]} />}
        {e.count > 1 && (
          <section className="panel-sec">
            <h3>{t('panel.mergedDetail')}</h3>
            <ul className="flow-list">{e.codes.map((c) => <li key={c}><span className="fl-name code">{c}</span></li>)}</ul>
          </section>
        )}
      </>
    )
  } else if (content.kind === 'group') {
    const g = structure!.groups.get(content.groupId)
    title = g?.label ?? content.groupId
    subtitle = t('panel.collapsedZone', { n: g?.all.length ?? 0 })
    icon = 'group'
    openResource = biggestResource(content.related)
    if (g) edit = { type: 'zone', code: g.zone }
    body = (
      <>
        <button className="btn" onClick={() => onToggleGroup(content.groupId)}>{t('panel.expandZone')}</button>
        <FlowList title={t('io.input')} rows={content.related.filter((e) => e.target === content.id)} nameOf={nameOf} fmt={fmt} />
        <FlowList title={t('io.output')} rows={content.related.filter((e) => e.source === content.id)} nameOf={nameOf} fmt={fmt} />
      </>
    )
  } else {
    const n = content.node
    title = n.name
    const zone = graph.zones.find((z) => z.code === n.zone)
    subtitle = zone ? t('panel.inZone', { zone: zone.name }) : ''
    icon = 'entity'
    iconName = n.display?.icon
    const inflow = content.related.filter((e) => e.target === content.id)
    const outflow = content.related.filter((e) => e.source === content.id)
    openResource = biggestResource(inflow.length ? inflow : outflow)
    // Tout équipement ouvre la vue « par machine » centrée sur lui.
    openEntity = n.code
    edit = { type: 'entity', code: n.code }
    const storage = n.storage?.[0]
    // Revenu reçu : entrées au coût négatif (le réseau qui rachète le surplus solaire injecté).
    const revenue = -inflow.filter((e) => e.valued && e.cost !== null && e.cost < 0).reduce((s, e) => s + (e.cost ?? 0), 0)
    body = (
      <>
        {graph.at && <p className="muted">{graphWhen(graph, site.timezone)}</p>}
        {roles?.isOrigin(n.code) && <GainSection rows={outflow} nameOf={nameOf} labelOf={labelOfNode} fmt={fmt} />}
        {revenue >= MONEY_EPS && (
          <section className="panel-sec gain-sec">
            <h3>{t('panel.revenue.title')}</h3>
            <div className="big-gain">{fmtGain(revenue, fmt.currency)}</div>
            <p className="muted">{t('panel.revenue.hint')}</p>
          </section>
        )}
        <EquipmentDocSection code={n.code} legacy={n.description} />
        <FlowList title={t('io.input')} rows={inflow} nameOf={nameOf} fmt={fmt} />
        <FlowList title={t('io.output')} rows={outflow.filter((e) => !e.isLoss)} nameOf={nameOf} fmt={fmt} />
        <FlowList title={t('io.losses')} rows={outflow.filter((e) => e.isLoss)} nameOf={nameOf} fmt={fmt} />
        {storage && <StockSection entity={content.code} storage={storage} unit={resources.get(storage.resource)?.unit ?? ''} timezone={site.timezone} currency={fmt.currency} />}
        <Balance site={site} entity={content.code} graph={graph} nameOf={nameOf} fmt={fmt} />
      </>
    )
  }

  return (
    <aside className="panel" aria-label={t('panel.detailOf', { name: title })}>
      <header className="panel-head">
        <span className="panel-ico"><NodeIcon kind={icon} name={iconName} size={20} /></span>
        <div>
          <h2>{title}</h2>
          <p className="muted">{subtitle}</p>
        </div>
        {configureFlow && canEdit && (
          <a className="icon-btn" href={routeHref('flux', { flow: configureFlow })} aria-label={t('panel.configureFlow')} title={t('panel.configureFlow')}>
            <Pencil size={15} strokeWidth={2.2} aria-hidden="true" />
          </a>
        )}
        {edit && canEdit && (
          <button className="icon-btn" onClick={() => editor.open(edit!)} aria-label={t('panel.edit', { name: title })} title={t('panel.edit', { name: title })}>
            <Pencil size={15} strokeWidth={2.2} aria-hidden="true" />
          </button>
        )}
        <button className="icon-btn" onClick={onClose} aria-label={t('panel.close')}>
          <X size={16} strokeWidth={2.2} aria-hidden="true" />
        </button>
      </header>
      <div className="panel-body">
        {body}
        {(openEntity || openResource) && (
          <button className="btn btn-primary" onClick={() => onOpenLayers(openEntity ? { entity: openEntity } : { resource: openResource! })}>
            {t(openEntity ? 'panel.openSheet' : 'panel.openLayers')}
          </button>
        )}
      </div>
    </aside>
  )
}
