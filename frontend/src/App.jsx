import React, { lazy, Suspense, useCallback, useEffect, useState } from 'react'
import Navbar from './components/Navbar'
import ScannerView from './components/ScannerView'
import { ErrorBoundary, Skeleton } from './components/ui'
import { getHealth, getMetrics } from './lib/api'

// Charts and long-form text load only when their page is opened.
const AnalyticsView = lazy(() => import('./components/AnalyticsView'))
const MethodologyView = lazy(() => import('./components/MethodologyView'))

const VIEWS = {
  scanner: 'Paper Risk Scanner',
  analytics: 'Model Analytics',
  methodology: 'Methodology',
}
const viewFromHash = () => {
  const id = window.location.hash.replace(/^#\/?/, '')
  return VIEWS[id] ? id : 'scanner'
}

export default function App() {
  const [view, setView] = useState(viewFromHash)
  const [health, setHealth] = useState({ state: 'checking' })
  const [metrics, setMetrics] = useState({ state: 'idle' })

  const checkHealth = useCallback(async () => {
    setHealth((previous) => ({ ...previous, state: 'checking' }))
    try {
      const data = await getHealth()
      setHealth({ state: data.model_loaded ? 'ready' : 'degraded', data })
    } catch (error) {
      setHealth({ state: 'offline', message: error.message })
    }
  }, [])

  const loadMetrics = useCallback(async () => {
    setMetrics({ state: 'loading' })
    try {
      setMetrics({ state: 'ready', data: await getMetrics() })
    } catch (error) {
      setMetrics({ state: 'error', message: error.message })
    }
  }, [])

  useEffect(() => {
    checkHealth()
    const onHash = () => {
      setView(viewFromHash())
      window.scrollTo(0, 0)
    }
    window.addEventListener('hashchange', onHash)
    return () => window.removeEventListener('hashchange', onHash)
  }, [checkHealth])

  // The scanner does not need the evaluation results, so they are fetched on the first visit elsewhere.
  useEffect(() => {
    if (view !== 'scanner' && metrics.state === 'idle') loadMetrics()
  }, [view, metrics.state, loadMetrics])

  // The API takes a few seconds to start, so keep trying while it is offline.
  useEffect(() => {
    if (health.state !== 'offline') return undefined
    const timer = setTimeout(() => { checkHealth(); if (metrics.state === 'error') loadMetrics() }, 5000)
    return () => clearTimeout(timer)
  }, [health, metrics.state, checkHealth, loadMetrics])

  useEffect(() => {
    document.title = `${VIEWS[view]} | RetractGuard`
  }, [view])

  return (
    <div className="flex min-h-screen flex-col">
      <a href="#main" onClick={(e) => { e.preventDefault(); document.getElementById('main').focus() }}
        className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-4 focus:z-50 focus:rounded focus:bg-primary focus:px-4 focus:py-2 focus:text-surface">
        Skip to content
      </a>
      <Navbar views={VIEWS} active={view} health={health} onRefresh={checkHealth} />
      <main id="main" tabIndex={-1} className="mx-auto w-full max-w-6xl flex-1 px-4 pb-20 pt-8 outline-none sm:px-6 sm:pt-12">
        {/* The scanner stays mounted so an analysis survives a look at another page. */}
        <div hidden={view !== 'scanner'}><ScannerView maxUploadMb={health.data?.max_upload_mb ?? 20} /></div>
        <ErrorBoundary key={view}>
          <Suspense fallback={<div aria-busy="true"><Skeleton className="h-8 w-64" /><Skeleton className="mt-8 h-80 w-full" /></div>}>
            {view === 'analytics' && <AnalyticsView metrics={metrics} onRetry={loadMetrics} />}
            {view === 'methodology' && <MethodologyView metrics={metrics.data} />}
          </Suspense>
        </ErrorBoundary>
      </main>
      <footer className="border-t border-line">
        <p className="mx-auto max-w-6xl px-4 py-6 text-sm leading-relaxed text-outline sm:px-6">
          RetractGuard estimates statistical patterns linked to retraction. It does not detect misconduct. Data from
          Retraction Watch, OpenAlex, Crossref and PubMed.
        </p>
      </footer>
    </div>
  )
}
