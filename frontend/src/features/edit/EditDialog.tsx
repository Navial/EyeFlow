import { Pencil, Plus, Trash2, Undo2, X } from 'lucide-react'
import { useEffect, useId, useMemo, useState, type FormEvent, type ReactNode } from 'react'
import type { ApiError } from '../../api/client'
import { useEditable, useSaveConfig, type SaveKind } from '../../api/queries'
import type { EditableModel, FlowItem, FlowUsage, SaveResult, ZoneBoundary } from '../../api/types'
import { Icon } from '../../components/Icon'
import { useLang, useT, type TKey } from '../../i18n'
import { LANGS } from '../../i18n/core'
import { fmtNumber, prettyUnit } from '../../lib/format'
import { GROUP_ORDER, entityIcon, groupLabel, resourceIcon } from '../../lib/icons'
import { useIconColor } from '../../state/theme'
import { CODE_RE, codeFromName, displayName, nameFields, namePayload, parseQuantity, uniqueCode, type NameFields } from './codes'
import { useEditor, type EditTarget, type Notice } from './EditContext'
import { IconPicker } from './IconPicker'
import { useAuth } from '../../auth/AuthContext'
import { canEditPrices, canWriteDocs } from '../../auth/model'
import { useEquipmentDoc, useSaveEquipmentDoc, uploadDocImage } from '../docs/hooks'
import { RichEditor } from '../docs/RichEditor'

const TITLE: Record<EditTarget['type'], [TKey, TKey]> = {
  resource: ['edit.title.newResource', 'edit.title.editResource'],
  zone: ['edit.title.newZone', 'edit.title.editZone'],
  entity: ['edit.title.newEntity', 'edit.title.editEntity'],
  flow: ['edit.title.newFlow', 'edit.title.newFlow'],     // un flux se crée ici ; il se modifie depuis la fiche de son équipement
}

