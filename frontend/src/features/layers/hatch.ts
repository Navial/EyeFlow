/** Rayures diagonales d'une couleur sur un fond léger de la même couleur (« Non attribué »). Le motif suit la densité de pixels. */
export function hatchPattern(color: string, dpr: number): { image: HTMLCanvasElement; repeat: 'repeat'; scaleX: number; scaleY: number } | string {
  if (typeof document === 'undefined') return color
  const size = 9, k = Math.max(1, dpr)
  const canvas = document.createElement('canvas')
  canvas.width = canvas.height = Math.round(size * k)
  const g = canvas.getContext('2d')
  if (!g) return color
  g.scale(k, k)
  g.globalAlpha = 0.2
  g.fillStyle = color
  g.fillRect(0, 0, size, size)
  g.globalAlpha = 0.95
  g.strokeStyle = color
  g.lineWidth = 2.6
  g.beginPath()
  // trois segments pour que le motif se raccorde d'une tuile à l'autre
  g.moveTo(-2, size + 2); g.lineTo(size + 2, -2)
  g.moveTo(-2, 2); g.lineTo(2, -2)
  g.moveTo(size - 2, size + 2); g.lineTo(size + 2, size - 2)
  g.stroke()
  return { image: canvas, repeat: 'repeat', scaleX: 1 / k, scaleY: 1 / k }
}
