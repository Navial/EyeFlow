import { SankeyChart } from 'echarts/charts'
import * as echarts from 'echarts/core'
import { CanvasRenderer } from 'echarts/renderers'
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type RefObject } from 'react'
import { Icon } from '../../components/Icon'
import { Prov, ProvenanceBadge, ShareNote } from '../../components/Provenance'
import { useT } from '../../i18n'
import { fmtMoney, fmtPercent, fmtQty, fmtUnitPrice } from '../../lib/format'
import { resourceIcon } from '../../lib/icons'
import { fmtEstQty, hasEstimate, isMixed } from '../../lib/provenance'
import { useIconColor, type ResolvedTheme } from '../../state/theme'
import { CENTER_ID, type SankeyLink, type SankeyModel, type SankeyNode } from './buildSankey'
import { buildSankeyOption, sankeyLayout } from './sankeyOption'

echarts.use([SankeyChart, CanvasRenderer])

type Tip = { kind: 'link' | 'node'; id: string; x: number; y: number }

interface Props {
  model: SankeyModel
  theme: ResolvedTheme
  currency: string
  /** Un clic sur un voisin sélectionnable recentre le diagramme sur lui. */
  onSelect: (entity: string) => void
}

/** Position d'un évènement ECharts dans le conteneur du graphique (souris ou toucher). */
function eventPoint(p: unknown): { x: number; y: number } | null {
  const e = (p as { event?: { offsetX?: number; offsetY?: number } }).event
  return e && typeof e.offsetX === 'number' && typeof e.offsetY === 'number' ? { x: e.offsetX, y: e.offsetY } : null
}

export function MachineSankey({ model, theme, currency, onSelect }: Props) {
  const t = useT()
  const tint = useIconColor()
  const wrap = useRef<HTMLDivElement>(null)
  const host = useRef<HTMLDivElement>(null)
  const chart = useRef<echarts.ECharts | null>(null)
  const [width, setWidth] = useState(0)
  const [tip, setTip] = useState<Tip | null>(null)
  const latest = useRef({ model, onSelect })
  latest.current = { model, onSelect }

  // Les largeurs de texte se mesurent avec la police du diagramme : on recalcule quand les polices web sont chargées.
  const [fontsReady, setFontsReady] = useState(0)
  useEffect(() => { void document.fonts?.ready.then(() => setFontsReady((n) => n + 1)) }, [])

  const layout = useMemo(() => sankeyLayout(width || 800, model), [width, model])
  const option = useMemo(
    () => buildSankeyOption({ model, theme, layout, tint, dpr: typeof window === 'undefined' ? 1 : window.devicePixelRatio || 1, noPriceLabel: t('sankey.noPrice.label') }),
    [model, theme, layout, tint, fontsReady, t],
  )

  useEffect(() => {
    if (!host.current) return
    const c = echarts.init(host.current, undefined, { renderer: 'canvas' })
    chart.current = c
    const measure = () => {
      if (!host.current) return
      setWidth(host.current.clientWidth)
      c.resize()
    }
    measure()
    const ro = new ResizeObserver(measure)
    ro.observe(host.current)

    const at = (p: unknown, kind: 'link' | 'node', id: string) => {
      const pt = eventPoint(p)
      if (pt) setTip({ kind, id, ...pt })
    }
    const idOf = (p: { dataType?: string; data?: { id?: string; name?: string } }): { kind: 'link' | 'node'; id: string } | null => {
      if (p.dataType === 'edge' && p.data?.id) return { kind: 'link', id: p.data.id }
      if (p.dataType === 'node' && p.data?.name) return { kind: 'node', id: p.data.name }
      return null
    }
    const track = (p: unknown) => {
      const hit = idOf(p as Parameters<typeof idOf>[0])
      if (hit) at(p, hit.kind, hit.id)
    }
    c.on('mouseover', track)
    c.on('mousemove', track)
    c.on('mouseout', () => setTip(null))
    c.on('globalout', () => setTip(null))
    c.on('click', (p) => {
      const hit = idOf(p as Parameters<typeof idOf>[0])
      if (!hit) return
      if (hit.kind === 'node') {
        const node = latest.current.model.nodes.find((n) => n.id === hit.id)
        if (node?.selectable) {
          setTip(null)
          latest.current.onSelect(node.entity)
          return
        }
      }
      track(p) // toucher : l'infobulle reste affichée jusqu'au prochain toucher
    })
    // Toucher dans le vide : on ferme l'infobulle.
    c.getZr().on('click', (e: { target?: unknown }) => { if (!e.target) setTip(null) })
    return () => { ro.disconnect(); c.dispose(); chart.current = null }
  }, [])

  useEffect(() => {
    setTip(null)
    chart.current?.setOption(option, { notMerge: true })
  }, [option])

  const nodeCursor = tip?.kind === 'node' && model.nodes.find((n) => n.id === tip.id)?.selectable
  return (
    <div className="sk-wrap" ref={wrap}>
      <div ref={host} className="sk-chart" role="img" aria-label={t('sankey.aria', { name: model.center.name })}
        style={{ height: layout.height, cursor: nodeCursor ? 'pointer' : 'default' }} />
      {tip && <SankeyTip tip={tip} model={model} currency={currency} wrap={wrap} />}
    </div>
  )
}

