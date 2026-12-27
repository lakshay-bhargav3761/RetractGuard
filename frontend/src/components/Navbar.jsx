import React from 'react'
import { ShieldCheck, RefreshCw, Search, BarChart3, BookOpen } from 'lucide-react'

export default function Navbar({ activeTab, setActiveTab, backendStatus, onRefreshHealth }) {
  const navItems = [
    { id: 'scanner', label: 'Paper Risk Scanner', icon: Search },
    { id: 'analytics', label: 'Model Analytics', icon: BarChart3 },
    { id: 'methodology', label: 'Methodology', icon: BookOpen },
  ]

  const isHealthy = backendStatus.state === 'healthy'
  const isDegraded = backendStatus.state === 'degraded'
  const isChecking = backendStatus.state === 'checking'

  const statusDot = isChecking
    ? 'bg-outline'
    : isHealthy
    ? 'bg-tertiary'
    : isDegraded
    ? 'bg-amber-400'
    : 'bg-error'

  const statusText = isChecking
    ? 'Checking API...'
    : isHealthy
    ? 'Backend Connected'
    : isDegraded
    ? 'Model Unavailable'
    : 'Backend Offline'

  return (
    <header className="sticky top-0 z-40 bg-surface/95 backdrop-blur-md border-b border-outline-variant/30">
      <div className="max-w-6xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="h-16 flex items-center justify-between gap-4">
          {/* Logo */}
          <button
            type="button"
            onClick={() => setActiveTab('scanner')}
            className="flex items-center gap-2.5 text-left focus:outline-none"
          >
            <div className="w-8 h-8 rounded-lg bg-primary-container/15 border border-primary-container/40 flex items-center justify-center shrink-0">
              <ShieldCheck className="w-4 h-4 text-primary" />
            </div>
            <span className="text-lg font-semibold tracking-tight text-on-surface">
              Retract<span className="text-primary">Guard</span>
            </span>
          </button>

          {/* Primary Navigation */}
          <nav className="hidden md:flex items-center gap-1 p-1 rounded-lg bg-surface-container-low border border-outline-variant/25">
            {navItems.map((item) => {
              const Icon = item.icon
              const active = activeTab === item.id
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setActiveTab(item.id)}
                  className={`inline-flex items-center gap-2 px-3.5 py-1.5 rounded-md text-xs font-medium transition-colors ${
                    active
                      ? 'bg-surface-container-high text-primary border border-outline-variant/40'
                      : 'text-on-surface-variant hover:text-on-surface hover:bg-surface-container'
                  }`}
                >
                  <Icon className="w-3.5 h-3.5" />
                  <span>{item.label}</span>
                </button>
              )
            })}
          </nav>

          {/* Genuine Backend Connection Indicator */}
          <div className="flex items-center gap-2 shrink-0">
            <div
              title={backendStatus.detail || statusText}
              className="inline-flex items-center gap-2 px-3 py-1.5 rounded-md bg-surface-container-low border border-outline-variant/30 text-xs font-mono"
            >
              <span className={`w-2 h-2 rounded-full ${statusDot}`} />
              <span className="text-on-surface-variant hidden sm:inline">{statusText}</span>
              <span className="text-on-surface-variant sm:hidden">
                {isHealthy ? 'API' : isDegraded ? 'Degraded' : 'Offline'}
              </span>
              <button
                type="button"
                onClick={onRefreshHealth}
                title="Refresh backend connection status"
                className="text-outline hover:text-on-surface transition-colors ml-0.5"
              >
                <RefreshCw className={`w-3 h-3 ${isChecking ? 'animate-spin' : ''}`} />
              </button>
            </div>
          </div>
        </div>

        {/* Mobile Navigation */}
        <nav className="flex md:hidden items-center gap-1 pb-3 overflow-x-auto">
          {navItems.map((item) => {
            const Icon = item.icon
            const active = activeTab === item.id
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setActiveTab(item.id)}
                className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-medium whitespace-nowrap transition-colors ${
                  active
                    ? 'bg-surface-container-high text-primary border border-outline-variant/40'
                    : 'text-on-surface-variant hover:text-on-surface bg-surface-container-low border border-outline-variant/20'
                }`}
              >
                <Icon className="w-3.5 h-3.5" />
                <span>{item.label}</span>
              </button>
            )
          })}
        </nav>
      </div>
    </header>
  )
}
