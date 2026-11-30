import { useEffect, useRef, useState } from 'react'
import { rematch, ApiError } from '../api.js'
import { t } from '../i18n.js'
import Counter from './Counter.jsx'
import MedEditor from './MedEditor.jsx'

const inr = (n) => '₹' + Math.round(n).toLocaleString('en-IN')
const price = (n) => '₹' + Number(n).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })

// Build slot groups in API order; rows come from medicines whose timing.slots include the slot.
function groupBySlot(data, meds) {
  const order = Object.keys(data.schedule || {})
  const groups = order.map((slot) => ({
    slot,
    label: data.slot_labels?.[slot] || slot.replace(/_/g, ' '),
    meds: meds.filter((m) => m.timing?.slots?.some((s) => s.slot === slot)),
  })).filter((g) => g.meds.length)
  const placed = new Set(groups.flatMap((g) => g.meds))
  const rest = meds.filter((m) => !placed.has(m))
  if (rest.length) groups.push({ slot: 'other', label: t.otherSlot, meds: rest })
  return groups
}

function Savings({ s }) {
  if (!s || !(s.monthly > 0 || s.yearly > 0)) return null
  return (
    <section aria-labelledby="sv-h" className="rounded-3xl bg-brand-700 p-5 text-white">
      <h2 id="sv-h" className="text-lg font-bold text-brand-100">{t.savingsTitle}</h2>
      <div className="mt-2 flex flex-wrap items-end gap-x-6 gap-y-1">
        <p><span className="text-4xl font-bold">{inr(s.monthly)}</span> <span className="text-lg">{t.perMonth}</span></p>
        <p><span className="text-2xl font-bold text-accent-500">{inr(s.yearly)}</span> <span className="text-lg">{t.perYear}</span></p>
      </div>
      {s.note && <p className="mt-3 text-base text-brand-100">{s.note}</p>}
    </section>
  )
}

const FIELDS = ['brand_name', 'strength', 'dose_pattern', 'frequency_raw', 'food_relation', 'duration']
const norm = (v) => (v || (v === 0 ? v : '')) + ''
let nextId = 1
const mkEntry = (ref) => ({ id: nextId++, ref, status: 'same', removed: false, fields: null })

function entryFields(e) {
  const o = e.ref ? e.ref.original : {}
  return { ...Object.fromEntries(FIELDS.map((k) => [k, norm(o[k])])), ...(e.fields || {}) }
}

function toExtracted(e) {
  const f = entryFields(e)
  if (e.status === 'same' && e.ref) return e.ref.original
  if (e.ref) return { ...e.ref.original, ...f, source: 'user', confidence: 'high' }
  return {
    raw_text: [f.brand_name, f.strength, f.dose_pattern, f.duration].filter(Boolean).join(' '),
    form: '', special_instructions: '', ...f, source: 'user', confidence: 'high',
  }
}

function Med({ m, entry, editing, busy, onEdit, onRemove, onSave, onCancel, edited }) {
  const o = m ? m.original : {}
  const f = entryFields(entry)
  const pending = entry.status !== 'same'
  const low = !pending && m?.confidence === 'low'
  const mid = !pending && m?.confidence === 'medium'
  const g = pending ? null : m?.generic
  const name = [f.brand_name, f.strength].filter(Boolean).join(' ')
  const dose = [f.dose_pattern, f.frequency_raw, f.duration].filter(Boolean).join(' · ')
  return (
    <li className={'rounded-2xl bg-white p-4 ring-1 ' + (low ? 'ring-2 ring-accent-600 border-l-8 border-accent-500' : 'ring-black/10')}>
      {editing ? (
        <MedEditor initial={f} onSave={onSave} onCancel={onCancel} />
      ) : (<>
        {(low || mid) && (
          <p className={'mb-2 inline-block rounded-lg px-2 py-1 text-sm font-bold ' + (low ? 'bg-accent-500 text-[#1b1200]' : 'bg-amber-100 text-amber-900')}>
            <span aria-hidden="true">⚠ </span>{low ? t.lowConf : t.medConf}
          </p>
        )}
        {pending ? (
          <p className="mb-2 inline-block rounded-lg bg-amber-100 px-2 py-1 text-sm font-bold text-amber-900">{t.pendingBadge}</p>
        ) : edited && (
          <p className="mb-2 inline-block rounded-lg bg-brand-100 px-2 py-1 text-sm font-bold text-brand-900"><span aria-hidden="true">✓ </span>{t.editedBadge}</p>
        )}
        <p className="text-base text-ink/80">{t.original}: <span className="font-bold text-ink">{name}</span></p>
        {dose && <p className="text-base text-ink/70">{dose}</p>}
        {g ? (
          <div className="mt-2 rounded-xl bg-brand-50 p-3">
            <p className="text-sm font-bold text-brand-700"><span aria-hidden="true">→ </span>{t.switchTo}</p>
            <p className="text-lg font-bold leading-snug text-brand-900">{g.name}</p>
            <p className="text-base text-ink/80">{t.mrp} {price(g.mrp)} · {t.pack} {g.pack_size}</p>
            {m.savings?.monthly > 0 && (
              <p className="mt-1 text-base font-bold text-brand-700">{t.saveMonth} {inr(m.savings.monthly)} {t.perMonth}</p>
            )}
          </div>
        ) : !pending && (
          <div className="mt-2 rounded-xl bg-stone-100 p-3">
            <p className="text-lg font-bold text-ink"><span aria-hidden="true">✓ </span>{t.continueAsPrescribed}</p>
            {m?.reason && <p className="text-base text-ink/80">{m.reason}</p>}
          </div>
        )}
        {!pending && m?.timing?.needs_confirmation && (
          <p className="mt-2 rounded-lg border-2 border-accent-600 bg-amber-50 p-2 text-base text-amber-950">
            <span className="font-bold">{t.confirmTiming}</span>
            {m.timing.raw && <span className="block text-sm">“{m.timing.raw}”</span>}
          </p>
        )}
        <div className="mt-3 flex gap-2">
          <button type="button" disabled={busy} onClick={onEdit} aria-label={`${t.edit}: ${name}`} className="btn btn-secondary flex-1 !min-h-[52px] !py-2 !text-base">
            <span aria-hidden="true">✏️</span> {t.edit}
          </button>
          <button type="button" disabled={busy} onClick={onRemove} aria-label={`${t.remove}: ${name}`} className="btn btn-secondary flex-1 !min-h-[52px] !py-2 !text-base">
            <span aria-hidden="true">🗑️</span> {t.remove}
          </button>
        </div>
      </>)}
    </li>
  )
}

