/** Placement automatique du schéma avec ELK (algorithme en couches, zones imbriquées). */
import type { ElkNode, ElkExtendedEdge } from 'elkjs/lib/elk-api'
import type { Point, Rect } from './geometry'
import {
  NODE_W, SCHEMA_SIZE, entityNodeId, groupNodeId, nodeHeight, schemaLabel, type Chip, type DisplayEdge, type Structure,
} from './model'

export interface PlacedNode {
  id: string
  kind: 'entity' | 'collapsed' | 'zone'
  /** Identifiant du groupe (zone) ou code de l'entité. */
  ref: string
  /** Position relative au parent, comme l'attend React Flow. */
  x: number
  y: number
  w: number
  h: number
  parent: string | null
}

export interface LayoutResult {
  nodes: PlacedNode[]
  /** Rectangles en coordonnées absolues. */
  rects: Map<string, Rect>
  /** Tracé de chaque flèche (départ, coudes, arrivée), en coordonnées absolues, par identifiant de lien. */
  routes: Map<string, Point[]>
}

export type Direction = 'RIGHT' | 'DOWN'

let elkPromise: Promise<{ layout(g: ElkNode): Promise<ElkNode> }> | null = null
function getElk() {
  elkPromise ??= import('elkjs/lib/elk.bundled.js').then((m) => new m.default())
  return elkPromise
}

const GROUP_PADDING = '[top=58,left=16,bottom=16,right=16]'
const SCHEMA_PADDING = '[top=48,left=18,bottom=16,right=18]'

/**
 * Point d'attache d'une ressource sur un symbole : un seul par ressource et par sens (les pertes à part). Les flux qui partagent un point partagent
 * aussi leur tracé : une conduite sort de l'équipement puis se ramifie, au lieu d'une ligne par destination.
 */
const portId = (node: string, dir: 'in' | 'out', e: DisplayEdge) => `${node}|${dir}|${e.resource}|${e.isLoss ? 'p' : 'u'}`

