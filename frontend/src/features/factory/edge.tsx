import { BaseEdge, EdgeLabelRenderer, type Edge, type EdgeProps } from '@xyflow/react'
import { useContext } from 'react'
import { Prov, ShareNote } from '../../components/Provenance'
import { useT } from '../../i18n'
import { fmtGain, fmtMoney, fmtQty } from '../../lib/format'
import { estimateTitle, fmtEstQty, hasEstimate, isMixed, provenanceDash } from '../../lib/provenance'
import { FactoryContext } from './context'
import type { EdgeShape } from './geometry'
import { MONEY_EPS } from './model'

export type FlowEdgeData = {
  color: string
  width: number
  quantity: number | null
  cost: number | null
  valued: boolean
  unit: string
  isLoss: boolean
  count: number
  /** Part (0..1) de la quantité estimée : > 0 = trait en pointillés et « ≈ » devant les valeurs (voir lib/provenance.ts). */
  estimatedShare: number
  dimmed: boolean
  highlighted: boolean
  shape: EdgeShape
}
export type FlowEdgeType = Edge<FlowEdgeData, 'flow'>

export function FlowEdge({ id, data, selected }: EdgeProps<FlowEdgeType>) {
  const { lod, animate, schematic, euro, currency } = useContext(FactoryContext)
  const t = useT()
  if (!data) return null

  const zero = !data.quantity
  const w = data.width
  const shape = data.shape
  // Schéma : trait gris = flux nul ou sans valeur, tirets = perte. La couleur et la pointe suffisent, sans transparence.
  const color = schematic && zero ? 'var(--line-strong)' : data.color
  const dash = schematic ? (data.isLoss ? '7 4' : undefined) : provenanceDash(data.estimatedShare, w, zero)
  const opacity = data.dimmed ? 0.12 : schematic ? 1 : zero ? 0.4 : data.isLoss ? 0.72 : 0.95
  const active = data.highlighted || selected
  const showLabel = !data.dimmed && (active || (!schematic && lod >= 2 && !zero))
  const asEuro = euro && data.valued
  // Coût négatif = argent reçu (surplus solaire racheté par le réseau) : écrit « +0,60 € », en vert.
  const earned = data.valued && data.cost !== null && data.cost < -MONEY_EPS
  const money = earned ? <span className="gain">{fmtGain(data.cost, currency)}</span> : fmtMoney(data.cost, currency)
  // Provenance : estimé = tirets, mixte = tirets plus courts et plus espacés ; mesuré (part nulle ou absente) = trait plein, comme avant.
  const share = data.estimatedShare
  const estimated = hasEstimate(share)

  return (
    <>
      {estimated && <title>{estimateTitle(share)}</title>}
      <BaseEdge
        id={id}
        path={shape.d}
        interactionWidth={18}
        style={{ stroke: color, strokeWidth: w, opacity, strokeLinecap: 'butt', strokeDasharray: dash, fill: 'none' }}
      />
      <polygon points={shape.arrow} style={{ fill: color }} opacity={opacity} className="edge-arrow" />
      {animate && !zero && !data.dimmed && (
        <path d={shape.d} className="flow-dash" style={{ strokeWidth: Math.max(1.4, Math.min(w * 0.32, 3.4)) }} />
      )}
      {showLabel && (
        <EdgeLabelRenderer>
          <div className={`edge-label${data.isLoss ? ' is-loss' : ''}`} style={{ transform: `translate(-50%, -50%) translate(${shape.mid.x}px, ${shape.mid.y}px)` }}>
            <span className="dot" style={{ background: data.color }} />
            <Prov share={share}>{asEuro ? money : fmtQty(data.quantity, data.unit)}</Prov>
            {data.valued && !asEuro && active && <em><Prov share={share}>{money}</Prov></em>}
            {asEuro && active && <em>{fmtEstQty(data.quantity, data.unit, share)}</em>}
            {active && isMixed(share) && <em><ShareNote share={share} /></em>}
            {data.isLoss && <em>{t('edge.loss')}</em>}
            {data.count > 1 && <em>{t('edge.flows', { n: data.count })}</em>}
          </div>
        </EdgeLabelRenderer>
      )}
    </>
  )
}