/** Infobulle : un lien (ressource, quantité, part, euros) ou un nœud (ses flux, ou le bilan de la machine). */
function SankeyTip({ tip, model, currency, wrap }: { tip: Tip; model: SankeyModel; currency: string; wrap: RefObject<HTMLDivElement | null> }) {
  const ref = useRef<HTMLDivElement>(null)
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null)
  useLayoutEffect(() => {
    const box = ref.current, area = wrap.current
    if (!box || !area) return
    const W = area.clientWidth, H = area.clientHeight, w = box.offsetWidth, h = box.offsetHeight
    let left = tip.x + 16
    if (left + w > W - 4) left = tip.x - 16 - w
    let top = tip.y + 16
    if (top + h > H - 4) top = tip.y - 16 - h
    setPos({ left: Math.max(4, Math.min(left, W - w - 4)), top: Math.max(4, top) })
  }, [tip.x, tip.y, tip.id, tip.kind, wrap])

  const link = tip.kind === 'link' ? model.links.find((l) => l.id === tip.id) : undefined
  const node = tip.kind === 'node' ? model.nodes.find((n) => n.id === tip.id) : undefined
  if (!link && !node) return null
  return (
    <div ref={ref} className="sk-tip" role="status" style={pos ? { left: pos.left, top: pos.top } : { left: tip.x, top: tip.y, visibility: 'hidden' }}>
      {link ? <LinkTip link={link} model={model} currency={currency} /> : <NodeTip node={node!} model={model} />}
    </div>
  )
}

function ResourceHead({ code, model }: { code: string; model: SankeyModel }) {
  const tint = useIconColor()
  const r = model.groups.find((g) => g.resource.code === code)?.resource
  if (!r) return <b>{code}</b>
  return (
    <div className="sk-tip-res">
      <span className="sk-tip-ico" style={{ color: tint(r.color) }}><Icon icon={resourceIcon(r)} size={15} stroke={2.1} /></span>
      <b>{r.name}</b>
    </div>
  )
}

function LinkTip({ link, model, currency }: { link: SankeyLink; model: SankeyModel; currency: string }) {
  const t = useT()
  const per = link.unitPriceAvg === null ? null : fmtUnitPrice(link.unitPriceAvg, currency, link.unit)
  return (
    <>
      <ResourceHead code={link.resource} model={model} />
      {link.isLoss && <span className="sk-tip-badge">{t('io.loss')}</span>}
      <dl className="sk-tip-kv">
        <dt>{t('sankey.tip.from')}</dt><dd>{link.fromName}</dd>
        <dt>{t('sankey.tip.to')}</dt><dd>{link.toName}</dd>
        <dt>{t('sankey.tip.quantity')}</dt>
        <dd><b><Prov share={link.estimatedShare}>{fmtQty(link.total, link.unit)}</Prov></b> <span className="muted">{t('sankey.tip.hours', { n: link.hours })}</span></dd>
        <dt>{t(link.direction === 'in' ? 'sankey.tip.shareIn' : 'sankey.tip.shareOut')}</dt>
        <dd>{link.share === null ? '—' : fmtPercent(link.share)}</dd>
        {!link.priced && <><dt>{t('sankey.tip.value')}</dt><dd className="sk-tip-warn"><b>{t('sankey.noPrice.tip')}</b></dd></>}
        {link.cost !== null && (
          <>
            <dt>{t('sankey.tip.value')}</dt>
            <dd><b><Prov share={link.estimatedShare}>{fmtMoney(link.cost, currency)}</Prov></b>{per && <span className="muted sk-tip-price"><span className="sk-tip-sep"> · </span>{t('sankey.tip.price')} {per}</span>}</dd>
          </>
        )}
        {hasEstimate(link.estimatedShare) && (
          <>
            <dt>{t('prov.source')}</dt>
            <dd><ProvenanceBadge mode="measured" share={link.estimatedShare} />{isMixed(link.estimatedShare) && <ShareNote share={link.estimatedShare} block />}</dd>
          </>
        )}
        {link.uncostedHours > 0 && <><dt /><dd className="muted">{t('sankey.tip.noPrice', { n: link.uncostedHours })}</dd></>}
      </dl>
    </>
  )
}

function NodeTip({ node, model }: { node: SankeyNode; model: SankeyModel }) {
  const t = useT()
  const isCenter = node.id === CENTER_ID
  // Machine : son bilan par ressource (tous flux, avant filtres) ; voisin : les flux qui le relient à la machine.
  const lines = isCenter
    ? model.groups.flatMap((g) => [
      ...(g.resource.totalIn > 0 ? [{ key: `${g.resource.code}-in`, res: g.resource.code, label: t('io.input'), value: fmtEstQty(g.resource.totalIn, g.resource.unit, g.resource.shareIn) }] : []),
      ...(g.resource.totalOut > 0 ? [{ key: `${g.resource.code}-out`, res: g.resource.code, label: t('io.output'), value: fmtEstQty(g.resource.totalOut, g.resource.unit, g.resource.shareOut) }] : []),
    ])
    : model.links.filter((l) => l.entity === node.entity && l.direction === node.side)
      .map((l) => ({ key: l.id, res: l.resource, label: l.isLoss ? t('io.loss') : '', value: fmtEstQty(l.total, l.unit, l.estimatedShare) }))
  return (
    <>
      <div className="sk-tip-title">{node.name}</div>
      <ul className="sk-tip-lines">
        {lines.map((l) => (
          <li key={l.key}>
            <ResourceHead code={l.res} model={model} />
            <span>{l.label && <span className="muted">{l.label} </span>}<b>{l.value}</b></span>
          </li>
        ))}
      </ul>
      {node.selectable && <p className="sk-tip-hint muted">{t('sankey.tip.centre')}</p>}
    </>
  )
}