export async function computeLayout(
  s: Structure, collapsed: ReadonlySet<string>, edges: DisplayEdge[], chips: Map<string, Chip[]>, direction: Direction = 'RIGHT',
  schematic = false,
): Promise<LayoutResult> {
  const nodeW = schematic ? SCHEMA_SIZE : NODE_W
  const roomy = collapsed.size > 0 && !schematic ? 24 : 0
  const down = direction === 'DOWN'
  const ports = new Map<string, Map<string, 'in' | 'out'>>()
  if (schematic) {
    for (const e of edges) {
      for (const [node, dir] of [[e.source, 'out'], [e.target, 'in']] as const) {
        const own = ports.get(node) ?? new Map<string, 'in' | 'out'>()
        ports.set(node, own.set(portId(node, dir, e), dir))
      }
    }
  }
  // Une zone repliée a un bouton « + » dans son en-tête : son titre passe à la ligne plus tôt (limite de 12 caractères au lieu de 19).
  const sizeOf = (id: string, gauge: boolean, label: string, nameLimit = 19): Partial<ElkNode> =>
    schematic ? symbolOf(id, label) : { width: NODE_W, height: nodeHeight(chips.get(id)?.length ?? 0, gauge, label, nameLimit) }

  // Le nom est une étiquette EXTÉRIEURE au symbole : ELK lui garde sa place, mais les conduites touchent le symbole et non le texte.
  const symbolOf = (id: string, label: string): Partial<ElkNode> => {
    const box = schemaLabel(label)
    return {
      width: SCHEMA_SIZE, height: SCHEMA_SIZE,
      labels: [{ text: label, width: box.width, height: box.height }],
      ports: [...(ports.get(id) ?? [])].map(([pid, dir]) => ({
        id: pid, width: 0, height: 0,
        layoutOptions: { 'elk.port.side': dir === 'in' ? (down ? 'NORTH' : 'WEST') : down ? 'SOUTH' : 'EAST' },
      })),
      layoutOptions: {
        'elk.portConstraints': 'FIXED_SIDE', 'elk.portAlignment.default': 'CENTER', 'elk.spacing.portPort': '9', 'elk.spacing.labelNode': '4',
        'elk.nodeLabels.placement': down ? 'OUTSIDE H_RIGHT V_CENTER' : 'OUTSIDE V_BOTTOM H_CENTER',
      },
    }
  }

  const entityLeaf = (code: string): ElkNode => {
    const id = entityNodeId(code)
    return { id, ...sizeOf(id, (s.nodes.get(code)?.storage?.length ?? 0) > 0, s.nodes.get(code)?.name ?? code) }
  }
  const buildGroup = (gid: string): ElkNode => {
    const g = s.groups.get(gid)!
    if (collapsed.has(gid)) return { id: groupNodeId(gid), ...sizeOf(groupNodeId(gid), false, g.label, 12) }
    return {
      id: groupNodeId(gid),
      layoutOptions: {
        'elk.padding': schematic ? SCHEMA_PADDING : GROUP_PADDING,
        // Largeur minimale : le titre de la zone (avec son compteur et son bouton) doit tenir sur une ligne.
        'elk.nodeSize.constraints': 'MINIMUM_SIZE',
        'elk.nodeSize.minimum': `(${Math.max(nodeW + 32, g.label.length * 9 + 96)}, 60)`,
      },
      children: [...g.children.map(buildGroup), ...g.entities.map(entityLeaf)],
    }
  }

  const children = [...s.roots.map(buildGroup), ...s.rootEntities.map(entityLeaf)]
  // Un tracé par lien (une ressource = une flèche) : ELK les écarte les unes des autres.
  const elkEdges: ElkExtendedEdge[] = edges.map((e) => ({ id: e.id, sources: [schematic ? portId(e.source, 'out', e) : e.source], targets: [schematic ? portId(e.target, 'in', e) : e.target] }))

  const graph: ElkNode = {
    id: 'root',
    layoutOptions: {
      'elk.algorithm': 'layered',
      'elk.direction': direction,
      'elk.hierarchyHandling': 'INCLUDE_CHILDREN',
      'elk.json.edgeCoords': 'ROOT',
      'elk.edgeRouting': 'ORTHOGONAL',
      'elk.padding': '[top=10,left=10,bottom=10,right=10]',
      // Des zones repliées sont de petites boîtes serrées : on les écarte davantage (le détail dépliera l'espace de lui-même).
      ...(schematic ? {
        'elk.spacing.nodeNode': '18',
        'elk.spacing.edgeEdge': '8',
        'elk.spacing.edgeNode': '12',
        'elk.layered.spacing.nodeNodeBetweenLayers': '30',
        'elk.layered.spacing.edgeNodeBetweenLayers': '14',
        'elk.layered.spacing.edgeEdgeBetweenLayers': '8',
      } : {
        'elk.spacing.nodeNode': String(26 + roomy),
        'elk.spacing.edgeEdge': '15',
        'elk.spacing.edgeNode': String(22 + roomy / 2),
        'elk.layered.spacing.nodeNodeBetweenLayers': String(58 + roomy * 5),
        'elk.layered.spacing.edgeNodeBetweenLayers': String(26 + roomy / 2),
        'elk.layered.spacing.edgeEdgeBetweenLayers': '15',
      }),
      'elk.spacing.componentComponent': String(40 + roomy),
      'elk.layered.crossingMinimization.strategy': 'LAYER_SWEEP',
      'elk.layered.nodePlacement.strategy': 'NETWORK_SIMPLEX',
      'elk.layered.considerModelOrder.strategy': 'NODES_AND_EDGES',
    },
    children,
    edges: elkEdges,
  }

  const elk = await getElk()
  const done = await elk.layout(graph)

  const nodes: PlacedNode[] = []
  const rects = new Map<string, Rect>()
  const walk = (n: ElkNode, parent: string | null, ox: number, oy: number) => {
    for (const c of n.children ?? []) {
      const x = c.x ?? 0, y = c.y ?? 0, w = c.width ?? nodeW, h = c.height ?? 60
      const isGroup = c.id.startsWith('g:')
      const hasKids = (c.children?.length ?? 0) > 0
      const ref = c.id.slice(2)
      nodes.push({ id: c.id, kind: isGroup ? (hasKids ? 'zone' : 'collapsed') : 'entity', ref, x, y, w, h, parent })
      rects.set(c.id, { x: ox + x, y: oy + y, w, h })
      walk(c, c.id, ox + x, oy + y)
    }
  }
  walk(done, null, 0, 0)

  // Les tracés sont lus partout dans l'arbre : ELK les attache au conteneur commun des deux extrémités.
  const routes = new Map<string, Point[]>()
  const collect = (n: ElkNode) => {
    for (const e of (n.edges ?? []) as ElkExtendedEdge[]) {
      const sec = e.sections?.[0]
      if (!sec) continue
      routes.set(e.id, [sec.startPoint, ...(sec.bendPoints ?? []), sec.endPoint].map((p) => ({ x: p.x, y: p.y })))
    }
    for (const c of n.children ?? []) collect(c)
  }
  collect(done)
  return { nodes, rects, routes }
}
