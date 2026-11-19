import { Handle, Position, type Node, type NodeProps } from '@xyflow/react'
import { Minus, Plus } from 'lucide-react'
import { useContext } from 'react'
import type { StorageLevel } from '../../api/types'
import { Icon } from '../../components/Icon'
import { translate, useT } from '../../i18n'
import { fmtGain, fmtMoney, fmtNumber, fmtQty, prettyUnit } from '../../lib/format'
import { entityIcon, resourceIcon, type NodeKind } from '../../lib/icons'
import { estimateTitle, weightedShare, withApprox } from '../../lib/provenance'
import { useIconColor } from '../../state/theme'
import { FactoryContext, type FactoryCtx } from './context'
import { MONEY_EPS, type Chip } from './model'

export type EntityNodeData = {
  kind: NodeKind
  label: string
  /** L'entité est dans une zone frontière (extérieur de l'usine) : dessinée en pointillés. */
  external?: boolean
  /** Origine (zone « in » ou rien en entrée) : ses pastilles d'argent sont celles de ce qu'elle fournit. */
  origin?: boolean
  /** Pictogramme demandé par la configuration (sinon choisi d'après le type de nœud). */
  iconName?: string | null
  chips: Chip[]
  storage: StorageLevel | null
  storageUnit?: string
  /** Pour un groupe replié : identifiant du groupe et nombre d'éléments. */
  groupId?: string
  memberCount?: number
  /** Plus-value de l'heure (source : achat évité + revenu) et revenu reçu (réseau : rachat du surplus), en vert. */
  gain?: number | null
  revenue?: number | null
  /** Au moins un flux non nul à cette heure. */
  active: boolean
  dimmed: boolean
  selected: boolean
}
export type EntityNodeType = Node<EntityNodeData, 'entity'>

export type ZoneNodeData = { label: string; groupId: string; depth: number; count: number; dimmed: boolean }
export type ZoneNodeType = Node<ZoneNodeData, 'zone'>

/** Pictogramme d'un nœud (entité ou zone repliée). */
export function NodeIcon({ kind, name, size = 16, stroke }: { kind: NodeKind; name?: string | null; size?: number; stroke?: number }) {
  return <Icon icon={entityIcon(kind, name)} size={size} stroke={stroke} className="kind-icon" />
}

/** Valeur d'une pastille : euros pour les ressources valorisées quand l'option est active, sinon la quantité. */
/** Pastille d'argent reçu (coût négatif : surplus injecté racheté) : écrite « +0,60 € », en vert. */
export const isGainChip = (c: Chip) => c.valued && c.cost !== null && c.cost < -MONEY_EPS

export function chipValue(c: Chip, ctx: Pick<FactoryCtx, 'lod' | 'euro' | 'currency'>): string {
  // « ≈ » devant une valeur estimée en tout ou en partie (la part vient de la quantité, le montant en est dérivé).
  if (ctx.euro && c.valued) return withApprox(isGainChip(c) ? fmtGain(c.cost, ctx.currency) : fmtMoney(c.cost, ctx.currency), c.estimatedShare)
  if (ctx.lod >= 2) return withApprox(fmtQty(c.quantity, c.unit), c.estimatedShare)
  return withApprox(c.quantity === null ? '—' : fmtNumber(c.quantity), c.estimatedShare)
}

function chipTitle(c: Chip, ctx: Pick<FactoryCtx, 'currency'>): string {
  const what = translate(c.dir === 'in' ? 'io.input' : c.isLoss ? 'io.loss' : 'io.output')
  const money = isGainChip(c) ? translate('node.revenueValue', { value: fmtGain(c.cost, ctx.currency) }) : fmtMoney(c.cost, ctx.currency)
  const title = translate('node.chip', { what, value: `${withApprox(fmtQty(c.quantity, c.unit), c.estimatedShare)}${c.valued ? ` · ${withApprox(money, c.estimatedShare)}` : ''}` })
  const est = estimateTitle(c.estimatedShare)
  return est ? `${title} (${est.toLowerCase()})` : title
}

