import { Plus, Trash2, Undo2, X } from 'lucide-react'
import { useEffect, useId, useMemo, useState, type FormEvent, type ReactNode } from 'react'
import type { ApiError } from '../../api/client'
import { useEditable, useSaveConfig, type SaveKind } from '../../api/queries'
import type { EditableModel, EntityKind, FlowItem, SaveResult } from '../../api/types'
import { Icon } from '../../components/Icon'
import { useLang, useT, type TKey } from '../../i18n'
import { LANGS } from '../../i18n/core'
import { GROUP_ORDER, entityIcon, groupLabel, resourceIcon } from '../../lib/icons'
import { useIconColor } from '../../state/theme'
import { CODE_RE, codeFromName, displayName, nameFields, namePayload, parseAttrValue, uniqueCode, type NameFields } from './codes'
import type { EditTarget, Notice } from './EditContext'
import { IconPicker } from './IconPicker'

const TITLE: Record<EditTarget['type'], [TKey, TKey]> = {
  resource: ['edit.title.newResource', 'edit.title.editResource'],
  zone: ['edit.title.newZone', 'edit.title.editZone'],
  entity: ['edit.title.newEntity', 'edit.title.editEntity'],
}

const KIND_OPTIONS: { value: EntityKind; label: TKey }[] = [
  { value: 'machine', label: 'edit.kindHint.machine' },
  { value: 'source', label: 'edit.kindHint.source' },
  { value: 'distribution', label: 'edit.kindHint.distribution' },
  { value: 'storage', label: 'edit.kindHint.storage' },
  { value: 'sink', label: 'edit.kindHint.sink' },
]

/** Message traduit d'un refus du serveur, d'après son `code` (le détail du serveur s'affiche à part, tel quel). */
const ERROR_KEYS: Record<string, TKey> = {
  config_invalid: 'edit.error.configInvalid',
  edit_conflict: 'edit.error.conflict',
  not_found: 'edit.error.notFound',
  edit_disabled: 'edit.error.disabled',
  edit_invalid: 'edit.error.invalid',
  validation_error: 'edit.error.invalid',
}

const UNITS = ['kWh', 'MWh', 'm3', 'Nm3', 'L', 'kg', 't']

interface Props { target: EditTarget; onClose: () => void; onSaved: (n: Notice) => void }

export function EditDialog({ target, onClose, onSaved }: Props) {
  const t = useT()
  const q = useEditable(true)
  const titleId = useId()
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  let body: ReactNode
  if (q.isLoading) body = <p className="muted modal-pad">{t('edit.loading')}</p>
  else if (q.isError || !q.data) body = <p className="form-error modal-pad">{(q.error as Error | null)?.message ?? t('edit.error.invalid')}</p>
  else if (!q.data.enabled) {
    body = (
      <div className="modal-pad">
        <p><b>{t('edit.disabled')}</b></p>
        <p className="muted">{t('edit.disabledHint')} <code>flowmon serve --config config\usine_demo.yaml</code></p>
      </div>
    )
  } else {
    const props = { model: q.data, code: target.code, onCancel: onClose, onSaved }
    body = target.type === 'resource' ? <ResourceForm {...props} /> : target.type === 'zone' ? <ZoneForm {...props} /> : <EntityForm {...props} />
  }

  return (
    <div className="modal-backdrop" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose() }}>
      <div className="modal" role="dialog" aria-modal="true" aria-labelledby={titleId}>
        <header className="modal-head">
          <h2 id={titleId}>{t(TITLE[target.type][target.code ? 1 : 0])}</h2>
          {q.data?.file && <span className="muted modal-file">{t('edit.file', { file: q.data.file })}</span>}
          <button className="icon-btn" onClick={onClose} aria-label={t('edit.close')}><X size={16} aria-hidden="true" /></button>
        </header>
        {body}
      </div>
    </div>
  )
}

/* ------------------------------------------------------------------ éléments communs */

interface FormProps { model: EditableModel; code: string | null; onCancel: () => void; onSaved: (n: Notice) => void }

function Field({ label, hint, children, wide }: { label: string; hint?: ReactNode; children: ReactNode; wide?: boolean }) {
  return (
    <label className={`ffield${wide ? ' is-wide' : ''}`}>
      <span className="ffield-label">{label}</span>
      {children}
      {hint && <span className="ffield-hint">{hint}</span>}
    </label>
  )
}

