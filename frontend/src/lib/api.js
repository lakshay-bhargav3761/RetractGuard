/** Fetch wrapper that turns every failure into a readable Error with a `code`. */
export class ApiError extends Error {
  constructor(message, { code = 'request_failed', status = 0, requestId = null, payload = null } = {}) {
    super(message)
    this.name = 'ApiError'
    Object.assign(this, { code, status, requestId, payload })
  }
}

async function request(path, options = {}) {
  let response
  try {
    response = await fetch(`/api${path}`, options)
  } catch (cause) {
    if (cause?.name === 'AbortError') throw cause
    throw new ApiError('The RetractGuard server could not be reached. Check that it is running, then try again.', { code: 'offline' })
  }
  if (response.ok) return response
  const payload = await response.json().catch(() => null)
  const fallback = response.status >= 502 ? 'The RetractGuard server is not responding.' : `The request failed (HTTP ${response.status}).`
  throw new ApiError(payload?.error || fallback, {
    code: payload?.code, status: response.status, requestId: payload?.request_id, payload,
  })
}

const postJson = (path, body, signal) =>
  request(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal })

export const getHealth = () => request('/health').then((r) => r.json())
export const getMetrics = () => request('/metrics').then((r) => r.json())
export const predictDoi = (doi, signal) => postJson('/predict', { doi }, signal).then((r) => r.json())
export const analyseDocument = (body, signal) => postJson('/analyze-document', body, signal).then((r) => r.json())
export const downloadReport = (analysis) => postJson('/report', { analysis }).then((r) => r.blob())

/** XMLHttpRequest, because fetch cannot report how much of a file has been sent. */
export function uploadPdf(file, signal, onProgress) {
  return new Promise((resolve, reject) => {
    const form = new FormData()
    form.append('file', file)
    const xhr = new XMLHttpRequest()
    xhr.open('POST', '/api/upload')
    xhr.upload.onprogress = (event) => event.lengthComputable && onProgress?.(event.loaded / event.total)
    xhr.onerror = () => reject(new ApiError('The RetractGuard server could not be reached. Check that it is running, then try again.', { code: 'offline' }))
    xhr.onabort = () => reject(new DOMException('Upload cancelled', 'AbortError'))
    xhr.onload = () => {
      let payload = null
      try { payload = JSON.parse(xhr.responseText) } catch { /* handled below */ }
      if (xhr.status >= 200 && xhr.status < 300 && payload) return resolve(payload)
      return reject(new ApiError(payload?.error || `The upload failed (HTTP ${xhr.status}).`, { code: payload?.code, status: xhr.status, requestId: payload?.request_id, payload }))
    }
    signal?.addEventListener('abort', () => xhr.abort())
    xhr.send(form)
  })
}
