import type { LucideIcon } from 'lucide-react'

/** Pictogramme décoratif (le nom est toujours écrit à côté) : trait fin et taille réglable. */
export function Icon({ icon: Glyph, size = 16, className, stroke = 1.9 }: { icon: LucideIcon; size?: number; className?: string; stroke?: number }) {
  return <Glyph className={className} size={size} strokeWidth={stroke} aria-hidden="true" focusable="false" />
}
