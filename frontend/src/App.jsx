import React, { useState, useEffect, useCallback } from 'react'
import Navbar from './components/Navbar'
import ScannerView from './components/ScannerView'
import AnalyticsView from './components/AnalyticsView'
import MethodologyView from './components/MethodologyView'

export default function App() {
  const [activeTab, setActiveTab] = useState('scanner')
  const [backendStatus, setBackendStatus] = useState({
    state: 'checking',
    detail: 'Checking Flask API health...',
    maxUploadMb: 20,
  })
  const [metrics, setMetrics] = useState(null)
  const [metricsLoading, setMetricsLoading] = useState(false)
  const [metricsError, setMetricsError] = useState('')

  const checkHealth = useCallback(async () => {
    setBackendStatus((prev) => ({ ...prev, state: 'checking' }))
    try {
      const res = await fetch('/api/health')
      if (!res.ok) throw new Error(`HTTP ${res.status}`)
      const data = await res.json()
      setBackendStatus({
        state: data.model_loaded ? 'healthy' : 'degraded',
        detail: data.model_loaded
          ? `${data.model_name} (Schema v${data.schema_version})`
          : data.error || 'Model artifact not loaded',
        maxUploadMb: data.max_upload_mb || 20,
      })
    } catch (err) {
      setBackendStatus({
        state: 'offline',
        detail: `Cannot reach Flask backend: ${err.message}`,
        maxUploadMb: 20,
      })
    }
  }, [])

  const loadMetrics = useCallback(async () => {
    setMetricsLoading(true)
    setMetricsError('')
    try {
      const res = await fetch('/api/metrics')
      const data = await res.json()
      if (!res.ok) {
        throw new Error(data.error || `HTTP ${res.status}`)
      }
      setMetrics(data)
    } catch (err) {
      setMetrics(null)
      setMetricsError(err.message || 'Failed to retrieve model evaluation metrics from Flask backend.')
    } finally {
      setMetricsLoading(false)
    }
  }, [])

  useEffect(() => {
    checkHealth()
    loadMetrics()
  }, [checkHealth, loadMetrics])

  return (
    <div className="min-h-screen bg-surface text-on-surface flex flex-col">
      <Navbar
        activeTab={activeTab}
        setActiveTab={setActiveTab}
        backendStatus={backendStatus}
        onRefreshHealth={checkHealth}
      />

      <main className="flex-1 w-full max-w-6xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
        {activeTab === 'scanner' && (
          <ScannerView maxUploadMb={backendStatus.maxUploadMb} />
        )}
        {activeTab === 'analytics' && (
          <AnalyticsView
            metrics={metrics}
            loading={metricsLoading}
            error={metricsError}
            onRetry={loadMetrics}
          />
        )}
        {activeTab === 'methodology' && <MethodologyView />}
      </main>

      <footer className="border-t border-outline-variant/25 py-5 mt-10">
        <div className="max-w-6xl mx-auto px-4 sm:px-6 lg:px-8 flex flex-col sm:flex-row items-center justify-between gap-2 text-xs text-outline">
          <span>RetractGuard — Academic Retraction Risk Analytics</span>
          <span className="font-mono">
            Data: Retraction Watch · OpenAlex · Crossref (Statistical Risk Indicator Only)
          </span>
        </div>
      </footer>
    </div>
  )
}
