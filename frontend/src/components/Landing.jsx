import { useRef } from 'react'
import { t } from '../i18n.js'

export default function Landing({ onFile, error, canRetry, onRetry }) {
  const cam = useRef(null)
  const pick = useRef(null)
  const handle = (e) => {
    const f = e.target.files?.[0]
    e.target.value = ''
    if (f) onFile(f)
  }
  return (
    <main className="mx-auto max-w-xl px-4 pb-12">
      <header className="-mx-4 bg-brand-700 px-4 pt-8 pb-10 text-white rounded-b-[2rem]">
        <p className="text-lg font-bold tracking-wide text-brand-100">
          <span aria-hidden="true">₹ </span>{t.appName}
        </p>
        <h1 className="mt-4 text-[1.7rem] leading-tight font-bold">{t.pitch}</h1>
      </header>

      <section className="-mt-6 rounded-3xl bg-white p-5 shadow-lg ring-1 ring-black/5" aria-labelledby="up-h">
        <h2 id="up-h" className="sr-only">{t.uploadCta}</h2>
        {error && (
          <div role="alert" className="mb-4 rounded-2xl border-2 border-red-700 bg-red-50 p-4 text-red-900 font-bold">
            {error}
            {canRetry && (
              <button type="button" onClick={onRetry} className="btn btn-secondary mt-3 w-full">{t.retry}</button>
            )}
          </div>
        )}
        <input ref={cam} type="file" accept="image/jpeg,image/png" capture="environment"
          onChange={handle} className="sr-only" tabIndex={-1} aria-hidden="true" />
        <input ref={pick} type="file" accept="image/jpeg,image/png,application/pdf"
          onChange={handle} className="sr-only" tabIndex={-1} aria-hidden="true" />
        <button type="button" onClick={() => cam.current.click()} className="btn btn-accent w-full text-xl min-h-[64px]">
          <span aria-hidden="true">📷</span> {t.takePhoto}
        </button>
        <button type="button" onClick={() => pick.current.click()} className="btn btn-primary mt-3 w-full text-xl min-h-[64px]">
          <span aria-hidden="true">📄</span> {t.chooseFile}
        </button>
        <p className="mt-3 text-center text-base text-ink/80">{t.fileHint}</p>
      </section>

      <section className="mt-8" aria-labelledby="how-h">
        <h2 id="how-h" className="text-xl font-bold text-brand-900">{t.howTitle}</h2>
        <ol className="mt-3 space-y-3">
          {t.steps.map(([title, body], i) => (
            <li key={title} className="flex gap-4 rounded-2xl bg-brand-50 p-4">
              <span aria-hidden="true" className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-brand-700 text-lg font-bold text-white">{i + 1}</span>
              <div>
                <p className="font-bold text-brand-900">{title}</p>
                <p className="text-base text-ink/90">{body}</p>
              </div>
            </li>
          ))}
        </ol>
      </section>

      <p className="mt-6 flex items-center justify-center gap-2 text-base font-bold text-brand-700">
        <span aria-hidden="true">🔒</span> {t.privacy}
      </p>
    </main>
  )
}
