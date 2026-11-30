import { useEffect, useId, useRef, useState } from 'react'
import { t } from '../i18n.js'
import { suggest } from '../api.js'

const FORM_WORDS = /\s+(tablets?|tabs?|capsules?|caps?|syrup|suspension|injection|drops?|cream|gel|ointment|ointments|lotion|powder|sachet|inhaler)$/i
const STRENGTH_RE = /(\d+(?:\.\d+)?)\s*(mg|mcg|µg|g|ml|iu|%)/gi

// Turn a suggestion into {brand, strength}. Strength only when the composition has exactly one.
export function applySuggestion(sg) {
  let brand = sg.brand.replace(FORM_WORDS, '').trim()
  const found = [...(sg.composition || '').matchAll(STRENGTH_RE)]
  let strength = ''
  if (found.length === 1) {
    strength = `${found[0][1]} ${found[0][2].toLowerCase()}`
    // "Telma 40" + strength "40 mg" would show "Telma 40 40 mg" — drop the duplicated number.
    brand = brand.replace(new RegExp(`\\s+${found[0][1]}$`), '')
  }
  return { brand, strength }
}

function Field({ id, label, children, hint }) {
  return (
    <div>
      <label htmlFor={id} className="block text-base font-bold text-brand-900">{label}</label>
      {children}
      {hint && <p id={id + '-h'} className="text-sm text-ink/70">{hint}</p>}
    </div>
  )
}
const inputCls = 'mt-1 block w-full min-h-[52px] rounded-xl border-2 border-brand-700/40 bg-white px-3 text-lg focus:border-brand-700'

function NameCombobox({ value, onChange, onPick, id, invalid }) {
  const [items, setItems] = useState([])
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(-1)
  const [failed, setFailed] = useState(false)
  const [loading, setLoading] = useState(false)
  const ctrl = useRef(null)
  const timer = useRef(null)
  const skip = useRef(false) // don't search right after picking a suggestion
  const listId = useId()

  useEffect(() => {
    clearTimeout(timer.current)
    ctrl.current?.abort()
    const q = value.trim()
    if (skip.current) { skip.current = false; return }
    if (q.length < 2) { setItems([]); setOpen(false); setLoading(false); return }
    timer.current = setTimeout(async () => {
      ctrl.current = new AbortController()
      setLoading(true)
      try {
        const r = await suggest(q, ctrl.current.signal)
        setItems(r); setActive(-1); setFailed(false); setOpen(true)
      } catch (e) {
        if (ctrl.current.signal.aborted) return
        setItems([]); setFailed(true); setOpen(true)
      } finally { setLoading(false) }
    }, 250)
    return () => { clearTimeout(timer.current); ctrl.current?.abort() }
  }, [value])

  function pick(sg) {
    skip.current = true
    setOpen(false); setItems([]); setActive(-1)
    onPick(sg)
  }
  function onKey(e) {
    if (e.key === 'ArrowDown') {
      if (!items.length) return
      e.preventDefault(); setOpen(true); setActive((a) => (a + 1) % items.length)
    } else if (e.key === 'ArrowUp') {
      if (!items.length) return
      e.preventDefault(); setOpen(true); setActive((a) => (a <= 0 ? items.length - 1 : a - 1))
    } else if (e.key === 'Enter' && open && active >= 0) {
      e.preventDefault(); pick(items[active])
    } else if (e.key === 'Escape' && open) {
      e.preventDefault(); e.stopPropagation(); setOpen(false)
    }
  }
  const showList = open && value.trim().length >= 2
  return (
    <div className="relative">
      <input id={id} className={inputCls} type="text" autoComplete="off" autoCapitalize="words" spellCheck="false"
        role="combobox" aria-expanded={showList} aria-controls={listId} aria-autocomplete="list"
        aria-activedescendant={showList && active >= 0 ? `${listId}-${active}` : undefined}
        aria-invalid={invalid || undefined} aria-describedby={id + '-h'}
        value={value} onChange={(e) => { skip.current = false; onChange(e.target.value) }} onKeyDown={onKey}
        onBlur={() => setOpen(false)} onFocus={() => items.length && setOpen(true)} />
      <ul id={listId} role="listbox" aria-label={t.suggestionsLabel} hidden={!showList}
        className="absolute left-0 right-0 z-20 mt-1 max-h-72 overflow-auto rounded-xl border-2 border-brand-700 bg-white shadow-lg">
        {items.map((s, i) => (
          <li key={s.brand + i} id={`${listId}-${i}`} role="option" aria-selected={i === active}
            onMouseDown={(e) => e.preventDefault()} onClick={() => pick(s)}
            className={'cursor-pointer border-b border-black/5 px-3 py-2 min-h-[52px] ' + (i === active ? 'bg-brand-100' : 'bg-white')}>
            <span className="block text-lg font-bold leading-tight text-brand-900">{s.brand}</span>
            {s.composition && <span className="block text-sm text-ink/70">{s.composition}</span>}
          </li>
        ))}
        {!items.length && !loading && (
          <li role="presentation" className="px-3 py-3 text-base text-ink/70">{failed ? t.suggestionsFailed : t.noSuggestions}</li>
        )}
      </ul>
    </div>
  )
}

