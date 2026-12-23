import {
  Background, BackgroundVariant, Controls, MiniMap, ReactFlow, ReactFlowProvider, useReactFlow, useStore,
  type Edge, type Node, type NodeTypes, type EdgeTypes,
} from '@xyflow/react'
import '@xyflow/react/dist/base.css'
import { Coins, Hash, TrendingDown } from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useGraph } from '../../api/queries'
import type { GraphEdge, GraphResponse, SiteInfo } from '../../api/types'
import { ErrorText } from '../../components/ErrorText'
import { Icon } from '../../components/Icon'
import { RichText, useLang, useT } from '../../i18n'
import { useFilters } from '../../state/filters'
import { useTheme } from '../../state/theme'
import { hasEstimate } from '../../lib/provenance'
import { FactoryContext, type Lod } from './context'
import { useProject } from '../../state/project'
import { readView, useRemembered, writeView } from '../../state/remember'
import { replaceHash, useRoute } from '../../state/route'
import { useIsCompact } from '../../lib/useMedia'
import { schemaSymbol } from '../../lib/symbols'
import { ViewMenu } from './ViewMenu'
import { DetailPanel, type Selection } from './DetailPanel'
import { FlowEdge, type FlowEdgeType } from './edge'
import { pointNear, routeShape } from './geometry'
import { computeLayout, type LayoutResult } from './layout'
import {
  SCHEMA_LINE, aggregateEdges, buildStructure, chipsByNode, entityNodeId, groupNodeId, nodeMoney, nodeRoles, widthScale, type Structure,
} from './model'
import { EntityNode, ZoneNode, type EntityNodeType, type ZoneNodeType } from './nodes'

const nodeTypes: NodeTypes = { entity: EntityNode, zone: ZoneNode }
const edgeTypes: EdgeTypes = { flow: FlowEdge }
const NONE: readonly string[] = []
/** Cadrage gardé d'une visite à l'autre ; `key` = le dessin auquel il correspond (un autre dessin est recadré en entier). */
interface SavedViewport { key: string; x: number; y: number; zoom: number }

const selectLod = (s: { transform: [number, number, number] }): Lod => (s.transform[2] < 0.42 ? 0 : s.transform[2] < 0.9 ? 1 : 2)

/** Identifie la structure du diagramme : change avec la langue (les noms de zones sont dans les libellés et dans la taille des boîtes). */
function structureKey(g: GraphResponse, lang: string): string {
  return lang + '!' + g.nodes.map((n) => `${n.code}:${n.zone}:${n.storage ? 's' : ''}:${n.name}`).join('|') +
    '#' + g.zones.map((z) => `${z.code}:${z.parent_code}:${z.name}`).join('|')
}