/** Nom : un champ par langue (le fichier d'usine garde les trois traductions). */
function NameField({ value, onChange }: { value: NameFields; onChange: (v: NameFields) => void }) {
  const t = useT()
  const { lang } = useLang()
  return (
    <div className="ffield is-wide">
      <span className="ffield-label">{t('edit.name')}</span>
      <div className="name-grid">
        {LANGS.map((l) => (
          <label key={l} className="name-lang">
            <span>{l.toUpperCase()}</span>
            <input type="text" value={value[l]} onChange={(e) => onChange({ ...value, [l]: e.target.value })} autoFocus={l === lang} />
          </label>
        ))}
      </div>
      <span className="ffield-hint">{t('edit.nameHint')}</span>
    </div>
  )
}

/** Code d'un nouvel élément : tiré du nom tant qu'on ne l'a pas écrit soi-même. */
function useCode(name: NameFields, taken: ReadonlySet<string>) {
  const { lang } = useLang()
  const [typed, setTyped] = useState<string | null>(null)
  const base = name[lang] || name.en || name.fr || name.it
  const value = typed ?? uniqueCode(codeFromName(base), taken)
  const error: TKey | null = !value ? 'edit.code.required' : !CODE_RE.test(value) ? 'edit.code.format' : taken.has(value) ? 'edit.code.taken' : null
  return { value, error, set: setTyped }
}

function CodeField({ code, editing }: { code: ReturnType<typeof useCode> | string; editing: boolean }) {
  const t = useT()
  if (editing) {
    return (
      <Field label={t('edit.code')} hint={t('edit.codeLocked')}>
        <input type="text" value={code as string} readOnly className="is-readonly" />
      </Field>
    )
  }
  const c = code as ReturnType<typeof useCode>
  const shown = c.value ? c.error : null              // vide : rien en rouge tant que rien n'est tapé (l'envoi reste bloqué)
  return (
    <Field label={t('edit.code')} hint={shown ? t(shown) : t('edit.codeAuto')}>
      <input type="text" value={c.value} onChange={(e) => c.set(e.target.value)} spellCheck={false} aria-invalid={shown !== null} />
    </Field>
  )
}

/** Envoi commun : erreurs du serveur affichées dans le formulaire, message de réussite à la fermeture. */
function useSubmit(kind: SaveKind, code: string | null, onSaved: (n: Notice) => void) {
  const t = useT()
  const save = useSaveConfig()
  const [local, setLocal] = useState<string[]>([])
  const submit = (newCode: string, body: Record<string, unknown>, what: string, problems: string[] = []) => {
    setLocal(problems)
    if (problems.length) return
    save.mutate({ kind, code, body: code ? body : { code: newCode, ...body } }, {
      onSuccess: (r: SaveResult) => {
        const lines = [...r.warnings]
        if (r.deactivated.flows.length) lines.unshift(t('edit.saved.deactivated', { codes: r.deactivated.flows.join(', ') }))
        onSaved({ title: t(code ? 'edit.saved.updated' : 'edit.saved.created', { what, file: r.file }), lines })
      },
    })
  }
  const err = save.error as ApiError | null
  let message: string | null = null, errors: string[] = []
  if (local.length) { message = t('edit.problems'); errors = local }
  else if (err) {
    const key = ERROR_KEYS[err.code]
    message = key ? t(key) : err.message
    errors = err.errors.length ? err.errors : err.detail && key !== 'edit.error.configInvalid' ? [err.detail] : []
  }
  return { submit, pending: save.isPending, message, errors }
}

function Footer({ s, onCancel }: { s: ReturnType<typeof useSubmit>; onCancel: () => void }) {
  const t = useT()
  return (
    <footer className="modal-foot">
      {s.message && (
        <div className="form-error" role="alert">
          <b>{s.message}</b>
          {s.errors.length > 0 && <ul>{s.errors.map((e) => <li key={e}>{e}</li>)}</ul>}
        </div>
      )}
      <div className="modal-actions">
        <span className="muted modal-note">{t('edit.note')}</span>
        <button type="button" className="btn" onClick={onCancel}>{t('edit.cancel')}</button>
        <button type="submit" className="btn btn-solid" disabled={s.pending}>{s.pending ? t('edit.saving') : t('edit.save')}</button>
      </div>
    </footer>
  )
}

