/** Géométrie des flèches : tracé orthogonal à coins arrondis calculé par ELK, pointe de flèche, milieu pour l'étiquette. */

export interface Point { x: number; y: number }
export interface Rect { x: number; y: number; w: number; h: number }

export interface EdgeShape {
  /** Tracé (s'arrête à la base de la pointe). */
  d: string
  /** Pointe de flèche (polygone). */
  arrow: string
  /** Point au milieu de la longueur du tracé, pour l'étiquette. */
  mid: Point
}

const dist = (a: Point, b: Point) => Math.hypot(b.x - a.x, b.y - a.y)

function dedupe(points: Point[]): Point[] {
  return points.filter((p, i) => i === 0 || dist(p, points[i - 1]) > 0.5)
}

export function polylineMid(points: Point[]): Point {
  const total = points.slice(1).reduce((a, p, i) => a + dist(points[i], p), 0)
  let left = total / 2
  for (let i = 1; i < points.length; i++) {
    const len = dist(points[i - 1], points[i])
    if (left <= len && len > 0) {
      const t = left / len
      return { x: points[i - 1].x + (points[i].x - points[i - 1].x) * t, y: points[i - 1].y + (points[i].y - points[i - 1].y) * t }
    }
    left -= len
  }
  return points[points.length - 1]
}

/** Point du tracé à `gap` px du départ ou de l'arrivée (au plus au milieu) : étiquette posée du côté propre à ce flux, hors de la conduite commune. */
export function pointNear(points: Point[], end: 'start' | 'end', gap: number): Point {
  const pts = end === 'start' ? points : [...points].reverse()
  const total = pts.slice(1).reduce((a, p, i) => a + dist(pts[i], p), 0)
  let left = Math.min(gap, total / 2)
  for (let i = 1; i < pts.length; i++) {
    const len = dist(pts[i - 1], pts[i])
    if (left <= len && len > 0) {
      const t = left / len
      return { x: pts[i - 1].x + (pts[i].x - pts[i - 1].x) * t, y: pts[i - 1].y + (pts[i].y - pts[i - 1].y) * t }
    }
    left -= len
  }
  return pts[pts.length - 1]
}

/**
 * Transforme une ligne brisée (départ, coudes, arrivée) en tracé SVG aux coins arrondis, terminé par une pointe.
 */
export function routeShape(route: Point[], radius = 14, arrowLen = 10, arrowHalf = 6): EdgeShape | null {
  const pts = dedupe(route)
  if (pts.length < 2) return null
  const mid = polylineMid(pts)

  const tip = pts[pts.length - 1]
  const prev = pts[pts.length - 2]
  const lastLen = dist(prev, tip)
  const len = Math.min(arrowLen, lastLen * 0.85)
  const ux = (tip.x - prev.x) / lastLen, uy = (tip.y - prev.y) / lastLen
  const base = { x: tip.x - ux * len, y: tip.y - uy * len }
  const line = [...pts.slice(0, -1), base]
  const half = arrowHalf * (len / arrowLen)

  let d = `M${line[0].x},${line[0].y}`
  for (let i = 1; i < line.length - 1; i++) {
    const p0 = line[i - 1], p1 = line[i], p2 = line[i + 1]
    const r = Math.min(radius, dist(p0, p1) / 2, dist(p1, p2) / 2)
    if (r < 1) { d += ` L${p1.x},${p1.y}`; continue }
    const a = { x: p1.x + ((p0.x - p1.x) / dist(p0, p1)) * r, y: p1.y + ((p0.y - p1.y) / dist(p0, p1)) * r }
    const b = { x: p1.x + ((p2.x - p1.x) / dist(p1, p2)) * r, y: p1.y + ((p2.y - p1.y) / dist(p1, p2)) * r }
    d += ` L${a.x},${a.y} Q${p1.x},${p1.y} ${b.x},${b.y}`
  }
  d += ` L${base.x},${base.y}`
  const px = -uy, py = ux
  const arrow = `${tip.x},${tip.y} ${base.x + px * half},${base.y + py * half} ${base.x - px * half},${base.y - py * half}`
  return { d, arrow, mid }
}
