import Image from '@tiptap/extension-image'
import { Markdown } from '@tiptap/markdown'
import Placeholder from '@tiptap/extension-placeholder'
import { Table, TableCell, TableHeader, TableRow } from '@tiptap/extension-table'
import { EditorContent, useEditor, useEditorState, type Editor } from '@tiptap/react'
import StarterKit from '@tiptap/starter-kit'
import { Bold, Code, Heading2, Heading3, ImagePlus, Italic, Link2, List, ListOrdered, Minus, Quote, Redo2, Strikethrough, Table2, Undo2, Wrench } from 'lucide-react'
import { useMemo, useRef, useState, type ReactNode } from 'react'
import { Icon } from '../../components/Icon'
import { useT } from '../../i18n'
import { useEquipmentChoices } from './hooks'
import { equipmentHref, filterChoices, type EquipmentChoice } from './model'

/**
 * Éditeur de texte riche (Tiptap). Le texte est enregistré en Markdown (`getMarkdown`) : lisible, comparable, indexable.
 * Même composant pour lire (`editable` faux : pas de barre d'outils, liens cliquables) et pour écrire. Les adresses de liens sont
 * filtrées par Tiptap (pas de `javascript:`), le texte n'est jamais inséré comme HTML brut.
 * Le texte de départ n'est lu qu'à l'ouverture : pour changer de texte, on recrée l'éditeur (`key` côté parent).
 */
export function RichEditor({ value, editable, onChange, placeholder, onUploadImage, onImageError }: {
  value: string
  editable: boolean
  onChange?: (markdown: string) => void
  placeholder?: string
  /** Envoie une image et renvoie son adresse ; absent = pas de bouton image, ni collage ni glisser-déposer d'images. */
  onUploadImage?: (file: File) => Promise<string>
  onImageError?: (error: unknown) => void
}) {
  const live = useRef({ onUploadImage, onImageError })
  live.current = { onUploadImage, onImageError }
  const target = useRef<Editor | null>(null)
  /** Envoie les images d'une liste de fichiers et les insère à la suite ; vrai si on a pris la main (il y avait une image). */
  const takeImages = (files: FileList | null | undefined): boolean => {
    const images = [...(files ?? [])].filter((f) => f.type.startsWith('image/'))
    const { onUploadImage: upload, onImageError: fail } = live.current
    if (!images.length || !upload || !target.current) return false
    for (const file of images) {
      upload(file).then(
        (src) => target.current?.chain().focus().setImage({ src, alt: file.name.replace(/\.[^.]+$/, '') }).run(),
        (e: unknown) => fail?.(e),
      )
    }
    return true
  }
  const editor = useEditor({
    extensions: [
      StarterKit.configure({
        heading: { levels: [2, 3] },
        link: { openOnClick: !editable, autolink: true, HTMLAttributes: { target: '_blank', rel: 'noopener noreferrer nofollow' } },
      }),
      Markdown,
      Table.configure({ resizable: false }),
      TableRow, TableHeader, TableCell,
      Image.configure({ allowBase64: false }),
      Placeholder.configure({ placeholder: placeholder ?? '' }),
    ],
    content: value,
    contentType: 'markdown',
    editable,
    editorProps: {
      handlePaste: (_view, event) => takeImages(event.clipboardData?.files),
      handleDrop: (_view, event) => takeImages(event.dataTransfer?.files),
      // Lecture : un lien vers un autre écran de l'application (page, équipement) s'ouvre dans cet onglet, pas dans un nouveau.
      handleClick: (_view, _pos, event) => {
        if (editable || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey) return false
        const href = (event.target as HTMLElement | null)?.closest('a')?.getAttribute('href')
        if (!href?.startsWith('#/')) return false
        event.preventDefault()
        window.location.hash = href.slice(1)
        return true
      },
    },
    onUpdate: ({ editor: e }) => onChange?.(tidy(e.getMarkdown())),
  })
  target.current = editor            // l'éditeur vivant (pas celui d'un montage précédent, détruit)
  return (
    <div className={`rich${editable ? ' is-editing' : ''}`}>
      {editable && editor && <Toolbar editor={editor} canUpload={!!onUploadImage} onFiles={takeImages} />}
      <EditorContent editor={editor} className="rich-content" />
    </div>
  )
}

