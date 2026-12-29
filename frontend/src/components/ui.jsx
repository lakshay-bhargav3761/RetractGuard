import React, { useId, useRef, useState } from 'react'
import { AlertCircle, ChevronDown, Info, Loader2, ShieldCheck } from 'lucide-react'

const BUTTONS = {
  primary: 'bg-primary text-surface hover:bg-on-surface disabled:hover:bg-primary',
  secondary: 'border border-outline-variant text-on-surface hover:border-outline hover:bg-surface-container',
  quiet: 'text-on-surface-variant hover:text-on-surface hover:bg-surface-container',
}

const BUTTON = 'inline-flex min-h-11 items-center justify-center gap-2 rounded-lg px-4 text-sm font-medium transition-colors'

export function Button({ variant = 'primary', busy = false, icon: Icon, children, className = '', disabled, ...props }) {
  return (
    <button
      type="button"
      disabled={disabled || busy}
      className={`${BUTTON} disabled:cursor-not-allowed disabled:opacity-50 ${BUTTONS[variant]} ${className}`}
      {...props}
    >
      {busy ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> : Icon && <Icon className="h-4 w-4" aria-hidden="true" />}
      {children}
    </button>
  )
}

/** A link that looks like a button, for moving to another page. */
export const ButtonLink = ({ variant = 'primary', className = '', children, ...props }) => (
  <a className={`${BUTTON} ${BUTTONS[variant]} ${className}`} {...props}>{children}</a>
)

export const Brand = () => (
  <a href="#home" className="flex min-h-14 w-fit items-center gap-2.5 text-base font-semibold">
    <span className="flex h-8 w-8 items-center justify-center rounded-lg border border-primary/30 bg-primary/10"><ShieldCheck className="h-[18px] w-[18px] text-primary" aria-hidden="true" /></span>
    RetractGuard
  </a>
)

