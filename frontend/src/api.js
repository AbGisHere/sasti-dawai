import sample from './mock/sample_result.json'
import { t } from './i18n.js'

const API = (import.meta.env.VITE_API_URL || '').replace(/\/+$/, '')
export const USE_MOCK = !API || import.meta.env.VITE_MOCK === '1'
export const ALLOWED = ['application/pdf', 'image/jpeg', 'image/png']
export const MAX_BYTES = 10 * 1024 * 1024

export class ApiError extends Error {}

export function validateFile(file) {
  if (!ALLOWED.includes(file.type)) return t.errType
  if (file.size === 0) return t.errEmpty
  if (file.size > MAX_BYTES) return t.errSize
  return null
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

async function request(url, opts, ms, signal) {
  const ctrl = new AbortController()
  const timer = setTimeout(() => ctrl.abort('timeout'), ms)
  signal?.addEventListener('abort', () => ctrl.abort('cancel'))
  try {
    return await fetch(url, { ...opts, signal: ctrl.signal })
  } catch (e) {
    if (ctrl.signal.reason === 'cancel') throw e
    throw new ApiError(ctrl.signal.aborted ? t.errTimeout : t.errNetwork)
  } finally {
    clearTimeout(timer)
  }
}

function httpError(status, fallback) {
  if (status === 400 || status === 422) return new ApiError(t.errBad)
  if (status >= 500) return new ApiError(t.errServer)
  return new ApiError(fallback)
}

// onStage(1|2|3) reports progress for UI messages.
export async function analyze(file, onStage, signal) {
  if (USE_MOCK) {
    onStage(1); await sleep(900)
    onStage(2); await sleep(2200)
    onStage(3); await sleep(2200)
    return sample
  }
  onStage(1)
  const up = await request(`${API}/upload`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ content_type: file.type, size: file.size }),
  }, 30000, signal)
  if (!up.ok) throw httpError(up.status, t.errUpload)
  const { upload_url, s3_key } = await up.json()

  const put = await request(upload_url, {
    method: 'PUT',
    headers: { 'Content-Type': file.type },
    body: file,
  }, 90000, signal)
  if (!put.ok) throw new ApiError(t.errUpload)

  onStage(2)
  const stageTimer = setTimeout(() => onStage(3), 7000)
  try {
    const res = await request(`${API}/process`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ s3_key }),
    }, 90000, signal)
    if (!res.ok) throw httpError(res.status, t.errServer)
    return await res.json()
  } finally {
    clearTimeout(stageTimer)
  }
}
