import React, { useState } from 'react'
import { AlertCircle, RefreshCw, X, Maximize2 } from 'lucide-react'

export default function AnalyticsView({ metrics, loading, error, onRetry }) {
  const [categoryFilter, setCategoryFilter] = useState('All')
  const [modalFig, setModalFig] = useState(null)

  if (loading) {
    return (
      <div className="py-20 flex flex-col items-center justify-center gap-3 text-on-surface-variant">
        <RefreshCw className="w-6 h-6 animate-spin text-primary" />
        <p className="text-sm font-mono">Loading model evaluation metrics from backend...</p>
      </div>
    )
  }

  if (error || !metrics) {
    return (
      <div className="bg-surface-container-low border border-error/40 rounded-xl p-6 space-y-4">
        <div className="flex items-start gap-3">
          <AlertCircle className="w-5 h-5 text-error shrink-0 mt-0.5" />
          <div className="space-y-1">
            <h2 className="text-base font-semibold text-on-surface">Model Analytics Unavailable</h2>
            <p className="text-sm text-on-surface-variant">
              {error || 'No evaluation metrics artifact was returned by the Flask backend.'}
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={onRetry}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-surface-container-high hover:bg-surface-variant border border-outline-variant/40 text-xs font-medium text-on-surface transition-colors"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          Retry Loading Metrics
        </button>
      </div>
    )
  }

  const kpis = metrics.kpis || {}
  const ds = metrics.dataset_summary || {}
  const cal = metrics.calibration || {}
  const imb = metrics.imbalance_comparison || {}
  const tempVal = metrics.temporal_validation || {}
  const grpVal = metrics.group_cv_validation || {}
  const threshVal = metrics.threshold_validation || {}
  const figures = metrics.figures || []

  const filteredFigs = figures.filter(
    (f) => categoryFilter === 'All' || f.category === categoryFilter
  )

  return (
    <div className="space-y-8">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
        <div className="space-y-1.5">
          <h1 className="text-2xl sm:text-3xl font-semibold tracking-tight text-on-surface">
            Model &amp; Exploratory Analytics
          </h1>
          <p className="text-sm text-on-surface-variant max-w-3xl">
            Measured outputs from the real Retraction Watch &amp; OpenAlex/Crossref dataset ({ds.total_papers ?? '—'} papers, schema v{metrics.schema_version}).
          </p>
        </div>
        <div className="text-xs font-mono text-outline">
          Selected Model: <span className="text-primary">{kpis.best_model}</span>
        </div>
      </div>

      {/* KPI Strip */}
      <section className="grid grid-cols-2 lg:grid-cols-5 gap-4">
        <div className="bg-surface-container-low border border-outline-variant/30 rounded-xl p-4 space-y-1">
          <span className="text-xs text-outline">Test PR-AUC</span>
          <div className="text-2xl font-semibold font-mono text-primary">
            {typeof kpis.pr_auc === 'number' ? kpis.pr_auc.toFixed(3) : 'Unavailable'}
          </div>
          <span className="text-[11px] text-on-surface-variant">Primary Imbalance Metric</span>
        </div>
        <div className="bg-surface-container-low border border-outline-variant/30 rounded-xl p-4 space-y-1">
          <span className="text-xs text-outline">Test ROC-AUC</span>
          <div className="text-2xl font-semibold font-mono text-secondary">
            {typeof kpis.roc_auc === 'number' ? kpis.roc_auc.toFixed(3) : 'Unavailable'}
          </div>
          <span className="text-[11px] text-on-surface-variant">Ranking Discrimination</span>
        </div>
        <div className="bg-surface-container-low border border-outline-variant/30 rounded-xl p-4 space-y-1">
          <span className="text-xs text-outline">Test F1-Score</span>
          <div className="text-2xl font-semibold font-mono text-tertiary">
            {typeof kpis.f1_score === 'number' ? kpis.f1_score.toFixed(3) : 'Unavailable'}
          </div>
          <span className="text-[11px] text-on-surface-variant">OOF-Validated Threshold</span>
        </div>
        <div className="bg-surface-container-low border border-outline-variant/30 rounded-xl p-4 space-y-1">
          <span className="text-xs text-outline">Calibrated Brier</span>
          <div className="text-2xl font-semibold font-mono text-on-surface">
            {typeof kpis.brier_score === 'number' ? kpis.brier_score.toFixed(3) : 'Unavailable'}
          </div>
          <span className="text-[11px] text-on-surface-variant">
            Uncal: {typeof cal.uncalibrated_test_brier === 'number' ? cal.uncalibrated_test_brier.toFixed(3) : '—'}
          </span>
        </div>
        <div className="bg-surface-container-low border border-outline-variant/30 rounded-xl p-4 space-y-1 col-span-2 lg:col-span-1">
          <span className="text-xs text-outline">Class Ratio</span>
          <div className="text-2xl font-semibold font-mono text-on-surface">
            {kpis.class_imbalance_ratio || '—'}
          </div>
          <span className="text-[11px] text-on-surface-variant">
            {ds.retracted_papers ?? 0} Retracted / {ds.control_papers ?? 0} Control
          </span>
        </div>
      </section>

      {/* Model Comparison Table */}
      <section className="bg-surface-container-low border border-outline-variant/30 rounded-xl p-5 sm:p-6 space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
          <div>
            <h2 className="text-base font-semibold text-on-surface">Cross-Model Test Evaluation</h2>
            <p className="text-xs text-on-surface-variant">
              All models trained strictly on the {ds.train_size ?? '80%'} training partition with in-fold preprocessing and evaluated on the untouched {ds.test_size ?? '20%'} test split.
            </p>
          </div>
          <span className="text-xs font-mono text-outline">Sorted by Test PR-AUC</span>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs font-mono border-collapse">
            <thead>
              <tr className="border-b border-outline-variant/30 text-outline">
                <th className="py-2.5 pr-4 font-medium">Model</th>
                <th className="py-2.5 px-3 font-medium">CV PR-AUC</th>
                <th className="py-2.5 px-3 font-medium">Precision</th>
                <th className="py-2.5 px-3 font-medium">Recall</th>
                <th className="py-2.5 px-3 font-medium">F1</th>
                <th className="py-2.5 px-3 font-medium">ROC-AUC</th>
                <th className="py-2.5 px-3 font-medium text-primary">PR-AUC</th>
                <th className="py-2.5 pl-3 font-medium">Brier</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-outline-variant/15">
              {(metrics.model_comparison || []).map((row) => (
                <tr key={row.model} className="hover:bg-surface-container/60 transition-colors">
                  <td className="py-2.5 pr-4 font-sans font-medium text-on-surface">{row.model}</td>
                  <td className="py-2.5 px-3 text-on-surface-variant">{row.cv_pr_auc?.toFixed(3)}</td>
                  <td className="py-2.5 px-3">{row.precision?.toFixed(3)}</td>
                  <td className="py-2.5 px-3">{row.recall?.toFixed(3)}</td>
                  <td className="py-2.5 px-3">{row.f1?.toFixed(3)}</td>
                  <td className="py-2.5 px-3">{row.roc_auc?.toFixed(3)}</td>
                  <td className="py-2.5 px-3 font-semibold text-primary">{row.pr_auc?.toFixed(3)}</td>
                  <td className="py-2.5 pl-3 text-on-surface-variant">{row.brier_score?.toFixed(3)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* Validation & Robustness Grid */}
      <section className="grid grid-cols-1 lg:grid-cols-3 gap-5">
        <div className="bg-surface-container-low border border-outline-variant/30 rounded-xl p-5 space-y-3">
          <h3 className="text-sm font-semibold text-on-surface">Imbalance Strategy (Train CV)</h3>
          <div className="space-y-2 text-xs font-mono">
            <div className="flex justify-between">
              <span className="text-on-surface-variant font-sans">SMOTE (In-Fold) PR-AUC</span>
              <span>{imb.smote_in_fold_cv_pr_auc?.toFixed(4) ?? '—'}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-on-surface-variant font-sans">Class-Weighted PR-AUC</span>
              <span>{imb.class_weighted_cv_pr_auc?.toFixed(4) ?? '—'}</span>
            </div>
            <div className="pt-2 border-t border-outline-variant/20 text-primary font-sans">
              Selected: {imb.selected_strategy || '—'}
            </div>
          </div>
        </div>

        <div className="bg-surface-container-low border border-outline-variant/30 rounded-xl p-5 space-y-3">
          <h3 className="text-sm font-semibold text-on-surface">Temporal &amp; Journal-Group Validation</h3>
          <div className="space-y-2 text-xs font-mono">
            <div className="flex justify-between">
              <span className="text-on-surface-variant font-sans">Temporal Split PR-AUC</span>
              <span>{typeof tempVal.pr_auc === 'number' ? tempVal.pr_auc.toFixed(3) : 'Unavailable'}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-on-surface-variant font-sans">Temporal ROC-AUC</span>
              <span>{typeof tempVal.roc_auc === 'number' ? tempVal.roc_auc.toFixed(3) : 'Unavailable'}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-on-surface-variant font-sans">Journal-Group CV PR-AUC</span>
              <span>{typeof grpVal.pr_auc === 'number' ? grpVal.pr_auc.toFixed(3) : 'Unavailable'}</span>
            </div>
            <div className="pt-2 border-t border-outline-variant/20 text-outline font-sans">
              {tempVal.validation_years ? `Future cohort: ${tempVal.validation_years}` : 'Journal-grouped 5-fold CV'}
            </div>
          </div>
        </div>

        <div className="bg-surface-container-low border border-outline-variant/30 rounded-xl p-5 space-y-3">
          <h3 className="text-sm font-semibold text-on-surface">Validated Operating Bands</h3>
          <div className="space-y-2 text-xs font-mono">
            {(threshVal.bands || []).map((b) => (
              <div key={b.band} className="flex items-center justify-between">
                <span className="text-on-surface-variant font-sans">{b.band}</span>
                <span>
                  OOF ret:{' '}
                  {typeof b.oof_observed_retraction_rate === 'number'
                    ? `${(b.oof_observed_retraction_rate * 100).toFixed(1)}% (n=${b.oof_count})`
                    : `n=${b.oof_count}`}
                </span>
              </div>
            ))}
            <div className="pt-2 border-t border-outline-variant/20 text-outline font-sans">
              OOF optimal F1 cutoff: {threshVal.oof_optimal_f1_threshold ?? '—'}
            </div>
          </div>
        </div>
      </section>

      {/* Figures Gallery */}
      <section className="bg-surface-container-low border border-outline-variant/30 rounded-xl p-5 sm:p-6 space-y-5">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold text-on-surface">Generated EDA &amp; Evaluation Plots</h2>
            <p className="text-xs text-on-surface-variant">
              Charts rendered directly from the executed pipeline over real data.
            </p>
          </div>
          <div className="flex items-center gap-1.5 flex-wrap">
            {['All', 'EDA', 'Modeling', 'Evaluation'].map((cat) => (
              <button
                key={cat}
                type="button"
                onClick={() => setCategoryFilter(cat)}
                className={`px-3 py-1 rounded-md text-xs font-medium transition-colors ${
                  categoryFilter === cat
                    ? 'bg-surface-container-high text-primary border border-outline-variant/50'
                    : 'bg-surface-container text-on-surface-variant hover:text-on-surface border border-transparent'
                }`}
              >
                {cat}
              </button>
            ))}
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {filteredFigs.map((fig) => (
            <button
              key={fig.id}
              type="button"
              onClick={() => setModalFig(fig)}
              className="group text-left bg-surface-container border border-outline-variant/30 hover:border-primary/50 rounded-xl overflow-hidden transition-colors flex flex-col"
            >
              <div className="relative aspect-[16/10] w-full bg-surface-container-lowest overflow-hidden">
                <img
                  src={`/api/figures/${fig.filename}`}
                  alt={fig.title}
                  loading="lazy"
                  className="w-full h-full object-contain p-1"
                />
                <div className="absolute top-2 right-2 opacity-0 group-hover:opacity-100 transition-opacity p-1.5 rounded bg-surface/85 border border-outline-variant/40 text-on-surface">
                  <Maximize2 className="w-3.5 h-3.5" />
                </div>
              </div>
              <div className="p-3 border-t border-outline-variant/20 flex items-center justify-between gap-2 w-full">
                <span className="text-xs font-medium text-on-surface truncate">{fig.title}</span>
                <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-surface-container-high text-outline uppercase shrink-0">
                  {fig.category}
                </span>
              </div>
            </button>
          ))}
        </div>
      </section>

      {/* Lightbox Modal */}
      {modalFig && (
        <div
          className="fixed inset-0 z-50 bg-surface/90 backdrop-blur-sm flex items-center justify-center p-4 sm:p-8"
          onClick={() => setModalFig(null)}
        >
          <div
            className="max-w-5xl w-full bg-surface-container-low border border-outline-variant/50 rounded-xl overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="px-4 py-3 border-b border-outline-variant/30 flex items-center justify-between gap-3">
              <div className="flex items-center gap-2 min-w-0">
                <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-surface-container-high text-primary uppercase">
                  {modalFig.category}
                </span>
                <h3 className="text-sm font-semibold text-on-surface truncate">{modalFig.title}</h3>
              </div>
              <button
                type="button"
                onClick={() => setModalFig(null)}
                className="p-1 text-outline hover:text-on-surface transition-colors"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="p-4 bg-surface-container-lowest flex items-center justify-center max-h-[80vh] overflow-auto">
              <img
                src={`/api/figures/${modalFig.filename}`}
                alt={modalFig.title}
                className="max-w-full max-h-[72vh] object-contain"
              />
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