const gaugeTitle = (storage: StorageLevel): string =>
  translate(storage.estimated ? 'node.gaugeDeduced' : storage.measured ? 'node.gaugeMeasured' : 'node.gauge',
    { level: fmtNumber(storage.level ?? 0), capacity: fmtNumber(storage.capacity ?? 0) })

function Gauge({ d }: { d: EntityNodeData }) {
  if (!d.storage || d.storage.level === null || !d.storage.capacity) return null
  const pct = Math.max(0, Math.min(100, (d.storage.level / d.storage.capacity) * 100))
  return (
    <div className="gauge" title={gaugeTitle(d.storage)}>
      <div className="gauge-bar"><div className="gauge-fill" style={{ width: `${pct}%` }} /></div>
      <span className="gauge-text">{d.storage.estimated ? '≈ ' : ''}{fmtNumber(d.storage.level)} / {fmtNumber(d.storage.capacity)} {prettyUnit(d.storageUnit ?? '')}</span>
    </div>
  )
}

function ExpandButton({ d, onToggleGroup }: { d: EntityNodeData; onToggleGroup: (id: string) => void }) {
  const t = useT()
  return (
    <button className="ent-expand nodrag nopan" title={t('node.expandZone')} aria-label={t('node.expand', { name: d.label })}
      onClick={(e) => { e.stopPropagation(); onToggleGroup(d.groupId!) }}>
      <Plus size={14} strokeWidth={2.4} aria-hidden="true" />
    </button>
  )
}

/** Vue schématique : un gros pictogramme, le nom, et de petits pictogrammes des ressources qui passent (sans chiffres). */
function SchemaTile({ d }: { d: EntityNodeData }) {
  const ctx = useContext(FactoryContext)
  const t = useT()
  const tint = useIconColor()
  const seen = new Map<string, Chip>()
  for (const c of d.chips) if (!seen.has(c.resource)) seen.set(c.resource, c)
  const list = [...seen.values()]
  const shown = list.slice(0, 5)
  const isGroup = d.kind === 'group'
  // Euros (option « Euros ») : ce que le nœud reçoit, ou fournit pour une source, au tarif de l'heure.
  const side = d.origin ? 'out' : 'in'
  const priced = ctx.euro ? d.chips.filter((c) => c.valued && c.dir === side && !c.isLoss) : []
  // Une source qui rapporte (solaire) montre sa plus-value en vert à la place.
  const euroSum = priced.length && !d.gain ? priced.reduce((sum, c) => sum + (c.cost ?? 0), 0) : null
  const euroShare = priced.length ? weightedShare(priced.map((c) => ({ weight: c.cost, share: c.estimatedShare }))) : 0
  return (
    <div className={`ent ent-schema ent-${d.kind}${d.external ? ' ent-external' : ''}${d.active ? ' is-active' : ' is-idle'}${d.dimmed ? ' is-dim' : ''}${d.selected ? ' is-selected' : ''}`}
      title={`${d.label}${d.active ? '' : ` ${t('node.idle')}`}`}>
      <Handle type="target" position={Position.Left} isConnectable={false} className="ghost-handle" />
      <Handle type="source" position={Position.Right} isConnectable={false} className="ghost-handle" />
      {isGroup && <ExpandButton d={d} onToggleGroup={ctx.onToggleGroup} />}
      {euroSum !== null && (
        <span className="schema-eur" style={{ color: tint(priced[0].color) }} title={t(ctx.byDay ? 'node.dayValue' : 'node.hourValue', { value: withApprox(fmtMoney(euroSum, ctx.currency), euroShare) })}>
          {withApprox(fmtMoney(euroSum, ctx.currency), euroShare)}
        </span>
      )}
      {d.gain ? (
        <span className="schema-eur is-gain" title={t('node.gainTitle', { value: fmtGain(d.gain, ctx.currency) })}>
          {fmtGain(d.gain, ctx.currency)}
        </span>
      ) : null}
      {ctx.euro && d.revenue && !isGroup ? (
        <span className="schema-eur is-gain is-right" title={t('node.revenueTitle', { value: fmtGain(d.revenue, ctx.currency) })}>
          {fmtGain(d.revenue, ctx.currency)}
        </span>
      ) : null}
      <span className="schema-ico"><NodeIcon kind={d.kind} name={d.iconName} size={34} stroke={1.55} /></span>
      <span className="schema-name">{d.label}</span>
      {d.storage && d.storage.level !== null && d.storage.capacity ? (
        <div className="schema-gauge" title={gaugeTitle(d.storage)}>
          <div className="gauge-bar"><div className="gauge-fill" style={{ width: `${Math.max(0, Math.min(100, (d.storage.level / d.storage.capacity) * 100))}%` }} /></div>
        </div>
      ) : null}
      <span className="schema-res">
        {shown.map((c) => {
          const r = ctx.resources.get(c.resource)
          return (
            <span key={c.resource} className={c.quantity ? '' : 'is-zero'} style={{ color: tint(c.color) }} title={r?.name ?? c.resource}>
              <Icon icon={resourceIcon(r ?? { category: 'utility' })} size={14} stroke={2.1} />
            </span>
          )
        })}
        {list.length > shown.length && <em>+{list.length - shown.length}</em>}
      </span>
    </div>
  )
}

