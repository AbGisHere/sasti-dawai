import { useState } from 'react'
import { t } from '../i18n.js'
import Counter from './Counter.jsx'

const inr = (n) => '₹' + Math.round(n).toLocaleString('en-IN')
const price = (n) => '₹' + Number(n).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })

// Build slot groups in API order; rows come from medicines whose timing.slots include the slot.
function groupBySlot(data) {
  const order = Object.keys(data.schedule || {})
  const meds = data.medicines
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

function Med({ m }) {
  const o = m.original, g = m.generic
  const low = m.confidence === 'low'
  const mid = m.confidence === 'medium'
  const name = [o.brand_name, o.strength].filter(Boolean).join(' ')
  const dose = [o.dose_pattern, o.frequency_raw, o.duration].filter(Boolean).join(' · ')
  return (
    <li className={'rounded-2xl bg-white p-4 ring-1 ' + (low ? 'ring-2 ring-accent-600 border-l-8 border-accent-500' : 'ring-black/10')}>
      {(low || mid) && (
        <p className={'mb-2 inline-block rounded-lg px-2 py-1 text-sm font-bold ' + (low ? 'bg-accent-500 text-[#1b1200]' : 'bg-amber-100 text-amber-900')}>
          <span aria-hidden="true">⚠ </span>{low ? t.lowConf : t.medConf}
        </p>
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
      ) : (
        <div className="mt-2 rounded-xl bg-stone-100 p-3">
          <p className="text-lg font-bold text-ink"><span aria-hidden="true">✓ </span>{t.continueAsPrescribed}</p>
          {m.reason && <p className="text-base text-ink/80">{m.reason}</p>}
        </div>
      )}
      {m.timing?.needs_confirmation && (
        <p className="mt-2 rounded-lg border-2 border-accent-600 bg-amber-50 p-2 text-base text-amber-950">
          <span className="font-bold">{t.confirmTiming}</span>
          {m.timing.raw && <span className="block text-sm">“{m.timing.raw}”</span>}
        </p>
      )}
    </li>
  )
}

export default function Result({ data, onReset }) {
  const [counter, setCounter] = useState(false)
  const groups = groupBySlot(data)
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

      <button type="button" onClick={() => setCounter(true)} className="btn btn-accent w-full text-xl min-h-[64px]">
        <span aria-hidden="true">🏪</span> {t.showCounter}
      </button>

      <h2 className="text-xl font-bold text-brand-900">{t.scheduleTitle}</h2>
      {groups.map((g) => (
        <section key={g.slot} aria-label={g.label} className="rounded-3xl bg-brand-50 p-3">
          <h3 className="px-1 pb-2 text-xl font-bold text-brand-900">{g.label}</h3>
          <ul className="space-y-3">{g.meds.map((m, i) => <Med key={i} m={m} />)}</ul>
        </section>
      ))}

      <aside className="rounded-2xl border-2 border-brand-700 bg-white p-4 text-base">
        <p className="font-bold text-brand-900">{t.disclaimerLabel}</p>
        <p>{data.disclaimer}</p>
      </aside>

      <button type="button" onClick={onReset} className="btn btn-secondary w-full">{t.uploadAnother}</button>
      {counter && <Counter medicines={data.medicines} onClose={() => setCounter(false)} />}
    </main>
  )
}
