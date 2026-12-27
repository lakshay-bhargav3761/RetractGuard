import React, { useId, useRef, useState } from 'react'
import { AlertCircle, ChevronDown, Info, Loader2 } from 'lucide-react'

const BUTTONS = {
  primary: 'bg-primary text-surface hover:bg-on-surface disabled:hover:bg-primary',
  secondary: 'border border-outline-variant text-on-surface hover:border-outline hover:bg-surface-container-low',
  quiet: 'text-on-surface-variant hover:text-on-surface hover:bg-surface-container',
}

export function Button({ variant = 'primary', busy = false, icon: Icon, children, className = '', disabled, ...props }) {
  return (
    <button
      type="button"
      disabled={disabled || busy}
      className={`inline-flex min-h-11 items-center justify-center gap-2 rounded-lg px-4 text-sm font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50 ${BUTTONS[variant]} ${className}`}
      {...props}
    >
      {busy ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> : Icon && <Icon className="h-4 w-4" aria-hidden="true" />}
      {children}
    </button>
  )
}

export function TextField({ label, hint, error, className = '', mono = false, ...props }) {
  const id = useId()
  return (
    <div className={className}>
      <label htmlFor={id} className="mb-1.5 block text-sm font-medium text-on-surface">{label}</label>
      <input
        id={id}
        aria-invalid={Boolean(error)}
        aria-describedby={error || hint ? `${id}-note` : undefined}
        className={`h-11 w-full rounded-lg border bg-surface-container-lowest px-3.5 text-sm text-on-surface placeholder:text-outline ${
          mono ? 'font-mono' : ''} ${error ? 'border-raised' : 'border-outline-variant hover:border-outline'}`}
        {...props}
      />
      {(error || hint) && (
        <p id={`${id}-note`} role={error ? 'alert' : undefined} className={`mt-1.5 text-sm ${error ? 'text-raised-text' : 'text-outline'}`}>
          {error || hint}
        </p>
      )}
    </div>
  )
}

export function Notice({ tone = 'info', title, children, action }) {
  const Icon = tone === 'info' ? Info : AlertCircle
  return (
    <div role={tone === 'error' ? 'alert' : 'note'}
      className={`flex gap-3 rounded-lg border px-4 py-3.5 text-sm ${tone === 'info' ? 'border-outline-variant/60' : 'border-raised/50'}`}>
      <Icon className={`mt-0.5 h-4 w-4 shrink-0 ${tone === 'info' ? 'text-primary' : 'text-raised-text'}`} aria-hidden="true" />
      <div className="min-w-0 flex-1 leading-relaxed text-on-surface-variant">
        {title && <p className="font-medium text-on-surface">{title}</p>}
        {children}
        {action && <div className="mt-2.5">{action}</div>}
      </div>
    </div>
  )
}

export function Disclosure({ title, summary, defaultOpen = false, children }) {
  const [open, setOpen] = useState(defaultOpen)
  const id = useId()
  return (
    <div className="border-b border-outline-variant/50">
      <h3>
        <button type="button" aria-expanded={open} aria-controls={id} onClick={() => setOpen(!open)}
          className="flex min-h-14 w-full items-center gap-3 py-3 text-left">
          <span className="flex-1 font-medium text-on-surface">{title}</span>
          {summary && <span className="text-right text-sm text-outline">{summary}</span>}
          <ChevronDown className={`h-4 w-4 shrink-0 text-outline transition-transform ${open ? 'rotate-180' : ''}`} aria-hidden="true" />
        </button>
      </h3>
      {open && <div id={id} className="pb-6">{children}</div>}
    </div>
  )
}

/** Accessible tab list with arrow-key navigation. */
export function Tabs({ tabs, active, onChange, label, idBase }) {
  const refs = useRef({})
  const onKeyDown = (event) => {
    const index = tabs.findIndex((t) => t.id === active)
    const next = { ArrowRight: index + 1, ArrowLeft: index - 1, Home: 0, End: tabs.length - 1 }[event.key]
    if (next === undefined) return
    event.preventDefault()
    const tab = tabs[(next + tabs.length) % tabs.length]
    onChange(tab.id)
    refs.current[tab.id]?.focus()
  }
  return (
    <div role="tablist" aria-label={label} onKeyDown={onKeyDown} className={`flex flex-wrap border-b ${tabs.length > 3 ? 'justify-between sm:justify-start sm:gap-x-6' : 'gap-x-6'}  border-outline-variant/50`}>
      {tabs.map((tab) => {
        const selected = tab.id === active
        return (
          <button key={tab.id} ref={(el) => { refs.current[tab.id] = el }} type="button" role="tab" id={`${idBase}-tab-${tab.id}`}
            aria-selected={selected} aria-controls={`${idBase}-panel`} tabIndex={selected ? 0 : -1} onClick={() => onChange(tab.id)}
            className={`-mb-px min-h-11 border-b-2 text-sm font-medium transition-colors ${
              selected ? 'border-primary text-on-surface' : 'border-transparent text-outline hover:text-on-surface'}`}>
            {tab.label}
          </button>
        )
      })}
    </div>
  )
}

export const Skeleton = ({ className = '' }) => <div aria-hidden="true" className={`animate-pulse rounded bg-surface-container-high ${className}`} />

export function Section({ title, intro, children, className = '' }) {
  return (
    <section className={className}>
      <h2 className="text-lg font-semibold text-on-surface">{title}</h2>
      {intro && <p className="mt-1 max-w-prose text-sm leading-relaxed text-on-surface-variant">{intro}</p>}
      <div className="mt-5">{children}</div>
    </section>
  )
}

export function Facts({ items, className = 'sm:grid-cols-2' }) {
  return (
    <dl className={`grid gap-x-10 gap-y-4 ${className}`}>
      {items.map(([label, value]) => (
        <div key={label} className="min-w-0">
          <dt className="text-sm text-outline">{label}</dt>
          <dd className="mt-0.5 break-words text-sm leading-relaxed text-on-surface">{value ?? 'Unavailable'}</dd>
        </div>
      ))}
    </dl>
  )
}
