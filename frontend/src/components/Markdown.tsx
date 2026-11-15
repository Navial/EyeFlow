import type { ReactNode } from 'react'
import { parseMarkdown, type Inline } from '../lib/markdown'

function inline(nodes: Inline[]): ReactNode[] {
  return nodes.map((n, i) => {
    switch (n.type) {
      case 'text': return n.text
      case 'strong': return <strong key={i}>{inline(n.children)}</strong>
      case 'em': return <em key={i}>{inline(n.children)}</em>
      case 'code': return <code key={i}>{n.text}</code>
      // Un lien « #/... » mène à un autre écran de l'application : on reste dans le même onglet.
      case 'link': return n.href.startsWith('#/')
        ? <a key={i} href={n.href}>{inline(n.children)}</a>
        : <a key={i} href={n.href} target="_blank" rel="noopener noreferrer">{inline(n.children)}</a>
    }
  })
}

/** Dessine la documentation d'un équipement (mini-Markdown, voir `lib/markdown.ts`). */
export function Markdown({ text, className }: { text: string; className?: string }) {
  const blocks = parseMarkdown(text)
  return (
    <div className={`md${className ? ` ${className}` : ''}`}>
      {blocks.map((b, i) => {
        if (b.type === 'heading') {
          const H = (`h${b.level + 2}` as 'h3' | 'h4' | 'h5')        // les titres du texte restent sous le titre de section
          return <H key={i}>{inline(b.children)}</H>
        }
        if (b.type === 'list') {
          const L = b.ordered ? 'ol' : 'ul'
          return <L key={i}>{b.items.map((it, j) => <li key={j}>{inline(it)}</li>)}</L>
        }
        return <p key={i}>{inline(b.children)}</p>
      })}
    </div>
  )
}
