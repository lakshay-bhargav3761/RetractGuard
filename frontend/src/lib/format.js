const DOI = /^10\.\d{4,9}\/\S+$/

export const cleanDoi = (value) =>
  value.trim().replace(/^https?:\/\/(?:dx\.)?doi\.org\//i, '').replace(/^doi:\s*/i, '').trim()

export const isDoi = (value) => DOI.test(value)

export function fileSize(bytes) {
  if (bytes == null) return ''
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toFixed(0)} KB`
  return `${(bytes / 1024 ** 2).toFixed(1)} MB`
}

export const num = (value, digits = 3) => (value == null ? 'n/a' : Number(value).toFixed(digits))
export const pct = (value, digits = 0) => (value == null ? 'n/a' : `${(100 * value).toFixed(digits)}%`)
export const range = (ci, digits = 2) => (ci ? `${num(ci[0], digits)} to ${num(ci[1], digits)}` : 'n/a')
export const count = (value) => (value == null ? 'n/a' : Number(value).toLocaleString('en-GB'))

export function longDate(iso) {
  if (!iso) return 'Unavailable'
  const date = new Date(iso.length === 10 ? `${iso}T00:00:00` : iso)
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric' })
}

export const dateTime = (iso) =>
  iso ? new Date(iso).toLocaleString('en-GB', { dateStyle: 'medium', timeStyle: 'short' }) : 'Unavailable'

/** SHAP contributions in probability units read better as points on the 0-100 scale. */
export const shapUnit = (unit) => (unit === 'probability' ? 'points' : unit)
export const contribution = (value, unit) => {
  const shown = unit === 'probability' ? (100 * value).toFixed(1) : Number(value).toFixed(2)
  if (Number(shown) === 0) return shown.replace('-', '')
  return `${value > 0 ? '+' : ''}${shown}`
}
/** A tiny probability as "about 7 in 10,000". */
export const oneIn = (rate) => {
  if (rate == null) return 'n/a'
  const base = rate < 0.001 ? 100000 : 10000
  return `${Math.max(1, Math.round(rate * base)).toLocaleString('en-GB')} in ${base.toLocaleString('en-GB')}`
}
