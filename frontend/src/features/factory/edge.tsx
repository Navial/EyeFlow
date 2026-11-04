import { BaseEdge, EdgeLabelRenderer, type Edge, type EdgeProps } from '@xyflow/react'
import { useContext } from 'react'
import { useT } from '../../i18n'
import { fmtGain, fmtMoney, fmtQty } from '../../lib/format'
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
  const opacity = data.dimmed ? 0.12 : zero ? 0.4 : data.isLoss ? 0.72 : 0.95
  const active = data.highlighted || selected
  const showLabel = !data.dimmed && (active || (!schematic && lod >= 2 && !zero))
  const asEuro = euro && data.valued
  // Coût négatif = argent reçu (surplus solaire racheté par le réseau) : écrit « +0,60 € », en vert.
  const earned = data.valued && data.cost !== null && data.cost < -MONEY_EPS
  const money = earned ? <span className="gain">{fmtGain(data.cost, currency)}</span> : fmtMoney(data.cost, currency)

  return (
    <>
      <BaseEdge
        id={id}
        path={shape.d}
        interactionWidth={18}
        style={{ stroke: data.color, strokeWidth: w, opacity, strokeLinecap: 'butt', strokeDasharray: zero ? '5 5' : undefined, fill: 'none' }}
      />
      <polygon points={shape.arrow} fill={data.color} opacity={opacity} className="edge-arrow" />
      {animate && !zero && !data.dimmed && (
        <path d={shape.d} className="flow-dash" style={{ strokeWidth: Math.max(1.4, Math.min(w * 0.32, 3.4)) }} />
      )}
      {showLabel && (
        <EdgeLabelRenderer>
          <div className={`edge-label${data.isLoss ? ' is-loss' : ''}`} style={{ transform: `translate(-50%, -50%) translate(${shape.mid.x}px, ${shape.mid.y}px)` }}>
            <span className="dot" style={{ background: data.color }} />
            {asEuro ? money : fmtQty(data.quantity, data.unit)}
            {data.valued && !asEuro && active && <em>{money}</em>}
            {asEuro && active && <em>{fmtQty(data.quantity, data.unit)}</em>}
            {data.isLoss && <em>{t('edge.loss')}</em>}
            {data.count > 1 && <em>{t('edge.flows', { n: data.count })}</em>}
          </div>
        </EdgeLabelRenderer>
      )}
    </>
  )
}