function Canvas({ site }: { site: SiteInfo }) {
  const t = useT()
  const { lang } = useLang()
  const { at, span, hiddenEntities, setHiddenEntities, hiddenResources, showLosses, setShowLosses, animate, setAnimate, schematic, setSchematic, direction, setDirection, euro, setEuro } = useFilters()
  const { project } = useProject()
  const graphQ = useGraph(at, span)
  const graph = graphQ.data
  const rf = useReactFlow()
  const { resolved } = useTheme()
  const zoomLod = useStore(selectLod)
  const compact = useIsCompact()
  // En vue schématique les symboles restent lisibles de loin : on ne descend pas sous le niveau 1.
  const lod: Lod = schematic ? (Math.max(1, zoomLod) as Lod) : zoomLod

  const [collapsedList, setCollapsedList] = useRemembered<readonly string[]>('usine.collapsed', NONE)
  const collapsed = useMemo<ReadonlySet<string>>(() => new Set(collapsedList), [collapsedList])
  const [selection, setSelection] = useRemembered<Selection | null>('usine.selection', null)
  const [hover, setHover] = useState<string | null>(null)
  const [layout, setLayout] = useState<LayoutResult | null>(null)

  const sKey = graph ? structureKey(graph, lang) : ''
  const structure: Structure | null = useMemo(
    () => (graph ? buildStructure(graph.nodes, graph.zones) : null),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [sKey],
  )

  // Ressources valorisées en euros (électricité) et leur fiche.
  const valued = useMemo<ReadonlySet<string>>(
    () => new Set((graph?.resources ?? []).filter((r) => r.valuation === 'tariff').map((r) => r.code)),
    [graph],
  )
  const resourceMap = useMemo(() => new Map((graph?.resources ?? []).map((r) => [r.code, r])), [graph])

  // Tous les flux, sans filtre : sert au placement et à l'échelle des épaisseurs (stables quand on filtre).
  const allEdges = useMemo(
    () => (graph && structure ? aggregateEdges(graph.edges, structure, collapsed, () => true, valued) : []),
    [graph, structure, collapsed, valued],
  )
  const layoutKey = `${schematic ? 'S' : 'D'}${direction}@${sKey}@${[...collapsed].sort().join(',')}@${allEdges.map((e) => e.id).sort().join(';')}`
  const latest = useRef({ structure, collapsed, allEdges, direction, schematic })
  latest.current = { structure, collapsed, allEdges, direction, schematic }

  useEffect(() => {
    const { structure: s, collapsed: c, allEdges: e, direction: dir, schematic: sch } = latest.current
    if (!s || e.length === 0) return
    let cancelled = false
    computeLayout(s, c, e, chipsByNode(e), dir, sch).then((r) => { if (!cancelled) setLayout(r) })
    return () => { cancelled = true }
  }, [layoutKey])

  const accept = useCallback(
    (e: GraphEdge) =>
      !hiddenEntities.has(e.from_entity) && !hiddenEntities.has(e.to_entity) && !hiddenResources.has(e.resource) && (showLosses || !e.is_loss),
    [hiddenEntities, hiddenResources, showLosses],
  )
  const shown = useMemo(
    () => (graph && structure ? aggregateEdges(graph.edges, structure, collapsed, accept, valued) : []),
    [graph, structure, collapsed, accept, valued],
  )
  const widthOf = useMemo(() => (schematic ? () => SCHEMA_LINE : widthScale(allEdges)), [allEdges, schematic])
  const chips = useMemo(() => chipsByNode(shown), [shown])

  const unitOf = useMemo(() => new Map((graph?.resources ?? []).map((r) => [r.code, r.unit])), [graph])
  const roles = useMemo(() => nodeRoles(graph ?? { nodes: [], zones: [], edges: [] }), [graph])
  const graphNodes = useMemo(() => new Map((graph?.nodes ?? []).map((n) => [n.code, n])), [graph])

  const entityShown = useCallback((code: string) => !hiddenEntities.has(code), [hiddenEntities])
  const groupShown = useCallback(
    (gid: string) => structure?.groups.get(gid)?.all.some(entityShown) ?? false,
    [structure, entityShown],
  )

  // Nœud mis en avant : survol, sinon sélection (si elle est encore dessinée : un équipement supprimé ou replié ne grise pas tout le reste).
  const focusNode = hover ?? (selection?.type === 'node' && layout?.nodes.some((n) => n.id === selection.id) ? selection.id : null)
  const focusEdge = selection?.type === 'edge' ? shown.find((e) => e.id === selection.id) : undefined
  const neighbours = useMemo(() => {
    if (!focusNode && !focusEdge) return null
    const set = new Set<string>()
    if (focusNode) {
      set.add(focusNode)
      for (const e of shown) if (e.source === focusNode || e.target === focusNode) { set.add(e.source); set.add(e.target) }
    }
    if (focusEdge) { set.add(focusEdge.source); set.add(focusEdge.target) }
    return set
  }, [focusNode, focusEdge, shown])

  const rfNodes = useMemo<Node[]>(() => {
    if (!layout || !structure) return []
    return layout.nodes.map((n): Node => {
      const base = { id: n.id, position: { x: n.x, y: n.y }, parentId: n.parent ?? undefined, width: n.w, height: n.h }
      if (n.kind === 'zone') {
        const g = structure.groups.get(n.ref)!
        const depth = (g.parent && structure.groups.has(g.parent) ? 1 : 0) as number
        return {
          ...base, type: 'zone', draggable: false, selectable: false, focusable: false, hidden: !groupShown(n.ref),
          data: { label: g.label, groupId: n.ref, depth, count: g.all.filter(entityShown).length, dimmed: false },
        } satisfies ZoneNodeType
      }
      if (n.kind === 'collapsed') {
        const g = structure.groups.get(n.ref)!
        return {
          ...base, type: 'entity', zIndex: 1000, hidden: !groupShown(n.ref),
          data: {
            kind: 'group', label: g.label, groupId: n.ref, memberCount: g.all.length, chips: chips.get(n.id) ?? [], storage: null,
            active: (chips.get(n.id) ?? []).some((c) => (c.quantity ?? 0) > 0),
            dimmed: neighbours !== null && !neighbours.has(n.id), selected: focusNode === n.id,
          },
        } satisfies EntityNodeType
      }
      const gn = graphNodes.get(n.ref)
      const money = nodeMoney(chips.get(n.id) ?? [], roles.isOrigin(n.ref))
      const storage = gn?.storage?.[0] ?? null
      const boundary = roles.boundary(n.ref)
      return {
        ...base, type: 'entity', zIndex: 1000, hidden: !entityShown(n.ref),
        data: {
          kind: 'entity', external: boundary !== null, origin: roles.isOrigin(n.ref), label: gn?.name ?? n.ref, iconName: gn?.display?.icon,
          symbol: schemaSymbol(gn?.display?.icon, { boundary, stock: storage ? (resourceMap.get(storage.resource)?.category === 'material' ? 'material' : 'other') : null }),
          chips: chips.get(n.id) ?? [], storage,
          active: (chips.get(n.id) ?? []).some((c) => (c.quantity ?? 0) > 0),
          storageUnit: storage ? unitOf.get(storage.resource) : undefined, gain: money.gain, revenue: money.revenue,
          dimmed: neighbours !== null && !neighbours.has(n.id), selected: selection?.type === 'node' && selection.id === n.id,
        },
      } satisfies EntityNodeType
    })
  }, [layout, structure, chips, graphNodes, roles, unitOf, resourceMap, neighbours, selection, focusNode, entityShown, groupShown])

  // React Flow ajoute à une flèche le niveau du nœud qu'elle touche (1000) : une valeur négative la garde SOUS les symboles ; les grises tout au fond.
  const rfEdges = useMemo<Edge[]>(() => {
    if (!layout) return []
    return shown.flatMap((e): FlowEdgeType[] => {
      const route = layout.routes.get(e.id)
      const width = widthOf(e)
      if (!route) return []
      // Schéma : la conduite commence SOUS le symbole (qui la cache), pour toucher son dessin même quand il ne remplit pas toute la case.
      const line = schematic ? [direction === 'DOWN' ? { ...route[0], y: route[0].y - 20 } : { ...route[0], x: route[0].x - 20 }, ...route.slice(1)] : route
      const shape = routeShape(line, schematic ? 6 : 14, 6 + width, 3.5 + width * 0.62)
      if (!shape) return []
      const connected = focusNode !== null && (e.source === focusNode || e.target === focusNode)
      if (schematic && connected) shape.mid = pointNear(route, e.source === focusNode ? 'end' : 'start', 44)
      const isSel = focusEdge?.id === e.id
      return [{
        id: e.id, type: 'flow', source: e.source, target: e.target, zIndex: !schematic ? 500 : e.quantity ? -40 : -50, selected: isSel,
        data: {
          color: e.color, width, quantity: e.quantity, cost: e.cost, valued: e.valued, unit: e.unit, isLoss: e.isLoss, count: e.count, estimatedShare: e.estimatedShare,
          dimmed: (focusNode !== null || focusEdge !== undefined) && !connected && !isSel,
          highlighted: connected || isSel, shape,
        },
      }]
    })
  }, [layout, shown, widthOf, focusNode, focusEdge, schematic, direction])

  // Cadrage : à l'arrivée d'un nouveau placement et quand la sélection de machines change.
  const visibleIds = useMemo(
    () => (layout?.nodes ?? []).filter((n) => n.kind !== 'zone' && (n.kind === 'collapsed' ? groupShown(n.ref) : entityShown(n.ref))).map((n) => n.id),
    [layout, groupShown, entityShown],
  )
  const fitKey = `${layoutKey}|${[...hiddenEntities].sort().join(',')}`
  const firstFit = useRef(true)
  const idsRef = useRef(visibleIds)
  // Téléphone : le schéma entier y serait illisible, on s'ouvre sur la première zone de l'usine (le bouton de cadrage montre le reste).
  const firstZone = compact && schematic && hiddenEntities.size === 0
    ? [...(structure?.groups.values() ?? [])].find((g) => g.entities.length > 0 && roles.boundary(g.entities[0]) === null) : undefined
  const zoneIds = new Set(firstZone?.all.map(entityNodeId))
  const inZone = visibleIds.filter((id) => zoneIds.has(id))
  idsRef.current = inZone.length > 0 ? inZone : visibleIds
  // Lien vers un équipement (`#/usine?entity=code`, depuis la documentation) : on le sélectionne, son panneau s'ouvre et le cadrage se fait sur lui
  // et ses voisins. Tant que ce cadrage n'est pas fait, le cadrage général attend (sinon il le défait).
  const [route] = useRoute()
  const wanted = route.name === 'usine' ? route.params.get('entity') : null
  const focused = useRef<string | null>(null)
  const focusPending = wanted !== null && focused.current !== wanted
  useEffect(() => {
    if (!wanted || focused.current === wanted || !layout || !graph) return
    if (!graphNodes.has(wanted)) { focused.current = wanted; return }                  // équipement inconnu ou retiré : on affiche l'usine entière
    if (hiddenEntities.has(wanted)) {                                                    // masqué par un filtre : on le réaffiche
      const next = new Set(hiddenEntities)
      next.delete(wanted)
      setHiddenEntities(next)
      return
    }
    const id = entityNodeId(wanted)
    const around = new Set<string>([id])
    for (const e of shown) if (e.source === id || e.target === id) { around.add(e.source); around.add(e.target) }
    const timer = window.setTimeout(() => {
      if (!rf.getNode(id)) { focused.current = wanted; return }
      focused.current = wanted
      setSelection({ type: 'node', id })
      replaceHash('usine')                       // un rechargement garde ce qu'on regarde alors, sans revenir à l'équipement du lien
      rf.fitView({ nodes: [...around].filter((n) => rf.getNode(n)).map((n) => ({ id: n })), padding: 0.3, maxZoom: 1.3, duration: firstFit.current ? 0 : 600 })
      firstFit.current = false
    }, 150)
    return () => window.clearTimeout(timer)
  }, [wanted, layout, graph, graphNodes, hiddenEntities, setHiddenEntities, shown, rf, setSelection])
  const fitKeyRef = useRef(fitKey)
  fitKeyRef.current = fitKey
  useEffect(() => {
    if (!layout || focusPending) return
    const ids = idsRef.current
    if (ids.length === 0) return
    const timer = window.setTimeout(() => {
      const saved = firstFit.current ? readView<SavedViewport | null>('usine.viewport', null) : null
      if (saved?.key === fitKey) {
        void rf.setViewport(saved)
        firstFit.current = false
        return
      }
      rf.fitView({ nodes: ids.map((id) => ({ id })), padding: 0.08, maxZoom: 1.1, duration: firstFit.current ? 0 : 450 })
      firstFit.current = false
    }, 80)
    return () => window.clearTimeout(timer)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fitKey, layout, focusPending])

  const toggleGroup = useCallback((gid: string) => {
    setSelection(null)
    setCollapsedList((prev) => (prev.includes(gid) ? prev.filter((g) => g !== gid) : [...prev, gid]))
  }, [setSelection, setCollapsedList])
  const focusGroup = useCallback((gid: string) => {
    const g = structure?.groups.get(gid)
    if (!g) return
    const ids = g.all.filter(entityShown).map(entityNodeId)
    rf.fitView({ nodes: (ids.length ? ids : [groupNodeId(gid)]).map((id) => ({ id })), padding: 0.2, maxZoom: 1.6, duration: 600 })
  }, [structure, rf, entityShown])
  const currency = graph?.currency ?? site.currency
  const ctx = useMemo(
    () => ({ lod, animate, schematic, direction, euro: euro && valued.size > 0, byDay: span === 'day', currency, resources: resourceMap, onToggleGroup: toggleGroup, onFocusGroup: focusGroup }),
    [lod, animate, schematic, direction, euro, valued, span, currency, resourceMap, toggleGroup, focusGroup],
  )

  // Au moins un flux affiché est estimé (en tout ou en partie) : la note du bas explique « ≈ ».
  const anyEstimated = shown.some((e) => hasEstimate(e.estimatedShare))

  const nothing = graph && graph.edges.length === 0
  // Hors des heures de production (dimanche, nuit) presque tous les flux sont à zéro : on le dit, pour que ça ne ressemble pas à une panne.
  const activeShare = allEdges.length === 0 ? 1 : allEdges.filter((e) => (e.quantity ?? 0) > 0).length / allEdges.length
  // Aucune valeur du tout à cette heure (usine sans mesure, heure non encore reçue) : ce n'est pas « l'arrêt », c'est l'absence de données.
  const anyValue = allEdges.some((e) => e.quantity !== null && e.quantity !== undefined)
  const quiet = !!graph && graph.at !== null && !nothing && anyValue && activeShare < 0.4 && span === 'hour'   // sans mesure (projet neuf) : pas d'heure à changer ; une journée entière n'est jamais « à l'arrêt » faute d'heure choisie

  return (
    <div className={`factory lod-${lod}${schematic ? ' is-schematic' : ''}`}>
      {/* La zone du diagramme commence sous la bande des euros et la rangée de boutons (React Flow impose height:100% en ligne). */}
      <div className="canvas-area">
      <FactoryContext.Provider value={ctx}>
        <ReactFlow
          nodes={rfNodes}
          edges={rfEdges}
          colorMode={resolved}
          nodeTypes={nodeTypes}
          edgeTypes={edgeTypes}
          minZoom={0.12}
          maxZoom={2.5}
          nodesConnectable={false}
          nodesDraggable={false}
          elementsSelectable
          elevateEdgesOnSelect={!schematic}
          zoomOnDoubleClick={false}
          onNodeClick={(_, n) => { if (n.type === 'entity') setSelection({ type: 'node', id: n.id }) }}
          onEdgeClick={(_, e) => setSelection({ type: 'edge', id: e.id })}
          onMoveEnd={(_, v) => { if (!firstFit.current) writeView('usine.viewport', { key: fitKeyRef.current, x: v.x, y: v.y, zoom: v.zoom }) }}
          onPaneClick={() => setSelection(null)}
          onNodeMouseEnter={(_, n) => { if (n.type === 'entity') setHover(n.id) }}
          onNodeMouseLeave={() => setHover(null)}
          proOptions={{ hideAttribution: false }}
          aria-label={t('factory.diagram')}
        >
          <Background variant={BackgroundVariant.Dots} gap={26} size={1.4} className="rf-bg" />
          <Controls showInteractive={false} position="bottom-left" />
          <MiniMap pannable zoomable className="rf-minimap" nodeStrokeWidth={2}
            nodeColor={(n) => (n.type === 'zone' ? 'transparent' : 'var(--minimap-node)')} maskColor="var(--minimap-mask)" />
        </ReactFlow>
      </FactoryContext.Provider>
      </div>

      <div className="canvas-tools">
        {valued.size > 0 && (
          <div className="seg" role="group" aria-label={t('factory.unit.label')}>
            <button className={!euro ? 'is-on' : ''} aria-pressed={!euro} aria-label={t('factory.unit.quantities')} onClick={() => setEuro(false)} title={t('factory.unit.quantities.hint')}><Icon icon={Hash} size={15} /><span className="lbl">{t('factory.unit.quantities')}</span></button>
            <button className={euro ? 'is-on' : ''} aria-pressed={euro} aria-label={t('factory.unit.euros')} onClick={() => setEuro(true)} title={t('factory.unit.euros.hint')}><Icon icon={Coins} size={15} /><span className="lbl">{t('factory.unit.euros')}</span></button>
          </div>
        )}
        <button className={`btn tool-toggle${showLosses ? ' is-on' : ''}`} aria-pressed={showLosses} onClick={() => setShowLosses(!showLosses)} title={t('filter.losses.hint')}>
          <Icon icon={TrendingDown} size={15} /><span className="lbl">{t('filter.losses')}</span>
        </button>
        <ViewMenu direction={direction} setDirection={setDirection} schematic={schematic} setSchematic={setSchematic} animate={animate} setAnimate={setAnimate}
          canExpand={collapsed.size > 0} canCollapse={!!structure && !structure.roots.every((r) => collapsed.has(r))}
          onExpandAll={() => { setSelection(null); setCollapsedList(NONE) }}
          onCollapseAll={() => { setSelection(null); if (structure) setCollapsedList(structure.roots) }} />
      </div>

      <div className="legend-note" aria-hidden="true">
        {schematic ? `${t('factory.note.schematic')} ` : ''}{euro && valued.size > 0 ? `${t(span === 'day' ? 'factory.note.euroDay' : 'factory.note.euro')} ` : ''}{schematic ? '' : t('factory.note.width')}{anyEstimated ? ` ${t('prov.legend')}` : ''}
      </div>

      {!layout && !nothing && <div className="overlay-msg">{t('factory.computing')}</div>}
      {nothing && <div className="overlay-msg">{t(project !== null ? 'project.noFlows' : 'factory.noFlows')}</div>}
      {quiet && !graphQ.isError && (
        <div className="overlay-msg is-hint" role="status">
          <RichText k="factory.quiet" values={{
            where: <><span className="hint-wide">{t('factory.quiet.above')}</span><span className="hint-narrow">{t('factory.quiet.menu')}</span></>,
          }} />
        </div>
      )}
      {graphQ.isError && <div className="overlay-msg is-error"><ErrorText error={graphQ.error} /></div>}

      <DetailPanel
        site={site}
        graph={graph ?? null}
        selection={selection}
        structure={structure}
        edges={allEdges}
        onClose={() => setSelection(null)}
        onToggleGroup={toggleGroup}
      />
    </div>
  )
}

export function FactoryView(props: { site: SiteInfo }) {
  return (
    <ReactFlowProvider>
      <Canvas {...props} />
    </ReactFlowProvider>
  )
}
