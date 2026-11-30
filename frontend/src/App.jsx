import { useRef, useState } from 'react'
import { t } from './i18n.js'
import { analyze, validateFile, ApiError } from './api.js'
import Landing from './components/Landing.jsx'
import Progress from './components/Progress.jsx'
import Result from './components/Result.jsx'

export default function App() {
  const [view, setView] = useState('landing') // landing | loading | result
  const [stage, setStage] = useState(1)
  const [error, setError] = useState('')
  const [result, setResult] = useState(null)
  const lastFile = useRef(null)
  const ctrl = useRef(null)

  async function run(file) {
    const bad = validateFile(file)
    if (bad) { setError(bad); setView('landing'); return }
    lastFile.current = file
    setError(''); setStage(1); setView('loading')
    ctrl.current = new AbortController()
    try {
      const data = await analyze(file, setStage, ctrl.current.signal)
      if (data.is_prescription === false) throw new ApiError(t.errNotRx)
      if (!data.medicines?.length) throw new ApiError(t.errNoMeds)
      setResult(data); setView('result'); window.scrollTo(0, 0)
    } catch (e) {
      if (ctrl.current.signal.aborted) return
      setError(e instanceof ApiError ? e.message : t.errServer)
      setView('landing')
    }
  }

  function reset() {
    ctrl.current?.abort()
    setResult(null); setError(''); setView('landing'); window.scrollTo(0, 0)
  }

  return (
    <div className="min-h-dvh">
      {view === 'landing' && (
        <Landing onFile={run} error={error} canRetry={!!lastFile.current && !!error}
          onRetry={() => run(lastFile.current)} />
      )}
      {view === 'loading' && <Progress stage={stage} onCancel={reset} />}
      {view === 'result' && <Result data={result} onReset={reset} />}
    </div>
  )
}
