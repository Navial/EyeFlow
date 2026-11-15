/**
 * Mini-Markdown pour la documentation des équipements : titres (#, ##, ###), paragraphes, listes à puces (- ou *) et numérotées (1.),
 * **gras**, *italique*, `code` et [liens](https://...). Rien d'autre : pas de HTML (il reste du texte), pas d'image, et un lien ne
 * peut être que http(s), mailto ou une adresse de l'application (#/...). Le résultat est un arbre de données : le composant React le dessine sans `dangerouslySetInnerHTML`.
 */
export type Inline =
  | { type: 'text'; text: string }
  | { type: 'strong' | 'em'; children: Inline[] }
  | { type: 'code'; text: string }
  | { type: 'link'; href: string; children: Inline[] }

export type Block =
  | { type: 'heading'; level: 1 | 2 | 3; children: Inline[] }
  | { type: 'paragraph'; children: Inline[] }
  | { type: 'list'; ordered: boolean; items: Inline[][] }

const SAFE_HREF = /^(https?:\/\/|mailto:|#\/)/i

/** Texte en ligne. Les marques mal fermées restent du texte tel quel. */
export function parseInline(src: string): Inline[] {
  const out: Inline[] = []
  let buf = ''
  const flush = () => { if (buf) { out.push({ type: 'text', text: buf }); buf = '' } }
  let i = 0
  while (i < src.length) {
    const rest = src.slice(i)
    let m: RegExpExecArray | null
    if ((m = /^`([^`\n]+)`/.exec(rest))) { flush(); out.push({ type: 'code', text: m[1] }); i += m[0].length; continue }
    if ((m = /^\*\*([^\n]+?)\*\*/.exec(rest))) { flush(); out.push({ type: 'strong', children: parseInline(m[1]) }); i += m[0].length; continue }
    if ((m = /^(?:\*([^*\s][^*\n]*?)\*|_([^_\s][^_\n]*?)_)/.exec(rest))) {
      flush(); out.push({ type: 'em', children: parseInline(m[1] ?? m[2]) }); i += m[0].length; continue
    }
    if ((m = /^\[([^\]\n]+)\]\(([^)\s]+)\)/.exec(rest))) {
      if (SAFE_HREF.test(m[2])) { flush(); out.push({ type: 'link', href: m[2], children: parseInline(m[1]) }); i += m[0].length; continue }
    }
    buf += src[i]
    i++
  }
  flush()
  return out
}

export function parseMarkdown(src: string): Block[] {
  const blocks: Block[] = []
  const lines = src.replace(/\r\n?/g, '\n').split('\n')
  let para: string[] = []
  let list: { ordered: boolean; items: string[] } | null = null
  const endPara = () => { if (para.length) { blocks.push({ type: 'paragraph', children: parseInline(para.join(' ')) }); para = [] } }
  const endList = () => { if (list) { blocks.push({ type: 'list', ordered: list.ordered, items: list.items.map(parseInline) }); list = null } }
  for (const raw of lines) {
    const line = raw.trimEnd()
    let m: RegExpExecArray | null
    if (line.trim() === '') { endPara(); endList(); continue }
    if ((m = /^(#{1,3})\s+(.*)$/.exec(line))) {
      endPara(); endList()
      blocks.push({ type: 'heading', level: m[1].length as 1 | 2 | 3, children: parseInline(m[2]) })
    } else if ((m = /^\s*[-*]\s+(.*)$/.exec(line))) {
      endPara()
      if (!list || list.ordered) { endList(); list = { ordered: false, items: [] } }
      list.items.push(m[1])
    } else if ((m = /^\s*\d+[.)]\s+(.*)$/.exec(line))) {
      endPara()
      if (!list || !list.ordered) { endList(); list = { ordered: true, items: [] } }
      list.items.push(m[1])
    } else {
      endList()
      para.push(line.trim())
    }
  }
  endPara(); endList()
  return blocks
}