export function EntityNode({ data }: NodeProps<EntityNodeType>) {
  const ctx = useContext(FactoryContext)
  const t = useT()
  const tint = useIconColor()
  const { lod, onToggleGroup, schematic } = ctx
  const d = data
  if (schematic) return <SchemaTile d={d} />
  const isGroup = d.kind === 'group'
  return (
    <div className={`ent ent-${d.kind}${d.external ? ' ent-external' : ''} lod-${lod}${d.dimmed ? ' is-dim' : ''}${d.selected ? ' is-selected' : ''}`}>
      <Handle type="target" position={Position.Left} isConnectable={false} className="ghost-handle" />
      <Handle type="source" position={Position.Right} isConnectable={false} className="ghost-handle" />
      <div className="ent-head">
        <span className="ent-ico"><NodeIcon kind={d.kind} name={d.iconName} size={17} /></span>
        <span className="ent-name">{d.label}</span>
        {isGroup && <ExpandButton d={d} onToggleGroup={onToggleGroup} />}
      </div>
      <div className="ent-sub">
        {isGroup ? t('node.members', { n: d.memberCount ?? 0 }) : null}
        {d.gain ? <span className="gain" title={t('node.gainTitle', { value: fmtGain(d.gain, ctx.currency) })}>{' · '}{t('node.gain', { value: fmtGain(d.gain, ctx.currency) })}</span> : null}
      </div>
      {d.chips.length > 0 && (
        <ul className="chips">
          {d.chips.map((c) => {
            const r = ctx.resources.get(c.resource)
            return (
              <li key={c.key} className={`chip${c.isLoss ? ' is-loss' : ''}${ctx.euro && c.valued ? ' is-euro' : ''}${ctx.euro && isGainChip(c) ? ' is-gain' : ''}`} title={chipTitle(c, ctx)}>
                <span className="chip-ico" style={{ color: tint(c.color) }}><Icon icon={resourceIcon(r ?? { category: 'utility' })} size={13} stroke={2.1} /></span>
                <span className="dir">{c.dir === 'in' ? '↓' : c.isLoss ? '✕' : '↑'}</span>
                <span className="val">{chipValue(c, ctx)}</span>
              </li>
            )
          })}
        </ul>
      )}
      <Gauge d={d} />
    </div>
  )
}

export function ZoneNode({ data }: NodeProps<ZoneNodeType>) {
  const { onToggleGroup, onFocusGroup } = useContext(FactoryContext)
  const t = useT()
  return (
    <div className={`zone zone-d${Math.min(data.depth, 2)}${data.dimmed ? ' is-dim' : ''}`}>
      <div className="zone-bar">
        <button className="zone-title nodrag nopan" onClick={() => onFocusGroup(data.groupId)} title={t('zone.zoom')}>
          {data.label}
          <span className="zone-count">{data.count}</span>
        </button>
        <button className="zone-toggle nodrag nopan" onClick={() => onToggleGroup(data.groupId)} title={t('zone.collapse')} aria-label={t('zone.collapseNamed', { name: data.label })}>
          <Minus size={14} strokeWidth={2.4} aria-hidden="true" />
        </button>
      </div>
    </div>
  )
}
