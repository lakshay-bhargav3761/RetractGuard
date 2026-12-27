import React from 'react'
import { RefreshCw, ShieldCheck } from 'lucide-react'

const STATUS = {
  checking: ['bg-outline', 'Checking server'],
  ready: ['bg-tone-low', 'Model ready'],
  degraded: ['bg-tone-moderate', 'Model unavailable'],
  offline: ['bg-tone-high', 'Server offline'],
}

export default function Navbar({ views, active, health, onRefresh }) {
  const [dot, label] = STATUS[health.state]
  return (
    <header className="sticky top-0 z-30 border-b border-outline-variant/40 bg-surface">
      <div className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-x-8 px-4 sm:px-6">
        <a href="#scanner" className="flex min-h-14 items-center gap-2.5 text-base font-semibold">
          <ShieldCheck className="h-5 w-5 text-primary" aria-hidden="true" />
          RetractGuard
        </a>
        <button type="button" onClick={onRefresh} title="Check the server again"
          className="flex min-h-11 items-center gap-2 text-sm text-outline hover:text-on-surface sm:order-last">
          <span className={`h-2 w-2 rounded-full ${dot}`} aria-hidden="true" />
          <span aria-live="polite">{label}</span>
          <RefreshCw className={`h-3.5 w-3.5 ${health.state === 'checking' ? 'animate-spin' : ''}`} aria-hidden="true" />
        </button>
        <nav aria-label="Main" className="flex w-full justify-between gap-4 sm:w-auto sm:flex-1 sm:justify-start sm:gap-7">
          {Object.entries(views).map(([id, name]) => (
            <a key={id} href={`#${id}`} aria-current={active === id ? 'page' : undefined}
              className={`-mb-px flex min-h-11 items-center border-b-2 text-sm font-medium transition-colors sm:min-h-14 ${
                active === id ? 'border-primary text-on-surface' : 'border-transparent text-outline hover:text-on-surface'}`}>
              {id === 'scanner' ? <><span className="sm:hidden">Scanner</span><span className="hidden sm:inline">{name}</span></>
                : id === 'analytics' ? <><span className="sm:hidden">Analytics</span><span className="hidden sm:inline">{name}</span></> : name}
            </a>
          ))}
        </nav>
      </div>
    </header>
  )
}