export default function Result({ data, onReset, onUpdate, userNames = [] }) {
  const [counter, setCounter] = useState(false)
  const [entries, setEntries] = useState(() => data.medicines.map(mkEntry))
  const [editing, setEditing] = useState(null) // entry id | 'new' | null
  const [toast, setToast] = useState(null) // id of last removed entry
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const toastTimer = useRef(null)
  useEffect(() => () => clearTimeout(toastTimer.current), [])

  const live = entries.filter((e) => !e.removed)
  const refEntry = new Map(entries.filter((e) => e.ref).map((e) => [e.ref, e]))
  const added = live.filter((e) => !e.ref)
  const changed = entries.filter((e) => (e.status !== 'same' || e.removed) && !(e.removed && !e.ref))
  const names = new Set(userNames)
  const isEdited = (m) => m.original?.source === 'user' || names.has(norm(m.original?.brand_name).toLowerCase())
  const groups = groupBySlot(data, data.medicines.filter((m) => !refEntry.get(m)?.removed))
  const needsHelp = data.warnings?.length > 0 || data.medicines.some((m) => m.confidence === 'low' || m.confidence === 'medium')

  const patch = (id, fn) => setEntries((es) => es.map((e) => (e.id === id ? fn(e) : e)))

  function save(entry, vals) {
    const o = entry.ref ? entry.ref.original : null
    const same = o && FIELDS.every((k) => norm(o[k]) === vals[k])
    patch(entry.id, (e) => ({ ...e, fields: same ? null : vals, status: same ? 'same' : e.ref ? 'edit' : 'add' }))
    setEditing(null); setError('')
  }
  function addNew(vals) {
    const e = { ...mkEntry(null), status: 'add', fields: vals }
    setEntries((es) => [...es, e]); setEditing(null); setError('')
  }
  function remove(entry) {
    if (!entry.ref) { setEntries((es) => es.filter((e) => e.id !== entry.id)) }
    else patch(entry.id, (e) => ({ ...e, removed: true }))
    if (entry.ref) {
      setToast(entry.id); clearTimeout(toastTimer.current)
      toastTimer.current = setTimeout(() => setToast(null), 10000)
    }
    if (editing === entry.id) setEditing(null)
    setError('')
  }
  function undo() {
    patch(toast, (e) => ({ ...e, removed: false })); setToast(null)
  }

  async function update() {
    if (!live.length) { setError(t.nothingLeft); return }
    const corrections = []
    for (const e of entries) {
      const f = entryFields(e)
      if (e.removed && e.ref) corrections.push({ ocr_text: e.ref.original.raw_text || '', corrected_brand: norm(e.ref.original.brand_name), action: 'remove' })
      else if (e.removed) continue
      else if (e.status === 'edit' && f.brand_name !== norm(e.ref.original.brand_name)) corrections.push({ ocr_text: e.ref.original.raw_text || '', corrected_brand: f.brand_name, action: 'edit' })
      else if (e.status === 'add') corrections.push({ ocr_text: '', corrected_brand: f.brand_name, action: 'add' })
    }
    setBusy(true); setError('')
    try {
      const res = await rematch(live.map(toExtracted), corrections)
      if (!res?.medicines?.length) throw new ApiError(t.errNoMeds)
      const edited = live.filter((e) => e.status !== 'same').map((e) => entryFields(e).brand_name.toLowerCase())
      onUpdate(res, [...new Set([...userNames, ...edited])])
    } catch (e) {
      setError(e instanceof ApiError && e.message !== t.errServer ? `${e.message} ${t.updateFailed}` : t.updateFailed)
      setBusy(false)
    }
  }

  const medProps = (entry) => ({
    entry, busy, editing: editing === entry.id,
    onEdit: () => setEditing(entry.id), onRemove: () => remove(entry),
    onSave: (v) => save(entry, v), onCancel: () => setEditing(null),
  })

  return (
    <main className="mx-auto max-w-xl space-y-5 px-4 py-5 pb-10">
      <p className="text-lg font-bold text-brand-700"><span aria-hidden="true">₹ </span>{t.appName}</p>
      <Savings s={data.total_savings} />

      {data.warnings?.length > 0 && (
        <section role="alert" aria-labelledby="wr-h" className="rounded-2xl border-2 border-accent-600 bg-amber-100 p-4 text-amber-950">
          <h2 id="wr-h" className="text-lg font-bold"><span aria-hidden="true">⚠ </span>{t.warnings}</h2>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-base">
            {data.warnings.map((w, i) => <li key={i}>{typeof w === 'string' ? w : JSON.stringify(w)}</li>)}
          </ul>
        </section>
      )}

      {needsHelp && (
        <p className="rounded-2xl bg-brand-50 p-3 text-base font-bold text-brand-900">{t.somethingWrong}</p>
      )}

      <button type="button" onClick={() => setCounter(true)} className="btn btn-accent w-full text-xl min-h-[64px]">
        <span aria-hidden="true">🏪</span> {t.showCounter}
      </button>

      <h2 className="text-xl font-bold text-brand-900">{t.scheduleTitle}</h2>
      {groups.map((g) => (
        <section key={g.slot} aria-label={g.label} className="rounded-3xl bg-brand-50 p-3">
          <h3 className="px-1 pb-2 text-xl font-bold text-brand-900">{g.label}</h3>
          <ul className="space-y-3">
            {g.meds.map((m) => <Med key={refEntry.get(m).id} m={m} edited={isEdited(m)} {...medProps(refEntry.get(m))} />)}
          </ul>
        </section>
      ))}

      {added.length > 0 && (
        <section aria-labelledby="nm-h" className="rounded-3xl bg-brand-50 p-3">
          <h3 id="nm-h" className="px-1 text-xl font-bold text-brand-900">{t.newMedsTitle}</h3>
          <p className="px-1 pb-2 text-base text-ink/80">{t.newMedsNote}</p>
          <ul className="space-y-3">{added.map((e) => <Med key={e.id} m={null} {...medProps(e)} />)}</ul>
        </section>
      )}

      <section aria-label={t.addMed} className="space-y-3">
        {editing === 'new' ? (
          <div className="rounded-2xl bg-white p-4 ring-2 ring-brand-700">
            <MedEditor initial={{}} onSave={addNew} onCancel={() => setEditing(null)} />
          </div>
        ) : (
          <button type="button" disabled={busy} onClick={() => setEditing('new')} className="btn btn-secondary w-full">
            <span aria-hidden="true">➕</span> {t.addMed}
          </button>
        )}
        <p className="text-sm text-ink/70">{t.correctionPrivacy}</p>
      </section>

      <aside className="rounded-2xl border-2 border-brand-700 bg-white p-4 text-base">
        <p className="font-bold text-brand-900">{t.disclaimerLabel}</p>
        <p>{data.disclaimer}</p>
      </aside>

      <button type="button" onClick={onReset} className="btn btn-secondary w-full">{t.uploadAnother}</button>

      {(changed.length > 0 || toast || error) && (
        <div className="sticky bottom-3 z-30 space-y-2">
          {toast && (
            <div role="status" className="flex items-center justify-between gap-3 rounded-2xl bg-ink px-4 py-2 text-white shadow-lg">
              <span className="text-base">{t.removedMsg}</span>
              <button type="button" onClick={undo} className="min-h-[48px] px-3 text-lg font-bold text-accent-500 underline">{t.undo}</button>
            </div>
          )}
          {error && <p role="alert" className="rounded-2xl border-2 border-red-800 bg-red-50 p-3 text-base font-bold text-red-900">{error}</p>}
          {changed.length > 0 && (
            <button type="button" disabled={busy} onClick={update} className="btn btn-accent w-full text-xl min-h-[64px] shadow-lg disabled:opacity-70">
              {busy ? t.updating : `🔄 ${t.updateResults}`}
              {!busy && <span className="text-base font-normal"> · {t.pendingCount(changed.length)}</span>}
            </button>
          )}
        </div>
      )}
      {counter && <Counter medicines={data.medicines.filter((m) => !refEntry.get(m)?.removed)} onClose={() => setCounter(false)} />}
    </main>
  )
}
