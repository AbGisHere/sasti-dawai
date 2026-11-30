import { t } from '../i18n.js'

export default function Progress({ stage, onCancel }) {
  const msg = { 1: t.stage1, 2: t.stage2, 3: t.stage3 }[stage] || t.stage4
  return (
    <main className="mx-auto flex min-h-dvh max-w-xl flex-col items-center justify-center px-6 text-center">
      <div className="text-6xl" aria-hidden="true">💊</div>
      <p role="status" aria-live="polite" className="mt-6 text-2xl font-bold text-brand-900">{msg}</p>
      <div className="mt-6 h-3 w-full max-w-xs overflow-hidden rounded-full bg-brand-100" aria-hidden="true">
        <div className="h-full w-2/5 rounded-full bg-brand-700" style={{ animation: 'bar 1.6s ease-in-out infinite' }} />
      </div>
      <p className="mt-6 text-base text-ink/80">{t.wait}</p>
      <button type="button" onClick={onCancel} className="btn btn-secondary mt-8">{t.startOver}</button>
    </main>
  )
}