// value: {brand_name, strength, dose_pattern, frequency_raw, food_relation, duration}
export default function MedEditor({ initial, onSave, onCancel }) {
  const uid = useId()
  const [f, setF] = useState({
    brand_name: initial.brand_name || '', strength: initial.strength || '', dose_pattern: initial.dose_pattern || '',
    frequency_raw: initial.frequency_raw || '', food_relation: initial.food_relation || 'unspecified', duration: initial.duration || '',
  })
  const [moreOpen, setMoreOpen] = useState(!!(initial.frequency_raw || initial.duration || (initial.food_relation && initial.food_relation !== 'unspecified')))
  const [err, setErr] = useState(false)
  const set = (k) => (v) => setF((x) => ({ ...x, [k]: v }))
  const nameRef = useRef(null)
  useEffect(() => { nameRef.current?.querySelector('input')?.focus() }, [])

  function submit(e) {
    e.preventDefault()
    if (!f.brand_name.trim()) { setErr(true); nameRef.current?.querySelector('input')?.focus(); return }
    onSave(Object.fromEntries(Object.entries(f).map(([k, v]) => [k, v.trim()])))
  }
  function pick(sg) {
    const { brand, strength } = applySuggestion(sg)
    setF((x) => ({ ...x, brand_name: brand, strength: x.strength.trim() ? x.strength : strength }))
  }
  return (
    <form onSubmit={submit} onKeyDown={(e) => e.key === 'Escape' && onCancel()} className="space-y-3" noValidate>
      <div ref={nameRef}>
        <Field id={uid + 'n'} label={t.fName} hint={t.fNameHint}>
          <NameCombobox id={uid + 'n'} value={f.brand_name} invalid={err}
            onChange={(v) => { setErr(false); set('brand_name')(v) }} onPick={pick} />
        </Field>
        {err && <p role="alert" className="mt-1 text-base font-bold text-red-800">{t.nameRequired}</p>}
      </div>
      <div className="grid grid-cols-2 gap-3">
        <Field id={uid + 's'} label={t.fStrength}>
          <input id={uid + 's'} className={inputCls} value={f.strength} placeholder={t.fStrengthPh} onChange={(e) => set('strength')(e.target.value)} />
        </Field>
        <Field id={uid + 'd'} label={t.fDose}>
          <input id={uid + 'd'} className={inputCls} value={f.dose_pattern} placeholder={t.fDosePh} inputMode="text" onChange={(e) => set('dose_pattern')(e.target.value)} />
        </Field>
      </div>
      <details open={moreOpen} onToggle={(e) => setMoreOpen(e.currentTarget.open)} className="rounded-xl bg-white/60">
        <summary className="flex min-h-[52px] cursor-pointer items-center text-base font-bold text-brand-700">{t.more}</summary>
        <div className="space-y-3 pb-1">
          <Field id={uid + 'f'} label={t.fFreq}>
            <input id={uid + 'f'} className={inputCls} value={f.frequency_raw} placeholder={t.fFreqPh} onChange={(e) => set('frequency_raw')(e.target.value)} />
          </Field>
          <Field id={uid + 'fo'} label={t.fFood}>
            <select id={uid + 'fo'} className={inputCls} value={f.food_relation} onChange={(e) => set('food_relation')(e.target.value)}>
              <option value="unspecified">{t.foodUnspecified}</option>
              <option value="after_food">{t.foodAfter}</option>
              <option value="before_food">{t.foodBefore}</option>
              <option value="with_food">{t.foodWith}</option>
            </select>
          </Field>
          <Field id={uid + 'du'} label={t.fDuration}>
            <input id={uid + 'du'} className={inputCls} value={f.duration} placeholder={t.fDurationPh} onChange={(e) => set('duration')(e.target.value)} />
          </Field>
        </div>
      </details>
      <div className="flex gap-3">
        <button type="submit" className="btn btn-primary flex-1">{t.save}</button>
        <button type="button" onClick={onCancel} className="btn btn-secondary flex-1">{t.cancel}</button>
      </div>
    </form>
  )
}