const USAGE_OPTIONS: { value: FlowUsage; label: TKey; hint: TKey }[] = [
  { value: 'consumption', label: 'edit.usage.consumption', hint: 'edit.usage.consumption.hint' },
  { value: 'transit', label: 'edit.usage.transit', hint: 'edit.usage.transit.hint' },
  { value: 'storage', label: 'edit.usage.storage', hint: 'edit.usage.storage.hint' },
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
    body = target.type === 'resource' ? <ResourceForm {...props} /> : target.type === 'zone' ? <ZoneForm {...props} /> : target.type === 'flow' ? <FlowForm {...props} /> : <EntityForm {...props} />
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
  /** `after` : à faire une fois la configuration enregistrée (ex. écrire la fiche de documentation) ; son échec s'ajoute au message de réussite. */
  const submit = (newCode: string, body: Record<string, unknown>, what: string, problems: string[] = [], after?: (savedCode: string) => Promise<unknown>) => {
    setLocal(problems)
    if (problems.length) return
    save.mutate({ kind, code, body: code || kind === 'flows' ? body : { code: newCode, ...body } }, {
      onSuccess: async (r: SaveResult) => {
        const lines = [...r.warnings]
        if (r.deactivated.flows.length) lines.unshift(t('edit.saved.deactivated', { codes: r.deactivated.flows.join(', ') }))
        if (after) {
          try { await after(r.code) } catch (e) { lines.push(t('edit.docNotSaved', { reason: e instanceof Error ? e.message : String(e) })) }
        }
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
  const [addPrice, setAddPrice] = useState(false)
  const canPrice = canEditPrices(useAuth().state)
  const { openPrice } = useEditor()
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
    }, displayName(namePayload(name), lang, codeField.value), problems,
    addPrice && !code ? async (saved) => { openPrice(saved) } : undefined)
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
        {!code && canPrice && (
          <Field label={t('edit.addPrice')} hint={t('edit.addPriceHint')}>
            <span className="check"><input type="checkbox" checked={addPrice} onChange={(e) => setAddPrice(e.target.checked)} />{t('edit.addPriceCheck')}</span>
          </Field>
        )}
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
  const [boundary, setBoundary] = useState<ZoneBoundary | ''>(existing?.boundary ?? '')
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
    s.submit(codeField.value, { name: namePayload(name), parent: orNull(parent), boundary: boundary || null, description: orNull(description) },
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
        <Field label={t('edit.boundary')} hint={t('edit.boundaryHint')}>
          <select value={boundary} onChange={(e) => setBoundary(e.target.value as ZoneBoundary | '')}>
            <option value="">{t('edit.boundary.none')}</option>
            <option value="in">{t('edit.boundary.in')}</option>
            <option value="out">{t('edit.boundary.out')}</option>
          </select>
        </Field>
        <Field label={t('edit.description')} wide><textarea rows={2} value={description} onChange={(e) => setDescription(e.target.value)} /></Field>
        {!code && <p className="muted is-wide">{t('edit.zoneEmptyHint')}</p>}
      </div>
      <Footer s={s} onCancel={onCancel} />
    </form>
  )
}

/* ------------------------------------------------------------------ flux seul */

/** Création d'un flux entre deux équipements existants (sans passer par la fiche d'un équipement). */
function FlowForm({ model, onCancel, onSaved }: FormProps) {
  const t = useT()
  const { lang } = useLang()
  const s = useSubmit('flows', null, onSaved)
  const [source, setSource] = useState('')
  const [target, setTarget] = useState('')
  const [resource, setResource] = useState(model.resources[0]?.code ?? '')
  const [loss, setLoss] = useState(false)
  const [usage, setUsage] = useState<FlowUsage>('consumption')
  const [max, setMax] = useState('')
  const [description, setDescription] = useState('')
  const entities = useMemo(() => model.entities.map((e) => ({ code: e.code, name: displayName(e.name, lang, e.code) }))
    .sort((a, b) => a.name.localeCompare(b.name, lang)), [model, lang])
  const resourceName = (code: string) => displayName(model.resources.find((r) => r.code === code)?.name ?? code, lang, code)
  const unit = model.resources.find((r) => r.code === resource)?.unit ?? ''

  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    const problems: string[] = []
    if (!source || !target || !resource) problems.push(t('edit.problem.flowEnds'))
    else if (source === target) problems.push(t('edit.problem.flowSame'))
    const maxValue = parseQuantity(max)
    if (!loss && max.trim() !== '' && !(maxValue > 0)) problems.push(t('edit.problem.max'))
    s.submit('', {
      from_entity: source, to_entity: target, resource, loss,
      ...(!loss && usage !== 'consumption' ? { usage } : {}), ...(!loss && usage !== 'transit' && maxValue > 0 ? { max: maxValue } : {}),
      ...(orNull(description) ? { description: orNull(description) } : {}),
    }, `${resourceName(resource)}: ${entities.find((x) => x.code === source)?.name ?? source} → ${entities.find((x) => x.code === target)?.name ?? target}`, problems)
  }

  const picker = (value: string, set: (v: string) => void, label: TKey) => (
    <Field label={t(label)}>
      <select value={value} onChange={(e) => set(e.target.value)}>
        <option value="">{t('edit.flowChoose')}</option>
        {entities.map((x) => <option key={x.code} value={x.code}>{x.name}</option>)}
      </select>
    </Field>
  )
  return (
    <form className="modal-form" onSubmit={onSubmit}>
      <div className="modal-body form-grid">
        <Field label={t('edit.flowResource')}>
          <select value={resource} onChange={(e) => setResource(e.target.value)}>
            {model.resources.map((r) => <option key={r.code} value={r.code}>{resourceName(r.code)}</option>)}
          </select>
        </Field>
        <div className="ffield">
          <span className="ffield-label">{t('edit.flowKind')}</span>
          <LossCheck checked={loss} onChange={setLoss} />
          {loss && <span className="ffield-hint">{t('edit.flowLossHint')}</span>}
        </div>
        {picker(source, setSource, 'edit.flowFromField')}
        {picker(target, setTarget, 'edit.flowToField')}
        {!loss && (
          <div className="ffield is-wide">
            <span className="ffield-label">{t('edit.flowUsageField')}</span>
            <UsageControls usage={usage} max={max} unit={unit} onUsage={setUsage} onMax={setMax} />
            <span className="ffield-hint">{t('edit.flowUsageHint')}</span>
          </div>
        )}
        <Field label={t('edit.description')} wide><input type="text" value={description} onChange={(e) => setDescription(e.target.value)} /></Field>
      </div>
      <Footer s={s} onCancel={onCancel} />
    </form>
  )
}

/* ------------------------------------------------------------------ entité (machine, source...) et ses flux */

interface NewFlow { id: number; direction: 'in' | 'out'; resource: string; other: string; loss: boolean; usage: FlowUsage; max: string }
/** Usage / maximum modifiés sur une ligne existante (le maximum se saisit en texte). */
interface LineEdit { usage?: FlowUsage; max?: string; other?: string; loss?: boolean }
let nextId = 1

/** « Consommation · max 40 kWh / h » : ce que la ligne dit, y compris les modifications en cours. */
function lineSummary(t: (k: TKey, v?: Record<string, string | number>) => string, edit: LineEdit | undefined, f: FlowItem, unit: string): string {
  const usage = edit?.usage ?? f.usage
  const text = edit?.max !== undefined ? edit.max.trim() : f.max === null ? '' : String(f.max)
  const max = parseQuantity(text)
  const label = t(USAGE_OPTIONS.find((o) => o.value === usage)!.label)
  if (usage === 'transit' || !(max > 0)) return ` · ${label}`
  return ` · ${label}, ${t(usage === 'storage' ? 'edit.maxIs.storage' : 'edit.maxIs.consumption', { value: `${fmtNumber(max)} ${prettyUnit(unit)}` })}`
}

/** Usage d'une ligne Input (consommation par défaut, transit, stockage) et son maximum : par heure, ou capacité du stock. */
function UsageControls({ usage, max, unit, onUsage, onMax }: {
  usage: FlowUsage; max: string; unit: string; onUsage: (u: FlowUsage) => void; onMax: (m: string) => void
}) {
  const t = useT()
  return (
    <span className="fe-usage">
      <select value={usage} aria-label={t('edit.usage')} title={t(USAGE_OPTIONS.find((o) => o.value === usage)!.hint)} onChange={(e) => onUsage(e.target.value as FlowUsage)}>
        {USAGE_OPTIONS.map((o) => <option key={o.value} value={o.value}>{t(o.label)}</option>)}
      </select>
      {usage !== 'transit' && (
        <label className="fe-max">
          <input type="text" inputMode="decimal" value={max} placeholder={t(usage === 'storage' ? 'edit.max.storage' : 'edit.max.consumption')}
            aria-label={t(usage === 'storage' ? 'edit.max.storage' : 'edit.max.consumption')} onChange={(e) => onMax(e.target.value)} />
          <span className="muted">{prettyUnit(unit)}{usage === 'consumption' ? '/h' : ''}</span>
        </label>
      )}
    </span>
  )
}

/** Case « Perte » d'une sortie : ce qui sort sans être utilisé (chaleur perdue, rejets). */
function LossCheck({ checked, onChange }: { checked: boolean; onChange: (v: boolean) => void }) {
  const t = useT()
  return (
    <label className="fe-loss" title={t('edit.flowLossHint')}>
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} /> {t('edit.lossCheck')}
    </label>
  )
}