export function TextField({ label, hint, error, className = '', mono = false, ...props }) {
  const id = useId()
  return (
    <div className={className}>
      <label htmlFor={id} className="mb-1.5 block text-sm font-medium text-on-surface">{label}</label>
      <input
        id={id}
        aria-invalid={Boolean(error)}
        aria-describedby={error || hint ? `${id}-note` : undefined}
        className={`h-11 w-full rounded-lg border bg-surface px-3.5 text-sm text-on-surface transition-colors placeholder:text-outline ${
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
      className={`flex gap-3 rounded-xl border px-4 py-3.5 text-sm ${{ info: 'border-line bg-surface-container-low', warning: 'border-[#bd9029]/50 bg-[#bd9029]/5' }[tone] || 'border-raised/50 bg-raised/5'}`}>
      <Icon className={`mt-0.5 h-4 w-4 shrink-0 ${{ info: 'text-primary', warning: 'text-[#d9ae4a]' }[tone] || 'text-raised-text'}`} aria-hidden="true" />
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
    <div className="border-b border-line last:border-b-0">
      <h3>
        <button type="button" aria-expanded={open} aria-controls={id} onClick={() => setOpen(!open)}
          className="group flex min-h-14 w-full items-center gap-3 py-3 text-left">
          <span className="flex-1 font-medium text-on-surface transition-colors group-hover:text-primary">{title}</span>
          {summary && <span className="text-right text-sm text-outline">{summary}</span>}
          <ChevronDown className={`h-4 w-4 shrink-0 text-outline transition-transform ${open ? 'rotate-180' : ''}`} aria-hidden="true" />
        </button>
      </h3>
      {open && <div id={id} className="rise pb-6">{children}</div>}
    </div>
  )
}

const TAB_STYLES = {
  line: {
    list: 'no-scrollbar gap-x-6 overflow-x-auto border-b border-line',
    tab: 'min-h-11 shrink-0 whitespace-nowrap border-b-2',
    on: 'border-primary text-on-surface', off: 'border-transparent text-outline hover:text-on-surface',
  },
  segment: {
    list: 'gap-1 rounded-lg border border-line bg-surface p-1',
    tab: 'min-h-10 flex-1 rounded-md px-3',
    on: 'bg-surface-container-high text-on-surface', off: 'text-outline hover:text-on-surface',
  },
}

/** Accessible tab list with arrow-key navigation. */
export function Tabs({ tabs, active, onChange, label, idBase, variant = 'line' }) {
  const refs = useRef({})
  const style = TAB_STYLES[variant]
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
    <div role="tablist" aria-label={label} onKeyDown={onKeyDown} className={`flex ${style.list}`}>
      {tabs.map((tab) => {
        const selected = tab.id === active
        return (
          <button key={tab.id} ref={(el) => { refs.current[tab.id] = el }} type="button" role="tab" id={`${idBase}-tab-${tab.id}`}
            aria-selected={selected} aria-controls={`${idBase}-panel`} tabIndex={selected ? 0 : -1} onClick={() => onChange(tab.id)}
            className={`text-sm font-medium outline-offset-[-2px] transition-colors ${style.tab} ${selected ? style.on : style.off}`}>
            {tab.label}
          </button>
        )
      })}
    </div>
  )
}

export const Skeleton = ({ className = '' }) => <div aria-hidden="true" className={`animate-pulse rounded bg-surface-container-high ${className}`} />

/** The one container used for grouped content on every page. */
export function Card({ title, intro, action, children, className = '', as: Tag = 'section', level: Level = 'h2', ...props }) {
  return (
    <Tag className={`card min-w-0 p-5 sm:p-6 ${className}`} {...props}>
      {title && (
        <div className="mb-5 flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
          <div className="min-w-0">
            <Level className="text-base font-semibold text-on-surface">{title}</Level>
            {intro && <p className="prose-text mt-1">{intro}</p>}
          </div>
          {action}
        </div>
      )}
      {children}
    </Tag>
  )
}

export function Facts({ items, className = 'sm:grid-cols-2' }) {
  return (
    <dl className={`grid gap-x-8 gap-y-4 ${className}`}>
      {items.map(([label, value]) => (
        <div key={label} className="min-w-0">
          <dt className="text-sm text-outline">{label}</dt>
          <dd className="mt-0.5 break-words text-sm leading-relaxed text-on-surface">{value ?? 'Unavailable'}</dd>
        </div>
      ))}
    </dl>
  )
}

export function DataTable({ caption, head, rows }) {
  return (
    <div className="overflow-x-auto" tabIndex={0} role="region" aria-label={caption}>
      <table className="w-full text-sm">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr className="border-b border-line text-xs text-outline">
            {head.map((h, i) => <th key={h} scope="col" className={`whitespace-nowrap py-2 font-medium ${i ? 'pl-4 text-right' : 'text-left'}`}>{h}</th>)}
          </tr>
        </thead>
        <tbody>
          {rows.map(([name, ...cells]) => (
            <tr key={name} className="border-b border-line/70 last:border-b-0">
              <th scope="row" className="py-2.5 text-left font-normal text-on-surface-variant">{name}</th>
              {cells.map((cell, i) => <td key={i} className="whitespace-nowrap pl-4 text-right tabular-nums">{cell}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

/** Short definition shown on hover, keyboard focus or tap. */
export function Hint({ label, children }) {
  const id = useId()
  const [open, setOpen] = useState(false)
  return (
    <span className="relative inline-flex">
      <button type="button" aria-label={`About ${label}`} aria-describedby={open ? id : undefined}
        onMouseEnter={() => setOpen(true)} onMouseLeave={() => setOpen(false)} onFocus={() => setOpen(true)} onBlur={() => setOpen(false)}
        onKeyDown={(e) => e.key === 'Escape' && setOpen(false)} onClick={() => setOpen(true)}
        className="-m-1.5 p-1.5 text-outline transition-colors hover:text-on-surface">
        <Info className="h-3.5 w-3.5" aria-hidden="true" />
      </button>
      {open && (
        <span id={id} role="tooltip" className="absolute right-0 top-full z-20 mt-2 w-56 rounded-lg border border-outline-variant bg-surface-container-high px-3 py-2 text-left text-xs font-normal leading-relaxed text-on-surface shadow-lg">
          {children}
        </span>
      )}
    </span>
  )
}

const LEVELS = { Low: 'bg-tone-low', Moderate: 'bg-tone-moderate', High: 'bg-tone-high' }
export const LEVEL_TEXT = { Low: 'text-tone-low', Moderate: 'text-tone-moderate', High: 'text-tone-high-text' }

/** Risk category as text plus one, two or three filled marks, so colour is never the only cue. */
export function RiskLevel({ level, className = '' }) {
  const filled = { Low: 1, Moderate: 2, High: 3 }[level]
  return (
    <span className={`inline-flex items-center gap-2.5 font-semibold ${LEVEL_TEXT[level]} ${className}`}>
      <span className="flex items-end gap-0.5" aria-hidden="true">
        {[1, 2, 3].map((i) => <span key={i} style={{ height: 4 + i * 4 }} className={`w-1 rounded-sm ${i <= filled ? LEVELS[level] : 'bg-surface-container-highest'}`} />)}
      </span>
      {level}
    </span>
  )
}

export class ErrorBoundary extends React.Component {
  state = { failed: false }

  static getDerivedStateFromError() { return { failed: true } }

  render() {
    if (!this.state.failed) return this.props.children
    return (
      <Notice tone="error" title="This page could not be displayed" action={<Button variant="secondary" onClick={() => window.location.reload()}>Reload the page</Button>}>
        <p>Something went wrong while drawing it. Reloading usually helps.</p>
      </Notice>
    )
  }
}
