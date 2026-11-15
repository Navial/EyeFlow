import { describe, expect, it } from 'vitest'
import { parseInline, parseMarkdown } from './markdown'

describe('mini-Markdown', () => {
  it('gras, italique, code et lien', () => {
    expect(parseInline('a **b** *c* `d` [e](https://x.be)')).toEqual([
      { type: 'text', text: 'a ' }, { type: 'strong', children: [{ type: 'text', text: 'b' }] }, { type: 'text', text: ' ' },
      { type: 'em', children: [{ type: 'text', text: 'c' }] }, { type: 'text', text: ' ' }, { type: 'code', text: 'd' }, { type: 'text', text: ' ' },
      { type: 'link', href: 'https://x.be', children: [{ type: 'text', text: 'e' }] },
    ])
  })
  it('un lien dangereux ou une marque non fermée restent du texte', () => {
    expect(parseInline('[x](javascript:alert(1))')).toEqual([{ type: 'text', text: '[x](javascript:alert(1))' }])
    expect(parseInline('2 * 3 et **ouvert')).toEqual([{ type: 'text', text: '2 * 3 et **ouvert' }])
  })
  it("un lien interne à l'application (#/…) est gardé, par exemple vers un équipement", () => {
    expect(parseInline('[la chaudière](#/usine?entity=chaudiere)')).toEqual([
      { type: 'link', href: '#/usine?entity=chaudiere', children: [{ type: 'text', text: 'la chaudière' }] },
    ])
  })
  it('le HTML reste du texte', () => {
    expect(parseInline('<script>x</script>')).toEqual([{ type: 'text', text: '<script>x</script>' }])
  })
  it('titres, paragraphes, listes à puces et numérotées', () => {
    const b = parseMarkdown('# Titre\n\nUne ligne\nsuite\n\n- un\n- deux\n\n1. a\n2. b')
    expect(b.map((x) => x.type)).toEqual(['heading', 'paragraph', 'list', 'list'])
    expect(b[1]).toMatchObject({ type: 'paragraph', children: [{ type: 'text', text: 'Une ligne suite' }] })
    expect(b[2]).toMatchObject({ type: 'list', ordered: false })
    expect((b[2] as { items: unknown[] }).items).toHaveLength(2)
    expect(b[3]).toMatchObject({ type: 'list', ordered: true })
  })
  it('texte vide : aucun bloc', () => {
    expect(parseMarkdown('  \n\n')).toEqual([])
  })
})