function EntityForm({ model, code, onCancel, onSaved }: FormProps) {
  const t = useT()
  const { lang } = useLang()
  const existing = code ? model.entities.find((x) => x.code === code) : undefined
  const [name, setName] = useState<NameFields>(nameFields(existing?.name))
  const [zone, setZone] = useState(existing?.zone ?? model.zones.find((z) => z.parent)?.code ?? '')
  const [icon, setIcon] = useState<string | null>(existing?.display?.icon ?? null)
  // Description = fiche de l'équipement dans la documentation (créée à la première description). `null` : pas touchée.
  const canWiki = canWriteDocs(useAuth().state)
  const docQ = useEquipmentDoc(code, lang)
  const doc = docQ.data?.page ?? null
  const saveDoc = useSaveEquipmentDoc()
  const [description, setDescription] = useState<string | null>(null)
  const docReady = code === null || docQ.isSuccess
  const docStart = doc?.body ?? existing?.description ?? ''
  const [lineEdits, setLineEdits] = useState<Record<string, LineEdit>>({})
  const [editing, setEditing] = useState<ReadonlySet<string>>(new Set())   // lignes dont le crayon est ouvert
  const [removed, setRemoved] = useState<ReadonlySet<string>>(new Set())
  const [added, setAdded] = useState<NewFlow[]>([])
  const codeField = useCode(name, useMemo(() => new Set(model.entities.map((x) => x.code)), [model]))
  const s = useSubmit('entities', code, onSaved)

  const entityName = useMemo(() => new Map(model.entities.map((x) => [x.code, displayName(x.name, lang, x.code)])), [model, lang])
  const resourceUnit = useMemo(() => new Map(model.resources.map((r) => [r.code, r.unit])), [model])
  const resourceName = useMemo(() => new Map(model.resources.map((r) => [r.code, displayName(r.name, lang, r.code)])), [model, lang])
  const current: FlowItem[] = code ? model.flows.filter((f) => f.from === code || f.to === code) : []
  const others = useMemo(() => model.entities.filter((x) => x.code !== code)
    .sort((a, b) => (entityName.get(a.code) ?? '').localeCompare(entityName.get(b.code) ?? '', lang)), [model, code, entityName, lang])
  if (code && !existing) return <Missing code={code} onCancel={onCancel} />

  const patch = (id: number, p: Partial<NewFlow>) => setAdded((list) => list.map((f) => (f.id === id ? { ...f, ...p } : f)))
  const addFlow = (direction: 'in' | 'out') =>
    setAdded((list) => [...list, { id: nextId++, direction, resource: model.resources[0]?.code ?? '', other: '', loss: false, usage: 'consumption', max: '' }])
  const toggleEditing = (c: string) => setEditing((prev) => {
    const next = new Set(prev)
    if (next.has(c)) next.delete(c)
    else next.add(c)
    return next
  })
  const editLine = (c: string, p: LineEdit) => setLineEdits((prev) => ({ ...prev, [c]: { ...prev[c], ...p } }))
  const toggleRemoved = (c: string) => setRemoved((prev) => {
    const next = new Set(prev)
    if (next.has(c)) next.delete(c)
    else next.add(c)
    return next
  })

  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    const problems = baseProblems(t, name, code, codeField.error)
    if (added.some((f) => !f.resource || !f.other)) problems.push(t('edit.problem.flow'))
    const badMax = [...Object.values(lineEdits).map((l) => l.max), ...added.map((f) => f.max)]
      .some((m) => m !== undefined && m.trim() !== '' && !(parseQuantity(m) > 0))
    if (badMax) problems.push(t('edit.problem.max'))
    const flows = [
      ...current.filter((f) => !removed.has(f.code)).map((f) => {
        const e = lineEdits[f.code]
        const incoming = f.to === code
        const end = incoming ? f.from : f.to
        const max = e?.max !== undefined ? parseQuantity(e.max) : NaN
        const cleared = e?.max !== undefined && e.max.trim() === '' && f.max !== null
        return {
          code: f.code, ...(e?.other && e.other !== end ? { other: e.other } : {}),
          ...(!incoming && e?.loss !== undefined && e.loss !== f.loss ? { loss: e.loss } : {}),
          ...(e?.usage && e.usage !== f.usage ? { usage: e.usage } : {}),
          ...(max > 0 && max !== f.max ? { max } : {}), ...(cleared || e?.usage === 'transit' ? { no_max: true } : {}),
        }
      }),
      ...added.map((f) => {
        const isIn = f.direction === 'in' && !f.loss
        const max = parseQuantity(f.max)
        return {
          direction: f.direction, resource: f.resource, other: f.other, loss: f.direction === 'out' && f.loss,
          ...(isIn && f.usage !== 'consumption' ? { usage: f.usage } : {}), ...(isIn && f.usage !== 'transit' && max > 0 ? { max } : {}),
        }
      }),
    ]
    const written = description !== null && description.trim() !== docStart.trim() ? description : null
    // La version modifiée est celle qu'on a lue : la langue de la fiche existante (même si ce n'est pas celle de l'interface), sinon la langue de l'interface.
    const writeDoc = written === null || !canWiki ? undefined
      : (savedCode: string) => saveDoc.mutateAsync({ code: savedCode, lang: doc?.lang ?? lang, body: written, baseRev: doc?.rev })
    s.submit(codeField.value, { name: namePayload(name), zone: orNull(zone), icon, flows }, displayName(namePayload(name), lang, codeField.value), problems, writeDoc)
  }

  return (
    <form className="modal-form" onSubmit={onSubmit}>
      <div className="modal-body form-grid">
        <NameField value={name} onChange={setName} />
        <CodeField code={code ?? codeField} editing={!!code} />
        <Field label={t('edit.zone')}>
          <select value={zone} onChange={(e) => setZone(e.target.value)}>
            <option value="">{t('edit.zoneNone')}</option>
            {model.zones.map((z) => <option key={z.code} value={z.code}>{displayName(z.name, lang, z.code)}</option>)}
          </select>
        </Field>
        <Field label={t('edit.icon')} wide>
          <IconPicker value={icon} onChange={setIcon} fallback={entityIcon('entity')} />
        </Field>

        {canWiki && (
          <div className="ffield is-wide">
            <span className="ffield-label">{t('edit.documentation')}</span>
            {docReady
              ? (
                <RichEditor key={`${code}-${doc?.rev ?? 0}`} value={docStart} editable placeholder={t('edit.documentation.placeholder')} onChange={setDescription}
                  onUploadImage={async (file) => (await uploadDocImage(file)).url} />
              )
              : <p className="muted">{t('docs.loading')}</p>}
            <span className="ffield-hint">{t(doc?.fallback ? 'edit.documentation.fallback' : 'edit.documentation.hint', { lang: doc ? doc.lang.toUpperCase() : lang.toUpperCase() })}</span>
          </div>
        )}

        <fieldset className="fset is-wide">
          <legend>{t('edit.flows')}</legend>
          {current.length === 0 && added.length === 0 && <p className="ffield-hint">{t('edit.flowsNone')}</p>}
          <ul className="flow-edit">
            {current.map((f) => {
              const incoming = f.to === code
              const gone = removed.has(f.code)
              const edit = lineEdits[f.code]
              const other = edit?.other ?? (incoming ? f.from : f.to)
              const loss = !incoming && (edit?.loss ?? f.loss)
              const open = editing.has(f.code) && !gone
              return (
                <li key={f.code} className={gone ? 'is-removed' : ''}>
                  <span className="fe-dir">{incoming ? t('io.input') : loss ? t('io.outputLoss') : t('io.output')}</span>
                  <span className="fe-text">
                    <b>{resourceName.get(f.resource) ?? f.resource}</b> {incoming ? t('edit.flowFrom') : t('edit.flowTo')} {entityName.get(other) ?? other}
                    {incoming && !f.loss && <em className="fe-summary">{lineSummary(t, edit, f, resourceUnit.get(f.resource) ?? '')}</em>}
                  </span>
                  {!gone && (
                    <button type="button" className={`icon-btn${open ? ' is-on' : ''}`} onClick={() => toggleEditing(f.code)}
                      aria-expanded={open} aria-label={t('edit.flowEdit')} title={t('edit.flowEdit')}>
                      <Pencil size={15} aria-hidden="true" />
                    </button>
                  )}
                  <button type="button" className="icon-btn" onClick={() => toggleRemoved(f.code)}
                    aria-label={gone ? t('edit.flowKeep') : t('edit.flowRemove')} title={gone ? t('edit.flowKeep') : t('edit.flowRemoveHint')}>
                    {gone ? <Undo2 size={15} aria-hidden="true" /> : <Trash2 size={15} aria-hidden="true" />}
                  </button>
                  {open && (
                    <div className="fe-panel">
                      <label className="fe-other">
                        <span className="muted">{incoming ? t('edit.flowFromField') : t('edit.flowToField')}</span>
                        <select value={other} aria-label={t('edit.flowOther')} onChange={(e) => editLine(f.code, { other: e.target.value })}>
                          {others.map((x) => <option key={x.code} value={x.code}>{entityName.get(x.code)}</option>)}
                        </select>
                      </label>
                      {!incoming && <LossCheck checked={loss} onChange={(v) => editLine(f.code, { loss: v })} />}
                      {incoming && !f.loss && (
                        <UsageControls usage={edit?.usage ?? f.usage} max={edit?.max ?? (f.max === null ? '' : String(f.max))}
                          unit={resourceUnit.get(f.resource) ?? ''} onUsage={(usage) => editLine(f.code, { usage })} onMax={(max) => editLine(f.code, { max })} />
                      )}
                    </div>
                  )}
                </li>
              )
            })}
            {added.map((f) => {
              const choices = others
              return (
                <li key={f.id} className="is-new">
                  <select value={f.direction} aria-label={t('edit.flowDirection')}
                    onChange={(e) => patch(f.id, { direction: e.target.value === 'in' ? 'in' : 'out', loss: false, other: '' })}>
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
                  {f.direction === 'out' && <LossCheck checked={f.loss} onChange={(loss) => patch(f.id, { loss })} />}
                  {f.direction === 'in' && (
                    <UsageControls usage={f.usage} max={f.max} unit={resourceUnit.get(f.resource) ?? ''}
                      onUsage={(usage) => patch(f.id, { usage })} onMax={(max) => patch(f.id, { max })} />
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
            <button type="button" className="btn" onClick={() => addFlow('out')} disabled={model.resources.length === 0}><Icon icon={Plus} size={14} /> {t('io.output')}</button>
            <span className="ffield-hint">{t('edit.flowsHint')}</span>
          </div>
        </fieldset>
      </div>
      <Footer s={s} onCancel={onCancel} />
    </form>
  )
}