/** Le Markdown de Tiptap garde des lignes vides en trop (fin de tableau, fin de texte) : on les retire pour qu'un texte inchangé reste identique. */
export const tidy = (markdown: string): string => markdown.replace(/\n{3,}/g, '\n\n').trim()

function Toolbar({ editor, canUpload, onFiles }: { editor: Editor; canUpload: boolean; onFiles: (files: FileList | null) => boolean }) {
  const t = useT()
  const picker = useRef<HTMLInputElement>(null)
  const [linkOpen, setLinkOpen] = useState(false)
  const [href, setHref] = useState('')
  const [equipOpen, setEquipOpen] = useState(false)
  const [equipQuery, setEquipQuery] = useState('')
  const choices = useEquipmentChoices()
  const matches = useMemo(() => filterChoices(choices, equipQuery), [choices, equipQuery])
  // Le bouton est « enfoncé » quand le curseur est dans un texte ainsi mis en forme.
  const s = useEditorState({
    editor,
    selector: ({ editor: e }) => ({
      bold: e.isActive('bold'), italic: e.isActive('italic'), strike: e.isActive('strike'), h2: e.isActive('heading', { level: 2 }),
      h3: e.isActive('heading', { level: 3 }), bullets: e.isActive('bulletList'), numbers: e.isActive('orderedList'), quote: e.isActive('blockquote'),
      code: e.isActive('codeBlock'), link: e.isActive('link'), table: e.isActive('table'), canUndo: e.can().undo(), canRedo: e.can().redo(),
    }),
  })
  const run = () => editor.chain().focus()
  const insertEquipment = (c: EquipmentChoice) => {
    const link = equipmentHref(c.code)
    if (editor.state.selection.empty) run().insertContent({ type: 'text', text: c.name, marks: [{ type: 'link', attrs: { href: link } }] }).run()
    else run().setLink({ href: link }).run()
    setEquipOpen(false)
    setEquipQuery('')
  }
  const openLink = () => { setHref((editor.getAttributes('link').href as string | undefined) ?? ''); setLinkOpen(true) }
  const applyLink = () => {
    const url = href.trim()
    if (url) run().extendMarkRange('link').setLink({ href: url }).run()
    else run().extendMarkRange('link').unsetLink().run()
    setLinkOpen(false)
  }
  return (
    <div className="rich-bar" role="toolbar" aria-label={t('docs.tb.label')}>
      <Btn label={t('docs.tb.bold')} on={s.bold} onClick={() => run().toggleMark('bold').run()}><Icon icon={Bold} size={16} /></Btn>
      <Btn label={t('docs.tb.italic')} on={s.italic} onClick={() => run().toggleMark('italic').run()}><Icon icon={Italic} size={16} /></Btn>
      <Btn label={t('docs.tb.strike')} on={s.strike} onClick={() => run().toggleMark('strike').run()}><Icon icon={Strikethrough} size={16} /></Btn>
      <span className="rich-sep" />
      <Btn label={t('docs.tb.h2')} on={s.h2} onClick={() => run().toggleHeading({ level: 2 }).run()}><Icon icon={Heading2} size={16} /></Btn>
      <Btn label={t('docs.tb.h3')} on={s.h3} onClick={() => run().toggleHeading({ level: 3 }).run()}><Icon icon={Heading3} size={16} /></Btn>
      <span className="rich-sep" />
      <Btn label={t('docs.tb.bullets')} on={s.bullets} onClick={() => run().toggleBulletList().run()}><Icon icon={List} size={16} /></Btn>
      <Btn label={t('docs.tb.numbers')} on={s.numbers} onClick={() => run().toggleOrderedList().run()}><Icon icon={ListOrdered} size={16} /></Btn>
      <Btn label={t('docs.tb.quote')} on={s.quote} onClick={() => run().toggleBlockquote().run()}><Icon icon={Quote} size={16} /></Btn>
      <Btn label={t('docs.tb.code')} on={s.code} onClick={() => run().toggleCodeBlock().run()}><Icon icon={Code} size={16} /></Btn>
      <span className="rich-sep" />
      <Btn label={t('docs.tb.link')} on={s.link || linkOpen} onClick={() => { setEquipOpen(false); openLink() }}><Icon icon={Link2} size={16} /></Btn>
      <Btn label={t('docs.tb.equipment')} on={equipOpen} onClick={() => { setLinkOpen(false); setEquipOpen((o) => !o) }}><Icon icon={Wrench} size={16} /></Btn>
      {canUpload && (
        <>
          <Btn label={t('docs.tb.image')} on={false} onClick={() => picker.current?.click()}><Icon icon={ImagePlus} size={16} /></Btn>
          <input ref={picker} type="file" accept="image/png,image/jpeg,image/gif,image/webp" multiple hidden
            onChange={(e) => { onFiles(e.target.files); e.target.value = '' }} />
        </>
      )}
      <Btn label={t('docs.tb.table')} on={s.table} onClick={() => run().insertTable({ rows: 3, cols: 3, withHeaderRow: true }).run()}><Icon icon={Table2} size={16} /></Btn>
      <Btn label={t('docs.tb.rule')} on={false} onClick={() => run().setHorizontalRule().run()}><Icon icon={Minus} size={16} /></Btn>
      <span className="rich-sep" />
      <Btn label={t('docs.tb.undo')} on={false} disabled={!s.canUndo} onClick={() => run().undo().run()}><Icon icon={Undo2} size={16} /></Btn>
      <Btn label={t('docs.tb.redo')} on={false} disabled={!s.canRedo} onClick={() => run().redo().run()}><Icon icon={Redo2} size={16} /></Btn>
      {s.table && (
        <div className="rich-table-tools">
          <button type="button" className="btn btn-sm" onClick={() => run().addRowAfter().run()}>{t('docs.tb.addRow')}</button>
          <button type="button" className="btn btn-sm" onClick={() => run().addColumnAfter().run()}>{t('docs.tb.addCol')}</button>
          <button type="button" className="btn btn-sm" onClick={() => run().deleteRow().run()}>{t('docs.tb.delRow')}</button>
          <button type="button" className="btn btn-sm" onClick={() => run().deleteColumn().run()}>{t('docs.tb.delCol')}</button>
          <button type="button" className="btn btn-sm" onClick={() => run().deleteTable().run()}>{t('docs.tb.delTable')}</button>
        </div>
      )}
      {equipOpen && (
        <div className="rich-equip">
          <input type="text" autoFocus value={equipQuery} onChange={(e) => setEquipQuery(e.target.value)} placeholder={t('docs.equip.search')} aria-label={t('docs.equip.search')}
            onKeyDown={(e) => {
              if (e.key === 'Escape') { e.stopPropagation(); setEquipOpen(false) }
              if (e.key === 'Enter') { e.preventDefault(); if (matches[0]) insertEquipment(matches[0]) }
            }} />
          <ul role="listbox" aria-label={t('docs.tb.equipment')}>
            {matches.map((c) => (
              <li key={c.code}>
                <button type="button" role="option" aria-selected="false" onMouseDown={(e) => e.preventDefault()} onClick={() => insertEquipment(c)}>
                  <b>{c.name}</b>{c.zone && <span className="muted"> · {c.zone}</span>}
                </button>
              </li>
            ))}
            {matches.length === 0 && <li className="muted rich-equip-none">{t('docs.equip.none')}</li>}
          </ul>
          <p className="muted rich-equip-hint">{t('docs.equip.hint')}</p>
        </div>
      )}
      {linkOpen && (
        <form className="rich-link" onSubmit={(e) => { e.preventDefault(); applyLink() }}>
          <input type="text" inputMode="url" autoFocus value={href} onChange={(e) => setHref(e.target.value)} placeholder={t('docs.link.url')}
            aria-label={t('docs.link.url')} onKeyDown={(e) => { if (e.key === 'Escape') { e.stopPropagation(); setLinkOpen(false) } }} />
          <button type="submit" className="btn btn-sm btn-solid">{t('docs.link.apply')}</button>
          {s.link && <button type="button" className="btn btn-sm" onClick={() => { setHref(''); run().extendMarkRange('link').unsetLink().run(); setLinkOpen(false) }}>{t('docs.link.remove')}</button>}
        </form>
      )}
    </div>
  )
}

function Btn({ label, on, disabled, onClick, children }: { label: string; on: boolean; disabled?: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button type="button" className={`rich-btn${on ? ' is-on' : ''}`} aria-label={label} title={label} aria-pressed={on} disabled={disabled}
      onMouseDown={(e) => e.preventDefault()} onClick={onClick}>
      {children}
    </button>
  )
}