const orNull = (s: string) => (s.trim() === '' ? null : s.trim())

function Missing({ code, onCancel }: { code: string; onCancel: () => void }) {
  const t = useT()
  return (
    <div className="modal-pad">
      <p>{t('edit.missing', { code })}</p>
      <button className="btn" onClick={onCancel}>{t('edit.close')}</button>
    </div>
  )
}

/** Problèmes communs : nom et code. */
function baseProblems(t: ReturnType<typeof useT>, name: NameFields, code: string | null, codeError: TKey | null): string[] {
  return [
    ...(namePayload(name) ? [] : [t('edit.problem.name')]),
    ...(!code && codeError ? [t('edit.problem.code', { error: t(codeError) })] : []),
  ]
}

/* ------------------------------------------------------------------ ressource */

function ResourceForm({ model, code, onCancel, onSaved }: FormProps) {
  const t = useT()
  const { lang } = useLang()
  const tint = useIconColor()
  const existing = code ? model.resources.find((r) => r.code === code) : undefined
  const [name, setName] = useState<NameFields>(nameFields(existing?.name))
  const [unit, setUnit] = useState(existing?.unit ?? 'kWh')
  const [category, setCategory] = useState(existing?.category ?? 'energy')
  const [color, setColor] = useState(existing?.color ?? '#4F8EDB')
  const [icon, setIcon] = useState<string | null>(existing?.icon ?? null)
  const [euro, setEuro] = useState(existing?.valuation === 'tariff')
  const [description, setDescription] = useState(existing?.description ?? '')
  const codeField = useCode(name, useMemo(() => new Set(model.resources.map((r) => r.code)), [model]))
  const s = useSubmit('resources', code, onSaved)
  if (code && !existing) return <Missing code={code} onCancel={onCancel} />

  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    const problems = [
      ...baseProblems(t, name, code, codeField.error),
      ...(unit.trim() ? [] : [t('edit.problem.unit')]),
      ...(/^#[0-9a-f]{6}$/i.test(color) ? [] : [t('edit.problem.color')]),
    ]
    s.submit(codeField.value, {
      name: namePayload(name), unit: unit.trim(), category, color, icon, valuation: euro ? 'tariff' : null, description: orNull(description),
    }, displayName(namePayload(name), lang, codeField.value), problems)
  }
  return (
    <form className="modal-form" onSubmit={onSubmit}>
      <div className="modal-body form-grid">
        <NameField value={name} onChange={setName} />
        <CodeField code={code ?? codeField} editing={!!code} />
        <Field label={t('edit.unit')} hint={t('edit.unitHint')}>
          <input type="text" list="units" value={unit} onChange={(e) => setUnit(e.target.value)} required />
          <datalist id="units">{UNITS.map((u) => <option key={u} value={u} />)}</datalist>
        </Field>
        <Field label={t('edit.category')} hint={t('edit.categoryHint')}>
          <select value={category} onChange={(e) => setCategory(e.target.value)}>
            {GROUP_ORDER.map((c) => <option key={c} value={c}>{groupLabel(c)}</option>)}
          </select>
        </Field>
        <Field label={t('edit.color')}>
          <span className="color-pair">
            <input type="color" value={/^#[0-9a-f]{6}$/i.test(color) ? color : '#000000'} onChange={(e) => setColor(e.target.value.toUpperCase())} aria-label={t('edit.colorPick')} />
            <input type="text" value={color} onChange={(e) => setColor(e.target.value)} spellCheck={false} aria-label={t('edit.colorCode')} />
          </span>
        </Field>
        <Field label={t('edit.valuation')} hint={t('edit.valuationHint')}>
          <span className="check"><input type="checkbox" checked={euro} onChange={(e) => setEuro(e.target.checked)} />{t('edit.valuationCheck')}</span>
        </Field>
        <Field label={t('edit.icon')} wide>
          <IconPicker value={icon} onChange={setIcon} color={tint(color)} fallback={resourceIcon({ category })} />
        </Field>
        <Field label={t('edit.description')} wide><textarea rows={2} value={description} onChange={(e) => setDescription(e.target.value)} /></Field>
      </div>
      <Footer s={s} onCancel={onCancel} />
    </form>
  )
}

/* ------------------------------------------------------------------ zone */

function ZoneForm({ model, code, onCancel, onSaved }: FormProps) {
  const t = useT()
  const { lang } = useLang()
  const existing = code ? model.zones.find((z) => z.code === code) : undefined
  const [name, setName] = useState<NameFields>(nameFields(existing?.name))
  const [parent, setParent] = useState(existing?.parent ?? '')
  const [description, setDescription] = useState(existing?.description ?? '')
  const codeField = useCode(name, useMemo(() => new Set(model.zones.map((z) => z.code)), [model]))
  const s = useSubmit('zones', code, onSaved)
  // Une zone ne peut pas être rangée sous elle-même ni sous une de ses sous-zones.
  const excluded = useMemo(() => {
    const out = new Set<string>()
    if (!code) return out
    out.add(code)
    let grew = true
    while (grew) {
      grew = false
      for (const z of model.zones) if (z.parent && out.has(z.parent) && !out.has(z.code)) { out.add(z.code); grew = true }
    }
    return out
  }, [model, code])
  if (code && !existing) return <Missing code={code} onCancel={onCancel} />

  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    s.submit(codeField.value, { name: namePayload(name), parent: orNull(parent), description: orNull(description) },
      displayName(namePayload(name), lang, codeField.value), baseProblems(t, name, code, codeField.error))
  }
  return (
    <form className="modal-form" onSubmit={onSubmit}>
      <div className="modal-body form-grid">
        <NameField value={name} onChange={setName} />
        <CodeField code={code ?? codeField} editing={!!code} />
        <Field label={t('edit.parent')} hint={t('edit.parentHint')}>
          <select value={parent} onChange={(e) => setParent(e.target.value)}>
            <option value="">{t('edit.parentNone')}</option>
            {model.zones.filter((z) => !excluded.has(z.code)).map((z) => <option key={z.code} value={z.code}>{displayName(z.name, lang, z.code)}</option>)}
          </select>
        </Field>
        <Field label={t('edit.description')} wide><textarea rows={2} value={description} onChange={(e) => setDescription(e.target.value)} /></Field>
        {!code && <p className="muted is-wide">{t('edit.zoneEmptyHint')}</p>}
      </div>
      <Footer s={s} onCancel={onCancel} />
    </form>
  )
}

