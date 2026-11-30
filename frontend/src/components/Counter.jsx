import { useEffect, useRef } from 'react'
import { t } from '../i18n.js'

export default function Counter({ medicines, onClose }) {
  const btn = useRef(null)
  useEffect(() => {
    btn.current?.focus()
    const prev = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    const esc = (e) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', esc)
    return () => { document.body.style.overflow = prev; window.removeEventListener('keydown', esc) }
  }, [onClose])

  const seen = new Set()
  const items = medicines.map((m) => {
    const generic = !!m.generic
    const name = generic ? m.generic.name : [m.original.brand_name, m.original.strength].filter(Boolean).join(' ')
    return { name, generic }
  }).filter((i) => !seen.has(i.name) && seen.add(i.name))

  return (
    <div role="dialog" aria-modal="true" aria-labelledby="ct-h"
      className="fixed inset-0 z-50 overflow-y-auto bg-black text-white">
      <div className="mx-auto max-w-xl px-5 py-6">
        <div className="flex items-start justify-between gap-3">
          <h2 id="ct-h" className="text-2xl font-bold text-yellow-300">{t.counterTitle}</h2>
          <button ref={btn} type="button" onClick={onClose}
            className="btn shrink-0 bg-white text-black min-h-[52px]">{t.close} ✕</button>
        </div>
        <ol className="mt-6 space-y-5">
          {items.map((i) => (
            <li key={i.name} className="border-b-2 border-white/30 pb-4">
              <p className="text-3xl font-bold leading-tight">{i.name}</p>
              <p className="mt-1 text-lg font-bold text-yellow-300">{i.generic ? t.counterGeneric : t.counterContinue}</p>
            </li>
          ))}
        </ol>
        <button type="button" onClick={onClose} className="btn mt-8 w-full bg-white text-black">{t.close}</button>
      </div>
    </div>
  )
}