/* ------------------------------------------------------------------ entité (machine, source...) et ses flux */

interface NewFlow { id: number; direction: 'in' | 'out'; resource: string; other: string; loss: boolean }
interface Attr { id: number; key: string; value: string }
let nextId = 1

function EntityForm({ model, code, onCancel, onSaved }: FormProps) {
  const t = useT()
  const { lang } = useLang()
  const existing = code ? model.entities.find((x) => x.code === code) : undefined
  const [name, setName] = useState<NameFields>(nameFields(existing?.name))
  const [kind, setKind] = useState<EntityKind>(existing?.kind ?? 'machine')
  const [zone, setZone] = useState(existing?.zone ?? model.zones.find((z) => z.parent)?.code ?? '')
  const [type, setType] = useState(existing?.type ?? '')
  const [icon, setIcon] = useState<string | null>(existing?.display?.icon ?? null)
  const [description, setDescription] = useState(existing?.description ?? '')
  const [attrs, setAttrs] = useState<Attr[]>(() =>
    Object.entries(existing?.attributes ?? {}).map(([key, value]) => ({ id: nextId++, key, value: String(value) })))
  const [removed, setRemoved] = useState<ReadonlySet<string>>(new Set())
  const [added, setAdded] = useState<NewFlow[]>([])
  const codeField = useCode(name, useMemo(() => new Set(model.entities.map((x) => x.code)), [model]))
  const s = useSubmit('entities', code, onSaved)

  const entityName = useMemo(() => new Map(model.entities.map((x) => [x.code, displayName(x.name, lang, x.code)])), [model, lang])
  const entityKind = useMemo(() => new Map(model.entities.map((x) => [x.code, x.kind])), [model])
  const resourceName = useMemo(() => new Map(model.resources.map((r) => [r.code, displayName(r.name, lang, r.code)])), [model, lang])
  const current: FlowItem[] = code ? model.flows.filter((f) => f.from === code || f.to === code) : []
  const others = useMemo(() => model.entities.filter((x) => x.code !== code)
    .sort((a, b) => (entityName.get(a.code) ?? '').localeCompare(entityName.get(b.code) ?? '', lang)), [model, code, entityName, lang])
  if (code && !existing) return <Missing code={code} onCancel={onCancel} />

  const patch = (id: number, p: Partial<NewFlow>) => setAdded((list) => list.map((f) => (f.id === id ? { ...f, ...p } : f)))
  const addFlow = (direction: 'in' | 'out') =>
    setAdded((list) => [...list, { id: nextId++, direction, resource: model.resources[0]?.code ?? '', other: '', loss: false }])
  const toggleRemoved = (c: string) => setRemoved((prev) => {
    const next = new Set(prev)
    if (next.has(c)) next.delete(c)
    else next.add(c)
    return next
  })

  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    const problems = baseProblems(t, name, code, codeField.error)
    for (const a of attrs) if (a.key.trim() && !CODE_RE.test(a.key.trim())) problems.push(t('edit.problem.attr', { name: a.key }))
    if (added.some((f) => !f.resource || !f.other)) problems.push(t('edit.problem.flow'))
    const flows = [
      ...current.filter((f) => !removed.has(f.code)).map((f) => ({ code: f.code })),
      ...added.map((f) => ({ direction: f.direction, resource: f.resource, other: f.other, loss: f.direction === 'out' && f.loss })),
    ]
    s.submit(codeField.value, {
      name: namePayload(name), kind, zone: orNull(zone), type: orNull(type), icon, description: orNull(description),
      attributes: Object.fromEntries(attrs.filter((a) => a.key.trim()).map((a) => [a.key.trim(), parseAttrValue(a.value)])),
      flows,
    }, displayName(namePayload(name), lang, codeField.value), problems)
  }

  return (
    <form className="modal-form" onSubmit={onSubmit}>
      <div className="modal-body form-grid">
        <NameField value={name} onChange={setName} />
        <CodeField code={code ?? codeField} editing={!!code} />
        <Field label={t('edit.role')}>
          <select value={kind} onChange={(e) => setKind(e.target.value as EntityKind)}>
            {KIND_OPTIONS.map((k) => <option key={k.value} value={k.value}>{t(k.label)}</option>)}
          </select>
        </Field>
        <Field label={t('edit.zone')}>
          <select value={zone} onChange={(e) => setZone(e.target.value)}>
            <option value="">{t('edit.zoneNone')}</option>
            {model.zones.map((z) => <option key={z.code} value={z.code}>{displayName(z.name, lang, z.code)}</option>)}
          </select>
        </Field>
        <Field label={t('edit.type')} hint={t('edit.typeHint')}>
          <input type="text" value={type} onChange={(e) => setType(codeFromName(e.target.value) || e.target.value.toLowerCase())} spellCheck={false} />
        </Field>
        <Field label={t('edit.description')}><input type="text" value={description} onChange={(e) => setDescription(e.target.value)} /></Field>
        <Field label={t('edit.icon')} wide>
          <IconPicker value={icon} onChange={setIcon} fallback={entityIcon(kind)} />
        </Field>

        <fieldset className="fset is-wide">
          <legend>{t('edit.attributes')}</legend>
          {kind === 'storage' && <p className="ffield-hint">{t('edit.attrStorageHint')}</p>}
          {attrs.map((a) => (
            <div className="attr-row" key={a.id}>
              <input type="text" placeholder={t('edit.attrName')} value={a.key} spellCheck={false} aria-label={t('edit.attrName')}
                onChange={(e) => setAttrs((l) => l.map((x) => (x.id === a.id ? { ...x, key: e.target.value } : x)))} />
              <input type="text" placeholder={t('edit.attrValue')} value={a.value} aria-label={t('edit.attrValue')}
                onChange={(e) => setAttrs((l) => l.map((x) => (x.id === a.id ? { ...x, value: e.target.value } : x)))} />
              <button type="button" className="icon-btn" aria-label={t('edit.attrRemove')} onClick={() => setAttrs((l) => l.filter((x) => x.id !== a.id))}>
                <Trash2 size={15} aria-hidden="true" />
              </button>
            </div>
          ))}
          <button type="button" className="link-btn" onClick={() => setAttrs((l) => [...l, { id: nextId++, key: kind === 'storage' && !l.length ? 'capacity' : '', value: '' }])}>
            <Plus size={13} aria-hidden="true" /> {t('edit.attrAdd')}
          </button>
        </fieldset>

        <fieldset className="fset is-wide">
          <legend>{t('edit.flows')}</legend>
          {current.length === 0 && added.length === 0 && <p className="ffield-hint">{t('edit.flowsNone')}</p>}
          <ul className="flow-edit">
            {current.map((f) => {
              const incoming = f.to === code
              const gone = removed.has(f.code)
              const other = incoming ? f.from : f.to
              return (
                <li key={f.code} className={gone ? 'is-removed' : ''}>
                  <span className="fe-dir">{incoming ? t('io.input') : f.loss ? t('io.loss') : t('io.output')}</span>
                  <span className="fe-text">
                    <b>{resourceName.get(f.resource) ?? f.resource}</b> {incoming ? t('edit.flowFrom') : t('edit.flowTo')} {entityName.get(other) ?? other}
                  </span>
                  <button type="button" className="icon-btn" onClick={() => toggleRemoved(f.code)}
                    aria-label={gone ? t('edit.flowKeep') : t('edit.flowRemove')} title={gone ? t('edit.flowKeep') : t('edit.flowRemoveHint')}>
                    {gone ? <Undo2 size={15} aria-hidden="true" /> : <Trash2 size={15} aria-hidden="true" />}
                  </button>
                </li>
              )
            })}
            {added.map((f) => {
              const choices = others.filter((x) => (f.direction === 'in' ? x.kind !== 'sink' : !f.loss || x.kind === 'sink'))
              return (
                <li key={f.id} className="is-new">
                  <select value={f.direction} aria-label={t('edit.flowDirection')} onChange={(e) => patch(f.id, { direction: e.target.value as 'in' | 'out', other: '', loss: false })}>
                    <option value="in">{t('io.input')}</option>
                    <option value="out">{t('io.output')}</option>
                  </select>
                  <select value={f.resource} aria-label={t('edit.flowResource')} onChange={(e) => patch(f.id, { resource: e.target.value })}>
                    {model.resources.map((r) => <option key={r.code} value={r.code}>{resourceName.get(r.code)}</option>)}
                  </select>
                  <span className="fe-word">{f.direction === 'in' ? t('edit.flowFrom') : t('edit.flowTo')}</span>
                  <select value={f.other} aria-label={t('edit.flowOther')} onChange={(e) => patch(f.id, { other: e.target.value })}>
                    <option value="">{t('edit.flowChoose')}</option>
                    {choices.map((x) => <option key={x.code} value={x.code}>{entityName.get(x.code)}</option>)}
                  </select>
                  {f.direction === 'out' && (
                    <label className="check" title={t('edit.flowLossHint')}>
                      <input type="checkbox" checked={f.loss} onChange={(e) => patch(f.id, { loss: e.target.checked, other: e.target.checked && entityKind.get(f.other) !== 'sink' ? '' : f.other })} />
                      {t('edit.flowLoss')}
                    </label>
                  )}
                  <button type="button" className="icon-btn" aria-label={t('edit.flowNewRemove')} onClick={() => setAdded((l) => l.filter((x) => x.id !== f.id))}>
                    <Trash2 size={15} aria-hidden="true" />
                  </button>
                </li>
              )
            })}
          </ul>
          <div className="flow-add">
            <button type="button" className="btn" onClick={() => addFlow('in')} disabled={model.resources.length === 0}><Icon icon={Plus} size={14} /> {t('io.input')}</button>
            <button type="button" className="btn" onClick={() => addFlow('out')} disabled={model.resources.length === 0 || kind === 'sink'}><Icon icon={Plus} size={14} /> {t('io.output')}</button>
            <span className="ffield-hint">{t('edit.flowsHint')}</span>
          </div>
          {kind === 'sink' && current.some((f) => f.from === code && !removed.has(f.code)) && <p className="form-error">{t('edit.sinkNoOutput')}</p>}
        </fieldset>
      </div>
      <Footer s={s} onCancel={onCancel} />
    </form>
  )
}
